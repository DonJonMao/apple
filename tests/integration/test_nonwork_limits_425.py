"""Exercise restrictions survive between sessions without becoming work results."""

from datetime import datetime, timedelta, timezone

import pytest

from healthzip.training.current import current_advice, save_equipment_loads
from healthzip.ui.training_bridge import _session
from tests.integration.test_option_scope_422 import PLAN, command, issue, seed, send
from tests.integration.test_training_guard_424 import change, choices, read, record
from tests.integration.test_training_guard_424 import service as service
from tests.muscle_judgment_fixture import BENCH, training_clock


def nonwork(svc, target, when, *, role="warmup", cause="pain", load=20, completed=False):
    with training_clock(when) as clock:
        session = svc.start_session("已记录尝试")
        item = svc.add_exercise(session["id"], BENCH, target["condition"])
        clock[0] += timedelta(minutes=1)
        result = svc.add_set(item["id"], dict(
            set_type=role, completion_state="completed" if completed else "aborted",
            load_value=load, load_unit="kg", reps=3 if completed else 0,
            quality_status="technique_limited" if cause == "technical_limit" else "acceptable",
            pain_flag=cause == "pain", stop_reason=cause, started_at=when.isoformat(),
            ended_at=clock[0].isoformat()))
        clock[0] += timedelta(minutes=1)
        svc.end_session(session["id"])
    return result


@pytest.mark.parametrize("kind,cause,load,completed,label", [
    ("warmup", "pain", 20, False, "热身组中止、不适"),
    ("warmup", "pain", 60, True, "热身组不适"),
    ("warmup", "technical_limit", 20, False, "热身组中止、动作质量受限"),
    ("assessment", "pain", 60, False, "测试组中止、不适"),
    ("other", "pain", 20, True, "其他组不适"),
])
def test_restricted_nonwork_does_not_relicense_old_work(service, kind, cause, load, completed, label):
    (previous,), (target,) = seed(service)
    original = issue(service, target)
    assert choices(original)
    day = datetime.now(timezone.utc) - timedelta(days=2)
    limited = nonwork(service, target, day, role=kind, cause=cause, load=load, completed=completed)
    assert send(service, command(original))["status"] == "error"
    for extra in (False, True):
        if extra:
            record(service, target, "warm", day + timedelta(hours=1))
        review = issue(service, target)
        action = review["actions"][0]
        assert label in review["today_reading"]["action"]
        assert not choices(review)
        assert action["local_applicability"]["candidate_permitted"] is False
        assert current_advice(service.repo, target["session_exercise_id"])["local_applicability"]["candidate_permitted"] is False
        barrier, = action["history"]["restriction_records"]
        assert barrier["set_uuid"] == limited["set_uuid"] and barrier["work_position"] is None
        assert barrier["reps"] == limited["reps"] and barrier["revision"] == limited["revision"]
        done, = action["history"]["latest_work_completions"]
        assert done["set_uuid"] == previous["set_uuid"]
        assert send(service, command(review))["status"] == "error"
        read(service, target, PLAN)


@pytest.mark.parametrize("next_kind,allowed", [
    ("other", False), ("side", False), ("tied", False), ("complete", True), ("ordinary", True),
])
def test_nonwork_resolution_keeps_original_scope(service, next_kind, allowed):
    (previous,), (target,) = seed(service)
    day = datetime.now(timezone.utc) - timedelta(days=2)
    if next_kind == "ordinary":
        record(service, target, "warm", day)
    else:
        barrier = nonwork(service, target, day)
        later = record(service, target, next_kind, day if next_kind == "tied" else day + timedelta(days=1))
    review = issue(service, target)
    history = review["actions"][0]["history"]
    assert bool(choices(review)) is allowed
    if next_kind == "complete":
        resolution, = history["resolved_restrictions"]
        assert (resolution["set_uuid"], resolution["later_set_uuid"]) == (barrier["set_uuid"], later["set_uuid"])
    elif next_kind == "ordinary":
        assert history["comparable_set_uuids"] == [previous["set_uuid"]]
    assert send(service, command(review))["status"] == ("saved" if allowed else "error")
    read(service, target, {**PLAN, "load_value": 65, "reps_max": 8} if allowed else PLAN)


def test_adoption_identifies_the_signed_side_after_another_edit(service):
    _, (target,) = seed(service, other_side=True)
    change(service, target, side="left")
    save_equipment_loads(service.repo, target["session_exercise_id"], [60, 65], load_unit="kg")
    answer = issue(service, target)
    assert send(service, command(answer))["status"] == "saved"

    def scope():
        return _session(service, target["session_id"])["exercises"][0]["sets"][0]["adopted_scope"]

    original = {"side": "left", "equipment": "合成器械", "position": 1, "changed": False}
    assert scope() == original
    change(service, target, side="right")
    assert scope() == {**original, "changed": True}
