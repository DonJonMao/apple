"""Real locks and process exits, on synthetic local databases only."""
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from healthzip.db import publication, workspace
from healthzip.db.backup import backup_database, restore_database
from healthzip.db.repository import Repository
from healthzip.training import TrainingService


def test_authority_after_switch(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    first = workspace.activate(a, create=True)
    with closing(Repository(a)) as stale:
        backup_database(stale, tmp_path / "copy")
        restore_database(tmp_path / "copy", b)
        TrainingService(stale).start_session("after backup")
        second = workspace.activate(b, "Asia/Tokyo", expected=first["activation_id"])
        assert second["activation_id"] != first["activation_id"]
        assert second["workspace_uuid"] == first["workspace_uuid"]
        assert workspace.inspect(second["preserved"])["counts"]["training_event"] == 1
        assert workspace.active()["timezone"] == "Asia/Tokyo"
        with pytest.raises(workspace.WorkspaceError):
            TrainingService(stale).start_session("stale")
        with pytest.raises(workspace.WorkspaceError):
            Repository(b, expected_activation=first["activation_id"])
        with pytest.raises(workspace.WorkspaceError):
            Repository(a)
    with closing(Repository(b)) as current:
        TrainingService(current).start_session("good")
        assert workspace.active()["watermark"][0] == 1
    b.rename(tmp_path / "moved")
    with pytest.raises(workspace.WorkspaceError):
        Repository(b)
    assert not b.exists()
    restore_database(tmp_path / "copy", b)
    with pytest.raises(workspace.WorkspaceError):
        Repository(b)


@pytest.mark.parametrize("phase", ["before", "prepared", "committed", "selected"])
@pytest.mark.parametrize("direction", ["continue", "back"])
def test_interrupted_switch(tmp_path, phase, direction):
    a, b = tmp_path / "a", tmp_path / "b"
    first = workspace.activate(a, create=True)
    backup_database(a, b)
    child = os.fork()
    if not child:
        save = workspace._save

        def stop(path, state):
            preparing = state["state"] == "switching"
            if phase == ("before" if preparing else "committed"):
                os._exit(73)
            save(path, state)
            if phase == ("prepared" if preparing else "selected"):
                os._exit(73)

        with patch.object(workspace, "_save", stop):
            workspace.activate(b, expected=first["activation_id"])
        os._exit(99)
    assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 73
    if phase in ("prepared", "committed"):
        for target in (a, b):
            with pytest.raises(workspace.WorkspaceError):
                Repository(target)
        workspace.activate(None, resume=direction)
        assert workspace.active()["activation_id"] != first["activation_id"]
    target = a if phase == "before" or (phase != "selected" and direction == "back") else b
    with closing(Repository(target)) as live:
        TrainingService(live).start_session("only")
    with pytest.raises(workspace.WorkspaceError):
        Repository(a if target == b else b)


def test_rollback_does_not_destroy_clock_evidence(tmp_path):
    with closing(Repository(tmp_path / "clock")) as repo:
        svc = TrainingService(repo)
        future = datetime.now(timezone.utc) + timedelta(days=1)
        with patch.object(publication, "_clock", return_value=future.isoformat()):
            svc.start_session("fast")
        with pytest.raises(publication.PublicationPending, match="发布时间待核"):
            svc.start_session("corrected")
        now = datetime.now(timezone.utc).isoformat()
        assert repo.count("strength_session") == 2
        rows = repo.rows("SELECT published_at,observed_at FROM fact_publication ORDER BY sequence")
        assert rows[0][0] == future.isoformat() and rows[1][0] is None
        assert rows[1][1] <= now
        with pytest.raises(publication.PublicationPending, match="发布时间待核"):
            publication.publication_snapshot(repo, now)
        with pytest.raises(publication.PublicationPending):
            svc.history_as_of(cutoff_time=now)


def test_clock_recovery_never_backdates_into_a_frozen_cutoff(tmp_path):
    from healthzip.training import semantics

    class Behind(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) - timedelta(days=1)

    path = tmp_path / "desktop"
    first = workspace.activate(path, create=True)
    with closing(Repository(path)) as db:
        svc = TrainingService(db)
        svc.start_session("before")
        frozen = datetime.now(timezone.utc).isoformat()
        assert publication.publication_snapshot(db, frozen)["sequence"] == 1
        with patch.object(publication, "datetime", Behind), patch.object(semantics, "datetime", Behind):
            for event in ("late", "later"):
                with pytest.raises(publication.PublicationPending, match="发布时间待核"):
                    svc.start_session(event, event_id=event)
            assert db.count("strength_session") == 3
            assert workspace.active()["watermark"][0] == 3
        with pytest.raises(publication.PublicationPending, match="发布时间待核"):
            svc.sessions_as_of(cutoff_time=frozen)
        proof = list(map(tuple, db.rows("SELECT publication_id,observed_at FROM fact_publication ORDER BY sequence")))
        assert len(set(k for k, _ in proof)) == 3 and all(k and stamp for k, stamp in proof)
        assert proof[1][1] < proof[2][1] < proof[0][1]
    restored = restore_database(backup_database(path, tmp_path / "copy"), tmp_path / "restored")
    for target in (path, restored):
        if target == restored:
            workspace.activate(target, expected=first["activation_id"])
        with closing(Repository(target)) as db:
            now = datetime.now(timezone.utc).isoformat()
            assert list(map(tuple, db.rows(
                "SELECT publication_id,observed_at FROM fact_publication ORDER BY sequence"))) == proof
            assert publication.publication_snapshot(db, frozen)["sequence"] == 1
            assert publication.publication_snapshot(db, now)["sequence"] == 3
            svc = TrainingService(db)
            assert [r["name"] for r in svc.sessions_as_of(cutoff_time=frozen)] == ["before"]
            assert {r["name"] for r in svc.sessions_as_of(cutoff_time=now)} == {"before", "late", "later"}
            assert svc.start_session("late", event_id="late")["replayed"]
            assert db.count("strength_session") == 3


def test_workspace_watermark_rewind(tmp_path):
    path = tmp_path / "active"
    workspace.activate(path, create=True)
    snapshot = backup_database(path, tmp_path / "snapshot")
    with closing(Repository(path)) as db:
        TrainingService(db).start_session("new")
    with closing(sqlite3.connect(snapshot)) as old, closing(sqlite3.connect(path)) as current:
        old.backup(current)
    with pytest.raises(workspace.WorkspaceError, match="水位"):
        Repository(path)
