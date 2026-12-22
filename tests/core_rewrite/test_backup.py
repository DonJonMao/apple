"""Only an identified active snapshot may be offered as the current backup."""
import sqlite3
from contextlib import closing

import pytest

from healthzip import cli
from healthzip.db import backup, workspace
from healthzip.db.repository import Repository
from healthzip.training import TrainingService


@pytest.fixture
def main_copy(tmp_path):
    path = tmp_path / "main"
    workspace.activate(path, create=True)
    with closing(Repository(path)) as repo:
        TrainingService(repo).start_session("first", session_id="s", event_id="one")
    return path, backup.backup_database(path, tmp_path / "first")


def test_rewind_never_becomes_current_backup(main_copy, tmp_path):
    live, first = main_copy
    with closing(Repository(live)) as repo:
        TrainingService(repo).start_session("second", event_id="two")
    with closing(sqlite3.connect(first)) as src, closing(sqlite3.connect(live)) as dst:
        src.backup(dst)
    marker = workspace.active()
    for args in ([], ["--db-path", str(live)]):
        with pytest.raises(workspace.WorkspaceError, match="水位"):
            cli.main([*args, "backup", str(tmp_path / "bad")])
        assert not (tmp_path / "bad").exists()
    with pytest.raises(workspace.WorkspaceError, match="水位"):
        workspace.activate(first, expected=marker["activation_id"])
    restored = backup.restore_database(first, tmp_path / "restored")
    assert workspace.inspect(restored)["counts"]["training_event"] == 1


def test_physical_replacement_while_copy_is_checked(main_copy, tmp_path, monkeypatch):
    live, first = main_copy
    validate = backup._validate_snapshot

    def replace(conn):
        validate(conn)
        live.rename(tmp_path / "displaced")
        first.rename(live)

    monkeypatch.setattr(backup, "_validate_snapshot", replace)
    with pytest.raises(workspace.WorkspaceError):
        cli.main(["backup", str(tmp_path / "bad")])
    assert not (tmp_path / "bad").exists()


@pytest.mark.parametrize("damage", [
    "DROP TABLE month_request",
    "ALTER TABLE training_event RENAME COLUMN result_json TO lost",
    "DELETE FROM training_publication",
])
def test_explicit_recovery_from_incomplete_retains_original(main_copy, damage):
    live, first = main_copy
    with closing(sqlite3.connect(live)) as conn:
        conn.execute(damage)
        conn.commit()
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    before = workspace.active()
    with pytest.raises(ValueError):
        workspace.activate(first, expected=before["activation_id"])
    original = live.read_bytes()
    assert workspace.active() == before
    state = workspace.activate(first, recover=True)
    assert state["activation_id"] != before["activation_id"] and original == live.read_bytes()
    with closing(Repository(first)) as repo:
        assert TrainingService(repo).start_session("first", session_id="s", event_id="one")["replayed"]
        assert repo.one("SELECT count(*) FROM training_event")[0] == 1


def test_future_revision_is_not_damage(main_copy):
    live, first = main_copy
    with closing(sqlite3.connect(live)) as conn:
        conn.execute("UPDATE schema_meta SET value='99' WHERE key='repository_migration_revision'")
        conn.commit()
    before = workspace.active()
    with pytest.raises(ValueError, match="unsupported"):
        workspace.activate(first, recover=True)
    assert workspace.active() == before


def test_pending_backup_recovers_one_original_operation(main_copy, tmp_path, monkeypatch):
    from healthzip.db import publication

    live, _ = main_copy
    snapshot = tmp_path / "pending"

    def interrupt(conn):
        raise OSError("power cut after durable business commit")

    with closing(Repository(live)) as repo, monkeypatch.context() as stop:
        stop.setattr(publication, "_publication_time", interrupt)
        with pytest.raises(publication.PublicationPending):
            TrainingService(repo).start_session("pending", event_id="two")
    assert cli.main(["backup", str(snapshot)]) == 0
    restored = backup.restore_database(snapshot, tmp_path / "restored")
    with closing(Repository(restored, read_only=True)) as reader:
        assert reader.count("strength_session") == 2
        with pytest.raises(publication.PublicationPending):
            publication.publication_snapshot(reader, "2099-01-01T00:00:00Z")
    next_state = workspace.activate(restored, expected=workspace.active()["activation_id"])
    with closing(Repository(restored)) as writer:
        receipt = TrainingService(writer).start_session("pending", event_id="two")
        assert receipt["replayed"] and receipt["request_event_id"] == "two"
        assert writer.count("strength_session") == 2
        assert next_state["watermark"][0] == 2
        assert writer.one("SELECT COUNT(*) FROM fact_publication WHERE published_us IS NOT NULL")[0] == 2


@pytest.mark.parametrize("copy", [backup.backup_database, backup.restore_database])
def test_copy_cannot_claim_a_reserved_name(main_copy, copy):
    live, first = main_copy
    for path in (live.with_name(live.name + "-journal"), workspace.selector().with_name("settings.json")):
        assert not path.exists()
        with pytest.raises(workspace.WorkspaceError):
            copy(first, path)
        assert not path.exists()
    assert workspace.active()["path"] == str(live)
