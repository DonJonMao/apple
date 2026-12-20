"""Immutable identities for accepted sync events, independent of delivery location."""

from __future__ import annotations

from dataclasses import dataclass

from healthzip.normalize import stable_fingerprint

LEGACY_PREFIX = "~legacy/"


def ensure_sync_schema(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS sync_event_receipt (
        source_id INTEGER NOT NULL REFERENCES sync_source(id),
        event_id TEXT NOT NULL CHECK(length(event_id)>0),
        previous_event_id TEXT CHECK(previous_event_id IS NULL OR previous_event_id<>event_id),
        ingest_event_id INTEGER NOT NULL UNIQUE REFERENCES ingest_event(id),
        PRIMARY KEY(source_id,event_id),
        UNIQUE(source_id,previous_event_id)
    ) WITHOUT ROWID""")
    for verb in ("UPDATE", "DELETE"):
        conn.execute(f"""CREATE TRIGGER IF NOT EXISTS sync_receipt_no_{verb}
            BEFORE {verb} ON sync_event_receipt
            BEGIN SELECT RAISE(ABORT, 'immutable_sync_receipt'); END""")
    conn.execute("""CREATE INDEX IF NOT EXISTS idx_ingest_subject
        ON ingest_event(entity_key,id DESC) WHERE status='processed'""")


@dataclass(frozen=True)
class Head:
    event_id: str
    digest: str | None
    origin: str | None
    stream: str | None = None

    @property
    def explicit(self):
        return not self.event_id.startswith(LEGACY_PREFIX)


def accepted(repo, source_id, event_id):
    return repo.one("""SELECT e.entity_key,e.record_digest,r.previous_event_id
        FROM sync_event_receipt r JOIN ingest_event e ON e.id=r.ingest_event_id
        WHERE r.source_id=? AND r.event_id=?""", (source_id, event_id))


def remember(repo, source_id, ingest_id, event_id, previous_event_id):
    # Do not use INSERT OR IGNORE. A colliding identity aborts the fact write.
    repo.conn.execute("""INSERT INTO sync_event_receipt
        (source_id,ingest_event_id,event_id,previous_event_id) VALUES(?,?,?,?)""",
        (source_id, ingest_id, event_id, previous_event_id))


def seen(repo, source_id, key, digest, origin=None):
    query = """SELECT 1 FROM ingest_event e JOIN import_batch b ON b.id=e.batch_id
               WHERE e.entity_key=? AND e.source_id=? AND e.status='processed'
                 AND e.record_digest=? AND e.event_kind<>'kept'"""
    params = (key, source_id, digest)
    if origin is not None:
        query += " AND b.source_ref=?"
        params += (origin,)
    return repo.one(query + " LIMIT 1", params) is not None


def current(repo, source_id, key):
    # Ignore delivery-only receipts, especially old files re-read after deletion.
    row = repo.one("""SELECT e.id,e.record_digest,r.event_id,b.file_name,e.stream_key
        FROM ingest_event e JOIN import_batch b ON b.id=e.batch_id
        LEFT JOIN sync_event_receipt r ON r.ingest_event_id=e.id
        WHERE e.entity_key=? AND e.source_id=? AND e.status='processed'
          AND (r.event_id IS NOT NULL OR e.event_kind IN ('new','updated','deleted'))
        ORDER BY e.id DESC LIMIT 1""", (key, source_id))
    if row is None:
        # A pre-migration deletion that preceded its first observation was
        # reported as "duplicate". It still protects against late deliveries.
        row = repo.one("""SELECT e.id,e.record_digest,NULL,b.file_name,e.stream_key
            FROM ingest_event e JOIN import_batch b ON b.id=e.batch_id
            WHERE e.entity_key=? AND e.source_id=? AND e.status='processed'
              AND e.event_kind='duplicate' AND e.record_digest=?
            ORDER BY e.id LIMIT 1""", (key, source_id, stable_fingerprint(["deleted", None])))
    if row is not None:
        identity = row[2] or LEGACY_PREFIX + stable_fingerprint([key, row[0], row[1]])
        return Head(identity, row[1], row[3], row[4])
    return None


def legacy_anchor(repo, source_id, source_kind, table, key, data):
    """Require acknowledgement for pre-ledger rows, including old tombstones."""
    if table not in {"health_sample", "workout"}:
        raise ValueError("unsupported_incremental_table")
    record = data.get("source_record_id")
    predicate = "source_record_id=?" if record else "source_record_id IS NULL AND logical_key=?"
    row = repo.one(f"""SELECT t.id,t.fingerprint,t.record_status FROM {table} t
        WHERE source_kind=? AND {predicate} AND record_status IN ('active','deleted')
        AND (EXISTS (SELECT 1 FROM ingest_event e WHERE e.batch_id=t.import_batch_id AND e.source_id=?)
             OR NOT EXISTS (SELECT 1 FROM ingest_event e WHERE e.batch_id=t.import_batch_id))
        ORDER BY t.id DESC LIMIT 1""", (source_kind, record or data.get("logical_key"), source_id))
    if row:
        return Head(LEGACY_PREFIX + stable_fingerprint([key, *row]), None, None)
    return None


def delete_current(repo, source_id, source_kind, table, record_id):
    existing = repo.active_incremental(table, source_kind, source_id, record_id)
    if existing is None:
        return "duplicate"
    from .source_writes import retire_incremental

    retire_incremental(repo.conn, table, existing, "deleted")
    return "deleted"
