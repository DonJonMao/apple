"""A legal WAL reader can be behind a healthy writer. A replaced prefix cannot."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest

from healthzip.db import workspace
from healthzip.db.backup import backup_database
from healthzip.db.publication import ensure_publications_ready
from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.training.offline import browser_bootstrap, inspect_training
from healthzip.training.session_review import capture_request, issue_review
from healthzip.ui.training_bridge import calendar_sessions, handle_command


@pytest.mark.parametrize("rewind", [False, True])
def test_nested_snapshot_checks_the_published_prefix(tmp_path, rewind):
    path = tmp_path / "live.db"
    workspace.activate(path, create=True)
    with closing(Repository(path)) as reader, closing(Repository(path)) as writer:
        first = TrainingService(reader)
        second = TrainingService(writer)
        first.start_session("one")
        old = backup_database(path, tmp_path / "old.db")

        def overlap():
            with reader.transaction():
                assert len(first.list_sessions()) == 1
                for i in range(3):
                    second.start_session(f"later-{i}")
                if rewind:
                    with closing(sqlite3.connect(old)) as src, closing(sqlite3.connect(path)) as dst:
                        src.backup(dst)
                with reader.transaction():
                    assert ensure_publications_ready(reader.conn)
                    assert len(first.list_sessions()) == 1

        if rewind:
            with pytest.raises(workspace.WorkspaceError, match="水位"):
                overlap()
            with pytest.raises(workspace.WorkspaceError, match="水位"):
                first.start_session("must not enter a rewound database")
        else:
            overlap()
            assert len(first.list_sessions()) == 4
        assert not reader.conn.in_transaction


@pytest.mark.parametrize("entry", ["detail", "calendar", "bootstrap", "inspect", "advice"])
def test_auto_review_during_workbench_read(tmp_path, monkeypatch, entry):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "training.db"
    workspace.activate(path, create=True)
    with closing(Repository(path)) as reader, ThreadPoolExecutor(1) as pool:
        svc = TrainingService(reader)
        session = svc.start_session("Chest", session_id="s")
        svc.add_exercise("s", "psa.ex.smith_incline_press",
                         {"load_basis": "external_total_kg", "load_basis_confirmed": True},
                         session_exercise_id="x")
        svc.add_set("x", planned={"reps_min": 7, "reps_max": 12, "rir": 3})
        request = capture_request(reader, session["id"], request_id="automatic-review")
        command = {"id": "advice", "action": "advice", "payload": {"instance_id": "x"}}
        actions = {
            "detail": lambda: svc.get_session(session["id"]),
            "calendar": lambda: calendar_sessions(svc, session["session_date"][:7]),
            "bootstrap": lambda: browser_bootstrap(reader),
            "inspect": lambda: inspect_training(reader, {"session_uuid": session["session_uuid"]}),
            "advice": lambda: handle_command(reader, command, {"workbench_before_start": True}),
        }
        receipts = []

        def reviewer():
            with closing(Repository(path)) as writer:
                return issue_review(writer, request)

        def during_read(sql):
            if not receipts and reader.conn.in_transaction and "from strength_session" in sql.lower():
                receipts.append(pool.submit(reviewer))
                receipts[0].result(timeout=10)

        reader.conn.set_trace_callback(during_read)
        try:
            result = actions[entry]()
        finally:
            reader.conn.set_trace_callback(None)
        assert len(receipts) == 1 and receipts[0].result()["status"] == "ready"
        assert result
        if entry == "advice":
            assert result["status"] == "saved"
            assert reader.one("SELECT count(*) FROM current_training_advice")[0] == 1


@pytest.mark.parametrize("entry", ["bootstrap", "inspect"])
def test_read_waits_outside_snapshot_until_real_writer_confirms(tmp_path, monkeypatch, entry):
    from threading import Event

    from healthzip.db import publication

    path = tmp_path / "live.db"
    workspace.activate(path, create=True)
    with closing(Repository(path)) as reader, ThreadPoolExecutor(1) as pool:
        TrainingService(reader).start_session("one", session_id="one")
        committed, observed = Event(), Event()
        confirm = publication._confirm

        def pause(conn, **options):
            committed.set()
            assert observed.wait(5)
            return confirm(conn, **options)

        def writer():
            with closing(Repository(path)) as db:
                return TrainingService(db).start_session("two", session_id="two")

        def trace(sql):
            if reader.conn.in_transaction and "published_us IS NULL" in sql:
                observed.set()

        monkeypatch.setattr(publication, "_confirm", pause)
        reader.conn.set_trace_callback(trace)
        future = pool.submit(writer)
        try:
            assert committed.wait(5)
            if entry == "bootstrap":
                assert {s["session_uuid"] for s in browser_bootstrap(reader)["sessions"]} == {"one", "two"}
            else:
                assert inspect_training(reader, {"session_uuid": "two"})["session"]["name"] == "two"
        finally:
            observed.set()
            reader.conn.set_trace_callback(None)
        assert future.result()["status"] == "saved"
        assert not reader.conn.in_transaction


def test_published_read_never_retries_body_or_commits_caller_transaction(tmp_path):
    from healthzip.db.publication import PublicationPending, published_read

    with closing(Repository(tmp_path / "owned.db")) as repo:
        calls = []
        with pytest.raises(PublicationPending, match="caller"):
            with published_read(repo):
                calls.append("called")
                raise PublicationPending("caller")
        assert calls == ["called"]
        with pytest.raises(InterruptedError), repo.transaction(immediate=True):
            TrainingService(repo).start_session("uncommitted")
            with pytest.raises(PublicationPending):
                browser_bootstrap(repo)
            assert repo.conn.in_transaction and repo.count("strength_session") == 1
            raise InterruptedError
        assert repo.count("strength_session") == 0
