"""Review uncertain Apple measurements without replacing signed or historical facts."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from dataclasses import field as data_field
from uuid import UUID

from healthzip.db.source_writes import (
    apply_weight_status,
    can_observe,
    observe_legacy_statistic,
    retire_statistic_revisions,
    update_apple_workout,
)
from healthzip.normalize import parse_apple_datetime, quantity_value, stable_fingerprint


def _entries(row):
    try:
        entries = json.loads(row["metadata_json"] or "{}").get("MetadataEntry", [])
    except (ValueError, TypeError, AttributeError):
        return {}
    if not isinstance(entries, list):
        return {}
    values = defaultdict(set)
    for entry in entries:
        if (
            isinstance(entry, dict)
            and isinstance(entry.get("key"), str)
            and isinstance(entry.get("value"), str)
        ):
            values[entry["key"]].add(entry["value"].strip())
    return {key: next(iter(items)) for key, items in values.items() if len(items) == 1}


@dataclass(eq=False)
class _Group:
    aliases: set = data_field(default_factory=set)
    ids: set = data_field(default_factory=set)


def index_aliases(index, aliases, uid):
    """Share one membership set across every alias, including bridges between older exports."""
    group = None
    for key in aliases:
        if group is None:
            group = index.get(key) or _Group()
        elif key in index and index[key] is not group:
            other = index[key]
            group.aliases.update(other.aliases)
            group.ids.update(other.ids)
            for alias in other.aliases:
                index[alias] = group
        group.aliases.add(key)
        index[key] = group
    if group:
        group.ids.add(uid)
        return group.ids
    return None


def _weight_aliases(row):
    # Neither source ID has priority. A matching alias identifies a reason
    # to review, never authority to replace. Never join across devices or times.
    if not row["source_name"] or not row["start_utc"]:
        return
    scope = row["source_name"], row["device"], row["start_utc"], row["end_utc"]
    if sync := _entries(row).get("HKMetadataKeySyncIdentifier"):
        yield *scope, "sync", sync
    # A free-form XML id is not necessarily a durable UUID.
    try:
        raw = json.loads(row["metadata_json"] or "{}").get("uuid")
        if raw and raw == row["source_record_id"] and (identifier := UUID(raw)).int:
            yield *scope, "uuid", identifier.hex
    except (AttributeError, ValueError, TypeError):
        return


def _weight_groups(rows):
    index, records = {}, []
    for row in rows:
        index_aliases(index, _weight_aliases(row), len(records))
        records.append(row)
    for group in dict.fromkeys(index.values()):
        # An archived rejection may be the only link between partial IDs.
        # It is evidence for grouping, never a selectable measurement.
        current = [records[i] for i in sorted(group.ids) if records[i]["record_status"] != "superseded"]
        if current:
            yield current


def uuid_weight_collisions(conn):
    """Unreviewed current groups, including legacy rows missing either alias."""
    independent = [
        set(json.loads(r[0]))
        for r in conn.execute(
            "SELECT members_json FROM apple_weight_decision WHERE selection='independent'"
        )
    ]
    rows = conn.execute("""SELECT * FROM health_sample WHERE source_kind='apple_zip'
            AND canonical_type='body_mass_kg' AND record_status IN ('active','pending_review','superseded')
            ORDER BY id""")
    for group in _weight_groups(rows):
        if len(group) < 2:
            continue
        members = {row["fingerprint"] for row in group}
        active = [row["id"] for row in group if row["record_status"] == "active"]
        if active and not any(members <= saved for saved in independent):
            yield active


def migrate_weight_aliases(conn):
    """Append pending revisions without editing earlier facts or prior decisions."""
    ids = [uid for group in uuid_weight_collisions(conn) for uid in group]
    if ids:
        apply_weight_status(conn, (
            ("pending_review", row[0]) for row in conn.execute(
                "SELECT fingerprint FROM health_sample WHERE id IN (SELECT value FROM json_each(?))",
                (json.dumps(ids),))
        ), pending=False)


def semantic_metadata(meta):
    """Compare XML entries as a multiset without reordering the stored source."""
    if not isinstance(meta, dict) or not isinstance(meta.get("MetadataEntry"), list):
        return meta
    ordered = sorted(meta["MetadataEntry"], key=lambda item: json.dumps(item, sort_keys=True))
    return {**meta, "MetadataEntry": ordered}


def _weight_identity(row):
    # Earlier readers hashed the XML sequence. Compare content across both
    # formats, including rejected variants, without rewriting their hashes.
    try:
        meta = json.loads(row["metadata_json"] or "{}")
    except (ValueError, TypeError):
        meta = row["metadata_json"]
    if isinstance(meta, dict):
        meta.pop("unit_normalization", None)
        meta.pop("original_timestamps", None)
    return stable_fingerprint(
        [
            row[k]
            for k in (
                "raw_type",
                "raw_value",
                "raw_unit",
                "start_utc",
                "end_utc",
                "creation_utc",
                "source_name",
                "source_version",
                "device",
                "source_record_id",
            )
        ]
        + [semantic_metadata(meta)]
    )


def insert_apple_weight(repo, batch_id, data):
    if not repo.conn.in_transaction:
        repo.conn.begin_write()
    rows = repo.rows(
        """SELECT * FROM health_sample WHERE source_kind='apple_zip'
           AND canonical_type='body_mass_kg' AND logical_key=?""",
        (data["logical_key"],),
    )
    identity = _weight_identity(data)
    if any(_weight_identity(row) == identity for row in rows):
        return False
    if not any(_weight_aliases(data)):
        return repo.insert_sample(batch_id, data)
    rows = repo.rows(
        """SELECT * FROM health_sample WHERE source_kind='apple_zip' AND canonical_type='body_mass_kg'
           AND start_utc=? AND record_status IN ('active','pending_review','superseded')""",
        (data["start_utc"],),
    )
    # The incoming pair can bridge two previously separate partial records.
    peers = next(group[1:] for group in _weight_groups([data, *rows]) if group[0] is data)
    if not peers:
        return repo.insert_sample(batch_id, data)
    repo.conn.execute("SAVEPOINT apple_measurement")
    try:
        inserted = repo.insert_sample(batch_id, {**data, "record_status": "pending_review"})
        if inserted:
            apply_weight_status(repo.conn, (
                ("pending_review", peer["fingerprint"]) for peer in peers if peer["record_status"] == "active"
            ), pending=False)
    except BaseException:
        repo.conn.execute("ROLLBACK TO apple_measurement")
        raise
    finally:
        repo.conn.execute("RELEASE apple_measurement")
    return inserted


def pending_weights(repo):
    """Tokens cover the exact records and their revisions, including competing writes."""
    pending = repo.rows("""SELECT h.*, (SELECT max(revision_id) FROM source_revision
                       WHERE table_name='health_sample' AND record_id=h.id) AS revision
                       FROM health_sample h WHERE record_status IN ('pending_review','superseded')
                       AND start_utc IN (SELECT start_utc FROM health_sample WHERE record_status='pending_review')
                       AND source_kind='apple_zip' AND canonical_type='body_mass_kg'
                       ORDER BY start_utc DESC, fingerprint""")
    output = []
    for rows in _weight_groups(map(dict, pending)):
        token = stable_fingerprint([repo.workspace_uuid, repo.activation_id,
                                    [(row["fingerprint"], row["revision"]) for row in rows]])
        output.append(
            {
                "token": token,
                "identity": "sync"
                if any(_entries(r).get("HKMetadataKeySyncIdentifier") for r in rows)
                else "uuid",
                "source": rows[0]["source_name"],
                "measured": rows[0]["start_utc"],
                "device": rows[0]["device"],
                "variants": [
                    {
                        "fingerprint": row["fingerprint"],
                        "raw": row["raw_value"],
                        "unit": row["raw_unit"],
                        "kg": quantity_value(row)["value"],
                        "version": _entries(row).get("HKMetadataKeySyncVersion"),
                        "received": row["created_at"],
                    }
                    for row in rows
                ],
            }
        )
    return output


def resolve_weight(repo, token, choice):
    """Only the reviewed versions may be accepted. Previously rejected bytes stay archived."""
    with repo.transaction(immediate=True) as conn:
        group = next((g for g in pending_weights(repo) if g["token"] == token), None)
        if not group:
            raise ValueError("stale_weight_review")
        variants = group["variants"]
        members = [v["fingerprint"] for v in variants]
        if choice != "independent" and choice not in members:
            raise ValueError("invalid_weight_choice")
        if any(
            not v["kg"] or v["kg"] <= 0
            for v in variants
            if choice in ("independent", v["fingerprint"])
        ):
            raise ValueError("invalid_weight_unit")
        conn.execute(
            """INSERT INTO apple_weight_decision(token, members_json, selection, saved_at)
                        VALUES(?,?,?,strftime('%Y-%m-%dT%H:%M:%fZ','now'))""",
            (token, json.dumps(members), choice),
        )
        apply_weight_status(conn, (
            ("active" if choice in ("independent", member) else "superseded", member)
            for member in members
        ), pending=True)


def _child_identity(table, child, *, numbered=True):
    def moment(raw):
        return parse_apple_datetime(raw)[0] or raw

    try:
        meta = json.loads(child["metadata_json"] or "{}")
    except (ValueError, TypeError):
        meta = child["metadata_json"]
    if table == "workout_statistic":
        if isinstance(meta, dict) and (source := meta.pop("$healthzip_observation", None)) and numbered:
            meta["$healthzip_observation"] = source["version"]
        parts = [
            child["raw_type"],
            moment(child["statistic_start"]),
            moment(child["statistic_end"]),
            child["average_value"],
            child["minimum_value"],
            child["maximum_value"],
            child["sum_value"],
            child["unit"],
        ]
    else:
        parts = [child["event_type"], moment(child["event_date"]), child["duration_seconds"]]
        if isinstance(meta, dict):
            meta = {k: v for k, v in meta.items() if k not in ("type", "date", "duration")}
    return stable_fingerprint([parts, semantic_metadata(meta)])


def sync_number(value):
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 19:
        number = int(value)
        if number < 2**63:
            return number
    return None


def append_children(repo, workout_id, workout, batch_id):
    """Write the multiset difference. A repeated parent may have *new* events."""
    from healthzip.db.apple_measurements import ACTIVE_ENERGY, trusted_id

    version = _entries(workout).get("HKMetadataKeySyncVersion")
    numbered = trusted_id(workout) and (workout["device"] or "").strip() and sync_number(version) is not None
    linked = False
    added = {"statistics": 0, "events": 0}
    for table, field in (("workout_statistic", "statistics"), ("workout_event", "events")):
        if not workout.get(field):
            continue
        existing = defaultdict(list)
        for row in repo.rows(
            f"SELECT * FROM {table} WHERE workout_id=? AND record_status IN ('active','pending_review','superseded')",
            (workout_id,),
        ):
            existing[_child_identity(table, row, numbered=numbered)].append(row)
        for item in workout[field]:
            # Whole-workout energy has its own explicit user selection.
            # Non-energy statistics have no header decision. Keep their
            # source version even for a parent with no measurements.
            source = None
            if (numbered and field == "statistics" and item.get("raw_type")
                    and item["raw_type"] != ACTIVE_ENERGY and item.get("start") and item.get("end")):
                source = {"version": version, "batch": batch_id}
                item = dict(item, metadata={**item.get("metadata", {}), "$healthzip_observation": source})
            row = {"metadata_json": json.dumps(item.get("metadata", {}))}
            if table == "workout_statistic":
                row.update(
                    raw_type=item.get("raw_type"),
                    statistic_start=item.get("start"),
                    statistic_end=item.get("end"),
                    average_value=item.get("average"),
                    minimum_value=item.get("minimum"),
                    maximum_value=item.get("maximum"),
                    sum_value=item.get("sum"),
                    unit=item.get("unit"),
                )
                insert = repo.insert_workout_stat
            else:
                row.update(
                    event_type=item.get("type"),
                    event_date=item.get("date"),
                    duration_seconds=item.get("duration"),
                )
                insert = repo.insert_workout_event
            identity = _child_identity(table, row)
            if existing[identity]:
                existing[identity].pop()
            elif source and (legacy := existing[_child_identity(table, row, numbered=False)]):
                # A newly supplied, exactly matching original can identify
                # an older observation. Never infer it from a parent alone.
                observe_legacy_statistic(repo.conn, legacy.pop(), source)
                linked = True
            else:
                insert(workout_id, item)
                added[field] += 1
    if numbered and (linked or added["statistics"]):
        refresh_statistics(repo, workout_id)
    if linked or any(added.values()):
        # A field review binds the parent revision. Extend that revision when
        # a subsequent archive supplies new child evidence but no new header.
        parent = repo.one("SELECT * FROM workout WHERE id=?", (workout_id,))
        if parent["import_batch_id"] != batch_id and "apple_identity_json" in parent.keys():
            context = json.loads(parent["apple_identity_json"] or "{}")
            if can_observe(parent):
                update_apple_workout(repo.conn, workout_id, observed=True, apple_identity_json=json.dumps(
                    dict(context, children_batch=batch_id)))
    return added


def _older_statistics(statistics):
    # Only competing statistics on identical endpoints can supersede
    # one another. Preserve duplicates within each original multiset.
    versions = defaultdict(list)
    for stat in statistics:
        source = json.loads(stat["metadata_json"] or "{}").get("$healthzip_observation")
        if isinstance(source, dict) and (number := sync_number(source.get("version"))) is not None:
            start = parse_apple_datetime(stat["statistic_start"])[0]
            end = parse_apple_datetime(stat["statistic_end"])[0]
            if start and end:
                versions[stat["raw_type"], start, end].append((number, stat["id"]))
    for measurements in versions.values():
        latest = max(measurements)[0]
        yield from (i for v, i in measurements if v < latest)


def refresh_statistics(repo, workout_id):
    stats = repo.rows("SELECT * FROM workout_statistic WHERE workout_id=? AND record_status='active'",
                      (workout_id,))
    retire_statistic_revisions(repo.conn, workout_id, list(_older_statistics(stats)))


def visible_children(table, children, parents):
    """Project aliases without moving source rows or reviving retired measurements."""
    by_parent = defaultdict(list)
    for child in children:
        by_parent[child["workout_id"]].append(child)
    for parent in parents:
        uid = parent["id"]
        if "interval_members" not in parent:
            yield from (r for r in by_parent[uid] if r["record_status"] in ("active", "pending_review"))
            continue
        candidates = [r for alias, (status, retired) in parent["interval_members"].items()
                      for r in by_parent[alias] if r["record_status"] == status and r["id"] not in retired.get(table, ())]
        older = set(_older_statistics(candidates)) if table == "workout_statistic" else set()
        # A repeated export is evidence for the largest per-source multiplicity.
        counts, seen = defaultdict(int), set()
        for child in candidates:
            if child["id"] in older:
                continue
            key = _child_identity(table, child, numbered=False)
            source = child["workout_id"]
            counts[source, key] += 1
            occurrence = key, counts[source, key]
            if occurrence not in seen:
                seen.add(occurrence)
                yield dict(child, workout_id=uid, source_workout_id=source, record_status="active")


def migrate_apple_history(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS apple_weight_decision(
        token TEXT PRIMARY KEY, members_json TEXT NOT NULL, selection TEXT NOT NULL, saved_at TEXT NOT NULL)""")
    conn.execute("""CREATE INDEX IF NOT EXISTS apple_pending_weight ON health_sample(start_utc)
                    WHERE record_status='pending_review'""")
    if conn.execute("SELECT 1 FROM schema_meta WHERE key='apple_history'").fetchone():
        return
    for table in ("workout_statistic", "workout_event"):
        conn.execute(f"CREATE INDEX IF NOT EXISTS {table}_by_parent ON {table}(workout_id)")
        # 4.23 did not store a batch ID on child rows. Retain excess exact
        # copies for audit, without summing them as proven separate occurrences.
        previous, identities = None, set()
        for child in conn.execute(f"""SELECT c.* FROM {table} c JOIN workout w ON c.workout_id=w.id
                WHERE w.source_kind='apple_zip' AND c.record_status='active' ORDER BY c.workout_id,c.id"""):
            if child["workout_id"] != previous:
                previous, identities = child["workout_id"], set()
            key = _child_identity(table, child)
            if key in identities:
                conn.execute(
                    f"UPDATE {table} SET record_status='legacy_duplicate_unverified' WHERE id=?",
                    (child["id"],),
                )
            elif any(
                child[k]
                and conn.execute("SELECT julianday(?)", (child[k],)).fetchone()[0] is None
                and parse_apple_datetime(child[k])[0]
                for k in (
                    ("statistic_start", "statistic_end")
                    if table == "workout_statistic"
                    else ("event_date",)
                )
            ):
                # Append a corrected time projection as of migration. Earlier
                # payloads, raw timestamps and signed report objects are untouched.
                conn.execute(
                    f"UPDATE {table} SET metadata_json=metadata_json WHERE id=?", (child["id"],)
                )
            identities.add(key)
    conn.execute("INSERT INTO schema_meta(key,value) VALUES('apple_history','1')")


def reconcile_pending_weights(conn, *, independent_only=False):
    """Repair only legacy pending collisions. Never undo an explicit independent choice."""
    groups = _weight_groups(conn.execute("""SELECT * FROM health_sample WHERE source_kind='apple_zip'
           AND canonical_type='body_mass_kg' AND record_status='pending_review' ORDER BY id"""))
    independent = [
        set(json.loads(row[0]))
        for row in conn.execute(
            "SELECT members_json FROM apple_weight_decision WHERE selection='independent' ORDER BY rowid DESC"
        )
    ]
    for rows in groups:
        current = {row["fingerprint"] for row in rows}
        choice = next((saved for saved in independent if current & saved), None)
        if choice:
            # Reapply the exact independent set only if every additional row
            # is just a permutation. A genuinely new version stays pending.
            original = {_weight_identity(r) for r in rows if r["fingerprint"] in choice}
            if choice < current and all(_weight_identity(r) in original for r in rows):
                conn.executemany(
                    "UPDATE health_sample SET record_status=? WHERE id=?",
                    [
                        ("active" if r["fingerprint"] in choice else "superseded", r["id"])
                        for r in rows
                    ],
                )
            continue
        if independent_only:
            continue
        rejected = {
            _weight_identity(row)
            for row in conn.execute(
                """SELECT * FROM health_sample WHERE source_kind='apple_zip'
                    AND canonical_type='body_mass_kg' AND start_utc=? AND record_status='superseded'""",
                (rows[0]["start_utc"],),
            )
        }
        unique = {}
        for row in rows:
            identity = _weight_identity(row)
            if identity in unique or identity in rejected:
                conn.execute(
                    "UPDATE health_sample SET record_status='superseded' WHERE id=?", (row["id"],)
                )
            else:
                unique[identity] = row
        if len(unique) == 1 and len(rows) > 1:
            selected = next(iter(unique.values()))
            conn.execute(
                "UPDATE health_sample SET record_status='active' WHERE id=?", (selected["id"],)
            )
