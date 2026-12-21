"""Persist decisions as observed, including local predecessors and sibling edits."""
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingService

BENCH = "psa.ex.barbell_bench_press"


@pytest.mark.parametrize("status", ["paused", "completed", "aborted", "end_session"])
def test_terminal_inventory_and_independent_session(tmp_path, status):
    db = tmp_path / "device.sqlite"
    with closing(Repository(db)) as repo:
        s = TrainingService(repo)
        for sid in ("A", "B"):
            s.start_session(session_id=sid)
        op = "end_session" if status == "end_session" else "update_session"
        args = {"session_id": "A", "base_revision": 1}
        if status != "end_session":
            args["changes"] = {"session_status": status}
        s.queue_event(op, args, event_id="a")
        s.queue_event("update_session", dict(session_id="B", base_revision=1, changes={"notes": "b"}), event_id="b")
        s.queue_event("update_session", dict(session_id="A", base_revision=2, changes={"notes": "late"}), event_id="c")
        s.add_exercise("A", BENCH, {}, session_exercise_id="unseen")
        s.queue_event(op, args, event_id="a")
    with closing(Repository(db)) as repo:
        s = TrainingService(repo)
        results = s.replay_outbox()
        assert s.get_session("B")["notes"] == "b", results
        assert s.get_session("A")["session_status"] == (status if status == "paused" else "in_progress")
        if status == "paused":
            assert s.get_session("A")["notes"] == "late"
        else:
            assert "场内动作" in results[0]["error"]
            assert s.list_outbox()[2]["attempts"] == 0
            assert s.list_outbox()[0]["arguments"]["expected_basis"]["inventory"] == {}
        s.replay_outbox()
        assert s.get_session("B")["revision"] == 2


def test_close_after_local_child_receipts_and_stale_legacy(tmp_path):
    with closing(Repository(tmp_path / "device.db")) as repo:
        s = TrainingService(repo)
        commands = [
            ("start_session", dict(session_id="s")),
            ("add_exercise", dict(session_id="s", exercise_id=BENCH, condition={}, session_exercise_id="x")),
            ("add_set", dict(session_exercise_id="x", expected_exercise_revision=1, set_id="r")),
            ("edit_set", dict(set_id="r", base_revision=1, changes={"reps": 8, "completion_state": "completed"})),
            ("update_session", dict(session_id="s", base_revision=1, changes={"session_status": "completed"})),
        ]
        for i, (op, args) in enumerate(commands):
            s.queue_event(op, args, event_id=str(i))
        results = s.replay_outbox()
        assert [r["status"] for r in results] == ["applied"] * len(commands), results
        assert s.get_session("s")["session_status"] == "completed"
        assert s.replay_outbox() == []
        s.start_session(session_id="other")
        from healthzip.training.offline_basis import observe_deferred

        args = {"session_id": "other", "base_revision": 1}
        args["expected_basis"] = observe_deferred(s, "end_session", args)
        s.queue_event("end_session", args, event_id="legacy")
        assert s.replay_outbox()[0]["status"] == "failed"
