"""Plan edits require real matching work positions, a current check and an actual change."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from healthzip.advice import save_profile
from healthzip.ai.muscle_judgment import existing_candidates
from healthzip.db.repository import Repository
from healthzip.state_log import save_state
from healthzip.training.current import save_equipment_loads
from healthzip.training.service import TrainingService
from healthzip.training.session_review import capture_request, issue_review, load_review
from healthzip.ui.training_bridge import _session_review_reading, handle_command
from tests.integration.test_review_candidate_flow import synthetic_authority
from tests.muscle_judgment_fixture import BENCH, training_clock

PLAN = dict(
    load_basis="external_total_kg",
    load_unit="kg",
    load_value=60,
    reps_min=8,
    reps_max=12,
    rir=2,
    rest_seconds=180,
)


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "synthetic.sqlite3")) as repo:
        synthetic_authority(
            tmp_path / ".local/knowledge", "external_total_kg", actions=["double_progression"]
        )
        save_profile(repo, {"training_goal": "strength"})
        yield TrainingService(repo)


def seed(svc, reps=(12,), plan=(PLAN,), *, first_warmup=False, duplicate=False, other_side=False):
    station = svc.create_equipment("合成器械", "barbell")
    condition = dict(
        equipment_instance_id=station["id"],
        load_basis="external_total_kg",
        load_basis_confirmed=True,
        side="both",
        repetition_semantics="simultaneous",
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
    past = datetime.now(timezone.utc) - timedelta(days=5)
    source = []
    with training_clock(past) as clock:
        day = svc.start_session("前次")
        for occurrence in range(2 if duplicate else 1):
            old = svc.add_exercise(
                day["id"], BENCH, {**condition, "side": "left"} if other_side else condition
            )
            for i, value in enumerate(reps):
                start = past + timedelta(minutes=1 + (i + occurrence * len(reps)) * 3)
                clock[0] = start + timedelta(seconds=40)
                source.append(
                    svc.add_set(
                        old["id"],
                        {
                            "set_type": "warmup" if first_warmup and i == 0 else "work",
                            "completion_state": "completed",
                            "load_value": 60,
                            "load_unit": "kg",
                            "reps": value,
                            "rir": 2,
                            "quality_status": "acceptable",
                            "pain_flag": False,
                            "stop_reason": "target_rir",
                            "started_at": start.isoformat(),
                            "ended_at": clock[0].isoformat(),
                        },
                    )
                )
        clock[0] += timedelta(minutes=1)
        svc.end_session(day["id"])
    template = svc.create_template(
        "合成计划",
        [{"exercise_id": BENCH, "condition": condition, "targets": {"sets": list(plan)}}],
    )
    today = svc.start_session("本次", template_id=template["id"])
    instance = svc.get_session(today["id"])["exercises"][0]
    save_equipment_loads(svc.repo, instance["id"], [50, 55, 60, 65, 70], load_unit="kg")
    return source, instance["sets"]


def issue(svc, row):
    req = capture_request(svc.repo, row["session_id"], request_id=str(uuid4()), refresh=True)
    return issue_review(svc.repo, req)["review"]


def command(review, group=0, option=0, **extra):
    action = review["actions"][0]
    original = action["groups"][group]["original_target"]
    return {
        "action": "apply_session_review_option",
        "id": str(uuid4()),
        "payload": {
            "session_id": action["session_id"],
            "instance_id": action["instance_id"],
            "review_id": review["review_id"],
            "plan_revision": review["plan_revision"],
            "set_id": original["set_uuid"],
            "base_revision": original["revision"],
            "group_index": group,
            "option_index": option,
            **extra,
        },
    }


def send(svc, request):
    return handle_command(svc.repo, request, {"session_id": request["payload"]["session_id"]})


def events(svc):
    return [
        row[0]
        for row in svc.repo.rows(
            "SELECT action FROM training_event WHERE status='applied' AND action IN "
            "('update_set_target', 'apply_session_review_option') ORDER BY rowid"
        )
    ]


