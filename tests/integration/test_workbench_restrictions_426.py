"""Visible restrictions are not completions. Check both signed and transactional paths."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from healthzip.advice import save_profile
from healthzip.db.repository import Repository
from healthzip.training.current import current_advice, save_equipment_loads
from healthzip.training.service import TrainingService
from healthzip.training.session_review import load_review, review_state
from tests.integration.test_option_scope_422 import PLAN, command, issue, seed, send
from tests.integration.test_review_candidate_flow import synthetic_authority
from tests.integration.test_training_guard_424 import choices, read, record
from tests.integration.test_training_guard_424 import service as service
from tests.muscle_judgment_fixture import BENCH, training_clock


def skip(svc, instance, **fields):
    row = svc.add_set(instance, {"set_type": "warmup", "completion_state": "draft"})
    return svc.edit_set(
        row["set_uuid"], {"completion_state": "skipped", **fields}, base_revision=row["revision"]
    )


@pytest.mark.parametrize(
    "fields,blocked",
    [
        ({"pain_flag": True, "stop_reason": "pain"}, True),
        ({"pain_flag": True}, True),
        ({"stop_reason": "pain"}, True),
        ({"stop_reason": "technical_limit"}, True),
        ({"quality_status": "technique_limited"}, True),
        ({"pain_flag": False}, False),
        ({}, False),
    ],
)
def test_untimed_skip_changes_applicability_without_adding_performance(service, fields, blocked):
    (old,), (target,) = seed(service)
    instance = target["session_exercise_id"]
    initial = issue(service, target)
    request = command(initial)
    assert choices(initial)
    with closing(Repository(service.repo.path)) as repo:
        changed = skip(TrainingService(repo), instance, **fields)
    assert changed["started_at"] is changed["ended_at"] is None
    assert review_state(service.repo, target["session_id"])["status"] == (
        "stale" if blocked else "ready"
    )
    assert load_review(service.repo, target["session_id"], initial["review_id"]) == initial
    if blocked:
        assert send(service, request)["status"] == "error"
        read(service, target, PLAN)
    fresh = issue(service, target)
    check = fresh["actions"][0]
    today = current_advice(service.repo, instance)
    assert not today["selected_instance_observations"]
    assert today["local_applicability"]["candidate_permitted"] is not blocked
    assert bool(choices(fresh)) is not blocked
    assert check["history"]["comparable_set_uuids"] == [old["set_uuid"]]
    if blocked:
        (limited,) = check["history"]["restriction_records"]
        assert (limited["set_uuid"], limited["revision"]) == (
            changed["set_uuid"],
            changed["revision"],
        )
        assert "跳过" in fresh["today_reading"]["alert"]
        assert send(service, command(fresh))["status"] == "error"
        read(service, target, PLAN)
        assert service.get_set(target["set_uuid"])["revision"] == target["revision"]
        # The restriction applies to progression, never manual recording.
        done = service.edit_set(
            target["set_uuid"],
            dict(
                completion_state="completed",
                load_value=40,
                load_unit="kg",
                reps=6,
                ended_at=datetime.now(timezone.utc).isoformat(),
            ),
            base_revision=target["revision"],
        )
        assert done["reps"] == 6 and done["planned"] == PLAN
    else:
        assert send(service, command(fresh))["status"] == "saved"
        read(service, target, {**PLAN, "load_value": 65, "reps_max": 8})


@pytest.mark.parametrize(
    "next_step,eligible",
    [
        ("nothing", False),
        ("delete", True),
        ("correct", True),
        ("undo_delete", False),
        ("earlier", False),
        ("later", True),
        ("another_machine", False),
        ("another_user", True),
    ],
)
def test_prior_untimed_disclosure_visible_only_while_applicable(service, next_step, eligible):
    _, (target,) = seed(service)
    when = datetime.now(timezone.utc) - timedelta(days=3)
    other = (
        TrainingService(service.repo, user_id="other") if next_step == "another_user" else service
    )
    with training_clock(when) as clock:
        session = other.start_session("补记限制")
        condition = dict(target["condition"])
        if other is not service:
            condition["equipment_instance_id"] = other.create_equipment("另一人器械", "barbell")[
                "id"
            ]
        item = other.add_exercise(session["id"], BENCH, condition)
        clock[0] += timedelta(minutes=1)
        barrier = skip(other, item["id"], pain_flag=True)
        clock[0] += timedelta(minutes=1)
        other.end_session(session["id"])
    uid = barrier["set_uuid"]
    if next_step in ("later", "earlier", "another_machine"):
        offset = -1 if next_step == "earlier" else 1
        record(
            service,
            target,
            "other" if next_step == "another_machine" else "complete",
            when + timedelta(days=offset),
        )
    if next_step == "correct":
        service.edit_set(uid, {"pain_flag": False}, base_revision=barrier["revision"])
    if next_step in ("delete", "undo_delete"):
        removed = service.delete_set(uid, base_revision=barrier["revision"], event_id="delete")
        if next_step == "undo_delete":
            service.undo_event("delete", base_revision=removed["revision"])
    review = issue(service, target)
    history = review["actions"][0]["history"]
    assert bool(choices(review)) is eligible
    assert uid not in history["comparable_set_uuids"]
    assert (uid in [r["set_uuid"] for r in history["restriction_records"]]) is not eligible
    assert send(service, command(review))["status"] == ("saved" if eligible else "error")
    read(service, target, {**PLAN, "load_value": 65, "reps_max": 8} if eligible else PLAN)


def dual_template(svc, order):
    synthetic_authority(Path(".local/knowledge"), "single_implement_kg", ["double_progression"])
    save_profile(svc.repo, {"training_goal": "strength"})
    row = "psa.ex.single_arm_dumbbell_row"
    items, history = [], []
    with training_clock("2026-11-01T16:00:00+08:00"):
        station = svc.create_equipment("合成哑铃", "dumbbell")
    for side in order:
        day = 18 if side == "right" else 21
        cond = dict(
            equipment_instance_id=station["id"],
            side=side,
            repetition_semantics="per_limb",
            load_basis="single_implement_kg",
            load_basis_confirmed=True,
            settings_confirmed=True,
            rom_protocol="full",
            settings={"grip": "neutral"},
            reference_protocol=dict(
                protocol_id="row",
                version="1",
                reference_policy_id="first_work_set",
                effort_protocol="self_reported_RIR",
                tempo="controlled",
                rest_protocol="150s",
            ),
        )
        plan = {**PLAN, "load_basis": cond["load_basis"], "load_value": 20, "rest_seconds": 150}
        items.append(dict(exercise_id=row, condition=cond, targets={"sets": [plan]}))
        with training_clock(f"2026-11-{day}T16:00:00+08:00") as t:
            past = svc.start_session("上次划船")
            instance = svc.add_exercise(past["id"], row, cond)
            t[0] += timedelta(minutes=1)
            history.append(
                svc.add_set(
                    instance["id"],
                    dict(
                        set_type="work",
                        completion_state="completed",
                        load_value=20,
                        load_unit="kg",
                        reps=12,
                        rir=2,
                        pain_flag=False,
                        stop_reason="target_rir",
                        quality_status="acceptable",
                        ended_at=t[0].isoformat(),
                    ),
                )
            )
            t[0] += timedelta(minutes=1)
            svc.end_session(past["id"])
    save_equipment_loads(
        svc.repo, history[0]["session_exercise_id"], [17.5, 20, 22.5, 25], load_unit="kg"
    )
    return dict(history=history, template=svc.create_template("本次安排", items))


@pytest.mark.parametrize("order", [("left", "right"), ("right", "left")])
@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("untimed", [True, False])
def test_cross_instance_block_keeps_the_actual_side_and_history(
    tmp_path, monkeypatch, order, side, untimed
):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "dual.sqlite")) as repo:
        svc = TrainingService(repo)
        spec = dual_template(svc, order)
        sid = svc.start_session("双侧", template_id=spec["template"]["id"])["id"]
        actions = svc.get_session(sid)["exercises"]
        position = order.index(side)
        source = actions[position]["id"]
        target = actions[0]["sets"][0]
        before = issue(svc, target)
        assert choices(before)
        if untimed:
            stop = skip(svc, source, stop_reason="pain")
        else:
            stop = svc.add_set(
                source,
                dict(
                    set_type="warmup",
                    completion_state="aborted",
                    stop_reason="pain",
                    pain_flag=True,
                    quality_status="acceptable",
                    load_value=8,
                    load_unit="kg",
                    reps=0,
                    ended_at=datetime.now(timezone.utc).isoformat(),
                ),
            )
        assert send(svc, command(before))["status"] == "error"
        fresh = issue(svc, target)
        assert not choices(fresh)
        today = fresh["today_reading"]
        assert today["instance_id"] == source
        name = f"第 {position + 1} 项" + ("左侧" if side == "left" else "右侧")
        assert name in today["alert"] and name in today["current_plan"]
        assert ("11/21" if side == "left" else "11/18") in today["alert"]
        for i, action in enumerate(fresh["actions"]):
            (row,) = action["history"]["restriction_records"]
            assert row["session_exercise_id"] == source and row["set_uuid"] == stop["set_uuid"]
            assert row["other_instance"] is (i != position)
            assert row["source_position"] == position
            assert action["local_applicability"]["candidate_permitted"] is False
            if i != position:
                note = " ".join(action["local_applicability"]["limitations"])
                assert name in note and "也需先核对" in note and "最近可比" not in note
            actual = actions[i]["sets"][0]
            request = command(
                fresh,
                instance_id=action["instance_id"],
                set_id=actual["set_uuid"],
                base_revision=actual["revision"],
            )
            refusal = send(svc, request)
            assert refusal["status"] == "error" and refusal["message"].count(name) == 1
            assert ("最近可比" in refusal["message"]) is (i == position)
            read(svc, actions[i]["sets"][0], actions[i]["sets"][0]["planned"])


@pytest.mark.parametrize(
    "has_plan,later,allowed",
    [
        (True, "complete", True),
        (True, "light", False),
        (False, "complete", False),
        (True, "second", False),
    ],
)
def test_skipped_work_recheck_requires_original_slot_and_documented_load(
    service, has_plan, later, allowed
):
    _, (target,) = seed(service)
    when = datetime.now(timezone.utc) - timedelta(days=3)
    with training_clock(when) as t:
        session = service.start_session("计划内跳过")
        item = service.add_exercise(session["id"], BENCH, target["condition"])
        t[0] += timedelta(minutes=1)
        skipped = service.add_set(
            item["id"],
            dict(set_type="work", completion_state="skipped", pain_flag=True),
            PLAN if has_plan else None,
        )
        t[0] += timedelta(minutes=1)
        service.end_session(session["id"])
    before = issue(service, target)
    assert not choices(before)
    checked = record(service, target, later, when + timedelta(days=1))
    fresh = issue(service, target)
    assert bool(choices(fresh)) is allowed
    if allowed:
        (resolved,) = fresh["actions"][0]["history"]["resolved_restrictions"]
        assert (resolved["set_uuid"], resolved["later_set_uuid"]) == (
            skipped["set_uuid"],
            checked["set_uuid"],
        )
    saved = service.get_set(skipped["set_uuid"])
    assert saved["load_value"] is saved["ended_at"] is saved["started_at"] is None
    assert send(service, command(fresh))["status"] == ("saved" if allowed else "error")
