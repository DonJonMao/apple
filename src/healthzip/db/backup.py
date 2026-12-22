"""SQLite online backup and atomic non-overwriting restore for private data."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from . import workspace
from .repository import CURRENT_SCHEMA_VERSION, REPOSITORY_MIGRATION_REVISION


class DamagedSnapshot(ValueError):
    """An integrity failure, not a future version or temporary read failure."""


def check_recovery_snapshot(path, private_dir):
    """Caller holds the exclusive workspace lock. SQLite can touch sidecars even in mode=ro."""
    with TemporaryDirectory(dir=private_dir, prefix=".recovery-") as folder:
        staged = Path(folder) / "probe"
        for suffix in ("", "-wal", "-journal"):
            source = Path(str(path) + suffix)
            if not suffix or source.exists():
                copyfile(source, str(staged) + suffix)
        # Let SQLite rebuild its transient WAL index and replay any hot journal on the copy.
        try:
            with closing(sqlite3.connect(staged)) as conn:
                _validate_snapshot(conn)
        except sqlite3.DatabaseError as exc:
            # Extended SQLite result codes keep the primary code in the low byte.
            if (getattr(exc, "sqlite_errorcode", 0) & 255) not in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
                raise
            raise DamagedSnapshot("backup_integrity_failed") from exc


def _validate_snapshot(conn):
    """Check the actual copy, without initializing or upgrading the database."""
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "schema_meta" not in tables:
        raise DamagedSnapshot("not_a_healthzip_database")
    metadata = dict(conn.execute("SELECT key,value FROM schema_meta"))
    version = int(metadata.get("schema_version", 0))
    revision = int(metadata.get("repository_migration_revision", 0))
    if not 1 <= version <= CURRENT_SCHEMA_VERSION or not 0 <= revision <= REPOSITORY_MIGRATION_REVISION:
        raise ValueError("unsupported_backup_version")
    if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise DamagedSnapshot("backup_integrity_failed")
    if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise DamagedSnapshot("backup_foreign_key_failed")
    try:
        _validate_contract(conn, tables, version, revision)
    except ValueError as exc:
        # Only a proven structural failure in a supported revision. SQLite
        # locks, I/O errors and unknown versions must propagate unchanged.
        raise DamagedSnapshot(str(exc)) from exc


def _validate_contract(conn, tables, version, revision):
    # Older HealthZIP snapshots are migrated only on a later writable open.
    required = {
        "import_batch": {"id", "file_sha256", "imported_at", "status"},
        "health_sample": {"id", "fingerprint", "import_batch_id", "raw_type"},
        "workout": {"id", "fingerprint", "import_batch_id", "activity_type"},
    }
    if version >= 3:
        required.update(
            strength_session={"id", "session_uuid", "revision"},
            strength_set={"id", "session_id", "set_uuid", "revision"},
            training_event={"event_id", "entity_id", "action"},
            source_revision={"revision_id", "record_id", "available_at"},
        )
    if revision >= 17:
        from . import revision17

        revision17.verify(conn)
        required["month_archive"] = {"user_id", "report_month", "report_id"}
        required["month_request"] = {"user_id", "request_key", "report_id", "receipt_json"}
    if revision >= 16:
        required["ingest_event"] = {"id", "upstream_id", "stream_key", "review_json"}
        required.setdefault("training_event", set()).update({"payload_hash", "result_json", "user_id", "status"})
        required["training_conflict"] = {"event_id", "current_json", "proposed_json", "resolved_by_event_id"}
        required["training_session_exercise"] = {"id", "session_id", "condition_json", "revision"}
        required["training_effect"] = {"kind", "identity", "revision", "event_id", "condition_version_id"}
        required["training_condition"] = {"version_id", "user_id", "instance_id", "snapshot"}
    if revision >= 15:
        from .publication import _LEDGERS, check_publication_schema

        check_publication_schema(conn)
        required["fact_publication"] = {"sequence", "input_change", "sealed", "published_at", "published_us"}
        if revision >= 16:
            required["fact_publication"].update({"observed_at", "publication_id"})
        required["sync_event_receipt"] = {"source_id", "event_id", "previous_event_id", "ingest_event_id"}
        for domain, (ledger, primary, _, _) in _LEDGERS.items():
            required[domain + "_publication"] = {primary, "sequence"}
            required.setdefault(ledger, set()).add(primary)
    for table, expected in required.items():
        if table not in tables or not expected <= {
            row[1] for row in conn.execute(f"PRAGMA table_info({table})")
        }:
            raise ValueError(f"incomplete_backup_table:{table}")

    if revision >= 16:
        from .revision16 import verify

        verify(conn)
    if revision >= 15:
        for domain, (ledger, _, _, _) in _LEDGERS.items():
            # The foreign key check above rules out orphan membership. PK
            # uniqueness plus equal cardinality proves total coverage.
            if conn.execute(f"SELECT (SELECT count(*) FROM {domain}_publication) "
                            f"!= (SELECT count(*) FROM {ledger})").fetchone()[0]:
                raise ValueError("missing_publication_membership:" + domain)


def backup_database(source, destination):
    """Default and bound backups retain the active identity through publication."""
    pointer = workspace.selector()
    with workspace.lock(pointer.with_suffix(".lock")):
        state = workspace._read(pointer)
        binding = getattr(getattr(source, "conn", None), "binding", None)
        if source is None or binding or (state and state["state"] == "active" and
                Path(getattr(source, "path", source)).expanduser().resolve() == Path(state["path"])):
            state = workspace.active()
            if binding:
                binding.check(state)
            if source is None:
                if not state:
                    raise workspace.WorkspaceError("请先启用主库或明确指定备份来源")
                source = state["path"]
        else:
            state = None  # explicitly named independent archive
        return _copy(source, _destination(source, destination), state)


def _destination(source, destination):
    path = Path(destination).expanduser()
    if os.path.lexists(path):
        raise FileExistsError(path)
    return workspace.check_output(getattr(source, "path", source), path)


def _copy(source, destination, state=None):
    """The caller holds the selector lock when a live binding is required."""
    dest = Path(destination).expanduser()
    path = dest.parent.resolve() / dest.name
    connection = getattr(source, "conn", None)
    own_connection = connection is None
    if own_connection:
        source_path = Path(source).expanduser().resolve()
        if not source_path.is_file():
            raise FileNotFoundError(source_path)
        connection = sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)
    elif connection.in_transaction:
        raise ValueError("Complete the current transaction before making a backup")
    try:
        if state:
            connection.execute("BEGIN")
            workspace._verify(connection, state, upgrading=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        # A private directory isolates SQLite sidecars. A crash can leave
        # staging data here, but never a partial file at the requested name.
        with TemporaryDirectory(dir=path.parent, prefix=".healthzip-") as folder:
            staged = Path(folder) / "snapshot.sqlite3"
            with closing(sqlite3.connect(staged)) as target:
                connection.backup(target)
                _validate_snapshot(target)
                if state:
                    workspace._verify(target, state, upgrading=True)
                    workspace._verify_marker(target, workspace._watermark(connection))
            staged.chmod(0o600)
            # Reusing a basename with a stale journal can change the restored
            # contents when it is first opened. link() also rejects races.
            for suffix in ("-wal", "-shm", "-journal"):
                if os.path.lexists(str(path) + suffix):
                    raise FileExistsError(path)
            if state and workspace._file(Path(state["path"])) != state["file"]:
                raise workspace.WorkspaceError("备份期间主库被替换，请核对现场")
            os.link(staged, path)
        return path
    finally:
        if own_connection:
            connection.close()
        elif state:
            connection.rollback()


def restore_database(backup, destination):
    """Restore to a new path, preserving the exact stored schema version."""
    return _copy(backup, _destination(backup, destination))
