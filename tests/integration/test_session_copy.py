"""Whole-session copy acceptance through the durable product command ledger."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from healthzip.db.repository import Repository
from healthzip.training.semantics import TrainingError
from healthzip.training.service import TrainingService
from healthzip.ui.training_bridge import build_snapshot, handle_command


@pytest.fixture
def workspace(tmp_path):
    with closing(Repository(tmp_path / "synthetic-copy.sqlite3")) as repo:
        svc = TrainingService(repo)
        source = svc.start_session("胸 A", started_at="2026-11-24T09:00:00+08:00")
        exercises = []
        for index, exercise_id in enumerate(("psa.ex.smith_incline_press",
                "psa.ex.cable_chest_fly", "psa.ex.cable_triceps_pushdown")):
            equipment = svc.create_equipment("合成器械", svc.get_exercise(exercise_id)["equipment_type"])
            inst = svc.add_exercise(source["id"], exercise_id, {
                "load_basis": "plates_per_side_kg", "load_basis_confirmed": True,
                "equipment_instance_id": equipment["id"], "side": "bilateral"})
            for reps in ([10, 9, 8] if index == 0 else [12, 11]):
                svc.add_set(inst["id"], {"completion_state": "completed", "load_value": 30,
                    "load_unit": "kg", "reps": reps, "rir": 2, "pain_flag": False,
                    "quality_status": "acceptable", "stop_reason": "target_rir",
                    "ended_at": "2026-11-24T09:30:00+08:00"})
            exercises.append(inst)
        svc.end_session(source["id"], ended_at="2026-11-24T10:00:00+08:00")
        yield repo, svc, svc.get_session(source["id"])


def command(source, **payload):
    return {"id": str(uuid4()), "action": "copy_session", "payload": {
        "source_session_id": source["id"], **payload}}


def test_selected_session_is_copied_in_order_and_second_row_can_complete(workspace):
    repo, svc, source = workspace
    decoy = svc.start_session("当天另一场", started_at="2026-11-24T07:00:00+08:00")
    svc.end_session(decoy["id"])
    original = svc.get_session(source["id"])
    cutoff = datetime.now(timezone.utc).isoformat()
    completed_before = svc.history_as_of(cutoff_time=cutoff)
    state = {"timezone_name": "Asia/Shanghai", "selected_date": "2026-11-24"}
    request = command(source)
    result = handle_command(repo, request, state)
    assert result["status"] == "saved", result
    copy = svc.get_session(result["data"]["id"])
    assert copy["id"] not in {source["id"], decoy["id"]}
    assert [i["catalog_id"] for i in copy["exercises"]] == [i["catalog_id"] for i in original["exercises"]]
    assert [[r["reps"] for r in i["sets"]] for i in copy["exercises"]] == [[10, 9, 8], [12, 11], [12, 11]]
    assert all(i["condition"] == old["condition"] for i, old in zip(copy["exercises"], original["exercises"]))
    assert not {r["set_uuid"] for r in copy["sets"]} & {r["set_uuid"] for r in original["sets"]}
    assert all(r["completion_state"] == "draft" for r in copy["sets"])
    assert all(r["weight_kg"] is None for r in copy["sets"])
    assert all(r.get(key) is None for r in copy["sets"] for key in (
        "rir", "rpe", "pain_flag", "quality_status", "stop_reason", "started_at", "ended_at",
        "reference_declared_at", "body_mass_kg", "session_rpe"))
    assert copy["completed_sets"] == 0
    assert copy["plan_snapshot"]["copy_source"]["session_id"] == source["id"]
    assert copy["session_date"] == state["selected_date"] == build_snapshot(repo, state)["today"]
    after = svc.history_as_of(cutoff_time=datetime.now(timezone.utc).isoformat())
    assert after == completed_before  # No actual volume, completed tests or PR points were added.
    assert svc.get_session(source["id"]) == original
    second = copy["exercises"][0]["sets"][1]
    saved = handle_command(repo, {"id": str(uuid4()), "action": "save_set", "payload": {
        "set_id": second["set_uuid"], "base_revision": second["revision"], "complete": True,
        "changes": {"reps": 10, "rir": 2}}}, state)
    assert saved["status"] == "saved"
    assert svc.get_session(copy["id"])["completed_sets"] == 1
    assert svc.get_session(source["id"])["exercises"][0]["sets"][1]["reps"] == 9
    assert svc.get_set(second["set_uuid"])["reps"] == 10


def test_retry_after_browser_loss_and_source_edit_returns_one_copy(workspace):
    repo, svc, source = workspace
    request = command(source)
    first = handle_command(repo, request, {})
    source_row = source["exercises"][0]["sets"][0]
    svc.edit_set(source_row["set_uuid"], {"reps": 11}, base_revision=source_row["revision"])
    retry = handle_command(repo, request, {})
    assert retry["status"] == "saved" and retry["replayed"]
    assert retry["data"]["id"] == first["data"]["id"]
    assert len(svc.list_sessions()) == 2
    assert svc.get_session(first["data"]["id"])["exercises"][0]["sets"][0]["reps"] == 10
    reused = {**request, "payload": {"source_session_id": source["id"], "allow_active": True}}
    assert handle_command(repo, reused, {})["status"] == "error"


def test_active_draft_requires_explicit_separate_copy_and_is_not_merged(workspace):
    repo, svc, source = workspace
    active = svc.start_session("今天原草稿")
    inst = svc.add_exercise(active["id"], "psa.ex.plank", {})
    svc.add_set(inst["id"], {"duration_s": 45})
    untouched = svc.get_session(active["id"])
    assert handle_command(repo, command(source), {})["status"] == "error"
    assert len(svc.list_sessions()) == 2
    separate = handle_command(repo, command(source, allow_active=True), {})
    assert separate["status"] == "saved"
    assert len(svc.list_sessions(active_only=True)) == 2
    assert svc.get_session(active["id"]) == untouched


def test_copy_is_atomic_and_same_failed_command_is_safe_to_retry(workspace, monkeypatch):
    repo, svc, source = workspace
    before_version = svc.data_version()
    original_insert = TrainingService._insert_set
    counter = 0

    def fail_midway(self, *args, **kwargs):
        nonlocal counter
        counter += 1
        if counter == 2:
            raise TrainingError("synthetic failure halfway")
        return original_insert(self, *args, **kwargs)

    request = command(source)
    with monkeypatch.context() as patch:
        patch.setattr(TrainingService, "_insert_set", fail_midway)
        assert handle_command(repo, request, {})["status"] == "error"
    assert len(svc.list_sessions()) == 1 and svc.data_version() == before_version
    assert repo.conn.execute("SELECT COUNT(*) FROM training_event WHERE event_id=?", (request["id"],)).fetchone()[0] == 0
    assert handle_command(repo, request, {})["status"] == "saved"
    assert len(svc.list_sessions()) == 2


@pytest.mark.parametrize("zone,instant,expected", [
    ("Asia/Shanghai", "2026-11-29T16:30:00+00:00", "2026-11-30"),
    ("America/Los_Angeles", "2026-12-01T02:30:00+00:00", "2026-11-30"),
])
def test_copy_uses_workspace_local_date_and_asof_excludes_drafts(workspace, zone, instant, expected):
    _, svc, source = workspace
    copy = svc.copy_session(source["id"], timezone_name=zone, started_at=instant)
    assert copy["session_date"] == expected
    assert all(row["set_date"] == expected for row in copy["sets"])
    event = next(e for e in svc.audit_events(copy["session_uuid"]) if e["action"] == "copy_session")
    assert all(row["available_at"] == event["recorded_at"] for row in copy["sets"])
    assert not [r for r in svc.history_as_of(cutoff_time="2026-12-03T00:00:00+00:00")
                if r["session_id"] == copy["id"]]


def test_source_can_be_draft_and_cross_user_access_is_denied(workspace):
    repo, svc, _ = workspace
    draft = svc.start_session("旧草稿")
    inst = svc.add_exercise(draft["id"], "psa.ex.plank", {})
    svc.add_set(inst["id"], {"duration_s": 42})
    copy = svc.copy_session(draft["id"], allow_active=True)
    assert copy["sets"][0]["duration_s"] == 42 and copy["completed_sets"] == 0
    outsider = TrainingService(repo, user_id="synthetic-other")
    with pytest.raises(TrainingError):
        outsider.copy_session(draft["id"], allow_active=True)


def test_concurrent_delivery_of_same_command_creates_one_copy(workspace):
    repo, svc, source = workspace
    request = command(source)

    def deliver(_):
        with closing(Repository(repo.path)) as connection:
            return handle_command(connection, request, {})

    with ThreadPoolExecutor(max_workers=2) as executor:
        receipts = list(executor.map(deliver, range(2)))
    assert all(receipt["status"] == "saved" for receipt in receipts)
    assert len({receipt["data"]["id"] for receipt in receipts}) == 1
    assert sorted(receipt["replayed"] for receipt in receipts) == [False, True]
    assert len(svc.list_sessions()) == 2
