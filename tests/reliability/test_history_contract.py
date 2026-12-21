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

    def check(receipt, expected_revision, reps, count):
        target = receipt["undo_target"]
        assert receipt["event_id"] == target == receipt["request_event_id"]
        assert receipt["applied_event_ids"] == [target]
        actual = svc.get_set(row["id"])
        assert actual["reps"] == receipt["reps"] == reps
        assert actual["revision"] == receipt["revision"] == expected_revision
        assert bool(actual["deleted_at"]) == bool(receipt["deleted_at"]) == (not count)
        live = svc.get_session(sid)
        snap = svc.session_as_of(sid, cutoff_time=CUTOFF)
        expected = [reps] if count else []
        assert [r["reps"] for r in live["sets"] if not r["deleted_at"]] == expected
        assert [r["reps"] for r in svc.history_as_of(cutoff_time=CUTOFF)] == expected
        assert snap["completed_sets"] == live["completed_sets"] == count
        assert snap["child_digest"] == live["child_digest"]
        assert not svc.list_conflicts()

    for i in range(100):
        revision = 2 + i * 6
        args = {"event_id": f"correction{i}", "base_revision": revision}
        change = {"reps": 9 + i % 8}
        edit = svc.edit_set(row["id"], change, **args)
        check(edit, revision + 1, change["reps"], 1)
        retry = svc.edit_set(row["id"], change, **args)
        assert retry["replayed"] and retry["event_id"] == edit["event_id"] == args["event_id"]
        check(retry, revision + 1, change["reps"], 1)
        for offset, reps in enumerate((8, change["reps"], 8), 2):
            edit = svc.undo_event(edit["undo_target"], base_revision=None)
            check(edit, revision + offset, reps, 1)
        deletion = svc.delete_set(row["id"], base_revision=edit["revision"])
        check(deletion, revision + 5, 8, 0)
        row = svc.undo_event(deletion["undo_target"], base_revision=None)
        check(row, revision + 6, 8, 1)


def test_kept_and_applied_decisions_need_fresh_preview(completed):
    from healthzip.training.offline_basis import decision_state

    svc, sid, _, row = completed
    uid = row["set_uuid"]
    svc.edit_set(uid, {"reps": 9}, base_revision=row["revision"])
    conflict = svc.delete_set(uid, base_revision=row["revision"])["conflict_id"]
    preview = decision_state(svc, conflict)
    assert svc.session_as_of(sid, cutoff_time=CUTOFF)["disputed_sets"] == 1
    current = svc.edit_set(uid, {"reps": 12}, base_revision=row["revision"]+1)
    for choice in ("keep_current", "apply_proposed"):
        with pytest.raises(TrainingError):
            svc.resolve_conflict(conflict, choice=choice, decision_basis=preview["decision_basis"])
    args = dict(choice="apply_proposed", event_id="decision",
                decision_basis=decision_state(svc, conflict)["decision_basis"])
    receipt = svc.resolve_conflict(conflict, **args)
    child = receipt["undo_target"]
    assert child and child != "decision" and receipt["applied_event_ids"] == [child]
    assert receipt["effects"][0]["deleted"]
    assert svc.get_set(uid)["deleted_at"]
    restored = svc.undo_event(child, base_revision=current["revision"]+1)
    assert restored["reps"] == 12 and not restored["deleted_at"]
    assert svc.resolve_conflict(conflict, **args)["undo_target"] == child
    assert not svc.get_set(uid)["deleted_at"]
    assert not svc.session_as_of(sid, cutoff_time=CUTOFF)["disputed_sets"]


def test_legacy_date_delete_and_restore(tmp_path):
    from tests.reliability.upgrade import quick

    with closing(Repository(tmp_path / "legacy")) as repo:
        record = quick(repo)
        sid = record["session_id"]
        repo.update_strength_session(sid, session_date="2025-10-06", started_at="2025-10-06",
                                     name="legacy", notes="")
        assert repo.list_strength_sets(sid)[0]["set_date"] == "2025-10-06"
        assert quick(repo)["replayed"]
        repo.delete_strength_session(sid)
        assert not repo.list_strength_sets(sid)
        deleted = repo.one("SELECT deleted_at FROM strength_session WHERE id=?", (sid,))[0]
        repo.restore_strength_session(sid, deleted_at=deleted)
        assert repo.list_strength_sets(sid)[0]["id"] == record["set_id"]
        assert repo.one("SELECT count(*) FROM training_effect WHERE kind='set'")[0] >= 3


def test_executed_then_reverted_is_still_bound(completed):
    svc, _, ex, row = completed
    svc.undo_event(row["event_id"], base_revision=row["revision"])
    with pytest.raises(TrainingError, match="条件"):
        svc.update_condition(ex, {**CONDITION, "load_basis": "plates_per_side_kg"}, base_revision=1)
    assert svc.conn.execute("SELECT count(DISTINCT condition_version_id) FROM training_effect "
                            "WHERE kind='set'").fetchone()[0] == 1


def test_replacement_requires_both_ends(completed):
    svc, sid, ex, _ = completed
    with pytest.raises(TrainingError, match="替换"):
        svc.add_exercise(sid, "psa.ex.smith_incline_press", CONDITION,
                         replaced_from_exercise_id=ex)
    assert not svc.get_session_exercise(ex)["replaced_by_instance_id"]


@pytest.mark.parametrize("decision", [False, True])
def test_reaffirmation_does_not_advertise_undo(completed, decision):
    svc, _, _, row = completed
    result = svc.edit_set(row["id"], {"reps": row["reps"]}, base_revision=0 if decision else row["revision"])
    if decision:
        result = svc.resolve_conflict(result["conflict_id"], choice="apply_proposed")
    assert result["undo_target"] is None
    child, = result["applied_event_ids"]
    with pytest.raises(TrainingError, match="没有可单独撤销"):
        svc.undo_event(child, base_revision=result["revision"])
    assert svc.get_set(row["id"])["revision"] == row["revision"] + 1
