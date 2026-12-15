"""Independent 4.24 write guards. All direct commands are checked on a second connection."""

import json
from contextlib import closing
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from healthzip.advice import save_profile
from healthzip.ai.muscle_judgment import existing_candidates
from healthzip.db.repository import Repository
from healthzip.state_log import action_binding, save_state
from healthzip.training.current import current_advice, save_equipment_loads
from healthzip.training.service import TrainingService
from healthzip.training.session_review import load_review
from tests.integration.test_option_scope_422 import PLAN, command, events, issue, seed, send
from tests.integration.test_review_candidate_flow import synthetic_authority
from tests.muscle_judgment_fixture import BENCH, training_clock


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "test.sqlite3")) as repo:
        synthetic_authority(tmp_path / ".local/knowledge", "external_total_kg",
                            actions=["double_progression", "repetition_progression"])
        save_profile(repo, {"training_goal": "strength"})
        yield TrainingService(repo)


def read(svc, target, expected):
    with closing(Repository(svc.repo.path)) as repo:
        other = TrainingService(repo)
        row = other.get_set(target["set_uuid"])
        assert row["completion_state"] == "draft"
        assert row["load_value"] is row["reps"] is row["rir"] is None
        assert row["planned"] == expected
        assert events(other) == ([] if expected == target["planned"] else [
            "update_set_target", "apply_session_review_option"])


def choices(review):
    return existing_candidates(review["actions"], include_plan_checks=True)


def scope(row):
    return dict(pain="reported", pain_side="right", pain_muscle="shoulders", movement_impact="右肩不适",
                pain_actions={"session_id": row["session_id"], "unrelated": [row["session_exercise_id"]]})


def change(svc, row, **fields):
    item = svc.get_session_exercise(row["session_exercise_id"])
    return svc.update_condition(item["id"], {**item["condition"], **fields}, base_revision=item["revision"])


@pytest.mark.parametrize("field", ["side", "back", "machine", "rom", "notes", "reorder", "missing", "legacy"])
def test_confirmed_scope(service, field):
    _, (target,) = seed(service)
    uid, sid = target["session_exercise_id"], target["session_id"]
    answer = scope(target)
    receipt = save_state(service.repo, **answer, event_id="initial")
    prior = issue(service, target)
    assert choices(prior)
    if field in ("side", "back"):
        change(service, target, side="left")
        if field == "back":
            change(service, target, side="both")
    elif field == "machine":
        machine = service.create_equipment("另一台", "barbell")
        change(service, target, equipment_instance_id=machine["id"])
    elif field == "rom":
        change(service, target, rom_protocol="partial")
    elif field == "missing":
        change(service, target, side="unknown")
        save_state(service.repo, **answer)
    elif field == "legacy":
        service.repo.conn.execute("UPDATE subjective_log SET action_scope_json=? WHERE id=?",
                                  (json.dumps(answer["pain_actions"]), receipt))
        service.repo.conn.commit()
    elif field == "reorder":
        copy = service.add_exercise(sid, BENCH, target["condition"])
        service.reorder_exercises(sid, [copy["id"], uid], base_revision=service.get_session(sid)["revision"])
    else:
        change(service, target, reference_protocol_note="仅备注")
    save_equipment_loads(service.repo, uid, [60, 65], load_unit="kg")
    assert save_state(service.repo, **answer, event_id="initial") == receipt
    assert send(service, command(prior))["status"] == "error"
    review = issue(service, target)
    local = next(a for a in review["actions"] if a["instance_id"] == uid)["local_applicability"]
    assert local == current_advice(service.repo, uid)["local_applicability"]
    assert local["candidate_permitted"] == (field in {"notes", "reorder"})
    if field not in {"notes", "reorder"}:
        assert not choices(review) and local["pending"]
        assert send(service, command(review))["status"] == "error"
    read(service, target, PLAN)
    assert load_review(service.repo, sid, prior["review_id"]) == prior
    if field == "back":
        save_state(service.repo, **answer)
        assert send(service, command(issue(service, target)))["status"] == "saved"
        read(service, target, {**PLAN, "load_value": 65, "reps_max": 8})


def test_condition_form_race(service):
    _, (row,) = seed(service)
    uid = row["session_exercise_id"]
    previous = {uid: action_binding(service.repo, service.get_session_exercise(uid))}
    with closing(Repository(service.repo.path)) as repo:
        other = TrainingService(repo)
        change(other, row, side="right")
        change(other, row, side="both")
    with pytest.raises(ValueError, match="重新核对"):
        save_state(service.repo, **scope(row), expected_action_conditions=previous)
    assert not service.repo.rows("SELECT 1 FROM subjective_log")
    read(service, row, PLAN)


def record(svc, target, kind, start):
    cond = target["condition"]
    if kind == "other":
        cond = {**cond, "equipment_instance_id": svc.create_equipment("另一台", "barbell")["id"]}
    if kind == "side":
        cond = {**cond, "side": "left"}
    with training_clock(start) as clock:
        session = svc.start_session(kind)
        instance = svc.add_exercise(session["id"], BENCH, cond)
        if kind == "second":
            svc.add_set(instance["id"], {"completion_state": "skipped", "set_type": "work"})
        failed = kind in ("abort", "second", "untimed")
        action = dict(set_type="warmup" if kind == "warm" else "work",
                      completion_state="aborted" if failed else "completed",
                      load_value=20 if kind == "warm" else 40 if kind == "light" else 60, load_unit="kg",
                      reps=0 if failed else 5 if kind == "warm" else 12, rir=2,
                      quality_status="technique_limited" if kind == "limited" else "acceptable",
                      pain_flag=failed, stop_reason="pain" if failed else "target_rir",
                      started_at=start.isoformat(), ended_at=(start + timedelta(minutes=1)).isoformat())
        clock[0] += timedelta(minutes=1)
        row = svc.add_set(instance["id"], action)
        if kind == "untimed":
            row = svc.edit_set(row["set_uuid"], {"started_at": None, "ended_at": None}, base_revision=row["revision"])
        clock[0] += timedelta(minutes=1)
        svc.end_session(session["id"])
        return row


@pytest.mark.parametrize("before,after,allowed", [
    ("abort", "warm", False), ("abort", "other", False), ("abort", "side", False),
    ("abort", "light", False), ("abort", "complete", True), ("second", "complete", False),
    ("limited", "warm", False), ("untimed", "complete", False), ("abort", "tied", False),
    ("abort", "reversed", False), ("abort", "delete", True), ("abort", "undo", False),
])
def test_work_attempts(service, before, after, allowed):
    _, (target,) = seed(service)
    signed = issue(service, target)
    day = (datetime.now(timezone.utc) - timedelta(days=2)).replace(hour=3)
    barrier = record(service, target, before, day)
    if after in {"delete", "undo"}:
        deleted = service.delete_set(barrier["set_uuid"], base_revision=barrier["revision"], event_id="remove")
        if after == "undo":
            service.undo_event("remove", base_revision=deleted["revision"])
    else:
        delay = 0 if after == "tied" else -1 if after == "reversed" else 2
        record(service, target, after, day + timedelta(hours=delay))
    assert send(service, command(signed))["status"] == "error"
    review = issue(service, target)
    action = review["actions"][0]
    assert action["local_applicability"]["candidate_permitted"] is allowed
    assert current_advice(service.repo, target["session_exercise_id"])["local_applicability"]["candidate_permitted"] is allowed
    if allowed:
        assert choices(review)
        assert send(service, command(review))["status"] == "saved"
        read(service, target, {**PLAN, "load_value": 65, "reps_max": 8})
    else:
        assert not choices(review)
        assert barrier["set_uuid"] in action["local_applicability"]["record_refs"]
        assert send(service, command(review))["status"] == "error"
        if before == "second":
            assert "第 2 组" in review["today_reading"]["action"]
        if after == "warm":
            assert "最近可比完成" in review["today_reading"]["action"]
        read(service, target, PLAN)


@pytest.mark.parametrize("steps,unit,mutate,allowed", [
    ([55, 65], "kg", None, False), ([40, 55], "kg", None, False), ([55, 60], "lb", None, False),
    ([55, 60], None, None, False), ([55, 60], "kg", "gear", False),
    ([55, 60], "kg", "state", False), ([55, 60], "kg", None, True),
])
def test_confirmed_load_is_a_member_of_current_equipment(service, steps, unit, mutate, allowed):
    plan = {**PLAN, "load_value": 55}
    _, (target,) = seed(service, reps=(10,), plan=[plan])
    uid = target["session_exercise_id"]
    save_equipment_loads(service.repo, uid, steps, load_unit=unit)
    review = issue(service, target)
    action = review["actions"][0]
    request = command(review, option=2)
    if allowed or mutate:
        choice, = choices(review)
        request["payload"]["checked_plan_candidate_id"] = choice["id"]
        check = send(service, {**request, "action": "check_session_review_option", "id": str(uuid4())})
        assert check["status"] == "saved"
        request["payload"]["check_event_id"] = check["data"]["event_id"]
        read(service, target, plan)
        with closing(Repository(service.repo.path)) as repo:
            if mutate == "gear":
                save_equipment_loads(repo, uid, [55, 65], load_unit="kg")
            elif mutate == "state":
                save_state(repo, fatigue=4)
    else:
        assert not choices(review)
        assert send(service, {**request, "action": "check_session_review_option", "id": str(uuid4())})["status"] == "error"
        if unit:
            trial = action["groups"][0]["options"][2]
            assert trial["load"] == 60 and trial["confirmation"]["status"] == "equipment_unavailable"
    assert send(service, request)["status"] == ("saved" if allowed else "error")
    read(service, target, {**plan, "load_value": 60, "reps_min": 12} if allowed else plan)
