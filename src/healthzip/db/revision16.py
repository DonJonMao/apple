"""Additive revision. Never reconstruct an old request or its publication time."""
from __future__ import annotations

import hashlib
import json
from uuid import uuid4


def condition_version(conn, row, source):
    raw = row["condition_json"] or "{}"
    owner = row["user_id"], row["session_exercise_id"]
    identity = (*owner, row["catalog_id"], row["definition_version"], raw, 1)
    key = hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()
    conn.execute("""INSERT INTO training_condition
        (user_id,instance_id,catalog_id,definition_version,snapshot,semantics,version_id,source)
        VALUES(?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING""", (*identity, key, source))
    return key


def refresh_interval_ids(conn):
    from .apple_intervals import interval_groups

    # Keep the small set of pre-upgrade overlaps discoverable even when
    # a corrected timestamp moves the other version outside the query.
    groups = interval_groups(conn.execute("""SELECT * FROM workout
        WHERE source_kind='apple_zip' AND record_status='active'"""))
    if groups:
        prior = conn.execute("SELECT value FROM schema_meta WHERE key='legacy_interval_ids'").fetchone()
        ids = set(json.loads(prior[0]) if prior else ())
        ids.update(r["id"] for group in groups for r in group)
        conn.execute("INSERT OR REPLACE INTO schema_meta(key,value) VALUES('legacy_interval_ids',?)",
                     (json.dumps(sorted(ids)),))


def migrate(conn):
    refresh_interval_ids(conn)
    for key in ("workspace_uuid", "activation_id"):
        conn.execute("INSERT OR IGNORE INTO schema_meta(key,value) VALUES(?,?)", (key, str(uuid4())))
    for table, fields in (
        ("ingest_event", ["stream_key", "review_json"]),
        ("fact_publication", ["observed_at", "publication_id"]),
    ):
        existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        for field in fields:
            if field not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {field} TEXT")
    conn.execute("""CREATE INDEX IF NOT EXISTS observed_publication
        ON fact_publication(sequence) WHERE observed_at IS NOT NULL""")
    conn.execute("""CREATE TABLE IF NOT EXISTS training_condition(
        version_id TEXT PRIMARY KEY NOT NULL,user_id TEXT NOT NULL,instance_id TEXT NOT NULL,
        catalog_id TEXT,definition_version INTEGER,snapshot TEXT NOT NULL,
        semantics INTEGER NOT NULL,source TEXT NOT NULL,
        UNIQUE(user_id,instance_id,version_id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS training_effect(
        kind TEXT NOT NULL,identity TEXT NOT NULL,revision INTEGER NOT NULL,
        event_id TEXT REFERENCES training_event(event_id), user_id TEXT NOT NULL,
        instance_id TEXT,condition_version_id TEXT,delta_json TEXT,
        PRIMARY KEY(kind,identity,revision),
        CHECK((instance_id IS NULL)=(condition_version_id IS NULL)),
        FOREIGN KEY(user_id,instance_id,condition_version_id)
            REFERENCES training_condition(user_id,instance_id,version_id))""")
    conn.execute("CREATE INDEX IF NOT EXISTS effect_event ON training_effect(event_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS effect_owner ON training_effect(user_id,instance_id)")
    conn.execute("""CREATE INDEX IF NOT EXISTS unresolved_training_object
        ON training_conflict(user_id,entity_type,entity_id) WHERE resolved_by_event_id IS NULL""")
    for table in ("training_condition", "training_effect"):
        for verb in ("UPDATE", "DELETE"):
            conn.execute(f"""CREATE TRIGGER IF NOT EXISTS immutable_{table}_{verb}
                BEFORE {verb} ON {table} BEGIN SELECT RAISE(ABORT,'immutable_revision'); END""")
    # A fingerprint remains the legacy wire identity. Keep UUIDs separate so
    # unversioned imports cannot address a versioned row through the old API.
    conn.execute("""CREATE TABLE IF NOT EXISTS legacy_identity(
        kind TEXT NOT NULL,fingerprint TEXT NOT NULL,identity TEXT NOT NULL UNIQUE,
        PRIMARY KEY(kind,fingerprint))""")
    for kind in ("session", "set"):
        for row in conn.execute(f"SELECT fingerprint,id FROM strength_{kind} WHERE {kind}_uuid IS NULL"):
            legacy_identity(conn, kind, row[0], row[1])
    for row in conn.execute("""SELECT * FROM strength_set WHERE session_exercise_id IS NOT NULL
            AND set_uuid IS NOT NULL"""):
        key = condition_version(conn, row, "migration")
        conn.execute("""INSERT OR IGNORE INTO training_effect
            (kind,identity,revision,user_id,instance_id,condition_version_id)
            VALUES('set',?,?,?,?,?)""", (row["set_uuid"], row["revision"], row["user_id"],
                                          row["session_exercise_id"], key))


def legacy_identity(conn, kind, fingerprint, local_id):
    # A local key locates a missing fingerprint only within an individual
    # database. Its generated opaque identity is preserved in backups.
    fingerprint = json.dumps(["local", local_id] if fingerprint is None else ["fingerprint", fingerprint])
    conn.execute("INSERT OR IGNORE INTO legacy_identity VALUES(?,?,?)",
                 (kind, fingerprint, str(uuid4())))
    return conn.execute("SELECT identity FROM legacy_identity WHERE kind=? AND fingerprint=?",
                        (kind, fingerprint)).fetchone()[0]


def verify(conn):
    expected = {"training_effect", "training_condition", "legacy_identity"}
    expected.update(f"immutable_{table}_{verb}" for table in ("training_condition", "training_effect")
                    for verb in ("UPDATE", "DELETE"))
    if expected - {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE name IN (" + ",".join("?" for _ in expected) + ")",
            tuple(expected))}:
        raise ValueError("incomplete_revision_16")
    conn.execute("SELECT stream_key,review_json FROM ingest_event LIMIT 0")
    conn.execute("SELECT observed_at,publication_id FROM fact_publication LIMIT 0")
    meta = dict(conn.execute("SELECT key,value FROM schema_meta WHERE key IN "
                             "('workspace_uuid','activation_id','selector')"))
    if not meta.get("workspace_uuid") or not meta.get("activation_id"):
        raise ValueError("missing_workspace_identity")
    return meta
