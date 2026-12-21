"""Exercise the recording protocol against explicit input clocks and raw SQL."""

from contextlib import closing
from datetime import datetime
from itertools import permutations
from uuid import uuid4

import pytest

from healthzip.db.repository import Repository
from healthzip.training.offline import apply_event_batch
from healthzip.training.offline_basis import observe_deferred
from healthzip.training.service import TrainingError, TrainingService
from healthzip.ui.training_bridge import build_snapshot, handle_command
from tests import pretraining_fixture_419 as pre
from tests.integration.test_workbench_starts_429 import _command
from tests.muscle_judgment_fixture import BENCH, training_clock


@pytest.fixture()
def service(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository("synthetic.db")) as repo:
        yield TrainingService(repo)


def at(minute):
    return f"2026-07-04T08:{minute:02d}:00+08:00"


def send(svc, action, **kwargs):
    return handle_command(svc.repo, {"id": str(uuid4()), "action": action, "payload": kwargs}, {})


@pytest.mark.parametrize("order", list(permutations(range(3))))
@pytest.mark.parametrize("intervals,expected", [
    ([(1, 2), (1, 3), (4, 5)], None),
    ([(1, 6), (2, 3), (4, 5)], None),
    ([(1, 2), (None, 4), (4, 5)], 0),
    ([(0, 1), (2, 3), (4, 5)], 60),
])
def test_interval_order_and_manual_rest(service, order, intervals, expected):
    with training_clock(at(8)):
        session = service.start_session(started_at=at(0))
        item = service.add_exercise(session["id"], BENCH, {})
        for index in order:
            start, end = intervals[index]
            service.add_set(item["id"], {
                "set_number": index + 1, "completion_state": "completed",
                "started_at": at(start) if start is not None else None, "ended_at": at(end),
                "reps": 8, "rest_recorded_s": 55, "rest_recorded_method": "manual",
            }, set_id=f"group-{index}")
        last = service.get_set("group-2")
        assert last["rest_actual_s"] == expected
        assert last["rest_recorded_s"] == 55 and last["rest_recorded_method"] == "manual"
        assert last["rest_derivation"]["previous_set_uuid"] == ("group-1" if expected is not None else None)
        assert last["rest_derivation"]["reason"] == (
            "derived_from_adjacent_endpoints" if expected is not None else "overlapping_endpoints"
        )


@pytest.mark.parametrize("choice", ["keep_current", "apply_proposed"])
def test_competing_edit_refreshes_history_and_workbench_without_signing_again(service, choice):
    session = pre.scenario(service.repo, "rise-plain")["session"]
    row = session["sets"][0]
    uid = row["set_uuid"]
    with training_clock("2026-12-05T17:20:00+08:00") as clock:
        cmd = _command(row, "start_set", started_at="2026-12-05T17:19:00+08:00")
        assert handle_command(service.repo, cmd, {})["status"] == "saved"
        row = service.get_set(uid)
        done = service.edit_set(uid, {"reps": 13, "load_value": 60, "load_unit": "kg",
                                      "rir": 2, "completion_state": "completed"},
                                base_revision=row["revision"])

        def inspect():
            snap = build_snapshot(service.repo, {"session_id": session["session_uuid"]})
            ctx = snap["session_review"]["set_context"][uid]
            live = next(s for s in snap["session"]["exercises"][0]["sets"] if s["set_uuid"] == uid)
            history = next(s for s in service.history_as_of(cutoff_time=clock[0].isoformat()) if s["set_uuid"] == uid)
            assert live["reps"] == history["reps"]
            assert bool(live.get("conflicted")) == history["conflicted"]
            return history, ctx

        assert inspect()[1]["reps_difference"] == 1
        service.edit_set(uid, {"rir": 1}, base_revision=done["revision"])
        version = service.data_version()
        clock[0] = datetime.fromisoformat("2026-12-05T17:21:00+08:00")
        conflict = service.edit_set(uid, {"reps": 7, "stop_reason": "pain"}, base_revision=done["revision"])
        assert conflict["status"] == "conflicted"
        assert version != service.data_version()
        version = service.data_version()
        fact, ctx = inspect()
        assert fact["conflicted"] and fact["reps"] == 13 and fact["stop_reason"] != "pain"
        assert "reps_difference" not in ctx and "冲突" in ctx["reason"]
        clock[0] = datetime.fromisoformat("2026-12-05T17:22:00+08:00")
        service.resolve_conflict(conflict["conflict_id"], choice=choice)
        assert version != service.data_version()
        fact, ctx = inspect()
        assert not fact["conflicted"]
        if choice == "keep_current":
            assert fact["reps"] == 13 and ctx["reps_difference"] == 1
        else:
            assert fact["reps"] == 7 and fact["stop_reason"] == "pain"
            assert "reps_difference" not in ctx


@pytest.mark.parametrize("entry", ["offline", "workbench"])
@pytest.mark.parametrize("parent", ["completed", "deleted"])
def test_delayed_correction_needs_actual_endpoint_and_live_parent(service, entry, parent):
    with training_clock("2026-11-30T23:53:00+08:00") as clock:
        session = service.start_session()
        item = service.add_exercise(session["id"], BENCH, {})
        draft = service.add_set(item["id"])
        uid = draft["set_uuid"]
        seen = observe_deferred(service, "edit_set", {"set_id": uid})
        clock[0] = datetime.fromisoformat("2026-12-01T00:02:00+08:00")
        if parent == "completed":
            service.end_session(session["id"])
        else:
            service.delete_session(session["id"], base_revision=session["revision"],
                                   expected_children=service.get_session(session["id"])["child_digest"])
        clock[0] = datetime.fromisoformat("2026-12-05T12:00:00+08:00")
        actual = "2026-11-30T23:59:00+08:00"
        for stamp in [None, clock[0].isoformat(), actual]:
            args = {"set_id": uid, "base_revision": 1}
            time_arg = {"ended_at": stamp} if stamp else {}
            ok = stamp == actual and parent == "completed"
            if entry == "offline":
                event = {"operation": "edit_set", "event_id": str(uuid4()), "arguments": {
                    **args, "expected_basis": seen, "changes": {"completion_state": "completed", "reps": 9, **time_arg}}}
                for _ in range(2):
                    result = apply_event_batch(service.repo, [event])["results"][0]
                    assert (result["status"] == "applied") == ok, result
            else:
                result = send(service, "save_set", **args, **time_arg,
                              complete=True, correction=True, changes={"reps": 9})
                assert (result["status"] == "saved") == ok, result
            current = service.get_set(uid)
            assert current["completion_state"] == ("completed" if ok else "draft")
            assert current["ended_at"] == (actual if ok else None)
        assert not service.history_as_of(cutoff_time="2026-12-02T00:00:00+08:00")
        for start, end, visible in [
            ("2026-11-01", "2026-12-01", parent == "completed"), ("2026-12-01", "2027-01-01", False)
        ]:
            rows = service.history_as_of(cutoff_time=clock[0].isoformat(),
                                         window_start=start + "T00:00:00+08:00",
                                         window_end=end + "T00:00:00+08:00")
            assert [s["reps"] for s in rows] == ([9] if visible else [])


def test_end_receipt_binds_request_and_feedback(service):
    session = service.start_session()
    cmd = {"id": "first", "action": "end_session", "payload": {
        "session_id": session["id"], "base_revision": session["revision"],
        "notes": "first", "duration_minutes": 30, "session_rpe": 6}}
    assert handle_command(service.repo, cmd, {})["status"] == "saved"
    assert handle_command(service.repo, cmd, {})["replayed"]
    competing = {**cmd["payload"], "notes": "second", "duration_minutes": 45, "session_rpe": 9}
    assert handle_command(service.repo, {**cmd, "payload": competing}, {})["status"] == "error"
    result = send(service, "end_session", **competing)
    assert result["status"] == "conflicted" and result["data"]["proposed"] == competing
    assert result["data"]["current"]["session_rpe"] == 6
    assert tuple(service.repo.one(
        "SELECT notes,json_extract(feedback_json,'$.notes'),session_rpe,duration_seconds FROM strength_session"
    )) == ("", "first", 6, 1800)


@pytest.mark.parametrize("entry", ["workbench", "offline"])
@pytest.mark.parametrize("mutation", ["complete", "edit", "add", "restore", "other"])
def test_delete_confirmation_covers_only_this_sessions_children(service, entry, mutation):
    session = service.start_session()
    item = service.add_exercise(session["id"], BENCH, {})
    row = service.add_set(item["id"], {"reps": 8})
    if mutation == "restore":
        row = service.delete_set(row["id"], base_revision=1)
    seen = service.get_session(session["id"])
    basis = observe_deferred(service, "delete_session", {"session_id": session["id"]})

    def remove(snapshot):
        args = dict(session_id=session["id"], base_revision=snapshot["revision"],
                    expected_children=snapshot["child_digest"])
        if entry == "workbench":
            return send(service, "delete_session", **args)
        args["expected_basis"] = basis if snapshot is seen else observe_deferred(service, "delete_session", args)
        event = {"operation": "delete_session", "event_id": str(uuid4()), "arguments": args}
        step = apply_event_batch(service.repo, [event])["results"][0]
        return {"status": "saved" if step["status"] == "applied" else step["status"], "data": step.get("result")}

    if mutation == "restore":
        service.undo_event(row["event_id"], base_revision=row["revision"])
    elif mutation == "add":
        service.add_set(item["id"])
    elif mutation == "other":
        service.start_session()
    else:
        changes = {"completion_state": "completed"} if mutation == "complete" else {"reps": 7}
        service.edit_set(row["id"], changes, base_revision=row["revision"])
    current = service.get_session(session["id"])
    assert current["revision"] == seen["revision"]
    response = remove(seen)
    if mutation != "other":
        assert response["status"] != "saved" and not service.get_session(session["id"])["deleted_at"]
        response = remove(current)
    assert response["status"] == "saved"
    deletion = response["data"]
    assert service.get_session(session["id"])["deleted_at"]
    service.undo_event(deletion["event_id"], base_revision=deletion["revision"])
    assert service.get_session(session["id"])["sets"] == current["sets"]


@pytest.mark.parametrize("mode", ["same", "warmup", "changed", "basis", "count", "side", "equipment", "whole"])
def test_copy_binds_displayed_values_type_and_units(service, mode):
    from tests.muscle_judgment_fixture import EQUIPMENT, INCLINE, _condition

    label, kind, *_ = EQUIPMENT[INCLINE]
    service.create_equipment("甲", kind, equipment_id=label)
    service.create_equipment("乙", kind, equipment_id=label + "_2")
    source = _condition(INCLINE)
    if mode in {"count", "basis"}:
        source["implement_count"] = 2 if mode == "count" else None
    old = service.start_session()
    previous = service.add_exercise(old["id"], INCLINE, source)
    row = service.add_set(previous["id"], {
        "reps": 8, "load_value": 20, "load_unit": "kg", "completion_state": "completed",
        "set_type": "warmup" if mode == "warmup" else "work", "rir": 2,
    })
    closed = service.end_session(old["id"])
    if mode == "whole":
        service.edit_set(row["id"], {"reps": 5}, base_revision=1)
        assert send(service, "copy_session", source_session_id=old["id"],
                    source_revision=closed["revision"], expected_children=closed["child_digest"])["status"] != "saved"
        assert service.count_sessions() == 1
        return
    target = dict(source)
    if mode in {"basis", "count"}:
        target["load_basis"] = "dumbbells_total_kg"
    if mode == "side":
        target["side"] = "left"
    if mode == "equipment":
        target["equipment_instance_id"] = label + "_2"
    session = service.start_session()
    item = service.add_exercise(session["id"], INCLINE, target)
    shown = send(service, "history", instance_id=item["id"])["data"]["records"][0]
    payload = {"instance_id": item["id"], "base_revision": item["revision"],
               "source_set_id": shown["set_uuid"], "source_revision": shown["revision"]}
    if mode == "changed":
        service.edit_set(row["id"], {"reps": 5, "load_value": 35}, base_revision=1)
    if mode not in {"same", "warmup"}:
        assert send(service, "copy_history", **payload)["status"] != "saved"
        assert not service.get_session(session["id"])["sets"]
        if mode == "changed":
            return
        payload["confirm_conditions"] = True
    cmd = {"id": str(uuid4()), "action": "copy_history", "payload": payload}
    first = handle_command(service.repo, cmd, {})
    assert first["status"] == "saved", first
    assert handle_command(service.repo, cmd, {})["replayed"]
    copy, = service.get_session(session["id"])["sets"]
    assert copy["completion_state"] == "draft" and not copy["ended_at"] and copy["rir"] is None
    assert copy["reps"] == 8 and copy["set_type"] == ("warmup" if mode == "warmup" else "work")
    if mode in {"side", "basis", "equipment"}:
        assert copy["load_value"] is copy["load_unit"] is None
    else:
        assert float(copy["load_value"]) == (40 if mode == "count" else 20)
        assert copy["load_unit"] == "kg"

@pytest.mark.parametrize("endpoint", ["started_at", "ended_at"])
def test_withdraw_actual_time_keeps_other_facts_and_never_uses_edit_time(service, endpoint):
    with training_clock(at(0)) as clock:
        session = service.start_session()
        exercise = service.add_exercise(session["id"], BENCH, {})
        clock[0] = datetime.fromisoformat(at(3))
        row = service.add_set(exercise["id"], {
            "completion_state": "completed", "reps": 9, "started_at": at(1), "ended_at": at(2)
        })
        service.end_session(session["id"])
        clock[0] = datetime.fromisoformat(at(6))
        service.edit_set(row["id"], {endpoint: None}, base_revision=row["revision"])
        current = service.get_set(row["id"])
        service.edit_set(row["id"], {"reps": 8}, base_revision=current["revision"])
        actual = service.get_set(row["id"])
        for key in ("started_at", "ended_at"):
            assert actual[key] == (None if endpoint == key else row[key])
        with pytest.raises(TrainingError):
            service.edit_set(row["id"], {"ended_at": at(6)}, base_revision=actual["revision"])
        assert actual == service.get_set(row["id"])
        assert service.get_session(session["id"])["sets"] == [actual]


def test_reviewed_feedback_changes_only_explicit_fields_and_keeps_the_original_end(service):
    session = service.start_session()
    action = service.add_exercise(session["id"], BENCH, {})
    draft = service.add_set(action["id"])
    params = {"session_id": session["id"], "base_revision": session["revision"], "session_rpe": 9}
    assert send(service, "revise_session_feedback", **params)["status"] == "error"
    closed = service.end_session(session["id"], session_rpe=6, rpe_scale="cr10",
                                 duration_seconds=1800, duration_protocol="elapsed", notes="original")
    assert send(service, "end_session", **params)["status"] == "conflicted"
    assert send(service, "revise_session_feedback", **params)["status"] == "conflicted"
    params["base_revision"] = closed["revision"]
    assert send(service, "revise_session_feedback", **params,
                discard_drafts={draft["set_uuid"]: 1})["status"] == "error"
    assert service.get_session(session["id"])["session_rpe"] == 6
    cmd = {"id": "save-correction", "action": "revise_session_feedback", "payload": params}
    assert handle_command(service.repo, cmd, {})["status"] == "saved"
    assert handle_command(service.repo, cmd, {})["replayed"]
    updated = service.get_session(session["id"])
    assert updated["revision"] == closed["revision"] + 1 and updated["session_rpe"] == 9
    for key in ("session_status", "ended_at", "duration_seconds", "duration_protocol", "notes", "sets"):
        assert updated[key] == closed[key]
