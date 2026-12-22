"""Authority boundaries. Real subprocess exits, copied fixtures and process-local clocks."""
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from healthzip.db import publication, workspace
from healthzip.db.backup import backup_database
from healthzip.db.repository import Repository
from healthzip.training import TrainingService


def overwrite_in_place(old, live):
    with closing(sqlite3.connect(old)) as src, closing(sqlite3.connect(live)) as dst:
        src.backup(dst)


def child_exit(operation):
    child = os.fork()
    if not child:
        try:
            operation()
        finally:
            os._exit(99)
    assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 76


def test_branches_with_equal_sequence_and_publication_clock(tmp_path):
    path = tmp_path / "desktop.db"
    workspace.activate(path, create=True)
    baseline = backup_database(path, tmp_path / "baseline.db")
    pointer = workspace.selector()
    initial = pointer.read_bytes()
    # Two valid continuations of the same physical snapshot, with clocks set
    # identically inside the process. Keep the second branch's external proof.
    clock = datetime.now(timezone.utc).isoformat()
    for name in ("fork", "desktop"):
        with closing(Repository(path)) as db, patch.object(publication, "_clock", return_value=clock):
            TrainingService(db).start_session(name, event_id=name)
        if name == "fork":
            backup_database(path, tmp_path / "fork.db")
            overwrite_in_place(baseline, path)
            pointer.write_bytes(initial)
    info = workspace.inspect(path)
    overwrite_in_place(tmp_path / "fork.db", path)
    changed = workspace.inspect(path)
    assert info["file"] == changed["file"]
    assert info["watermark"][:2] == changed["watermark"][:2]
    assert info["activation_id"] == changed["activation_id"]
    with pytest.raises(workspace.WorkspaceError, match="水位"):
        with closing(Repository(path)) as db:
            TrainingService(db).start_session("wrong branch")


def test_exit_after_publication_before_pointer(tmp_path):
    path = tmp_path / "desktop.db"
    workspace.activate(path, create=True)
    old = backup_database(path, tmp_path / "before.db")

    def run():
        with closing(Repository(path)) as db, patch.object(workspace, "_save", lambda *_: os._exit(76)):
            TrainingService(db).start_session("published", event_id="published")

    child_exit(run)
    with closing(Repository(path)) as db:
        assert TrainingService(db).start_session("published", event_id="published")["replayed"]
    assert workspace.active()["watermark"] == workspace.inspect(path)["watermark"]
    overwrite_in_place(old, path)
    with pytest.raises(workspace.WorkspaceError, match="水位"):
        Repository(path)


def test_reject_changed_switch_target_on_resume(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    first = workspace.activate(a, create=True)
    before = backup_database(a, tmp_path / "old")
    with closing(Repository(a)) as db:
        TrainingService(db).start_session("visible when selected")
    backup_database(a, b)

    def prepare():
        with patch.object(workspace, "_finish", lambda *_: os._exit(76)):
            workspace.activate(b, expected=first["activation_id"])

    child_exit(prepare)
    overwrite_in_place(before, b)
    with pytest.raises(workspace.WorkspaceError):
        workspace.activate(None, resume="continue")
    state = workspace.activate(None, resume="back")
    assert state["path"] == str(a)
    assert workspace.inspect(a)["counts"]["training_event"] == 1


def test_create_resume_does_not_activate_foreign_db(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    first = workspace.activate(a, create=True)

    def prepare():
        with patch.object(workspace, "_finish", lambda *_: os._exit(76)):
            workspace.activate(b, create=True, expected=first["activation_id"])

    child_exit(prepare)
    backup_database(a, b)
    with pytest.raises(workspace.WorkspaceError):
        workspace.activate(None, resume="continue")
    assert workspace.activate(None, resume="back")["path"] == str(a)


def test_corrupt_selector_recoverable(tmp_path):
    path = tmp_path / "desktop"
    state = workspace.activate(path, create=True)
    workspace.selector().write_text(json.dumps({**state, "watermark": ["unexpected"]}))
    with pytest.raises(workspace.WorkspaceError):
        workspace.active()
    assert workspace.activate(path, recover=True)["activation_id"] != state["activation_id"]


def test_exit_after_create_before_activation(tmp_path):
    path = tmp_path / "new"

    def prepare():
        from healthzip.db.backup import _validate_snapshot

        def exit_at_first_validation(conn):
            _validate_snapshot(conn)
            os._exit(76)

        with patch("healthzip.db.backup._validate_snapshot", exit_at_first_validation):
            workspace.activate(path, create=True)

    child_exit(prepare)
    assert workspace.activate(None, resume="continue")["path"] == str(path)
    with closing(Repository(path)) as db:
        TrainingService(db).start_session("ok")


def test_back_does_not_accept_replaced_previous(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    first = workspace.activate(a, create=True)
    before = backup_database(a, tmp_path / "old")
    with closing(Repository(a)) as db:
        TrainingService(db).start_session("visible when selected")
    backup_database(a, b)

    def prepare():
        with patch.object(workspace, "_finish", lambda *_: os._exit(76)):
            workspace.activate(b, expected=first["activation_id"])

    child_exit(prepare)
    overwrite_in_place(before, a)
    with pytest.raises(workspace.WorkspaceError, match="水位"):
        workspace.activate(None, resume="back")
    assert workspace.activate(None, resume="continue")["path"] == str(b)


@pytest.mark.parametrize("revision", [16, 17, 18])
def test_interrupted_switch_can_return_to_previous_supported_revision(tmp_path, revision):
    original = tmp_path / "main"
    before = workspace.activate(original, create=True)
    with closing(Repository(original)) as repo:
        TrainingService(repo).start_session("unchanged", event_id="kept")
    other = backup_database(original, tmp_path / "other")
    with closing(sqlite3.connect(original)) as conn:
        if revision == 16:
            conn.execute("DROP TABLE month_request")
            conn.execute("DROP TABLE month_archive")
        conn.execute("UPDATE schema_meta SET value=? WHERE key='repository_migration_revision'",
                     (str(revision),))
        conn.commit()

    def prepare():
        with patch.object(workspace, "_finish", lambda *_: os._exit(76)):
            workspace.activate(other, expected=before["activation_id"])

    child_exit(prepare)
    assert workspace.inspect(original)["revision"] == revision
    after = workspace.activate(None, resume="back")
    assert after["path"] == str(original) and after["activation_id"] != before["activation_id"]
    with closing(Repository(original)) as repo:
        assert repo.one("SELECT name FROM strength_session")[0] == "unchanged"
        assert repo.count("strength_session") == 1


@pytest.mark.parametrize("fault", ["header", "truncate", "empty"])
def test_explicit_recovery_preserves_broken_source_and_verifies_replacement(tmp_path, fault):
    live = tmp_path / "live"
    state = workspace.activate(live, create=True)
    with closing(Repository(live)) as repo:
        TrainingService(repo).start_session("saved", event_id="kept")
    good = backup_database(live, tmp_path / "checked")
    selector = workspace.selector()
    old_pointer = selector.read_bytes()
    with live.open("r+b") as out:
        if fault == "header":
            out.write(bytes(32))
        else:
            out.truncate(8192 if fault == "truncate" else 0)
    old = live.read_bytes()
    broken = tmp_path / "broken"
    broken.write_bytes(bytes(64))
    with pytest.raises((sqlite3.DatabaseError, ValueError, workspace.WorkspaceError)):
        workspace.activate(broken, recover=True)
    assert selector.read_bytes() == old_pointer
    with pytest.raises(workspace.WorkspaceError):
        workspace.activate(live, recover=True)
    assert selector.read_bytes() == old_pointer
    after = workspace.activate(good, recover=True)
    assert after["activation_id"] != state["activation_id"]
    assert after["generation"] == state["generation"] + 1
    assert live.read_bytes() == old
    assert any(p.read_bytes() == old_pointer for p in selector.parent.glob("selector-*.bak"))
    with closing(Repository(good)) as repo:
        assert TrainingService(repo).start_session("saved", event_id="kept")["replayed"]
        assert repo.count("strength_session") == 1


def test_recovery_does_not_displace_healthy_or_temporarily_unavailable_main(tmp_path):
    path = tmp_path / "live"
    workspace.activate(path, create=True)
    good = backup_database(path, tmp_path / "earlier")
    with closing(Repository(path)) as db:
        TrainingService(db).start_session("new")
    before = workspace.active()
    with pytest.raises(workspace.WorkspaceError):
        workspace.activate(good, recover=True)
    with patch("sqlite3.connect", side_effect=sqlite3.OperationalError("locked")):
        with pytest.raises((sqlite3.OperationalError, workspace.WorkspaceError)):
            workspace.activate(good, recover=True)
    assert workspace.active() == before
    with closing(Repository(path)) as db:
        assert db.count("strength_session") == 1


@pytest.mark.parametrize("truncate", [None, 0, 8192])
def test_recovery_probe_never_changes_the_original_wal_after_exit(tmp_path, truncate):
    path = tmp_path / "live"
    workspace.activate(path, create=True)
    good = backup_database(path, tmp_path / "backup")

    def last_write():
        db = Repository(path)
        TrainingService(db).start_session("only in WAL", event_id="added")
        os._exit(76)

    child_exit(last_write)
    if truncate is not None:
        with path.open("r+b") as out:
            out.truncate(truncate)

    def originals():
        return {p.name: p.read_bytes() for p in tmp_path.glob("live*")}

    before = originals()
    assert before["live-wal"] and before["live-shm"]
    if truncate is None:
        with pytest.raises(workspace.WorkspaceError):
            workspace.activate(good, recover=True)
    else:
        assert workspace.activate(good, recover=True)["path"] == str(good)
    assert originals() == before
