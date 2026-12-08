"""Persisted training histories for the F4 whole-session review acceptance."""
from contextlib import closing
from datetime import timedelta
from unittest.mock import patch

from healthzip.db.repository import Repository
from healthzip.training import service as training_service
from healthzip.training import session_review
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService

BENCH = "psa.ex.barbell_bench_press"
SECOND = "custom.synthetic-f4-second"
THIRD = "custom.synthetic-f4-unassigned"
CHEST = "muscle.pectoralis_major"
BACK = "muscle.latissimus_dorsi"
NAMES = {BENCH: "杠铃平板卧推", SECOND: "合成第二个动作", THIRD: "合成未分配动作"}
PROTOCOL = {"protocol_id": "synthetic-f4", "version": "1", "reference_policy_id": "first_work_set",
            "effort_protocol": "rir-2", "tempo": "regular", "rest_protocol": "synthetic-180s"}


def two_action_history(second=(7,), *, mixed=True):
    if mixed:
        rows = [(-19, 18, BENCH, 40, (8,)), (-16, 18, BENCH, 40, (12,)),
                (-5, 18, BENCH, 60, (10,)), (-2, 18, BENCH, 60, (8,))]
    else:
        rows = [(-5, 18, BENCH, 60, (8,)), (-2, 18, BENCH, 60, (10,))]
    return rows + [(day, 15, SECOND, 60, (value,)) for day, value in zip((-7, -3), second)]


def seed_target_history(database, cutoff, histories, *, plan=(BENCH, SECOND), split_targets=False,
                        second_mode="repetitions"):
    """The normal event service writes the original sets and a reusable template."""
    clock = [cutoff - timedelta(days=25)]

    def stamp(value=None):
        return timestamp(value) if value is not None else clock[0].isoformat()

    actuals = []
    with closing(Repository(database)) as repo, patch.object(training_service, "timestamp", stamp):
        service = TrainingService(repo)
        equipment = service.create_equipment("合成工作杠铃", "barbell", equipment_id="synthetic-f4-bar")
        condition = {"equipment_type": "barbell", "equipment_instance_id": equipment["id"],
            "load_basis": "external_total_kg", "load_basis_confirmed": True, "side": "both",
            "repetition_semantics": "simultaneous", "rom_protocol": "synthetic-full",
            "settings": {"bench_angle": 0, "grip_width": "synthetic_standard", "grip_orientation": "overhand"},
            "settings_confirmed": True, "reference_protocol": PROTOCOL}
        service.create_exercise(NAMES[SECOND], second_mode, "barbell", "external_total_kg", exercise_id=SECOND)
        service.create_exercise(NAMES[THIRD], "repetitions", "barbell", "external_total_kg", exercise_id=THIRD)
        field = {"repetitions": "reps", "duration": "duration_s", "distance": "distance_m"}[second_mode]
        for day, hour, exercise, load, values in sorted(histories):
            start = (cutoff + timedelta(days=day)).replace(hour=hour, minute=0, second=0, microsecond=0)
            clock[0] = start - timedelta(minutes=10)
            session = service.start_session("合成原训练", started_at=clock[0].isoformat())
            action = service.add_exercise(session["id"], exercise, condition)
            for index, value in enumerate(values):
                at = start + timedelta(minutes=index * 3)
                clock[0] = end = at + timedelta(seconds=30)
                row = service.add_set(action["id"], {"set_type": "work", "completion_state": "completed",
                    "load_value": load, "load_unit": "kg", field if exercise == SECOND else "reps": value,
                    "rir": 2, "quality_status": "acceptable", "pain_flag": False,
                    "started_at": at.isoformat(), "ended_at": end.isoformat()})
                actuals.append({"exercise_id": exercise, "session_id": session["id"], "record_ref": row["set_uuid"],
                    "row_id": row["id"], "revision": row["revision"], "position": row["set_number"],
                    "at": at.isoformat(), "load": load, "value": value})
            clock[0] += timedelta(minutes=1)
            service.end_session(session["id"], ended_at=clock[0].isoformat())
        clock[0] = cutoff - timedelta(minutes=20)
        items = []
        for exercise in plan:
            planned_measurement = {"load_value": 60, "load_unit": "kg", "load_basis": "external_total_kg"}
            mode = second_mode if exercise == SECOND else "repetitions"
            planned_measurement.update({"repetitions": {"reps_min": 8, "reps_max": 8},
                "duration": {"duration_s": 30}, "distance": {"distance_m": 30}}[mode])
            targets = {"sets": [planned_measurement]}
            if exercise != THIRD:
                targets["muscle_target_ids"] = [BACK if split_targets and exercise == SECOND else CHEST]
            items.append({"exercise_id": exercise, "condition": condition, "targets": targets})
        template = service.create_template("合成 F4 比较覆盖计划", items,
            template_goals={"muscle_target_ids": [CHEST, BACK] if split_targets else [CHEST]})
        return template["id"], actuals


def issue_target_review(database, template, cutoff):
    def stamp(value=None):
        return timestamp(value) if value is not None else cutoff.isoformat()

    with (closing(Repository(database)) as repo, patch.object(training_service, "timestamp", stamp),
          patch.object(session_review, "timestamp", stamp)):
        session = TrainingService(repo).start_session(template_id=template)
        request = session_review.capture_request(repo, session["id"], request_id="synthetic-f4-issue",
            knowledge_root=database.parent / "knowledge")
        result = session_review.issue_review(repo, request)
        assert result["status"] == "ready", result.get("status")
        review = result["review"]
        assert session_review.load_review(repo, session["id"], review["review_id"]) == review
        return review
