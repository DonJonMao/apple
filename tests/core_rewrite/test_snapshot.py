"""Concurrent writes at the history/version and calendar/detail boundaries."""
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.ui import training_bridge as bridge


@pytest.fixture
def readers(tmp_path):
    path = tmp_path / "two-days.db"
    with closing(Repository(path)) as a, closing(Repository(path)) as b:
        svc = TrainingService(a)
        for day in (5, 6):
            sid = str(day)
            instant = f"2024-03-0{day}T08:"
            svc.start_session(session_id=sid, started_at=instant + "00:00+08:00")
            svc.add_exercise(sid, "psa.ex.smith_incline_press", {}, session_exercise_id="move" + sid)
            if day == 5:
                svc.add_set("move5", {"reps": 8, "completion_state": "completed",
                                      "ended_at": instant + "10:00+08:00"}, set_id="R")
                svc.end_session(sid, ended_at=instant + "11:00+08:00")
        yield a, TrainingService(b), {"session_id": "6", "month": "2024-03"}


def test_refresh_during_history(readers, monkeypatch):
    a, other, state = readers
    before = other.data_version()
    command = dict(id="H", action="history", payload={"instance_id": "move6"})
    original = bridge.select_daily_history
    writes = []

    def during(*args, **kwargs):
        page = original(*args, **kwargs)
        writes.append(other.edit_set("R", {"reps": 12}, base_revision=1))
        return page

    def facts(data):
        return [(r["set_uuid"], r["revision"], r["reps"]) for r in data["records"]]

    with monkeypatch.context() as m:
        m.setattr(bridge, "select_daily_history", during)
        first = bridge.handle_command(a, command, state)
    assert len(writes) == 1 and writes[0]["status"] == "saved"
    assert facts(first["data"]) == [("R", 1, 8)] and state["history_version"] == before
    for _ in range(3):
        fresh = bridge.build_snapshot(a, state)
        assert fresh["data_version"] == other.data_version() != before and not fresh["history"]
    latest = bridge.handle_command(a, dict(command, id="H2"), state)
    assert facts(latest["data"]) == facts(bridge.build_snapshot(a, state)["history"]) == [("R", 2, 12)]
    assert not a.conn.in_transaction


def test_calendar_and_rows_refresh_together(readers, monkeypatch):
    a, other, state = readers
    before = other.data_version()
    original = bridge._calendar_rows
    writes = []

    def during(*args):
        page = original(*args)
        writes.append(other.add_set("move6", {"reps": 9, "completion_state": "completed",
                                              "ended_at": "2024-03-06T08:01:00+08:00"}, set_id="N"))
        return page

    def counts(page):
        def selected(key):
            return next(row["completed_sets"] for row in page[key] if row["session_uuid"] == "6")
        return selected("calendar"), page["session"]["completed_sets"], selected("active_sessions")

    with monkeypatch.context() as m:
        m.setattr(bridge, "_calendar_rows", during)
        first = bridge.build_snapshot(a, state)
    assert len(writes) == 1 and writes[0]["status"] == "saved"
    assert first["data_version"] == before and counts(first) == (0, 0, 0)
    latest = bridge.build_snapshot(a, state)
    assert latest["data_version"] == other.data_version() != before and counts(latest) == (1, 1, 1)
    assert latest["session"]["sets"][0]["set_uuid"] == "N" and not a.conn.in_transaction


def test_projection_outside_read_and_pending_view_is_not_exposed(readers, monkeypatch):
    from healthzip.db import publication

    a, other, state = readers
    rendered = []
    render = bridge._session_review_reading

    def project(*args, **kwargs):
        rendered.append(a.conn.in_transaction)
        return render(*args, **kwargs)

    monkeypatch.setattr(bridge, "_session_review_reading", project)
    changes = a.conn.total_changes
    assert bridge.build_snapshot(a, state)["session"]["session_uuid"] == "6"
    assert rendered == [False] and a.conn.total_changes == changes
    with a.transaction():
        TrainingService(a).add_set("move6", {"reps": 9})
        with pytest.raises(publication.PublicationPending):
            bridge.build_snapshot(a, state)
        assert a.conn.in_transaction and rendered == [False]
    assert bridge.build_snapshot(a, state)["data_version"] == other.data_version()
