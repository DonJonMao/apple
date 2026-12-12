"""Exercise the signed, synthetic report and the actual offline publication gate."""
from __future__ import annotations

import json
from contextlib import closing
from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator

from healthzip.ai.muscle_judgment import JudgmentBudget
from healthzip.analytics.muscle_judgment import prepare_report_judgments
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.muscle_judgment_reading import headline
from healthzip.workflows.period_report import create_report
from tests.integration.test_monthly_selection_baselines import _judge
from tests.monthly_report_v3_fixture import (
    CUTOFF,
    REPORT_MONTH,
    ZONE,
    _actual_session,
    seed_monthly_v3,
)
from tests.muscle_judgment_fixture import BENCH, CHEST, EQUIPMENT, FLY, INCLINE, training_clock
from tests.muscle_judgment_model_fixture import expand_timeline_records
from tests.muscle_judgment_selection_fixture import controlled_selection_response

MORNING = [(1, 8, BENCH, 8), (2, 8, BENCH, 9), (3, 8, BENCH, 10)]
REVERSAL = [*MORNING, (3, 18, BENCH, 7)]
STAGGERED = [*MORNING, (17, 8, INCLINE, 8), (22, 8, INCLINE, 9), (27, 8, INCLINE, 10)]


def case_from_service(folder, *, rows=(), fixture=None, with_plan=True):
    with closing(Repository(folder / "test.db")) as repo:
        if fixture:
            analysis = seed_monthly_v3(repo, fixture, with_plan=with_plan)["analysis"]
        else:
            analysis = {"cutoff_time": CUTOFF, "timezone": ZONE}
            with training_clock("2026-10-01T00:00:00+08:00"):
                for exercise in sorted({row[2] for row in rows}):
                    equip, kind, *_ = EQUIPMENT[exercise]
                    TrainingService(repo).create_equipment(equip, kind, equipment_id=equip)
            for index, (day, hour, exercise, value) in enumerate(rows):
                date = f"2026-11-{day:02d}"
                _actual_session(repo, date, {exercise: value}, (exercise,),
                                started_at=f"{date}T{hour:02}:00:00+08:00", event_suffix=f"-{index}")
        result = create_report(repo, analysis, period="month", report_month=REPORT_MONTH,
                               knowledge_root=folder / "no-knowledge", include_details=True)
        cases = prepare_report_judgments({**result["multi_period"], "calendar_facts": result["calendar_facts"]})
        return next(c for c in cases if c["target_id"] == CHEST)


def _transport(direction, *, override=None, validate=True):
    def inject(_, __, wire, ___):
        packet = json.loads(wire["messages"][1]["content"])["case"]
        response = controlled_selection_response(wire, direction=direction)
        if override:
            override(packet, response)
        if validate:
            Draft202012Validator(wire["response_format"]["json_schema"]["schema"]).validate(response)
        return response
    return inject


def test_evening_reversal_rejects_false_improvement_and_binds_the_actual_peak(tmp_path):
    case = case_from_service(tmp_path, rows=REVERSAL)
    invalid = _judge(case, _transport("improving", validate=False))
    assert invalid["status"] == "unavailable" and "direction" not in invalid
    result = _judge(case, _transport("indeterminate"))
    assert result["status"] == "completed", result["audit"]
    primary = next(iter(result["verified_comparisons"].values()))
    assert [p["value"] for p in primary["originals"]] == [8, 9, 10, 7]
    assert len({p["date"] for p in primary["originals"]}) == 3
    assert all(p["revision"] and p["occurred_at"] for p in primary["originals"])
    latest = result["next_step"]["baseline_record_ref"]
    assert result["personal_refs"][latest]["value"] == 7
    assert [result["personal_refs"][ref]["value"] for ref in result["transition"]["records"]] == [8, 10, 7]
    assert latest in result["summary"]["records"] and latest in result["recent"]["records"]
    assert "08:" in result["transition"]["text"] and "18:" in result["transition"]["text"]


def test_morning_without_reversal_still_supports_improvement(tmp_path):
    case = case_from_service(tmp_path, rows=MORNING)
    result = _judge(case, _transport("improving"))
    assert result["status"] == "completed" and result["direction"] == "improving"
    assert result["personal_refs"][result["next_step"]["baseline_record_ref"]]["value"] == 10


@pytest.mark.parametrize("reverse", [False, True])
def test_staggered_tasks_have_different_latest_actuals(tmp_path, reverse):
    case = case_from_service(tmp_path, rows=STAGGERED)
    if reverse:
        case["points"].reverse()
        for track in case["tracks"]:
            track["point_ids"].reverse()

    def current(packet, response):
        required = packet["required_recent_originals"]
        assert set(required) <= set(packet["recent_originals"])
        assert {expand_timeline_records(packet)[ref]["value"] for ref in required} == {10}
        response["recent"] = required

    result = _judge(case, _transport("improving", override=current))
    assert result["status"] == "completed", result["audit"]
    recent = [result["personal_refs"][ref] for ref in result["recent"]["records"]]
    assert {(p["exercise_id"], p["date"]) for p in recent} == {
        (BENCH, "2026-11-03"), (INCLINE, "2026-11-27")}
    assert all(date in result["recent"]["text"] for date in ("2026-11-03", "2026-11-27"))


@pytest.fixture(scope="module")
def divergent(tmp_path_factory):
    return case_from_service(tmp_path_factory.mktemp("divergent"), fixture="M04")


@pytest.mark.parametrize("direction", ["improving", "declining"])
def test_steady_second_task_cannot_hide_opposite_task(divergent, direction):
    def omit(packet, reply):
        reply["evidence"]["exception"] = None
        assert reply["evidence"]["secondary"][0]["pattern"] == "steady"
        reply["judgment_scope"] = "target_tasks"

    result = _judge(divergent, _transport(direction, override=omit, validate=False))
    assert result["status"] == "unavailable" and "summary" not in result
    assert not result["audit"]["attempts"][0]["publication_valid"]


@pytest.mark.parametrize("direction,exercise,body,accepted", [
    ("improving", BENCH, BENCH, True), ("declining", INCLINE, INCLINE, True),
    ("improving", BENCH, INCLINE, False), ("declining", INCLINE, BENCH, False),
])
def test_single_task_requires_its_own_body_pairing(divergent, direction, exercise, body, accepted):
    owners = {f"P{index}": p["exercise_id"] for index, p in enumerate(divergent["points"], 1)}

    def choose(packet, reply):
        reply["judgment_scope"] = "single_action"
        reply["evidence"]["exception"] = None
        reply["body_explanation"] = next(ref for ref, option in packet["body_options"].items()
                                         if {owners[p] for p in option["records"]} == {body})

    result = _judge(divergent, _transport(direction, override=choose))
    if not accepted:
        assert result["status"] == "unavailable" and "next_step" not in result
        assert "selection_body" in str(result["audit"]["attempts"][0]["validation_errors"])
        return
    assert result["status"] == "completed", result["audit"]
    assert {owners[p] for p in result["summary"]["records"]} == {exercise}
    assert {owners[p] for p in result["body_explanation"]["records"]} == {exercise}
    assert result["body_selection"]["paired_changes"] == 5
    assert result["body_selection"]["valid_option_count"] >= 2
    assert "胸大肌" in headline(result) and result["personal_refs"][result["summary"]["records"][0]]["exercise"] in headline(result)


def test_indeterminate_scope_still_requires_both_directions(divergent):
    def suppress_decline(_, __, wire, ___):
        split = controlled_selection_response(wire, direction="indeterminate")
        narrow = controlled_selection_response(wire, direction="improving")
        split["evidence"]["secondary"] = narrow["evidence"]["secondary"]
        assert split["evidence"]["secondary"][0]["pattern"] == "steady"
        return split

    result = _judge(divergent, suppress_decline)
    assert result["status"] == "unavailable"
    assert "selection_scope_must_address_both_opposing_tasks" in result["audit"]["attempts"][0]["validation_errors"]


def test_divergence_preserves_both_directions(divergent):
    result = _judge(divergent, _transport("indeterminate"))
    assert result["status"] == "completed", result["audit"]
    assert "分化" in headline(result)
    assert "平板" in headline(result) and "上斜" in headline(result)
    assert "平板" in result["summary"]["text"] and "上斜" in result["summary"]["text"]


@pytest.mark.parametrize("plan", ["none", "selected", "duplicate"])
def test_public_target_label_is_independent_of_plan_and_private_notes(divergent, plan):
    case = deepcopy(divergent)
    if plan == "none":
        case["plan"] = []
    if plan == "duplicate":
        case["plan"].append({**case["plan"][0], "instance_id": "private-test-instance"})
    for row in case["plan"]:
        row["targets"]["note"] = "private-test-note"
        row["local_applicability"] = {"reason": "private-test-status"}

    def inspect(packet, response):
        assert packet["target"] == "胸大肌"
        assert "private-test" not in json.dumps(packet)

    result = _judge(case, _transport("indeterminate", override=inspect))
    assert result["status"] == "completed", result["audit"]


def test_two_matching_supports_cannot_hide_a_third_counterexample(tmp_path):
    rows = [*MORNING,
            *((day, 10, INCLINE, reps) for day, reps in enumerate((8, 9, 10), 1)),
            *((day, 13, FLY, reps) for day, reps in enumerate((12, 11, 10), 1))]
    case = case_from_service(tmp_path, rows=rows)

    def omit(packet, reply):
        reply["evidence"]["exception"] = None
        assert reply["judgment_scope"] == "target_tasks"
        assert reply["evidence"]["secondary"][0]["pattern"] == "up"

    result = _judge(case, _transport("improving", override=omit, validate=False))
    assert result["status"] == "unavailable" and "direction" not in result
    assert "scope" in str(result["audit"]["attempts"][0]["validation_errors"])


def test_oversize_complete_request_never_spends_transport_or_repair(divergent):
    from healthzip.ai.consent import NetworkConsent
    from tests.integration.test_monthly_selection_baselines import _sources
    from tests.unit.test_muscle_judgment_model import _client

    sources = _sources()
    # Keep the compact packet under the limit while pushing the full request over it.
    sources[0]["context"] = ["测" * 13000]
    budget = JudgmentBudget(20)
    result = _client(lambda *_: pytest.fail("Oversize request should not be sent"), selection=True).judge(
        divergent, sources, allow_network=NetworkConsent(True).grant(), budget=budget)
    assert result["reason_code"] == "context_budget_exceeded"
    assert budget.repairs_used == 0


def test_stale_body_reading_never_reaches_transport(divergent):
    case = deepcopy(divergent)
    point = next(p for p in case["points"] if p["phase"] == "in_period" and p["sleep"])
    point["sleep"][0]["minutes"] += 1
    result = _judge(case, lambda *_: pytest.fail("Stale body facts must not leave the device"))
    assert result["status"] == "unavailable" and result["reason_code"] == "invalid_input"


def test_impossible_contract_is_caught_before_spending_attempts(divergent, monkeypatch):
    from healthzip.ai import muscle_selection_input

    build = muscle_selection_input.selection_packet

    def impossible(*args):
        packet, choices = build(*args)
        packet["case"]["required_recent_originals"] = ["P999"]
        return packet, choices

    monkeypatch.setattr(muscle_selection_input, "selection_packet", impossible)
    budget = JudgmentBudget(20)
    result = _judge(divergent, lambda *_: pytest.fail("No contract witness exists"), budget=budget)
    assert result["reason_code"] == "selection_contract_unsatisfiable"
    assert result["audit"]["model_calls"] == 0 and budget.repairs_used == 0


@pytest.mark.parametrize("name", ["M01", "M04", "M06"])
def test_reopen_compact_headline_retains_complete_signed_trajectory(tmp_path, name):
    from contextlib import ExitStack

    from healthzip.ai.client import AIConfig
    from healthzip.ai.muscle_judgment import MuscleJudgmentClient
    from healthzip.workflows.period_report import load_report
    from tools.monthly_offline_matrix import _run, _seed

    config = AIConfig("http://127.0.0.1:9/v1", "controlled-only", "synthetic", timeout_seconds=120,
                      muscle_judgment_selection=True)
    knowledge = tmp_path / "isolated"
    with ExitStack() as stack, closing(Repository(tmp_path / "signed.db")) as repo:
        endpoint = MuscleJudgmentClient(config, transport=lambda *_: pytest.fail("unexpected request")).endpoint
        _seed(stack, knowledge, endpoint, None)
        result = _run(tmp_path, knowledge, repo, name, config)
        identity = repo.one("SELECT report_id FROM joint_period_report")[0]
        signed = load_report(repo, identity)
        preview, = signed["muscle_judgments"]
        assert "personal_refs" not in preview and "descriptive_facts" not in preview
        assert headline(preview) == result["semantic"]["headline"]
        assert headline(preview) in signed["markdown"]
