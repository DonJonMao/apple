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


@pytest.mark.parametrize("eligible", [0, 1])
def test_all_records_inform_rules_but_only_matching_position_can_be_adopted(service, eligible):
    svc = service
    src, rows = seed(svc, (12, 6) if eligible == 0 else (6, 12), [PLAN, PLAN])
    review = issue(svc, rows[0])
    (action,) = review["actions"]
    assert action["daily_decisions"]["input_record_ids"] == [item["set_uuid"] for item in src]
    options = [
        next((idx, opt) for idx, opt in enumerate(g["options"]) if opt["load"] is not None)
        for g in action["groups"]
    ]
    assert all(o["basis"]["source_set_id"] == src[eligible]["set_uuid"] for _, o in options)
    (choice,) = existing_candidates(review["actions"])
    assert choice["target_set_uuid"] == rows[eligible]["set_uuid"]
    assert choice["source_set_id"] == src[eligible]["set_uuid"]
    other = 1 - eligible
    rejected = send(svc, command(review, other, options[other][0]))
    assert rejected["status"] == "error" and "其他工作组" in rejected["message"]
    assert not events(svc)
    saved = send(svc, command(review, eligible, choice["option_index"]))
    assert saved["status"] == "saved"
    event = saved["data"]["adoption"]
    assert event["source_work_position"] == event["target_work_position"] == eligible + 1
    assert event["source_revision"] == src[eligible]["revision"]
    assert (
        event["source_set_id"] == choice["source_set_id"] and event["candidate_id"] == choice["id"]
    )
    assert svc.get_set(rows[other]["set_uuid"]) == rows[other]
    current = svc.get_set(rows[eligible]["set_uuid"])
    assert current["planned"] == {**PLAN, "load_value": 65, "reps_max": 8}
    assert current["load_value"] is current["reps"] is current["rir"] is None
    assert load_review(svc.repo, rows[0]["session_id"], review["review_id"]) == review


@pytest.mark.parametrize("fixed", [False, True])
def test_new_requests_and_refreshes_cannot_duplicate_a_successful_plan_edit(service, fixed):
    svc = service
    _, (row,) = seed(svc, plan=[{**PLAN, "load_value": 65, "reps_max": 8} if fixed else PLAN])
    versions = []
    for attempt in range(3):
        review = issue(svc, row)
        versions.append(review["review_id"])
        request = command(review)
        if not fixed and not attempt:
            saved = send(svc, request)
            assert saved["status"] == "saved"
            replay = send(svc, request)
            assert replay["replayed"] and replay["data"]["adoption"] == saved["data"]["adoption"]
            assert send(svc, {**request, "id": str(uuid4())})["status"] == "error"
        else:
            assert not existing_candidates(review["actions"])
            rejected = send(svc, request)
            assert rejected["status"] == "error" and "已在计划中" in rejected["message"]
        assert svc.get_set(row["set_uuid"])["revision"] == row["revision"] + int(not fixed)
    assert len(set(versions)) == 3
    assert events(svc) == ([] if fixed else ["update_set_target", "apply_session_review_option"])


@pytest.mark.parametrize("weight", [50, 65, 70])
def test_distinguish_reps_range_from_fixed_target_and_check_changed_load(service, weight):
    svc = service
    _, (row,) = seed(svc, plan=[{**PLAN, "load_value": weight}])
    review = issue(svc, row)
    assert not existing_candidates(review["actions"])  # not a direct model selector
    screen = _session_review_reading(svc.repo, svc.get_session(row["session_id"]), {})
    (choice,) = screen["review"]["actions"][0]["option_selectors"]
    access = review["actions"][0]["groups"][0]["options"][choice["option_index"]]["confirmation"]
    assert access["from_history"] == 5 and access["from_plan"] == 65 - weight
    assert send(svc, command(review))["status"] == "error"
    assert send(svc, command(review, checked_plan_candidate_id="other"))["status"] == "error"
    assert not events(svc)
    req = command(review, checked_plan_candidate_id=choice["id"])
    assert send(svc, req)["status"] == "error"  # Knowing the candidate ID is not a plan review.
    check = send(svc, {**req, "id": str(uuid4()), "action": "check_session_review_option"})
    assert check["status"] == "saved" and not events(svc)
    result = send(svc, command(review, checked_plan_candidate_id=choice["id"], check_event_id=check["data"]["event_id"]))
    assert result["status"] == "saved" and result["data"]["adoption"]["plan_checked"]
    assert svc.get_set(row["set_uuid"])["planned"] == {**PLAN, "load_value": 65, "reps_max": 8}


@pytest.mark.parametrize(
    "answer, permitted",
    [
        ({"muscle": "胸", "soreness": 4}, False),
        ({"muscle": "胸", "pain": "reported"}, False),
        ({"muscle": "背", "soreness": 4}, True),
        ({"muscle": "背", "pain": "reported"}, False),  # No implicit clearance by region.
        ({"muscle": "背", "fatigue": 3}, False),
        ({"fatigue": 0, "pain": "denied"}, True),
        ({}, True),
    ],
)
def test_same_confirmation_scope_in_home_detail_explanation_and_transaction(
    service, answer, permitted
):
    svc = service
    _, (row,) = seed(svc)
    if answer:
        save_state(svc.repo, **answer)
    review = issue(svc, row)
    screen = _session_review_reading(svc.repo, svc.get_session(row["session_id"]), {})
    assert bool(existing_candidates(review["actions"])) is permitted
    assert bool(screen["review"]["actions"][0]["option_selectors"]) is permitted
    assert (send(svc, command(review))["status"] == "saved") is permitted
    if not permitted:
        assert not events(svc)
    if answer.get("muscle") == "胸" and answer.get("soreness"):
        check = review["actions"][0]["local_applicability"]
        assert check["status"] == "verify" and check["recordable"]
        save_state(svc.repo, muscle=answer["muscle"], soreness=0)
        updated = issue(svc, row)
        assert existing_candidates(updated["actions"])
        assert not events(svc)


@pytest.mark.parametrize(
    "setup", ["warmup_only", "different_side", "duplicate_source", "source_deleted"]
)
def test_ambiguous_missing_or_ineligible_work_slot_is_not_writable(service, setup):
    svc = service
    src, (row,) = seed(
        svc,
        (12, 12) if setup == "source_deleted" else (12,),
        first_warmup=setup == "warmup_only",
        duplicate=setup == "duplicate_source",
        other_side=setup == "different_side",
    )
    if setup == "source_deleted":
        svc.delete_set(src[0]["set_uuid"], base_revision=src[0]["revision"])
    review = issue(svc, row)
    assert not existing_candidates(review["actions"])
    assert send(svc, command(review))["status"] == "error"
    assert not events(svc)


def test_source_and_destination_work_slot_exclude_warmup(service):
    src, (warmup, row) = seed(
        service,
        (6, 12),
        [{"set_type": "warmup", "reps_min": 4}, {"reps_min": 8, "reps_max": 12, "rir": 2}],
        first_warmup=True,
    )
    review = issue(service, row)
    (choice,) = existing_candidates(review["actions"])
    assert (
        choice["target_set_uuid"] == row["set_uuid"]
        and choice["source_set_id"] == src[1]["set_uuid"]
    )
    result = send(service, command(review, option=choice["option_index"]))
    assert result["status"] == "saved"
    assert (
        result["data"]["adoption"]["target_work_position"]
        == result["data"]["adoption"]["source_work_position"]
        == 1
    )
    assert service.get_set(warmup["set_uuid"]) == warmup
    assert service.get_set(row["set_uuid"])["planned"]["load_basis"] == PLAN["load_basis"]
    refreshed = issue(service, row)
    result = send(service, command(refreshed, option=choice["option_index"]))
    assert result["status"] == "error" and "已在计划中" in result["message"]
    assert events(service) == ["update_set_target", "apply_session_review_option"]


def test_correcting_source_invalidates_prior_choice_and_new_review(service):
    (src,), (row,) = seed(service)
    review = issue(service, row)
    assert len(existing_candidates(review["actions"])) == 1
    service.edit_set(src["set_uuid"], {"reps": 6}, base_revision=src["revision"])
    assert send(service, command(review))["status"] == "error"
    assert not existing_candidates(issue(service, row)["actions"])
    assert not events(service)


def test_plan_equality_keeps_independent_fields_and_missing_semantics():
    from healthzip.training.option_scope import same_plan

    assert same_plan(PLAN, {**PLAN, "load_value": "60.0", "rir": "2"})
    assert same_plan({"reps_min": 8}, {"reps_min": 8, "rir": None})
    for field, value in dict(
        load_basis="plates_per_side_kg",
        load_unit="lb",
        load_value=61,
        reps_min=9,
        reps_max=8,
        rir=0,
        rest_seconds=0,
        set_type="warmup",
    ).items():
        assert not same_plan(PLAN, {**PLAN, field: value})
    assert not same_plan({"rir": 0}, {})


@pytest.mark.parametrize("missing", ["load_basis", "load_unit"])
def test_filled_load_with_unknown_convention_needs_review(service, missing):
    target = PLAN.copy()
    del target[missing]
    _, (row,) = seed(service, plan=[target])
    review = issue(service, row)
    assert not existing_candidates(review["actions"], include_plan_checks=True)
    assert send(service, command(review))["status"] == "error"
    assert not events(service)


def test_warmup_does_not_move_a_reached_work_set_upper_to_another_group(service):
    _, (warmup, row) = seed(service, plan=[{"set_type": "warmup", "reps_min": 4}, PLAN])
    review = issue(service, row)
    (candidate,) = existing_candidates(review["actions"])
    group = review["actions"][0]["groups"][candidate["group_index"]]
    proof = group["options"][candidate["option_index"]]["confirmation"]
    assert proof["reached_upper"] and proof["source_position"] == proof["target_position"] == 1
    assert candidate["target_set_uuid"] == row["set_uuid"] != warmup["set_uuid"]
