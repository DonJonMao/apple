"""Private source revision ledger and immutable analysis snapshots."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing, nullcontext
from datetime import datetime, timedelta, timezone
from time import perf_counter

from .publication import (
    PublicationPending,
    _instant_microseconds,
    ensure_publications_ready,
    published_read,
    source_publication_time,
)

EVENT_END = "COALESCE(json_extract(payload_json,'$.end_utc'),json_extract(payload_json,'$.measured_at'),json_extract(payload_json,'$.observed_at'))"
EVENT_END_SQL = f"julianday({EVENT_END})"
EVENT_START_SQL = "julianday(COALESCE(json_extract(payload_json,'$.start_utc'),json_extract(payload_json,'$.end_utc'),json_extract(payload_json,'$.measured_at'),json_extract(payload_json,'$.observed_at')))"
CANONICAL_TYPE_SQL = "json_extract(payload_json,'$.canonical_type')"
TYPE_EVENT_INDEX = "source_revision_type_window"
QUERY_PROJECTION_VERSION = "4.5"


def latest_visible_source(repo, table, cutoff_time, *, canonical_types=(), before=None, sources=()):
    """Recent confirmed observation, after resolving disputes and supersession."""
    if table not in _CURRENT_TABLES:
        raise ValueError("unsupported_source_table")
    end = _when(cutoff_time).astimezone(timezone.utc) + timedelta(microseconds=1)
    if before:
        end = min(end, _when(before))

    def eligible(row):
        name = row.get("source_name") or row.get("source_bundle_id") or row.get("source")
        return (not sources or name in sources) and _end(row) and _when(_end(row)) < end

    if table == "workout":
        return max(filter(eligible, samples_as_of(repo, cutoff_time, table)),
                   key=lambda r: _when(_end(r)), default=None)

    # Seek to an occupied part of the time index. A candidate only locates
    # the next page, it never decides which revision or provider wins.
    clauses, args = ["table_name=?"], [table]
    if canonical_types:
        clauses.append(CANONICAL_TYPE_SQL + " IN (" + ",".join("?" for _ in canonical_types) + ")")
        args.extend(canonical_types)
    index = TYPE_EVENT_INDEX if canonical_types else "source_revision_event_window"
    seek = f"""SELECT {EVENT_END} FROM source_revision INDEXED BY {index}
               WHERE {" AND ".join(clauses)} AND {EVENT_END_SQL}<=julianday(?)+0.001/86400
               AND healthzip_instant_us({EVENT_END})<? ORDER BY {EVENT_END_SQL} DESC LIMIT 1"""
    with nullcontext() if repo.conn.in_transaction else published_read(repo):
        width = timedelta(hours=12)
        while peak := repo.one(seek, (*args, end.isoformat(), _instant_microseconds(end))):
            stamp = _when(peak[0]).astimezone(timezone.utc)
            start = stamp - min(width, stamp - datetime.min.replace(tzinfo=timezone.utc))
            rows = samples_as_of(repo, cutoff_time, table, canonical_types=canonical_types,
                                 window_start=start.isoformat(), window_end=end.isoformat())
            best = max(filter(eligible, rows), key=lambda r: _when(_end(r)), default=None)
            if best:
                return best
            end = start
            width *= 2
    return None


def _revision_triggers(conn, table, columns):
    pairs = ",".join(f"'{key}',NEW.\"{key}\"" for key in columns)
    for operation in ("INSERT", "UPDATE"):
        name = f"ledger_{table}_{operation.lower()}"
        conn.execute(f"DROP TRIGGER IF EXISTS {name}")
        # Table changes are internal constants, never imported identifiers.
        conn.execute(f"""CREATE TRIGGER IF NOT EXISTS {name} AFTER {operation} ON {table}
            BEGIN
              INSERT INTO source_revision(table_name,record_id,available_at,payload_json,temporal_provenance)
              VALUES('{table}',NEW.id,strftime('%Y-%m-%dT%H:%M:%fZ','now'),
                     json_object({pairs}),'locally_observed');
              UPDATE analysis_run SET invalidated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE invalidated_at IS NULL;
            END""")


def migrate_temporal(conn: sqlite3.Connection) -> None:
    # Extend only the subjective ledger. Signed payloads and old observations
    # remain unmodified, with no implied exclusion of an exercise.
    columns = [r[1] for r in conn.execute("PRAGMA table_info(subjective_log)")]
    if "action_scope_json" not in columns:
        conn.execute("ALTER TABLE subjective_log ADD COLUMN action_scope_json TEXT")
        if "movement_impact" in columns:
            _revision_triggers(conn, "subjective_log", [*columns, "action_scope_json"])
    marker = conn.execute("SELECT value FROM schema_meta WHERE key='temporal_query_projection'").fetchone()
    if marker and marker[0] == QUERY_PROJECTION_VERSION:
        return
    if marker and marker[0] in {"4.3", "4.4"}:
        # Existing ledger bytes and indexes are already valid. Upgrade only
        # the new query index and dependency triggers, without rewriting data.
        _migrate_scoped_queries(conn)
        return
    conn.execute("""CREATE TABLE IF NOT EXISTS source_revision (
        revision_id INTEGER PRIMARY KEY, table_name TEXT NOT NULL, record_id INTEGER NOT NULL,
        available_at TEXT NOT NULL, payload_json TEXT NOT NULL, temporal_provenance TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS source_revision_lookup ON source_revision(table_name,record_id,available_at)")
    conn.execute("""CREATE TABLE IF NOT EXISTS analysis_run (
        run_id TEXT PRIMARY KEY, cutoff_time TEXT NOT NULL, computed_at TEXT NOT NULL,
        algorithm_version TEXT NOT NULL, data_hash TEXT NOT NULL, result_json TEXT NOT NULL,
        invalidated_at TEXT)""")
    for table in ("health_sample", "workout", "subjective_log", "body_measurement"):
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        for name in ("available_at", "invalidated_at", "temporal_provenance"):
            if name not in columns:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} TEXT")
        if table == "subjective_log":
            existing = {row[1] for row in conn.execute("PRAGMA table_info(subjective_log)")}
            for name in ("observed_at", "scale_version", "anchors", "muscle", "side", "pain", "location", "movement_impact"):
                if name not in existing:
                    conn.execute(f"ALTER TABLE subjective_log ADD COLUMN {name} TEXT")
        columns = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
        # A migrated record with no historical visibility remains unknown. Do
        # not fabricate a prior available_at from its physiological timestamp.
        conn.execute(f"UPDATE {table} SET temporal_provenance='legacy_visibility_unknown' WHERE temporal_provenance IS NULL")
        # Existing exports are visible now, although their availability before
        # this migration is unknown. A migration-time baseline keeps them in
        # current descriptive views without backdating them into past decisions.
        initial_pairs = ",".join(f"'{key}',source_row.\"{key}\"" for key in columns)
        conn.execute(f"""INSERT INTO source_revision(table_name,record_id,available_at,payload_json,temporal_provenance)
            SELECT ?,source_row.id,strftime('%Y-%m-%dT%H:%M:%fZ','now'),json_object({initial_pairs}),
                   'observed_at_migration_historical_visibility_unknown'
            FROM {table} AS source_row
            WHERE NOT EXISTS (SELECT 1 FROM source_revision r WHERE r.table_name=? AND r.record_id=source_row.id)
            """, (table, table))
        _revision_triggers(conn, table, columns)

    # Index expressions project immutable payloads inside SQLite. They remain
    # correct for old revisions and explicit availability corrections alike.
    conn.execute("DROP INDEX IF EXISTS source_revision_event_window")
    conn.execute(f"CREATE INDEX source_revision_event_window ON source_revision(table_name,{EVENT_END_SQL},{EVENT_START_SQL})")
    conn.execute("CREATE INDEX IF NOT EXISTS source_revision_record_versions ON source_revision(table_name,record_id,revision_id DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS analysis_run_invalidation ON analysis_run(invalidated_at)")
    for table, field in (("health_sample", "end_utc"), ("workout", "end_utc"),
                         ("body_measurement", "measured_at"), ("subjective_log", "observed_at")):
        conn.execute(f"CREATE INDEX IF NOT EXISTS current_{table}_support ON {table}(julianday({field}))")
    conn.execute("INSERT OR IGNORE INTO schema_meta(key,value) VALUES('source_data_version','0')")
    for operation in ("INSERT", "UPDATE", "DELETE"):
        conn.execute(f"""CREATE TRIGGER IF NOT EXISTS source_version_{operation.lower()}
            AFTER {operation} ON source_revision BEGIN
            UPDATE schema_meta SET value=CAST(value AS INTEGER)+1 WHERE key='source_data_version';
            END""")
    _migrate_scoped_queries(conn)


def _migrate_scoped_queries(conn):
    conn.execute(f"CREATE INDEX IF NOT EXISTS source_revision_type_window ON source_revision(table_name,{CANONICAL_TYPE_SQL},{EVENT_END_SQL},{EVENT_START_SQL},record_id)")
    for operation in ("INSERT", "UPDATE", "DELETE"):
        # These are cache dependency versions, not scientific data. Bump all
        # historical types associated with the changed identity: resolving a
        # correction away from a type must invalidate that type's old result.
        reference = "OLD" if operation == "DELETE" else "NEW"
        conn.execute(f"DROP TRIGGER IF EXISTS source_domain_{operation.lower()}")
        old = (" UNION SELECT OLD.table_name,COALESCE(json_extract(OLD.payload_json,'$.canonical_type'),'*')"
               if operation in {"UPDATE", "DELETE"} else "")
        conn.execute(f"""CREATE TRIGGER source_domain_{operation.lower()}
            AFTER {operation} ON source_revision BEGIN
            INSERT INTO schema_meta(key,value)
              SELECT 'source_domain:' || domain_table || ':' || domain_type, '1' FROM (
                SELECT table_name AS domain_table,COALESCE({CANONICAL_TYPE_SQL},'*') AS domain_type
                FROM source_revision WHERE table_name={reference}.table_name AND record_id={reference}.record_id
                UNION SELECT {reference}.table_name,'*' {old}
              ) WHERE true
              ON CONFLICT(key) DO UPDATE SET value=CAST(value AS INTEGER)+1;
            END""")
    conn.execute("INSERT OR REPLACE INTO schema_meta(key,value) VALUES('temporal_query_projection',?)", (QUERY_PROJECTION_VERSION,))


_CURRENT_TABLES = {"health_sample", "workout", "subjective_log", "body_measurement"}
_CHILDREN = {"workout_statistic", "workout_event"}


def _when(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("query_time_requires_timezone")
    return parsed


def _bounds(window_start, window_end):
    if bool(window_start) != bool(window_end):
        raise ValueError("query_window_requires_both_bounds")
    if not window_start:
        return None
    start, end = _when(window_start), _when(window_end)
    if start >= end:
        raise ValueError("query_window_must_be_positive")
    return start, end


def _end(row):
    return row.get("end_utc") or row.get("measured_at") or row.get("observed_at")


def _supported(row, bounds):
    if bounds is None:
        return True
    stamp = _end(row)
    if not stamp:
        return False
    start, end = bounds
    first, last = _when(row.get("start_utc") or stamp), _when(stamp)
    # Keep both end-dated measurements and intervals overlapping the window.
    # The metric owns the distinction between a completed event and duration.
    return start <= last < end or (last > start and first < end)


def _candidate_ids(table, window_start, window_end, types, raw):
    clauses, args = ["table_name=?"], [table]
    if types:
        clauses.append(CANONICAL_TYPE_SQL + " IN (" + ",".join("?" for _ in types) + ")")
        args.extend(types)
    if window_start and (table != "workout" or raw):
        # SQLite's coarse Julian days only nominate rows. A workout interval
        # may be disputed by another provider or a version on a different day.
        clauses.extend((f"{EVENT_END_SQL}>=julianday(?)-0.001/86400",
                        f"{EVENT_START_SQL}<=julianday(?)+0.001/86400"))
        args.extend((window_start, window_end))
    index = f" INDEXED BY {TYPE_EVENT_INDEX}" if types else ""
    candidates = "FROM source_revision" + index + " WHERE " + " AND ".join(clauses)
    if not window_start or table != "health_sample" or raw:
        return "SELECT DISTINCT record_id " + candidates, args
    # A different physical row can carry a correction or a tombstone outside
    # the period. Expand only types with an identified candidate. Membership
    # in this superset grants no authority to merge, suppress or select a row.
    identified = """(json_extract(payload_json,'$.source_record_id') IS NOT NULL
                   OR instr(payload_json,'HKMetadataKeySyncIdentifier')>0)"""
    return f"""WITH seed AS (
        SELECT record_id, CASE WHEN {identified} THEN {CANONICAL_TYPE_SQL} END AS linked_type
        {candidates})
        SELECT record_id FROM seed UNION
        SELECT record_id FROM source_revision INDEXED BY {TYPE_EVENT_INDEX}
        WHERE table_name='health_sample' AND {CANONICAL_TYPE_SQL} IN
            (SELECT linked_type FROM seed WHERE linked_type IS NOT NULL) AND {identified}""", args


def _select(repo, table, rows, bounds, types, *, excluded=None, include_pending=False,
            include_deleted=False, cutoff_time=None):
    if not include_deleted:
        if table == "health_sample":
            from .sample_identity import select_samples

            rejected = [] if excluded is not None else None
            rows = select_samples(repo.conn, rows, excluded=rejected, include_pending=include_pending)
            if rejected is not None:
                excluded.extend(row for row in rejected if _supported(row, bounds)
                                and (not types or row.get("canonical_type") in types))
        elif table == "workout":
            from .apple_intervals import visible_intervals

            rows = visible_intervals(rows, repo.conn, include_pending=include_pending)
        elif table in _CHILDREN and rows:
            from .apple_history import visible_children

            parents = samples_as_of(repo, cutoff_time, "workout")
            rows = visible_children(table, rows, parents)
        else:
            rows = [r for r in rows if r.get("record_status", "active") == "active"]
    return [r for r in rows if (not types or r.get("canonical_type") in types) and _supported(r, bounds)]


def samples_as_of(repo, cutoff_time: str, table: str = "health_sample", *,
                  window_start=None, window_end=None, canonical_types=None, timings=None,
                  include_deleted=False, include_revision_ids=False, include_pending=False,
                  excluded=None) -> list[dict]:
    """Resolve published physical revisions, then identities, then exact support."""
    if table not in _CURRENT_TABLES | _CHILDREN | {"activity_summary", "nutrition_day", "cycle_event"}:
        raise ValueError("unsupported_source_table")
    cutoff = _when(cutoff_time)
    bounds = _bounds(window_start, window_end)
    candidate, args = _candidate_ids(table, window_start, window_end, canonical_types, include_deleted)
    started = perf_counter()
    with nullcontext() if repo.conn.in_transaction else published_read(repo):
        visible = source_publication_time(repo.conn)
        rows = repo.rows(f"""SELECT revision_id,record_id,{visible} AS available_at,
                       payload_json,temporal_provenance FROM source_revision
                       WHERE table_name=? AND record_id IN ({candidate})
                       AND julianday(available_at)<=julianday(?)+0.001/86400
                       ORDER BY record_id,revision_id DESC""", (table, *args, cutoff_time))
        queried = perf_counter()
        latest = {}
        for row in rows:
            uid = row["record_id"]
            if uid in latest or row["available_at"] is None or _when(row["available_at"]) > cutoff:
                continue
            payload = json.loads(row["payload_json"])
            payload["available_at"] = row["available_at"]
            payload["temporal_provenance"] = row["temporal_provenance"]
            if include_revision_ids or table == "health_sample":
                payload["source_revision_id"] = row["revision_id"]
            latest[uid] = payload
        selected = _select(repo, table, list(latest.values()), bounds, canonical_types,
                           excluded=excluded, include_pending=include_pending,
                           include_deleted=include_deleted, cutoff_time=cutoff_time)
    if timings is not None:
        timings["sqlite_query_ms"] = timings.get("sqlite_query_ms", 0) + (queried - started) * 1000
        timings["revision_decode_ms"] = timings.get("revision_decode_ms", 0) + (perf_counter() - queried) * 1000
        timings["candidate_revision_rows"] = timings.get("candidate_revision_rows", 0) + len(rows)
    return selected


def current_source_rows(repo, table, *, window_start=None, window_end=None, canonical_types=None,
                        excluded=None, preview=False):
    """Current facts. Only an explicit local preview may include the caller's staged edits."""
    if table not in _CURRENT_TABLES:
        raise ValueError("unsupported_source_table")
    bounds = _bounds(window_start, window_end)
    clauses, args = [], []
    if canonical_types:
        clauses.append("entry.canonical_type IN (" + ",".join("?" for _ in canonical_types) + ")")
        args.extend(canonical_types)
    with nullcontext() if repo.conn.in_transaction else published_read(repo):
        # Join the current revision *before* checking publication. A missing
        # membership cannot promote an older version or masquerade as legacy.
        if ensure_publications_ready(repo.conn, include_unsealed=not preview):
            if preview and (staged := repo.one("SELECT sequence FROM fact_publication WHERE sealed=0")):
                # Raw SQLite commits can also leave an unsealed sequence. Only
                # the writer sees a sequence absent from the committed file.
                with closing(sqlite3.connect(repo.path.resolve().as_uri() + "?mode=ro", uri=True)) as peer:
                    if peer.execute("SELECT 1 FROM fact_publication WHERE sequence=?", (staged[0],)).fetchone():
                        raise PublicationPending("存在未确认的发布，不能作为本地预览。")
            clauses.append("""EXISTS (SELECT 1 FROM source_publication m
                LEFT JOIN fact_publication p USING(sequence) WHERE m.revision_id=revision.revision_id
                AND (m.sequence IS NULL OR p.sequence IS NOT NULL))""")
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        rows = [dict(r, retrospective=True) for r in repo.rows(
            f"""SELECT entry.*,revision.revision_id AS source_revision_id FROM {table} AS entry
                JOIN source_revision AS revision ON revision.revision_id=(
                    SELECT max(revision_id) FROM source_revision WHERE table_name=? AND record_id=entry.id)
                {where} ORDER BY entry.id""", (table, *args))]
        return _select(repo, table, rows, bounds, canonical_types, excluded=excluded)
