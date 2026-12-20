"""One-tap completion, including the time between deletion and restoration."""
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.workbench import execute_command

CUTOFF = "2099-01-01T00:00:00Z"
CONDITION = {"load_basis": "external_total_kg", "load_basis_confirmed": True}


@pytest.fixture
def completed(tmp_path):
    with closing(Repository(tmp_path / "training.db")) as db:
        svc = TrainingService(db)
        session = svc.start_session()
        ex = svc.add_exercise(session["id"], "psa.ex.smith_incline_press", CONDITION)
        draft = svc.add_set(ex["id"])
        row = execute_command(svc, "complete", "save_set", {
            "set_id": draft["set_uuid"], "base_revision": draft["revision"], "complete": True,
            "changes": {"reps": 8, "load_value": 60, "load_unit": "kg"},
        }, {})["data"]
        assert row["ended_at"] and not row["started_at"]
        yield svc, session["id"], ex["id"], row


def test_tombstone_does_not_release_condition(completed):
    svc, sid, ex, row = completed
    deletion = svc.delete_set(row["id"], base_revision=row["revision"])
    with pytest.raises(TrainingError, match="条件"):
        svc.update_condition(ex, {**CONDITION, "load_basis": "plates_per_side_kg"}, base_revision=1)
    restored = svc.undo_event(deletion["event_id"], base_revision=None)
    assert restored["condition"]["load_basis"] == CONDITION["load_basis"]
    assert svc.get_session(sid)["completed_sets"] == 1


def test_clearing_only_endpoint_is_atomic(completed):
    svc, sid, _, row = completed
    svc.end_session(sid)
    with pytest.raises(TrainingError, match="时间"):
        svc.edit_set(row["id"], {"ended_at": None}, base_revision=row["revision"])
    assert svc.get_set(row["id"])["ended_at"] == row["ended_at"]
    assert len(svc.history_as_of(cutoff_time=CUTOFF)) == 1


def test_each_intermediate_state(completed):
    svc, sid, _, row = completed
    svc.end_session(sid)
    for i in range(100):
        args = {"event_id": f"correction{i}", "base_revision": row["revision"]}
        change = {"reps": 9 + i % 8}
        edit = svc.edit_set(row["id"], change, **args)
        retry = svc.edit_set(row["id"], change, **args)
        assert retry["replayed"] and retry["revision"] == edit["revision"]
        for reps in (8, change["reps"], 8):
            edit = svc.undo_event(edit["event_id"], base_revision=None)
            assert edit["reps"] == reps
        deletion = svc.delete_set(row["id"], base_revision=edit["revision"])
        for count in (0, 1):
            if count:
                row = svc.undo_event(deletion["event_id"], base_revision=None)
            snap = svc.session_as_of(sid, cutoff_time=CUTOFF)
            live = svc.get_session(sid)
            assert len(svc.history_as_of(cutoff_time=CUTOFF)) == count
            assert snap["completed_sets"] == live["completed_sets"] == count
            assert snap["child_digest"] == live["child_digest"]
            assert not svc.list_conflicts()
        assert row["revision"] == 2 + 6 * (i + 1)
