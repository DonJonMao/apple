"""Synthetic acceptance for scoped target judgments and order provenance."""

import json
from contextlib import closing
from copy import deepcopy

import pytest

from healthzip.ai.muscle_selection import _restored_order_evidence
from healthzip.ai.muscle_synthesis import target_assessment
from healthzip.analytics.muscle_judgment import prepare_report_judgments
from healthzip.analytics.muscle_task_evidence import examined_actions
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.multi_period import build_multi_period
from tests.muscle_judgment_fixture import (
    BACK,
    BENCH,
    CHEST,
    INCLINE,
    MONTH_CUTOFF,
    PULLDOWN,
    ROW,
    ZONE,
    _condition,
    _selection,
    _session,
    seed_judgment_user,
    training_clock,
)
from tests.muscle_judgment_selection_fixture import controlled_selection_response
from tests.unit.test_muscle_judgment_model import _case, _judge


def _inventory(case):
    for point in case["points"]:
        point.setdefault("occurred_at", point["date"] + "T18:00:00+08:00")
        point.setdefault("exercise", point["exercise_id"])
        point.setdefault("limitations", [])
        point["condition"].update(definition_version=1)
    case["examined_actions"] = examined_actions(case["points"], case["plan"], kind=case["scope"]["kind"],
                                                 presented_ids={row["id"] for row in case["points"]})
    return case


@pytest.mark.parametrize(("direction", "representative"), [("improving", BENCH), ("declining", INCLINE)])
def test_actual_representative_strength_can_change_a_cross_action_judgment(direction, representative):
    case = _case()
    for point in case["points"]:
        point["is_reference"] = point["exercise_id"] == representative
    _inventory(case)

    def transport(_endpoint, _config, request, _timeout):
        selected = controlled_selection_response(request, direction=direction)
        selected.update(synthesis="predeclared_representative", judgment_scope="target_tasks")
        return selected

    result = _judge(transport, case=case, selection=True)
    assert result["status"] == "completed"
    assert result["target_assessment"]["direction"] == direction
    assert set(result["scope_exercise_ids"]) == {BENCH, INCLINE}
    roles = {row["exercise_id"]: row["reviewed_comparisons"][0]["role"] for row in result["examined_actions"]}
    assert roles[representative] == "supports" and set(roles.values()) == {"supports", "counterevidence"}
    assert all(item["originals"][0]["revision"] == 2 for row in result["examined_actions"]
               for item in row["reviewed_comparisons"])


def test_balanced_disagreement_may_narrow_and_cannot_be_relabelled_as_stable():
    case = _case()
    for point in case["points"]:
        point["is_reference"] = False
    _inventory(case)

    def transport(_endpoint, _config, request, _timeout):
        selected = controlled_selection_response(request, direction="improving")
        selected.update(synthesis="longer_repeated_evidence", judgment_scope="target_tasks")
        return selected

    assert _judge(transport, case=case, selection=True)["reason_code"] == "model_response_invalid"

    def balanced(_endpoint, _config, request, _timeout):
        selected = controlled_selection_response(request, direction="indeterminate", confidence="limited")
        selected.update(synthesis="balanced_conflict", judgment_scope="insufficient")
        return selected

    result = _judge(balanced, case=case, selection=True)
    assert result["status"] == "completed"
    assert result["target_assessment"]["direction"] == "indeterminate"
    assert result["target_assessment"]["basis"] == "balanced_conflict"

    originals = [point for point in case["points"] if point["exercise_id"] == BENCH]
    with pytest.raises(ValueError, match="scope_without_comparable_coverage"):
        target_assessment(case["examined_actions"], scope="target_tasks", direction="stable",
                          primary_exercise=BENCH, primary_originals=originals, synthesis="concordant", signed=True)


def test_pretraining_binds_legal_scope_without_preselecting_the_planned_action():
    case = _inventory(_case(kind="pretraining"))

    def transport(_endpoint, _config, request, _timeout):
        wire = json.loads(request["messages"][1]["content"])["case"]
        schema = request["response_format"]["json_schema"]["schema"]["properties"]
        assert set(schema["verdict"]["enum"]) == set(wire["verdict_options"])
        assert all(option["judgment_scope"] in {"insufficient", "single_action"}
                   for option in wire["verdict_options"].values() if option["direction"] == "indeterminate")
        assert len({row["action_ref"] for row in wire["observation_options"].values()}) == 2
        return controlled_selection_response(request, direction="indeterminate", action="A2")

    result = _judge(transport, case=case, selection=True)
    assert result["status"] == "completed" and result["direction"] == "indeterminate"
    assert result["next_step"]["exercise"]["exercise_id"] == INCLINE


def test_third_action_enters_review_when_only_one_action_per_comparison_is_shown():
    case = _case(values=((11, 9, 6), (10, 8, 6)))
    fly = "psa.ex.cable_chest_fly"
    points = [deepcopy(row) for row in case["points"] if row["exercise_id"] == INCLINE]
    for index, point in enumerate(points):
        point.update(id=f"fly-{index}", exercise_id=fly, series_id="fly", value=12, is_reference=False)
    case["points"].extend(points)
    _inventory(case)
    case["points"] = [row for row in case["points"] if row["exercise_id"] != fly]
    case["examined_actions"][-1]["omitted_records"] = 3

    def classify(_endpoint, _config, request, _timeout):
        wire = json.loads(request["messages"][1]["content"])["case"]
        assert {row["compared"][0]["pattern"] for row in wire["examined_actions"].values()} == {"down", "steady"}
        selected = controlled_selection_response(request, direction="declining")
        selected.update(synthesis="concordant", judgment_scope="task_class")
        return selected

    result = _judge(classify, case=case, selection=True)
    assert result["status"] == "completed"
    assert result["target_assessment"]["direction"] == "indeterminate"
    assert result["target_assessment"]["scoped_direction"] == "declining"
    assert result["target_assessment"]["task_class"] == "horizontal_press"
    observed_fly = next(row for row in result["examined_actions"] if row["exercise_id"] == fly)
    assert observed_fly["reviewed_comparisons"][0]["role"] == "observation"
    assert len(observed_fly["originals"]) == 3


def test_multiple_work_sets_from_one_session_and_only_indirect_records_show_no_direction():
    case = _case()
    for row in case["points"]:
        if row["exercise_id"] == BENCH:
            row.update(session_id="same-session")
        else:
            row["attribution"] = {"basis": "reviewed_anatomical_participation", "role": "indirect"}
    _inventory(case)
    actions = {row["exercise_id"]: row for row in case["examined_actions"]}
    assert actions[BENCH]["state"] == "no_comparable_history"
    assert not actions[BENCH]["comparisons"] and actions[BENCH]["period_sessions"] == 1
    assert actions[INCLINE]["state"] == "exposure_only" and not actions[INCLINE]["comparisons"]


def test_missing_source_permission_retains_the_examined_facts_without_signing():
    case = _inventory(_case())

    def forbidden(*_):
        pytest.fail("model transport invoked without an eligible original source")

    result = _judge(forbidden, case=case, sources=[])
    assert result["reason_code"] == "no_permitted_source"
    assert result["target_assessment"]["status"] == "unissued"
    assert result["target_assessment"]["direction"] == "indeterminate"
    assert result["examined_actions"] == case["examined_actions"]
    assert "next_step" not in result and "source_refs" not in result


def test_earlier_comparable_load_does_not_widen_the_scope_of_a_changed_current_load():
    case = _case(values=((8, 9, 10), (10, 10, 10)))
    incline = [row for row in case["points"] if row["exercise_id"] == INCLINE]
    for row in incline[:2]:
        row["phase"] = "reference"
    incline[-1].update(load=70, series_id="changed-load", value=7)
    case["tracks"][1]["point_ids"].remove(incline[-1]["id"])
    case["tracks"].append({**case["tracks"][1], "id": "changed-load", "point_ids": [incline[-1]["id"]]})
    _inventory(case)
    examined = next(row for row in case["examined_actions"] if row["exercise_id"] == INCLINE)
    assert examined["state"] == "conditions_limited"

    def transport(_endpoint, _config, request, _timeout):
        wire = json.loads(request["messages"][1]["content"])["case"]
        assert "target_tasks" not in wire["judgment_options"]["improving"]
        properties = request["response_format"]["json_schema"]["schema"]["properties"]
        assert "target_tasks" not in properties["judgment_scope"]["enum"]
        return controlled_selection_response(request, direction="improving")

    result = _judge(transport, case=case, selection=True)
    assert result["status"] == "completed" and result["judgment_scope"] == "single_action"


def test_persisted_month_covers_improved_declined_and_priority_without_records(tmp_path):
    shoulder = "muscle.deltoid"
    with closing(Repository(tmp_path / "reports.db")) as repo:
        seed_judgment_user(repo, fly=(None,) * 6, incline=(8, 8, 9, 9, 10, 11), incline_last_after=99)
        for day, value in (("2026-11-03", 11), ("2026-11-10", 9), ("2026-11-17", 7)):
            _session(repo, day, {PULLDOWN: value, ROW: value}, order=(PULLDOWN, ROW), target=BACK,
                     representative=PULLDOWN)
        with training_clock("2026-11-28T18:00:00+08:00"):
            service = TrainingService(repo)
            draft = service.start_session("合成肩部计划", started_at="2026-11-28T18:00:00+08:00")
            service.add_exercise(draft["id"], "psa.ex.barbell_overhead_press", _condition(BENCH),
                                 _selection(shoulder, 1), populate_sets=False)
        payload = build_multi_period(repo, {"cutoff_time": MONTH_CUTOFF, "timezone": ZONE}, period="month",
                                     display_count=2, with_judgment_history=True, knowledge_root=tmp_path / "empty")
    cases = {case["target_id"]: case for case in prepare_report_judgments(payload)}
    assert set(cases) == {CHEST, BACK, shoulder}
    assert cases[shoulder]["attribution"]["priority_without_current"] is True
    assert cases[shoulder]["examined_actions"][0]["state"] == "no_record"

    def signed(target, direction):
        return _judge(lambda _, __, request, ___: controlled_selection_response(request, direction=direction),
                      case=cases[target], selection=True)

    first = signed(CHEST, "improving")
    second = signed(BACK, "declining")
    assert first["status"] == "completed" and first["target_assessment"]["direction"] == "improving"
    assert second["target_assessment"]["direction"] == "declining"
    missing = signed(shoulder, "indeterminate")
    assert missing["target_assessment"]["status"] == "no_record"

    from streamlit.testing.v1 import AppTest

    from healthzip.workflows.coach_summary import build_coach_summary

    summary = build_coach_summary({"period": "month", "multi_period": payload,
                                   "muscle_judgments": [first, second, missing]})
    view = AppTest.from_string(
        "from healthzip.ui.coach_summary import render_coach_summary\n"
        f"render_coach_summary({summary!r}, 'three-targets', {{}})"
    ).run()
    assert not view.exception
    by_target = {part["target_id"]: part for part in summary["parts"]}
    assert {by_target[target]["direction"] for target in (CHEST, BACK, shoulder)} == {"进步", "退步", "本期缺记录"}
    shown = " ".join(item.value for item in [*view.markdown, *view.caption])
    for target in (CHEST, BACK, shoulder):
        assert by_target[target]["main_finding"]["headline"] in shown
    assert "本期缺少该部位的实际工作组" in shown


@pytest.mark.parametrize("confounded", [False, True])
def test_order_recovery_requires_constant_load_across_all_three_originals(confounded):
    records = {f"P{i}": row for i, row in enumerate(_case()["points"][:3], 1)}
    for row, order, value in zip(records.values(), (0, 1, 0), (10, 6, 10), strict=True):
        row.update(exercise_position=order, value=value, load=20, normalized_load=20)
    if confounded:
        records["P2"].update(load=30, normalized_load=30, series_id="30kg-series")
    result = _restored_order_evidence("P3", records)
    assert result == (None if confounded else ["P1", "P2", "P3"])


def test_load_order_exception_wire_cannot_offer_an_order_explanation_for_changed_load():
    case = _case(values=((8, 9, 10), (10, 6, 10)), kind="pretraining")
    incline = [row for row in case["points"] if row["exercise_id"] == INCLINE]
    for row in incline:
        row.update(load=20, normalized_load=20)
    shifted = incline[1]
    shifted.update(exercise_position=4, load=30, normalized_load=30, series_id="changed-load")
    case["tracks"][1]["point_ids"].remove(shifted["id"])
    case["tracks"].append({**case["tracks"][1], "id": "changed-load", "point_ids": [shifted["id"]]})
    case["prior"] = {"direction": "improving", "confidence": "moderate", "kind": "week",
                     "judgment_scope": "single_action", "exercise_ids": [BENCH], "new_record_ids": [incline[-1]["id"]]}

    def transport(_endpoint, _config, request, _timeout):
        wire = json.loads(request["messages"][1]["content"])["case"]
        assert {item["basis"] for item in wire["change_options"]} == {"new_observations"}
        cross = next(row for row in wire["comparisons"].values() if row["scope"] == "setup_contrast")
        assert cross["pattern_options"] == ["incomparable"] and "load" in cross["weight_options"]
        assert "order" not in cross["weight_options"]
        return controlled_selection_response(request, direction="improving")

    result = _judge(transport, case=case, selection=True)
    assert result["status"] == "completed"
    text = result["counterevidence"][0]["text"]
    assert "20 kg" in text and "30 kg" in text and "负荷与动作顺序同时改变" in text
