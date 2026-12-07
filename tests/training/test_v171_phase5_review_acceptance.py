"""Phase 5 review boundaries through independent connections and actual edit commands."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from threading import Event

import pytest
from test_v171_phase4_review_binding import clock
from test_v171_session_review import _capture, _facts, _plan

from healthzip.db.repository import Repository
from healthzip.science.contracts import instant
from healthzip.training.service import TrainingService
from healthzip.training.session_review import binding_as_of, issue_review, load_review, review_state
from healthzip.ui.training_bridge import handle_command


@pytest.mark.parametrize("boundary", ["first_work", "session_end"])
@pytest.mark.parametrize("publish_first", [True, False], ids=["issue-first", "boundary-first"])
def test_processing_order_across_connections_freezes_only_the_committed_binding(tmp_path, monkeypatch, boundary, publish_first):
    database = tmp_path / "review-order.sqlite3"
    knowledge = tmp_path / "no-knowledge"
    move = clock(monkeypatch)
    with closing(Repository(database)) as repo:
        _, sid, _, target = _plan(repo)
        move(10)
        request = _capture((repo, knowledge), sid, "synthetic-race")

    computing, resume = Event(), Event()

    def build(repo, session, **kwargs):
        computing.set()
        assert resume.wait(timeout=15)
        return _facts(repo, session, **kwargs)

    def publish():
        with closing(Repository(database)) as repo:
            return issue_review(repo, request, build=build)

    def close_at(at):
        with closing(Repository(database)) as repo:
            service = TrainingService(repo)
            if boundary == "session_end":
                return service.end_session(sid, ended_at=at, event_id="race-end")
            start = (instant(at) - timedelta(minutes=1)).isoformat()
            return service.edit_set(target["set_uuid"], {"completion_state": "completed", "reps": 8,
                "started_at": start, "ended_at": at}, base_revision=target["revision"], event_id="race-first")

    with ThreadPoolExecutor() as workers:
        pending = workers.submit(publish)
        try:
            assert computing.wait(timeout=15)
            if publish_first:
                resume.set()
                settled = pending.result(timeout=15)
                actual = close_at(move(21))
            else:
                actual = close_at(move(21))
                resume.set()
                settled = pending.result(timeout=15)
        finally:
            resume.set()

    with closing(Repository(database)) as repo:
        view = binding_as_of(repo, sid, cutoff_time=move(1))
        expected = (settled["review"] or {}).get("review_id")
        assert settled["status"] == ("ready" if publish_first else "started")
        assert view["status"] == ("locked" if publish_first else "locked_without_review")
        assert view["review_id"] == expected
        assert view["boundary"]["event_id"] == actual["event_id"]
        if expected:
            assert load_review(repo, sid, expected) == settled["review"]
        assert issue_review(repo, request)["replayed"] is True
        assert repo.one("SELECT count(*) FROM training_event WHERE event_id=?", (actual["event_id"],))[0] == 1
        assert repo.one("SELECT count(*) FROM training_event WHERE action='close_session_pretraining_review'")[0] == 1
        assert repo.one("SELECT count(*) FROM training_event WHERE json_type(result_json,'$.review')='object'")[0] == int(publish_first)
        service = TrainingService(repo)
        if boundary == "first_work":
            assert service.get_set(target["set_uuid"])["reps"] == 8
        else:
            assert service.get_session(sid)["session_status"] == "completed"


def test_workbench_can_add_and_correct_actuals_after_opening_without_a_second_review(tmp_path, monkeypatch):
    move = clock(monkeypatch)
    with closing(Repository(tmp_path / "free-recording.sqlite3")) as repo:
        knowledge = tmp_path / "no-knowledge"
        service, sid, _, target = _plan(repo)
        move(10)
        original = issue_review(repo, _capture((repo, knowledge), sid, "before-work"), build=_facts)["review"]
        at = move(21)
        service.edit_set(target["set_uuid"], {"completion_state": "completed", "reps": 8, "ended_at": at},
                         base_revision=target["revision"])
        state = {"session_id": original["session_uuid"]}
        added = handle_command(repo, {"id": "extra-action", "action": "add_exercises", "payload": {
            "session_id": sid, "exercises": ["psa.ex.barbell_back_squat"],
            "base_revision": service.get_session(sid)["revision"]}}, state)
        assert added["status"] == "saved"
        extra, = added["data"]["added_instance_ids"]
        new_set, = service.get_session_exercise(extra)["sets"]
        assert not new_set["planned"]

        saved = handle_command(repo, {"id": "extra-first-actual", "action": "save_set", "payload": {
            "set_id": new_set["set_uuid"], "base_revision": new_set["revision"], "complete": True,
            "changes": {"load_value": 30, "load_unit": "kg", "reps": 6}}}, state)
        assert saved["status"] == "saved"
        corrected = handle_command(repo, {"id": "extra-correct", "action": "save_set", "payload": {
            "set_id": new_set["set_uuid"], "base_revision": saved["data"]["revision"],
            "correction": True, "changes": {"reps": 7}}}, state)
        assert corrected["status"] == "saved" and corrected["data"]["reps"] == 7
        locked = review_state(repo, sid, knowledge_root=knowledge)
        assert locked["review"] == original
        assert extra not in {item["instance_id"] for item in original["actions"]}
        assert repo.one("SELECT count(*) FROM training_event WHERE json_type(result_json,'$.review')='object'")[0] == 1
