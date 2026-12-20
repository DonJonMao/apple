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
