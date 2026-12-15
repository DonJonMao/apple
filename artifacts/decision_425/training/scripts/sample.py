"""Independent synthetic training data. Only call with a fresh temporary Repository."""

from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from healthzip.advice import save_profile
from healthzip.training.current import save_equipment_loads
from tests.integration.test_review_candidate_flow import synthetic_authority
from tests.muscle_judgment_fixture import BENCH, training_clock
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService

ROW = "psa.ex.single_arm_dumbbell_row"


def stamp(day, minute=0):
    return f"2026-11-{day:02d}T16:{minute:02d}:00+08:00"


def now(minute=0):
    # Authority creation uses a machine clock. Keep the simulated workout
    # after that event even if the replay runs months after the example.
    day = max(datetime(2026, 12, 17).date(), datetime.now().date() + timedelta(days=2))
    return f"{day.isoformat()}T20:{minute:02d}:00+08:00"


def fresh(svc, side=False, permitted=True):
    assert not svc.list_sessions()
    basis = "single_implement_kg" if side else "external_total_kg"
    if permitted:
        synthetic_authority(Path(".local/knowledge"), basis, ["double_progression"])
        save_profile(svc.repo, {"training_goal": "strength"})
    with training_clock(stamp(2)):
        tool = svc.create_equipment(
            "蓝架可调哑铃" if side else "三号架杠铃", "dumbbell" if side else "barbell"
        )
    cond = dict(
        equipment_instance_id=tool["id"],
        load_basis=basis,
        load_basis_confirmed=True,
        side="left" if side else "both",
        repetition_semantics="per_limb" if side else "simultaneous",
        rom_protocol="full",
        settings={"grip": "neutral" if side else "wide"},
        settings_confirmed=True,
        reference_protocol=dict(
            protocol_id="desk425",
            version="1",
            reference_policy_id="first_work_set",
            effort_protocol="self_reported_RIR",
            tempo="controlled",
            rest_protocol="150s",
        ),
    )
    plan = dict(
        load_value=20 if side else 60,
        load_basis=basis,
        load_unit="kg",
        reps_min=8,
        reps_max=12,
        rir=2,
        rest_seconds=150,
    )
    return dict(condition=cond, plan=plan, exercise_id=ROW if side else BENCH, history=[])


def attempt(
    svc,
    spec,
    day,
    *,
    role="work",
    reps=12,
    load=None,
    cause="target_rir",
    pain=False,
    abort=False,
    quality="acceptable",
    side=None,
    minute=0,
    continued=False,
    missing=False,
    skip=False,
):
    start = datetime.fromisoformat(stamp(day, minute))
    cond = spec["condition"].copy()
    if side:
        cond["side"] = side
    with training_clock(start) as clock:
        session = svc.start_session("训练记录")
        inst = svc.add_exercise(session["id"], spec["exercise_id"], cond)
        if skip:
            svc.add_set(inst["id"], {"set_type": "work", "completion_state": "skipped"})
        clock[0] += timedelta(seconds=95)
        action = dict(
            set_type=role,
            completion_state="aborted" if abort else "completed",
            reps=reps,
            load_value=spec["plan"]["load_value"] if load is None else load,
            load_unit="kg",
            rir=None if abort else 2,
            started_at=(start + timedelta(minutes=1)).isoformat(),
            ended_at=clock[0].isoformat(),
            pain_flag=pain,
            stop_reason=cause,
            quality_status=quality,
        )
        row = svc.add_set(inst["id"], action)
        if missing:
            row = svc.edit_set(
                row["set_uuid"], dict(started_at=None, ended_at=None), base_revision=row["revision"]
            )
        spec["history"].append(row)
        if continued:
            clock[0] += timedelta(minutes=3)
            extra = dict(
                action,
                set_type="work",
                completion_state="completed",
                reps=12,
                load_value=60,
                rir=2,
                pain_flag=False,
                stop_reason="target_rir",
                quality_status="acceptable",
                started_at=(clock[0] - timedelta(seconds=34)).isoformat(),
                ended_at=clock[0].isoformat(),
            )
            spec["history"].append(svc.add_set(inst["id"], extra))
        clock[0] += timedelta(seconds=30)
        svc.end_session(session["id"])
    return row


def steps(svc, row, spec):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(stamp(30, 20)).astimezone(tz)

    with patch("healthzip.training.current.datetime", Clock):
        save_equipment_loads(
            svc.repo,
            row["session_exercise_id"],
            [17.5, 20, 22.5, 25] if spec["exercise_id"] == ROW else [40, 45, 55, 60, 65],
            load_unit="kg",
        )


def limited(svc, spec, day=25, **kwargs):
    params = dict(role="warmup", reps=0, load=24, cause="pain", pain=True, abort=True)
    return attempt(svc, spec, day, **{**params, **kwargs})


def plan(svc, spec):
    with training_clock(stamp(30, 23)):
        spec["template"] = svc.create_template(
            "本次安排",
            [
                dict(
                    exercise_id=spec["exercise_id"],
                    condition=spec["condition"],
                    targets={"sets": [spec["plan"]]},
                )
            ],
        )
    return spec


def seed(svc, case):
    side = case == "side"
    spec = fresh(svc, side, permitted=case != "no-permission")
    if side:
        attempt(svc, spec, 18, side="right")
    src = attempt(svc, spec, 21)
    steps(svc, src, spec)
    if case in (
        "warm",
        "same",
        "light",
        "second",
        "tied",
        "later",
        "missing",
        "unknown",
        "other",
        "test",
        "fatigue",
        "normal",
        "work",
    ):
        if case == "normal":
            attempt(svc, spec, 25, role="warmup", load=24, reps=6)
        elif case == "unknown":
            limited(svc, spec, cause=None, pain=None)
        elif case == "other":
            limited(svc, spec, role="other", reps=3, abort=False)
        elif case == "test":
            limited(
                svc,
                spec,
                role="assessment",
                reps=3,
                cause="technical_limit",
                pain=False,
                quality="technique_limited",
            )
        elif case == "fatigue":
            limited(svc, spec, role="warmup", reps=2, cause="fatigue", pain=False)
        elif case == "work":
            limited(svc, spec, role="work", load=60)
            attempt(svc, spec, 26, role="warmup", load=24, reps=6)
        else:
            limited(svc, spec, continued=case == "same", missing=case == "missing")
        if case in ("light", "second", "tied", "later", "missing"):
            attempt(
                svc,
                spec,
                25 if case == "tied" else 28,
                load=40 if case == "light" else 60,
                skip=case == "second",
            )
    return plan(svc, spec)


def progress(svc, which="single"):
    spec = fresh(svc, permitted=False)
    for d, n in [(21, 7), (25, 9), (26, 10), (28, 11)]:
        attempt(svc, spec, d, reps=n)
        if d == 28 and which == "end" or d == 26 and which == "earlier":
            attempt(svc, spec, d, reps=14)
    limited(svc, spec, 30, role="work", load=60)
    return spec


def read(db, identity):
    with closing(Repository(db)) as repo:
        return TrainingService(repo).get_set(identity)


def extract(row):
    return {
        k: row.get(k)
        for k in (
            "session_id",
            "session_exercise_id",
            "set_uuid",
            "completion_state",
            "revision",
            "set_type",
            "set_number",
            "load_value",
            "load_unit",
            "reps",
            "rir",
            "pain_flag",
            "stop_reason",
            "quality_status",
            "started_at",
            "ended_at",
            "available_at",
            "planned",
            "source_method",
        )
    }
