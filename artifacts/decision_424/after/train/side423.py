"""Using the same PYTHONPATH as train423.py, run python /path/to/side423.py."""

import os
from contextlib import chdir, closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from healthzip.state_log import save_state
from healthzip.training.current import save_equipment_loads

from train423 import (
    PLAN,
    Repository,
    TrainingService,
    confirm,
    describe,
    issue,
    readback,
    run,
    save_profile,
    short,
    synthetic_authority,
    training_clock,
)

ROW = "psa.ex.single_arm_dumbbell_row"
BASIS = "single_implement_kg"


def case(
    original="left",
    scope="unrelated",
    permit=True,
    update=True,
    explicit=False,
    restore_steps=True,
    pair=False,
):
    with (
        TemporaryDirectory() as tmp,
        chdir(tmp),
        closing(Repository(Path(tmp) / "test.sqlite3")) as repo,
    ):
        os.environ["HOME"] = tmp
        if permit:
            synthetic_authority(
                Path(tmp) / ".local/knowledge", BASIS, actions=["double_progression"]
            )
        save_profile(repo, {"training_goal": "strength"})
        svc = TrainingService(repo)
        station = svc.create_equipment("合成哑铃", "dumbbell")
        plan = {**PLAN, "load_basis": BASIS, "load_value": 20}
        cond = dict(
            equipment_instance_id=station["id"],
            load_basis=BASIS,
            load_basis_confirmed=True,
            side="right",
            repetition_semantics="per_limb",
            rom_protocol="full",
            settings={"position": "fixed"},
            settings_confirmed=True,
            reference_protocol=dict(
                protocol_id="synthetic",
                version="1",
                reference_policy_id="first_work_set",
                effort_protocol="self_reported_RIR",
                tempo="controlled",
                rest_protocol="180s",
            ),
        )
        when = datetime.now(timezone.utc) - timedelta(days=5)
        with training_clock(when) as clock:
            sid = svc.start_session("前次单臂划船")["id"]
            inst = svc.add_exercise(sid, ROW, cond)["id"]
            clock[0] += timedelta(minutes=1)
            src = svc.add_set(
                inst,
                dict(
                    completion_state="completed",
                    load_value=20,
                    load_unit="kg",
                    reps=12,
                    rir=2,
                    started_at=when.isoformat(),
                    ended_at=clock[0].isoformat(),
                    quality_status="acceptable",
                    pain_flag=False,
                    stop_reason="target_rir",
                    set_type="work",
                ),
            )
            clock[0] += timedelta(minutes=1)
            svc.end_session(sid)
        template = svc.create_template(
            "单臂划船",
            [
                {
                    "exercise_id": ROW,
                    "condition": {**cond, "side": original},
                    "targets": {"sets": [plan]},
                }
            ],
        )
        sid = svc.start_session("本次", template_id=template["id"])["id"]
        item = svc.get_session(sid)["exercises"][0]
        uid = item["id"]
        target = item["sets"][0]
        save_equipment_loads(repo, uid, [17.5, 20, 22.5, 25], load_unit="kg")
        answer = {
            "pain": "reported",
            "pain_muscle": "shoulders",
            "pain_side": "right",
            "movement_impact": "右手划船时疼，左侧没问题",
        }
        if scope:
            answer["pain_actions"] = {"session_id": sid, scope: [uid]}
        if pair:
            other = svc.add_exercise(sid, ROW, cond)
            other_target = svc.add_set(other["id"], planned=plan)
            save_equipment_loads(repo, other["id"], [17.5, 20, 22.5, 25], load_unit="kg")
            answer["pain_actions"]["affected"] = [other["id"]]
        save_state(repo, **answer)
        prior = issue(svc, target)
        before = describe(svc, target, prior)
        if update:
            changed = svc.update_condition(uid, cond, base_revision=item["revision"])
            if restore_steps:
                save_equipment_loads(repo, uid, [17.5, 20, 22.5, 25], load_unit="kg")
            if pair:
                other = svc.get_session_exercise(other["id"])
                svc.update_condition(
                    other["id"], {**cond, "side": "left"}, base_revision=other["revision"]
                )
                save_equipment_loads(repo, other["id"], [17.5, 20, 22.5, 25], load_unit="kg")
            stale = confirm(svc, prior)
        else:
            changed = item
            stale = None
        if explicit:
            save_state(repo, **{**answer, "pain_actions": {"session_id": sid, "affected": [uid]}})
        rev = issue(svc, target)

        def details(obj):
            return {
                "id": obj["id"],
                "instance_revision": obj["revision"],
                "side": obj["condition"]["side"],
                "condition_key": obj["condition"]["condition_key"],
            }

        result = {
            "permission": permit,
            "source": {**short(src), "side": "right"},
            "reconfirmed_equipment_steps": restore_steps and update,
            "initial": details(item),
            "input": answer,
            "before": before,
            "edited": details(changed),
            "stale_attempt": stale,
            "reconfirmed_affected": explicit,
            "stored": [
                dict(row)
                for row in repo.rows(
                    "SELECT id, pain, muscle, side,movement_impact,action_scope_json FROM subjective_log"
                )
            ],
            **describe(svc, target, rev),
        }
        result["attempt"] = confirm(svc, rev)
        return {**result, "after": readback(svc, [target, other_target] if pair else [target])}


if __name__ == "__main__":
    run(
        {
            "two_sides_swap": lambda: case(pair=True),
            "two_sides_original": lambda: case(pair=True, update=False),
            "left_clear_then_right": lambda: case(),
            "left_clear_then_right_no_steps": lambda: case(restore_steps=False),
            "left_unsure_then_right": lambda: case(scope=None),
            "left_clear_then_right_recheck": lambda: case(explicit=True),
            "right_affected": lambda: case("right", "affected", update=False),
            "left_clear_then_right_no_permission": lambda: case(permit=False),
        },
        "side.json",
    )
