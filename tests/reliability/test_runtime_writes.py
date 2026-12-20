"""Trace real compare-and-swap writes, including an interrupted child operation."""
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.offline_basis import decision_state
from healthzip.training.workbench import execute_command


@pytest.fixture
def service(tmp_path):
    with closing(Repository(tmp_path / "history.db")) as repo:
        svc = TrainingService(repo)
        svc.start_session(session_id="s", started_at="2025-10-31T23:40:00+08:00")
        svc.add_exercise("s", "psa.ex.smith_incline_press",
                         {"load_basis": "external_total_kg", "load_basis_confirmed": True},
                         session_exercise_id="x")
        svc.add_set("x", {"completion_state": "completed", "ended_at": "2025-10-31T23:59:00+08:00",
                          "load_value": 60, "load_unit": "kg", "reps": 8}, set_id="r")
        yield svc


def test_failed_child_compare_and_swap_rolls_back_decision(service):
    svc = service
    svc.edit_set("r", {"reps": 9}, base_revision=1)
    conflict = svc.edit_set("r", {"reps": 10}, base_revision=1)["conflict_id"]
    basis = decision_state(svc, conflict)["decision_basis"]
    request = dict(choice="apply_proposed", decision_basis=basis, event_id="take")
    db = svc.conn
    assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    tables = ["training_event", "training_effect", "training_conflict", "strength_set",
              "training_condition", "training_invalidation", "fact_publication"]

    def snapshot():
        return {t: list(map(tuple, db.execute(f"SELECT * FROM {t} ORDER BY rowid"))) for t in tables}

    before = snapshot()
    db.execute("""CREATE TEMP TRIGGER lost BEFORE UPDATE ON strength_set
        WHEN OLD.set_uuid='r' BEGIN SELECT RAISE(IGNORE); END""")
    trace = []
    db.set_trace_callback(trace.append)
    with pytest.raises(TrainingError, match="身份和修订"):
        svc.resolve_conflict(conflict, **request)
    assert snapshot() == before
    db.execute("DROP TRIGGER lost")
    result = svc.resolve_conflict(conflict, **request)
    db.set_trace_callback(None)
    changes = [q for q in trace if q.startswith("UPDATE strength_set")]
    print("transactions", [q for q in trace if q.startswith(("BEGIN", "ROLLBACK", "COMMIT"))])
    print("checked UPDATE", changes[-1])
    assert all("revision IS 2" in q and "user_id IS" in q and "set_uuid IS 'r'" in q for q in changes)
    assert any(q.startswith("ROLLBACK") for q in trace)
    assert svc.get_set("r")["reps"] == 10 and not svc.list_conflicts()
    assert result["effects"][0]["event_id"] == result["undo_target"] != "take"
    assert svc.resolve_conflict(conflict, **request)["replayed"]
    assert not list(db.execute("PRAGMA foreign_key_check"))


@pytest.mark.parametrize("choice", ["apply_proposed", "keep_current"])
def test_same_value_after_delete_requires_new_preview(service, choice):
    svc = service
    svc.edit_set("r", {"reps": 9}, base_revision=1)
    conflict = svc.edit_set("r", {"reps": 10}, base_revision=1)["conflict_id"]
    old = decision_state(svc, conflict)["decision_basis"]
    deletion = svc.delete_set("r", base_revision=2)
    svc.undo_event(deletion["event_id"], base_revision=3)
    assert svc.get_set("r")["reps"] == 9 and svc.get_set("r")["revision"] == 4
    with pytest.raises(TrainingError, match="更新"):
        svc.resolve_conflict(conflict, decision_basis=old, choice=choice)
    fresh = decision_state(svc, conflict)["decision_basis"]
    assert fresh != old
    svc.resolve_conflict(conflict, decision_basis=fresh, choice=choice)
    assert svc.get_set("r")["reps"] == (9 if choice == "keep_current" else 10)
    assert not svc.list_conflicts()


def test_end_discard_running_then_recover_with_offset(service):
    svc = service
    svc.add_set("x", {"completion_state": "in_progress", "started_at": "2025-11-01T01:00:00+09:00"},
                set_id="started")
    payload = {"session_id": "s", "base_revision": 1, "discard_drafts": {"started": 1}}
    command = execute_command(svc, "finish", "end_session", payload, {})
    assert command["data"]["discarded_draft_count"] == 1
    assert {r["identity"] for r in command["effects"]} == {"s", "started"}
    target, = [r["event_id"] for r in command["effects"] if r["identity"] == "started"]
    assert svc.get_set("started")["deleted_at"]
    assert execute_command(svc, "finish", "end_session", payload, {})["replayed"]
    row = svc.undo_event(target, base_revision=2, repair_time={"ended_at": "2025-11-01T00:00:30+08:00"})
    assert row["completion_state"] == "aborted" and not row["deleted_at"]
    assert row["started_at"] == "2025-11-01T01:00:00+09:00" and row["ended_at"] == "2025-11-01T00:00:30+08:00"
    assert svc.get_session("s")["completed_sets"] == 1
    print("recovery", {k: row[k] for k in ("started_at", "ended_at", "completion_state", "rest_actual_s")})
    assert row["rest_actual_s"] == 60
