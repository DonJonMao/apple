"""SQLite persistence with idempotent imports."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional, Union

from healthzip.normalize import stable_fingerprint

from . import revision16, workspace
from .publication import (
    PublicationConnection,
    check_publication_schema,
    check_training_receipt,
    migrate_publications,
)
from .source_writes import retire_incremental
from .sync_receipts import ensure_sync_schema
from .transactions import atomic_write, connection_transaction

SCHEMA = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")

CURRENT_SCHEMA_VERSION = 5
# Bump for any additive migration, including changes below schema version 5.
# This marker is committed only after the complete migration succeeds.
REPOSITORY_MIGRATION_REVISION = 16


def _json(value: Any) -> str:
    return json.dumps(
        value if value is not None else {}, ensure_ascii=False, sort_keys=True, default=str
    )


class Repository:
    def __init__(self, path: Union[str, Path], *, timeout: float = 30.0, read_only: bool = False,
                 expected_activation=None, _switch=None):
        self.path = Path(path).expanduser()
        binding = None
        if _switch is not None:
            if (workspace._read(workspace.selector()) != _switch or _switch["state"] != "switching"
                    or _switch["path"] != str(self.path.resolve())):
                raise workspace.WorkspaceError("无效的启用请求")
        elif not read_only:
            binding = workspace.Binding(self.path, workspace.active())
        if not read_only:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        existing = read_only or expected_activation or (binding and binding.state)
        target = self.path.resolve().as_uri() + ("?mode=ro" if read_only else "?mode=rw") if existing else str(self.path)
        self.conn = sqlite3.connect(target, timeout=timeout, uri=bool(existing), factory=PublicationConnection)
        self.conn.row_factory = sqlite3.Row
        try:
            from healthzip.training.history_candidates import register_history_functions

            self.conn.execute("PRAGMA foreign_keys=ON")
            if not self.conn.execute("PRAGMA foreign_keys").fetchone()[0]:
                raise RuntimeError("foreign_keys_disabled")
            register_history_functions(self.conn)
            current = self._schema_is_current()
            if current:
                check_publication_schema(self.conn)
                meta = revision16.verify(self.conn)
                if binding and meta.get("selector") and not binding.state:
                    raise workspace.WorkspaceError("受管副本尚未启用")
                if binding:
                    binding.verify(self.conn)
                self.workspace_uuid, self.activation_id = meta["workspace_uuid"], meta["activation_id"]
            elif binding and binding.state:
                raise workspace.WorkspaceError("活动库修订不符，请核对副本")
            if expected_activation and (not current or self.activation_id != expected_activation):
                raise workspace.WorkspaceError("启用代次不符，请重新配对")
            self.conn.binding = binding
            self.conn.publication_ready = current
            if read_only:
                self.conn.execute("PRAGMA query_only=ON")
                schema = self.one("SELECT value FROM schema_meta WHERE key='schema_version'")
                if schema is None or int(schema[0]) != CURRENT_SCHEMA_VERSION:
                    raise ValueError("unsupported_read_only_schema")
                if not current:
                    revision = self.one("SELECT value FROM schema_meta WHERE key='repository_migration_revision'")
                    if revision and int(revision[0]) >= 15:
                        check_publication_schema(self.conn)
                        self.conn.publication_ready = True
                    self.workspace_uuid = self.activation_id = None
                return
            if self.conn.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
                self.conn.execute("PRAGMA journal_mode=WAL")
            if current:
                self.conn.recover_publications()
                if binding:
                    binding.reconcile(self.conn)
                return
            self.conn.execute("BEGIN IMMEDIATE")
            # A concurrent opener may have completed the migration while this
            # connection waited for the writer. Recheck under the acquired lock.
            if not self._schema_is_current():
                self._migrate_schema()
                revision16.migrate(self.conn)
                if _switch and _switch["source"] is None:
                    # First durable commit of a newly created database proves
                    # which interrupted activation is allowed to finish it.
                    self.conn.execute("UPDATE schema_meta SET value=? WHERE key='activation_id'",
                                      (_switch["activation_id"],))
                revision16.verify(self.conn)
                if self.conn.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("migration_foreign_key_failed")
                self.conn.execute(
                    "INSERT OR REPLACE INTO schema_meta(key,value) VALUES('repository_migration_revision',?)",
                    (str(REPOSITORY_MIGRATION_REVISION),),
                )
            check_publication_schema(self.conn)
            meta = revision16.verify(self.conn)
            self.workspace_uuid, self.activation_id = meta["workspace_uuid"], meta["activation_id"]
            self.conn.publication_ready = True
            self.conn.commit()
            self.conn.recover_publications()
        except BaseException:
            self.conn.rollback()
            self.conn.close()
            raise

    def _schema_is_current(self) -> bool:
        """Check migration state without starting a transaction or changing data."""
        if not self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_meta'"
        ).fetchone():
            return False
        metadata = dict(self.conn.execute(
            "SELECT key,value FROM schema_meta WHERE key IN ('schema_version','repository_migration_revision')"
        ))
        version = int(metadata.get("schema_version", "0"))
        revision = int(metadata.get("repository_migration_revision", "0"))
        if version > CURRENT_SCHEMA_VERSION or revision > REPOSITORY_MIGRATION_REVISION:
            raise ValueError("database_schema_newer_than_application")
        return version == CURRENT_SCHEMA_VERSION and revision == REPOSITORY_MIGRATION_REVISION

    def _execute_schema(self, script: str) -> None:
        # sqlite3.executescript implicitly commits and would break rollback.
        statement = ""
        for char in script:
            statement += char
            if char == ";" and sqlite3.complete_statement(statement):
                self.conn.execute(statement)
                statement = ""
        if statement.strip():
            self.conn.execute(statement)

    def _migrate_schema(self) -> None:
        from healthzip.advice import migrate_advice
        from healthzip.db.apple_history import migrate_apple_history
        from healthzip.db.apple_workouts import migrate_apple_workouts
        from healthzip.db.observation_ledger import migrate_observation_ledger
        from healthzip.db.temporal_schema import migrate_temporal
        from healthzip.training.catalog_import import migrate_catalog
        from healthzip.training.schema import migrate_training
        from healthzip.workflows.storage import migrate_workflows

        if not self.conn.execute("SELECT 1 FROM sqlite_master WHERE name='schema_meta'").fetchone():
            self._execute_schema(SCHEMA)
        existing = self.conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()
        if existing and int(existing[0]) > CURRENT_SCHEMA_VERSION:
            raise ValueError("database_schema_newer_than_application")
        prior = self.conn.execute("SELECT value FROM schema_meta WHERE key='repository_migration_revision'").fetchone()
        if prior and prior[0] == "15" and existing and int(existing[0]) == CURRENT_SCHEMA_VERSION:
            check_publication_schema(self.conn)
            return
        if prior and prior[0] == "14" and existing and int(existing[0]) == CURRENT_SCHEMA_VERSION:
            # The prior release already completed all reconciliation. Do not
            # re-run Apple deduplication or alter any historical source rows.
            ensure_sync_schema(self.conn)
            migrate_publications(self.conn)
            return
        self._execute_schema(SCHEMA)
        self._migrate_v2()
        migrate_training(self.conn)
        migrate_catalog(self.conn)
        migrate_advice(self.conn)
        migrate_temporal(self.conn)
        migrate_observation_ledger(self.conn)
        migrate_apple_history(self.conn)
        migrate_apple_workouts(self.conn)
        migrate_workflows(self.conn)
        ensure_sync_schema(self.conn)
        migrate_publications(self.conn)
        self.conn.execute("UPDATE schema_meta SET value=? WHERE key='schema_version'", (str(CURRENT_SCHEMA_VERSION),))

    def _migrate_v2(self) -> None:
        """Upgrade v1 databases without replacing user data.

        The original prototype executed a CREATE-only schema on every open.
        Incremental sync adds columns to existing tables, so migrations must be
        explicit and idempotent.  SQLite has no ``ADD COLUMN IF NOT EXISTS``;
        inspect the current columns before applying each addition.
        """
        row = self.conn.execute(
            "SELECT value FROM schema_meta WHERE key='schema_version'"
        ).fetchone()
        version = int(row[0]) if row and str(row[0]).isdigit() else 1

        additions = {
            "import_batch": {
                "apple_scope_json": "TEXT",
                "source_kind": "TEXT NOT NULL DEFAULT 'apple_zip'",
                "source_ref": "TEXT",
                "received_at": "TEXT",
                "records_new": "INTEGER DEFAULT 0",
                "records_duplicate": "INTEGER DEFAULT 0",
                "records_updated": "INTEGER DEFAULT 0",
                "records_deleted": "INTEGER DEFAULT 0",
                "records_invalid": "INTEGER DEFAULT 0",
            },
            "ingest_event": {
                "entity_key": "TEXT", "sync_version": "INTEGER", "record_digest": "TEXT",
            },
            "health_sample": {
                "source_kind": "TEXT NOT NULL DEFAULT 'apple_zip'",
                "source_record_id": "TEXT",
                "logical_key": "TEXT",
                "record_status": "TEXT NOT NULL DEFAULT 'active'",
                "supersedes_id": "INTEGER",
            },
            "workout": {
                "source_kind": "TEXT NOT NULL DEFAULT 'apple_zip'",
                "source_record_id": "TEXT",
                "logical_key": "TEXT",
                "record_status": "TEXT NOT NULL DEFAULT 'active'",
                "supersedes_id": "INTEGER",
            },
        }
        for table, columns in additions.items():
            existing = {
                str(row[1]) for row in self.conn.execute(f"PRAGMA table_info({table})")
            }
            for name, declaration in columns.items():
                if name not in existing:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")

        self._execute_schema(
            """
            CREATE INDEX IF NOT EXISTS idx_ingest_versions ON ingest_event(entity_key, sync_version DESC)
                WHERE sync_version IS NOT NULL AND status='processed';
            CREATE INDEX IF NOT EXISTS idx_ingest_owner ON ingest_event(batch_id, source_id);
            CREATE INDEX IF NOT EXISTS idx_sample_source_record ON health_sample(source_kind, source_record_id);
            CREATE INDEX IF NOT EXISTS idx_sample_logical_key ON health_sample(source_kind, logical_key);
            CREATE INDEX IF NOT EXISTS idx_workout_source_record ON workout(source_kind, source_record_id);
            CREATE INDEX IF NOT EXISTS idx_workout_logical_key ON workout(source_kind, logical_key);
            CREATE TABLE IF NOT EXISTS sync_source (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, kind TEXT NOT NULL,
                config_json TEXT NOT NULL DEFAULT '{}', enabled INTEGER NOT NULL DEFAULT 1,
                last_cursor TEXT, last_success_at TEXT, last_error TEXT, created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sync_file (
                id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL REFERENCES sync_source(id) ON DELETE CASCADE,
                path TEXT NOT NULL, inode INTEGER, size_bytes INTEGER, mtime_ns INTEGER, content_hash TEXT,
                format TEXT NOT NULL, last_offset INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'pending',
                last_error TEXT, first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
                UNIQUE(source_id, path)
            );
            CREATE INDEX IF NOT EXISTS idx_sync_file_source ON sync_file(source_id, status);
            CREATE TABLE IF NOT EXISTS ingest_event (
                id INTEGER PRIMARY KEY, source_id INTEGER REFERENCES sync_source(id), batch_id INTEGER REFERENCES import_batch(id),
                upstream_id TEXT, event_kind TEXT NOT NULL, payload_hash TEXT, received_at TEXT NOT NULL,
                status TEXT NOT NULL, error TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_ingest_event_upstream ON ingest_event(source_id, upstream_id);
            """
        )
        if version < CURRENT_SCHEMA_VERSION:
            self.conn.execute(
                "INSERT INTO schema_meta(key,value) VALUES('schema_version',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(CURRENT_SCHEMA_VERSION),),
            )

    def close(self) -> None:
        self.conn.close()

    def transaction(self, *, immediate: bool = False):
        return connection_transaction(self.conn, immediate=immediate)

    @atomic_write
    def create_batch(
        self,
        *,
        file_sha256: str,
        file_name: str,
        file_size: int,
        xml_member_path: str,
        source_kind: str = "apple_zip",
        source_ref: Optional[str] = None,
        received_at: Optional[str] = None,
    ) -> int:
        cur = self.conn.execute(
            "INSERT INTO import_batch(file_sha256,file_name,file_size_bytes,imported_at,status,xml_member_path,source_kind,source_ref,received_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                file_sha256,
                file_name,
                file_size,
                datetime.now(timezone.utc).isoformat(),
                "running",
                xml_member_path,
                source_kind,
                source_ref,
                received_at or datetime.now(timezone.utc).isoformat(),
            ),
        )
        return int(cur.lastrowid)

    def existing_completed_batch(self, file_sha256: str) -> Optional[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM import_batch WHERE file_sha256=? AND status='completed' ORDER BY id DESC LIMIT 1",
            (file_sha256,),
        ).fetchone()

    @atomic_write
    def finish_batch(self, batch_id: int, *, commit=True, **fields: Any) -> None:
        allowed = {
            "exported_at",
            "apple_scope_json",
            "status",
            "records_seen",
            "records_inserted",
            "records_deduplicated",
            "records_skipped",
            "errors_count",
            "date_min",
            "date_max",
            "unknown_type_counts_json",
            "error_samples_json",
            "source_kind",
            "source_ref",
            "received_at",
            "records_new",
            "records_duplicate",
            "records_updated",
            "records_deleted",
            "records_invalid",
        }
        fields = {k: v for k, v in fields.items() if k in allowed}
        if not fields:
            return
        sql = ", ".join(f"{k}=?" for k in fields)
        self.conn.execute(f"UPDATE import_batch SET {sql} WHERE id=?", (*fields.values(), batch_id))

    def insert_sample(self, batch_id: int, data: dict[str, Any]) -> bool:
        data = dict(data)
        data.setdefault("source_kind", "apple_zip")
        data.setdefault("record_status", "active")
        cols = [
            "fingerprint",
            "import_batch_id",
            "raw_type",
            "canonical_type",
            "raw_value",
            "raw_unit",
            "normalized_value",
            "normalized_unit",
            "unit_status",
            "category_value",
            "start_utc",
            "end_utc",
            "creation_utc",
            "local_datetime",
            "local_date",
            "utc_offset_minutes",
            "source_name",
            "source_version",
            "device",
            "metadata_json",
            "quality_flags_json",
            "created_at",
            "source_kind",
            "source_record_id",
            "logical_key",
            "record_status",
            "supersedes_id",
        ]
        vals = [data.get(c) if c != "import_batch_id" else batch_id for c in cols]
        cur = self.conn.execute(
            f"INSERT OR IGNORE INTO health_sample({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
            vals,
        )
        return cur.rowcount == 1

    def active_incremental(self, table, source_kind, source_id, record_id, logical_key=None):
        """Restrict lookup to the owning sync source, even for legacy unscoped fallback keys.

        A printable namespace:id is not injective when either part contains a colon.
        Historical ingest events identify the owner without parsing that string.
        """
        if table not in {"health_sample", "workout"}:
            raise ValueError("unsupported_incremental_table")
        key = "source_record_id=?" if record_id is not None else "source_record_id IS NULL AND logical_key=?"
        args = [source_kind, record_id if record_id is not None else logical_key]
        # Older direct repository imports did not create ingest events. Only
        # the unambiguous namespace:id form can identify their owner. A
        # delimiter inside either part needs an actual ownership receipt.
        legacy_owner = None
        if isinstance(record_id, str) and record_id.count(":") == 1 and all(record_id.split(":")):
            legacy_owner = record_id.partition(":")[0]
        if source_id is None and legacy_owner:
            previous = self.one("SELECT id FROM sync_source WHERE name=?", (legacy_owner,))
            source_id = previous["id"] if previous else None
        no_receipt = "NOT EXISTS (SELECT 1 FROM ingest_event WHERE batch_id=entry.import_batch_id)"
        if source_id is None:
            key += f" AND {no_receipt}"
        else:
            key += " AND (EXISTS (SELECT 1 FROM ingest_event WHERE batch_id=entry.import_batch_id AND source_id=?)"
            args.append(source_id)
            if legacy_owner:
                key += f" OR ({no_receipt} AND EXISTS (SELECT 1 FROM sync_source WHERE id=? AND name=?))"
                args.extend([source_id, legacy_owner])
            key += ")"
        rows = self.rows(f"SELECT * FROM {table} entry WHERE source_kind=? AND record_status='active' "
                         f"AND {key} LIMIT 2", tuple(args))
        if len(rows) > 1:
            raise ValueError("ambiguous_active_source_identity")
        return rows[0] if rows else None

    def _insert_incremental(self, table, batch_id, data):
        data = dict(data)
        source_kind = data.setdefault("source_kind", "incremental")
        record_id = data.get("source_record_id")
        existing = self.active_incremental(table, source_kind, data.get("_sync_source_id"),
                                           record_id, data.get("logical_key"))
        if existing is not None:
            # Compare persisted fields, including legacy workouts whose old digest
            # omitted energy. Never borrow a physical row by matching its content.
            ignore = {"fingerprint", "created_at", "record_status", "suspected_duplicate"}
            if all(existing[k] == value for k, value in data.items()
                   if k in existing.keys() and k not in ignore):
                return "duplicate"
            data["supersedes_id"] = existing["id"]
            retire_incremental(self.conn, table, existing, "superseded")
        # The original schema requires a globally unique physical fingerprint.
        # Include revision lineage so returning to an earlier value appends history.
        data["fingerprint"] = stable_fingerprint([
            "incremental-v2", source_kind, data.get("_sync_source_id"), record_id, batch_id,
            data.get("supersedes_id"), data["fingerprint"],
        ])
        if table == "health_sample":
            inserted = self.insert_sample(batch_id, data)
        else:
            workout_id, inserted = self.insert_workout(batch_id, data)
            if inserted:
                for stat in data.get("statistics", []):
                    self.insert_workout_stat(workout_id, stat)
                for event in data.get("events", []):
                    self.insert_workout_event(workout_id, event)
        if not inserted:
            raise ValueError("incremental_insert_failed")
        return "updated" if existing is not None else "new"

    def insert_incremental_sample(self, batch_id: int, data: dict[str, Any]) -> str:
        return self._insert_incremental("health_sample", batch_id, data)

    def insert_workout(self, batch_id: int, data: dict[str, Any]) -> tuple[Optional[int], bool]:
        data = dict(data)
        data.setdefault("source_kind", "apple_zip")
        data.setdefault("record_status", "active")
        cols = [
            "fingerprint",
            "import_batch_id",
            "activity_type",
            "start_utc",
            "end_utc",
            "local_date",
            "duration_seconds",
            "distance_value",
            "distance_unit",
            "energy_value",
            "energy_unit",
            "source_name",
            "source_version",
            "device",
            "metadata_json",
            "suspected_duplicate",
            "source_kind",
            "source_record_id",
            "logical_key",
            "record_status",
            "supersedes_id",
        ]
        # Preserve overlapping sessions from different sources, but mark them for review.
        overlap = self.conn.execute(
            "SELECT 1 FROM workout WHERE activity_type=? AND start_utc=? AND end_utc=? AND source_name IS NOT ? LIMIT 1",
            (
                data.get("activity_type"),
                data.get("start_utc"),
                data.get("end_utc"),
                data.get("source_name"),
            ),
        ).fetchone()
        if overlap:
            data = dict(data)
            data["suspected_duplicate"] = 1
        vals = [data.get(c) if c != "import_batch_id" else batch_id for c in cols]
        before = self.conn.total_changes
        self.conn.execute(
            f"INSERT OR IGNORE INTO workout({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
            vals,
        )
        row = self.conn.execute(
            "SELECT id FROM workout WHERE fingerprint=?", (data["fingerprint"],)
        ).fetchone()
        return (int(row[0]) if row else None), self.conn.total_changes > before

    def insert_incremental_workout(self, batch_id: int, data: dict[str, Any]) -> str:
        return self._insert_incremental("workout", batch_id, data)

    @atomic_write
    def get_or_create_sync_source(
        self, name: str, kind: str, config: Optional[dict[str, Any]] = None
    ) -> sqlite3.Row:
        now = datetime.now(timezone.utc).isoformat()
        self.conn.execute(
            "INSERT OR IGNORE INTO sync_source(name,kind,config_json,created_at,updated_at) "
            "VALUES(?,?,?,?,?)",
            (name, kind, _json(config or {}), now, now),
        )
        self.conn.execute(
            "UPDATE sync_source SET kind=?,config_json=?,updated_at=? WHERE name=?",
            (kind, _json(config or {}), now, name),
        )
        row = self.one("SELECT * FROM sync_source WHERE name=?", (name,))
        if row is None:
            raise RuntimeError(f"sync source was not created: {name}")
        return row

    def get_sync_file(self, source_id: int, path: str) -> Optional[sqlite3.Row]:
        return self.one("SELECT * FROM sync_file WHERE source_id=? AND path=?", (source_id, path))

    @atomic_write
    def upsert_sync_file(self, source_id: int, path: str, fields: dict[str, Any]) -> sqlite3.Row:
        now = datetime.now(timezone.utc).isoformat()
        current = self.get_sync_file(source_id, path)
        if current is None:
            self.conn.execute(
                "INSERT INTO sync_file(source_id,path,inode,size_bytes,mtime_ns,content_hash,format,last_offset,status,last_error,first_seen_at,last_seen_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    source_id,
                    path,
                    fields.get("inode"),
                    fields.get("size_bytes"),
                    fields.get("mtime_ns"),
                    fields.get("content_hash"),
                    fields.get("format", "auto"),
                    int(fields.get("last_offset", 0)),
                    fields.get("status", "pending"),
                    fields.get("last_error"),
                    now,
                    now,
                ),
            )
        else:
            updates = {
                k: fields[k]
                for k in (
                    "inode",
                    "size_bytes",
                    "mtime_ns",
                    "content_hash",
                    "format",
                    "last_offset",
                    "status",
                    "last_error",
                )
                if k in fields
            }
            updates["last_seen_at"] = now
            if updates:
                sql = ",".join(f"{k}=?" for k in updates)
                self.conn.execute(
                    f"UPDATE sync_file SET {sql} WHERE source_id=? AND path=?",
                    (*updates.values(), source_id, path),
                )
        row = self.get_sync_file(source_id, path)
        if row is None:
            raise RuntimeError(f"sync file was not created: {path}")
        return row

    def record_ingest_event(
        self,
        *,
        source_id: Optional[int],
        batch_id: Optional[int],
        upstream_id: Optional[str],
        event_kind: str,
        payload_hash: Optional[str],
        status: str,
        error: Optional[str] = None,
        entity_key: Optional[str] = None,
        sync_version: Optional[int] = None,
        record_digest: Optional[str] = None,
        stream_key: Optional[str] = None,
        review_json: Optional[str] = None,
    ) -> int:
        cur = self.conn.execute(
            "INSERT INTO ingest_event(source_id,batch_id,upstream_id,event_kind,payload_hash,received_at,status,error,entity_key,sync_version,record_digest,stream_key,review_json) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                source_id,
                batch_id,
                upstream_id,
                event_kind,
                payload_hash,
                datetime.now(timezone.utc).isoformat(),
                status,
                error,
                entity_key,
                sync_version,
                record_digest,
                stream_key,
                review_json,
            ),
        )
        return int(cur.lastrowid)

    def sync_status(self) -> dict[str, Any]:
        return {
            "sources": [dict(row) for row in self.rows("SELECT * FROM sync_source ORDER BY name")],
            "files": [dict(row) for row in self.rows("SELECT * FROM sync_file ORDER BY source_id,path")],
            "recent_batches": [
                dict(row)
                for row in self.rows(
                    "SELECT * FROM import_batch WHERE source_kind<>'apple_zip' ORDER BY id DESC LIMIT 20"
                )
            ],
        }

    @atomic_write
    def update_sync_source_status(
        self, source_id: int, *, success: bool, error: Optional[str] = None, cursor: Optional[str] = None
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        if success:
            self.conn.execute(
                "UPDATE sync_source SET last_success_at=?,last_error=NULL,last_cursor=?,updated_at=? WHERE id=?",
                (now, cursor, now, source_id),
            )
        else:
            self.conn.execute(
                "UPDATE sync_source SET last_error=?,updated_at=? WHERE id=?",
                (error, now, source_id),
            )

    def insert_workout_stat(self, workout_id: int, data: dict[str, Any]) -> None:
        self.conn.execute(
            "INSERT INTO workout_statistic(workout_id,raw_type,statistic_start,statistic_end,average_value,minimum_value,maximum_value,sum_value,unit,metadata_json,record_status) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,(SELECT record_status FROM workout WHERE id=?))",
            (
                workout_id,
                data.get("raw_type"),
                data.get("start"),
                data.get("end"),
                data.get("average"),
                data.get("minimum"),
                data.get("maximum"),
                data.get("sum"),
                data.get("unit"),
                _json(data.get("metadata", {})),
                workout_id,
            ),
        )

    def insert_workout_event(self, workout_id: int, data: dict[str, Any]) -> None:
        self.conn.execute(
            "INSERT INTO workout_event(workout_id,event_type,event_date,duration_seconds,metadata_json,record_status) "
            "VALUES(?,?,?,?,?,(SELECT record_status FROM workout WHERE id=?))",
            (
                workout_id,
                data.get("type"),
                data.get("date"),
                data.get("duration"),
                _json(data.get("metadata", {})),
                workout_id,
            ),
        )

    def backfill_activity_metadata(self, file_sha256: str, date: str, metadata: str) -> None:
        """Only complete a missing field in the same previously imported export."""
        if not self.conn.in_transaction:
            raise ValueError("activity_backfill_requires_import_transaction")
        self.conn.execute(
            """UPDATE activity_summary SET metadata_json=?
               WHERE summary_date=? AND metadata_json='{}' AND import_batch_id IN
               (SELECT id FROM import_batch WHERE file_sha256=? AND status='completed')""",
            (metadata, date, file_sha256),
        )

    def insert_activity_summary(self, batch_id: int, data: dict[str, Any]) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO activity_summary(import_batch_id,summary_date,active_energy,active_energy_goal,exercise_minutes,exercise_minutes_goal,stand_hours,stand_hours_goal,metadata_json) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                batch_id,
                data.get("date"),
                data.get("active_energy"),
                data.get("active_energy_goal"),
                data.get("exercise_minutes"),
                data.get("exercise_minutes_goal"),
                data.get("stand_hours"),
                data.get("stand_hours_goal"),
                data.get("metadata_json", "{}"),
            ),
        )

    def insert_cycle_event(self, batch_id: int, data: dict[str, Any]) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO cycle_event(fingerprint,event_date,canonical_type,category_value,intensity,source,confirmed,notes,import_batch_id) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                data.get("fingerprint"),
                data.get("local_date"),
                data.get("canonical_type"),
                data.get("category_value"),
                None,
                data.get("source_name"),
                1,
                "",
                batch_id,
            ),
        )

    def rows(self, sql: str, args: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        return list(self.conn.execute(sql, args).fetchall())

    def one(self, sql: str, args: tuple[Any, ...] = ()) -> Optional[sqlite3.Row]:
        return self.conn.execute(sql, args).fetchone()

    def count(self, table: str) -> int:
        if table not in {
            "health_sample",
            "workout",
            "strength_session",
            "strength_set",
            "nutrition_day",
            "body_measurement",
            "subjective_log",
            "cycle_event",
        }:
            raise ValueError(table)
        where = " WHERE deleted_at IS NULL" if table in {"strength_session", "strength_set"} else ""
        return int(self.conn.execute(f"SELECT COUNT(*) FROM {table}{where}").fetchone()[0])

    @atomic_write
    def insert_external(self, table: str, data: dict[str, Any], columns: Iterable[str]) -> bool:
        # CSV adapters may insert standalone legacy sets only. Sessions,
        # actions, revisions and linked sets belong to the training service.
        if table not in {"strength_set", "nutrition_day", "body_measurement", "subjective_log"}:
            raise ValueError("unsupported_external_table")
        cols = list(columns)
        if table == "strength_set" and any(
            data.get(key) is not None for key in ("session_id", "set_uuid", "session_exercise_id")
        ):
            raise ValueError("legacy CSV cannot attach or identify a training set")
        known = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
        forbidden = {"id", "user_id", "revision", "session_id", "set_uuid", "session_exercise_id", "deleted_at"}
        if not cols or len(cols) != len(set(cols)) or not set(cols) <= known - forbidden:
            raise ValueError("unsupported_external_columns")
        values = [data.get(c) for c in cols]
        cur = self.conn.execute(
            f"INSERT OR IGNORE INTO {table}({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
            values,
        )
        return cur.rowcount == 1

    # The methods below are deliberately separate from ``insert_external``.  A
    # manually logged strength session is a parent record with several child
    # sets, so the complete write must be atomic and idempotent.
    def _legacy_session(self, session_id: int):
        """A legacy row has no event identity. Never edit a versioned aggregate here."""
        row = self.one(
            "SELECT session_date,session_uuid,user_id,deleted_at FROM strength_session WHERE id=?",
            (int(session_id),),
        )
        if row is not None and (row["session_uuid"] is not None or row["user_id"] != "local"):
            raise ValueError("此训练已启用修订记录，请通过训练工作台修改")
        return row

    def insert_legacy_exchange_set(self, session_id, values):
        """Legacy exchange cannot create a versioned child or change its owner."""
        if not self.conn.in_transaction:
            raise ValueError("legacy_exchange_requires_transaction")
        if session_id is not None and self._legacy_session(session_id) is None:
            raise ValueError("legacy_session_missing")
        if (values.get("session_id") != session_id or values.get("user_id") != "local"
                or values.get("set_uuid") is not None or values.get("session_exercise_id") is not None
                or not values.get("fingerprint")):
            raise ValueError("invalid_legacy_identity")
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(strength_set)")} - {"id"}
        if not values.keys() <= columns:
            raise ValueError("invalid_legacy_columns")
        result = self.conn.execute(
            f"INSERT INTO strength_set({','.join(values)}) VALUES({','.join('?' for _ in values)}) "
            "ON CONFLICT(fingerprint) DO NOTHING", tuple(values.values()))
        if not result.rowcount:
            found = self.one("SELECT * FROM strength_set WHERE fingerprint=?", (values["fingerprint"],))
            if not found or any(found[k] != v for k, v in values.items()):
                raise ValueError("legacy_fingerprint_conflict")
        return result.rowcount

    @atomic_write
    def create_strength_session(
        self,
        *,
        session_date: str,
        started_at: Optional[str] = None,
        name: str = "",
        source: str = "manual",
        notes: str = "",
        fingerprint: Optional[str] = None,
        commit: bool = True,
    ) -> tuple[int, bool]:
        fingerprint = fingerprint or stable_fingerprint(
            [session_date, started_at or "", name.strip(), source.strip(), notes.strip()]
        )
        before = self.conn.total_changes
        self.conn.execute(
            "INSERT OR IGNORE INTO strength_session(fingerprint,session_date,started_at,name,source,notes) "
            "VALUES(?,?,?,?,?,?)",
            (
                fingerprint,
                session_date,
                started_at or session_date,
                name.strip(),
                source.strip(),
                notes.strip(),
            ),
        )
        row = self.conn.execute(
            "SELECT id FROM strength_session WHERE fingerprint=?", (fingerprint,)
        ).fetchone()
        if row is None:
            raise RuntimeError("strength session was not created")
        legacy = self._legacy_session(row[0])
        if legacy["deleted_at"]:
            raise ValueError("旧场次已删除，请先核对恢复")
        inserted = self.conn.total_changes > before
        revision16.legacy_identity(self.conn, "session", fingerprint, row[0])
        if not inserted:
            stored = self.one("SELECT session_date,started_at,name,source,notes FROM strength_session WHERE id=?",
                              (row[0],))
            if tuple(stored) != (session_date, started_at or session_date, name.strip(), source.strip(), notes.strip()):
                raise ValueError("legacy_session_fingerprint_conflict")
        return int(row[0]), inserted

    @atomic_write
    def insert_strength_set(
        self,
        session_id: int,
        data: dict[str, Any],
        *,
        fingerprint: Optional[str] = None,
        commit: bool = True,
    ) -> tuple[int, bool]:
        session = self._legacy_session(session_id)
        if session is None or session["deleted_at"]:
            raise ValueError("训练记录不存在或已删除")

        def _float_or_none(value: Any) -> Optional[float]:
            return None if value is None or value == "" else float(value)

        fields = {
            "set_date": data.get("set_date"),
            "started_at": data.get("started_at") or data.get("set_date"),
            "exercise_id": data.get("exercise_id") or data.get("exercise_name"),
            "exercise_name": data.get("exercise_name"),
            "equipment": data.get("equipment") or "",
            "variation": data.get("variation") or "",
            "side": data.get("side") or "",
            "set_number": int(data["set_number"]) if data.get("set_number") is not None else None,
            "weight_kg": _float_or_none(data.get("weight_kg")),
            "reps": int(data["reps"]) if data.get("reps") is not None else None,
            "rir": _float_or_none(data.get("rir")),
            "rpe": _float_or_none(data.get("rpe")),
            "warmup": int(bool(data.get("warmup"))),
            "range_of_motion": data.get("range_of_motion") or "",
            "notes": data.get("notes") or "",
            "import_batch_id": data.get("import_batch_id"),
        }
        fingerprint = fingerprint or stable_fingerprint(
            [session_id]
            + [
                fields[key]
                for key in (
                    "set_date",
                    "started_at",
                    "exercise_name",
                    "equipment",
                    "variation",
                    "side",
                    "set_number",
                    "weight_kg",
                    "reps",
                    "rir",
                    "rpe",
                    "warmup",
                    "range_of_motion",
                    "notes",
                )
            ]
        )
        before = self.conn.total_changes
        cols = ["fingerprint", "session_id", *fields.keys()]
        values = [fingerprint, session_id, *fields.values()]
        self.conn.execute(
            f"INSERT OR IGNORE INTO strength_set({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
            values,
        )
        row = self.conn.execute(
            "SELECT id,session_id,set_uuid FROM strength_set WHERE fingerprint=?", (fingerprint,)
        ).fetchone()
        if row is None:
            raise RuntimeError("strength set was not created")
        if row["session_id"] != int(session_id) or row["set_uuid"] is not None:
            raise ValueError("此组已属于其他训练或已启用修订记录")
        inserted = self.conn.total_changes > before
        revision16.legacy_identity(self.conn, "set", fingerprint, row[0])
        return int(row[0]), inserted

    def save_strength_session(
        self,
        session: dict[str, Any],
        sets: Iterable[dict[str, Any]],
    ) -> dict[str, Any]:
        """Insert one session and all sets in a single transaction."""
        # A session fingerprint must include its child sets.  Using only the
        # date/name would merge two same-day sessions (for example a morning
        # push workout and an evening pull workout) and silently attach the
        # second session's sets to the first one.  Materializing this small
        # form payload is safe and keeps repeated submissions idempotent while
        # allowing distinct same-day sessions.
        normalized_sets = list(sets)
        session_data = dict(session)
        if not session_data.get("fingerprint"):
            session_data["fingerprint"] = stable_fingerprint(
                [
                    session_data.get("session_date"),
                    session_data.get("started_at") or "",
                    session_data.get("name", "").strip(),
                    session_data.get("source", "manual").strip(),
                    session_data.get("notes", "").strip(),
                    [
                        {
                            key: item.get(key)
                            for key in (
                                "set_date",
                                "started_at",
                                "exercise_name",
                                "equipment",
                                "variation",
                                "side",
                                "set_number",
                                "weight_kg",
                                "reps",
                                "rir",
                                "rpe",
                                "warmup",
                                "range_of_motion",
                                "notes",
                            )
                        }
                        for item in normalized_sets
                    ],
                ]
            )
        with self.transaction(immediate=True):
            session_id, session_inserted = self.create_strength_session(**session_data, commit=False)
            sets = [self.insert_strength_set(session_id, item, commit=False) for item in normalized_sets]
            inserted = [key for key, new in sets if new]
            result = {"session_id": session_id, "session_inserted": session_inserted,
                      "sets_inserted": len(inserted), "set_ids": [key for key, _ in sets]}
            if session_inserted or inserted:
                from healthzip.training import TrainingService

                payload = {"session": session_data, "sets": normalized_sets}
                TrainingService(self, initialize=False).record_legacy_creation(
                    result, inserted, payload, stable_fingerprint(payload))
            return result

    def append_strength_set(
        self,
        *,
        session_key: str,
        session_date: str,
        started_at: str = "",
        name: str = "手机快速记录",
        notes: str = "",
        data: dict[str, Any],
        force_next: bool = True,
        client_event_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Append a real set; a supplied request UUID makes retries idempotent.

        Callers creating a new real set must allocate a new client_event_id even
        when every measurement equals the previous set. Old callers retain the
        explicit set-number retry behavior with force_next=False.
        """
        session_fingerprint = stable_fingerprint(["quick_strength_session", session_key])
        payload = {
            "session_key": session_key, "session_date": session_date,
            "started_at": started_at, "name": name, "notes": notes,
            "data": data, "force_next": force_next,
        }
        payload_hash = stable_fingerprint(payload)
        request_key = "legacy_quick:" + client_event_id if client_event_id else None
        with self.transaction(immediate=True):
            if request_key:
                prior = self.one("SELECT * FROM training_event WHERE event_id=?", (request_key,))
                if prior:
                    if prior["payload_hash"] != payload_hash:
                        raise ValueError("client_event_id was reused with different content")
                    check_training_receipt(self.conn, request_key)
                    saved = json.loads(prior["result_json"])
                    return {**saved, "set_inserted": False, "session_inserted": False, "replayed": True}
            session_id, session_inserted = self.create_strength_session(
                session_date=session_date, started_at=started_at or session_date,
                name=name, source="mobile_quick", notes=notes,
                fingerprint=session_fingerprint, commit=False,
            )
            next_number = self.one(
                "SELECT COALESCE(MAX(set_number),0)+1 AS next_number FROM strength_set WHERE session_id=?",
                (session_id,),
            )["next_number"]
            item = dict(data)
            item["set_number"] = int(next_number if force_next else (item.get("set_number") or next_number))
            fingerprint = stable_fingerprint([request_key]) if request_key else None
            set_id, inserted = self.insert_strength_set(session_id, item, fingerprint=fingerprint, commit=False)
            result = {
                "session_id": session_id, "session_inserted": session_inserted,
                "set_id": set_id, "set_inserted": inserted, "set_number": item["set_number"],
                "client_event_id": client_event_id,
            }
            if request_key or inserted or session_inserted:
                from healthzip.training import TrainingService

                TrainingService(self, initialize=False).record_legacy_creation(
                    result, [set_id] if inserted else [], payload, payload_hash, request_key)
        return result

    def list_strength_sessions(self, limit: int = 30) -> list[sqlite3.Row]:
        return self.rows(
            "SELECT s.*, COUNT(t.id) AS set_count "
            "FROM strength_session s LEFT JOIN strength_set t ON t.session_id=s.id AND t.deleted_at IS NULL WHERE s.deleted_at IS NULL "
            "GROUP BY s.id ORDER BY COALESCE(s.started_at,s.session_date) DESC, s.id DESC LIMIT ?",
            (max(1, min(int(limit), 200)),),
        )

    def list_strength_sets(self, session_id: int) -> list[sqlite3.Row]:
        return self.rows(
            "SELECT * FROM strength_set WHERE session_id=? AND deleted_at IS NULL ORDER BY set_number, id",
            (int(session_id),),
        )

    @atomic_write
    def update_strength_session(
        self, session_id: int, *, session_date: str, started_at: str, name: str, notes: str
    ) -> None:
        from datetime import date

        try:
            date.fromisoformat(str(session_date))
        except ValueError as exc:
            raise ValueError("训练日期必须是 YYYY-MM-DD") from exc
        if self._legacy_session(session_id) is None:
            raise ValueError("训练记录不存在")
        from healthzip.training.service import TrainingService

        TrainingService(self).revise_legacy_session(int(session_id), {
            "session_date": session_date, "started_at": started_at, "name": name.strip(), "notes": notes.strip(),
        })

    def delete_strength_session(self, session_id: int) -> int:
        from healthzip.training.service import TrainingService

        with self.transaction(immediate=True):
            row = self._legacy_session(session_id)
            if row is None or row["deleted_at"]:
                return 0
            TrainingService(self).revise_legacy_session(int(session_id), {"deleted_at": True})
            return 1

    def restore_strength_session(self, session_id: int, *, deleted_at: str):
        from healthzip.training.service import TrainingService

        return TrainingService(self).revise_legacy_session(
            int(session_id), {"deleted_at": None}, restoring=deleted_at)
