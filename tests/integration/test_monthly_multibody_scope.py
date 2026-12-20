"""Public-service chest/back reports preserve joint and contrary body evidence.

The historical source arrival times below are explicit synthetic simulation
inputs, following the existing monthly fixture. No case, body hypothesis,
summary, action, or target attribution is injected after report generation.
"""
import json
import socket
from contextlib import closing
from datetime import datetime, timedelta

import pytest

from healthzip.ai import muscle_judgment
from healthzip.analytics.cache import clear
from healthzip.db.repository import Repository
from healthzip.importers.incremental import import_json_payload
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report
from healthzip.workflows.report_reading import observation_action_reading
from tests.monthly_report_v3_fixture import CUTOFF, DAYS, condition
from tests.muscle_judgment_fixture import (
    BACK,
    BENCH,
    CHEST,
    EQUIPMENT,
    PULLDOWN,
    _selection,
    training_clock,
)
from tests.synthetic_arrival import fixture_sql

DECLINE = (10, 11, 12, 12, 10, 8)
IMPROVE = (8, 9, 10, 10, 11, 12)
JOINT_RHR = (60, 60, 59, 60, 68, 70)
OPPOSING_RHR = (60, 60, 70, 60, 60, 60)
SHOULDER = "muscle.deltoid"
PRESS = "psa.ex.dumbbell_seated_shoulder_press"
TOOLS = {**EQUIPMENT, PRESS: ("synthetic-shoulder-tool", "dumbbell", "per_dumbbell_kg", "kg", 15)}
TARGETS = {BENCH: CHEST, PULLDOWN: BACK, PRESS: SHOULDER}
SCENARIOS = (
    "joint", "opposite_body", "missing_body", "divergent_target",
    "single_target", "one_body_point", "source_changed", "protocol_changed", "third_target_counterexample",
    "duplicate_compound", "latest_rebound", "missing_protocol",
)


def _items(exercises, *, shared_targets=False):
    items = []
    for exercise in exercises:
        equipment, kind, basis, unit, load = TOOLS[exercise]
        target = TARGETS[exercise]
        observed_condition = condition(exercise) if exercise != PRESS else {
            **condition(PULLDOWN), "equipment_instance_id": equipment, "equipment_type": kind,
            "load_basis": basis}
        items.append({"exercise_id": exercise, "condition": observed_condition, "targets": {
            **_selection(target, 1), "sets": [{"load_value": load, "load_unit": unit,
                "load_basis": basis, "reps_min": 8, "reps_max": 12}]}})
        if shared_targets:
            items[-1]["targets"]["muscle_target_ids"] = [CHEST, SHOULDER]
    return items


def _training(repo, day, values, *, shared_targets=False):
    service = TrainingService(repo)
    at = datetime.fromisoformat(day + "T18:00:00+08:00")
    originals = {}
    with training_clock(at) as clock:
        session = service.start_session("Synthetic chest and back", started_at=at.isoformat(),
            session_goals={"muscle_target_ids": [CHEST, BACK]}, event_id="mb-session-" + day)
        for position, item in enumerate(_items(tuple(values), shared_targets=shared_targets)):
            exercise = item["exercise_id"]
            action = service.add_exercise(session["id"], exercise, item["condition"], item["targets"],
                populate_sets=False, event_id=f"mb-action-{day}-{exercise}")
            began = at + timedelta(minutes=3 + 5 * position)
            clock[0] = began - timedelta(minutes=1)
            draft = service.add_set(action["id"], {"set_type": "work", "completion_state": "draft",
                "reference_set": True}, event_id=f"mb-draft-{day}-{exercise}")
            clock[0] = began + timedelta(seconds=40)
            _, _, _, unit, load = TOOLS[exercise]
            actual = service.edit_set(draft["set_uuid"], {"set_type": "work",
                "completion_state": "completed", "started_at": began.isoformat(),
                "ended_at": clock[0].isoformat(), "load_value": load, "load_unit": unit,
                "reps": values[exercise], "rir": 2, "quality_status": "acceptable", "pain_flag": False},
                base_revision=draft["revision"], event_id=f"mb-complete-{day}-{exercise}")
            originals[exercise] = actual["set_uuid"]
        clock[0] = at + timedelta(minutes=25)
        service.end_session(session["id"], ended_at=clock[0].isoformat(), event_id="mb-end-" + day)
    return {"session_id": session["id"], "originals": originals}


def _body(repo, scenario):
    if scenario == "missing_body":
        return []
    values = OPPOSING_RHR if scenario == "opposite_body" else JOINT_RHR
    originals = []
    for index, (day, value) in enumerate(zip(DAYS[2:], values, strict=True)):
        if scenario == "one_body_point" and index != 5:
            continue
        source = "Synthetic same-source RHR"
        protocol = "synthetic-morning-rhr-1"
        if scenario == "source_changed":
            source += " " + str(index)
        if scenario == "protocol_changed":
            protocol += "-" + str(index)
        if scenario == "missing_protocol":
            protocol = None
        at, arrival = day + "T07:30:00+08:00", day + "T07:35:00+08:00"
        item = {"id": "mb-rhr-" + day, "type": "HKQuantityTypeIdentifierRestingHeartRate",
                "value": value, "unit": "count/min", "start": at, "end": at,
                "sourceName": source, "sourceVersion": "synthetic-v1", "device": "synthetic-watch",
                **({"protocol_id": protocol} if protocol is not None else {})}
        previous = repo.one("SELECT COALESCE(MAX(revision_id),0) FROM source_revision")[0]
        result = import_json_payload({"samples": [item]}, repo,
            source_name="synthetic-multibody-exporter", source_kind="canonical")
        assert result.status == "completed" and result.new == 1 and result.invalid == 0
        # Only revisions created by this public import receive simulated
        # historical arrival times; no physiological value or binding changes.
        fixture_sql(repo.conn, "UPDATE source_revision SET available_at=? WHERE revision_id>?", (arrival, previous))
        repo.conn.commit()
        row = repo.one("SELECT record_id,revision_id FROM source_revision WHERE revision_id>?", (previous,))
        originals.append({"id": row[0], "revision": row[1], "date": day, "value": value,
                          "source": source, "protocol": protocol, "available_at": arrival})
    return originals


def _seed(repo, scenario):
    exercises = (BENCH,) if scenario in {"single_target", "duplicate_compound"} else (BENCH, PULLDOWN)
    if scenario == "third_target_counterexample":
        exercises += (PRESS,)
    service = TrainingService(repo)
    with training_clock("2026-10-01T00:00:00+08:00"):
        for exercise in exercises:
            equipment, kind, *_ = TOOLS[exercise]
            service.create_equipment(equipment, kind, equipment_id=equipment, event_id="mb-tool-" + equipment)
        template = service.create_template("Synthetic two-target plan",
            _items(exercises, shared_targets=scenario == "duplicate_compound"),
            template_id="mb-plan", template_goals={"muscle_target_ids": [CHEST, BACK]}, event_id="mb-template")
    sessions = {}
    for index, day in enumerate(DAYS):
        offset = index - 2
        values = {BENCH: DECLINE[offset] if offset >= 0 else 8}
        if scenario == "latest_rebound" and offset == 5:
            values[BENCH] = 11
        if PULLDOWN in exercises:
            trajectory = IMPROVE if scenario == "divergent_target" else DECLINE
            values[PULLDOWN] = trajectory[offset] if offset >= 0 else 8
        if PRESS in exercises:
            values[PRESS] = IMPROVE[offset] if offset >= 0 else 8
        sessions[day] = _training(repo, day, values, shared_targets=scenario == "duplicate_compound")
    with training_clock("2026-11-30T17:00:00+08:00"):
        plan = service.start_session("Synthetic selected plan", template_id=template["id"],
            template_version=template["version"], started_at="2026-11-30T17:00:00+08:00",
            event_id="mb-next-plan")
    body = _body(repo, scenario)
    return {"scenario": scenario, "sessions": sessions, "body": body,
            "analysis": {"cutoff_time": CUTOFF, "timezone": "Asia/Shanghai",
                         "selection_context": {"report_plan_session_id": plan["id"]}}}


def _projection(report):
    summary = report["multi_period"]["observation_summary"]
    return {"report_id": report["report_id"], "summary": summary,
            "actions": [observation_action_reading(a) for a in summary["actions"]],
            "scope_candidates": {k: value for k, value in summary.items()
                                 if k not in {"targets", "body", "actions", "records", "window"}},
            "body": summary["body"], "findings": report["multi_period"]["findings"]}


@pytest.fixture(scope="module")
def reports(tmp_path_factory):
    root = tmp_path_factory.mktemp("monthly-multibody-public-services")
    results, attempts = {}, []

    def forbidden(*args, **kwargs):
        attempts.append("forbidden_model_or_network")
        pytest.fail("This public-service regression has no model or network authorization")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(muscle_judgment, "_send", forbidden)
        patch.setattr(socket, "create_connection", forbidden)
        for scenario in SCENARIOS:
            clear()
            with closing(Repository(root / (scenario + ".sqlite3"))) as repo:
                seeded = _seed(repo, scenario)
                report = create_report(repo, seeded["analysis"], period="month", report_month="2026-11",
                    display_count=2, knowledge_root=root / "missing-knowledge", include_details=True,
                    request_id="multibody-" + scenario)
                assert all(j["reason_code"] == "model_not_requested" for j in report["muscle_judgments"])
                assert not repo.conn.in_transaction
                results[scenario] = {"seeded": seeded, "report": report}
                (root / (scenario + "-projection.json")).write_text(
                    json.dumps(_projection(report), ensure_ascii=False, indent=2) + "\n")
                (root / (scenario + "-month.md")).write_text(report["markdown"])
    assert attempts == []
    return results


def _facts(result):
    return {j["target_id"]: j["descriptive_facts"] for j in result["report"]["muscle_judgments"]}


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_real_services_preserve_distinct_target_actions_and_body_pair_boundaries(reports, scenario):
    result = reports[scenario]
    facts = _facts(result)
    expected = {CHEST} if scenario == "single_target" else {CHEST, BACK}
    if scenario == "third_target_counterexample":
        expected.add(SHOULDER)
    if scenario == "duplicate_compound":
        expected = {CHEST, SHOULDER}
    assert set(facts) == expected
    by_target = {target: [f for f in values if f["in_period"]["records"]] for target, values in facts.items()}
    assert all(len(values) == 1 for values in by_target.values())
    current = {target: values[0] for target, values in by_target.items()}
    assert current[CHEST]["exercise_id"] == BENCH
    expected_chest = [*DECLINE[:-1], 11] if scenario == "latest_rebound" else list(DECLINE)
    assert [p["value"] for p in current[CHEST]["points"] if p["phase"] == "in_period"] == expected_chest
    if BACK in current:
        assert current[BACK]["exercise_id"] == PULLDOWN
        expected_values = IMPROVE if scenario == "divergent_target" else DECLINE
        assert [p["value"] for p in current[BACK]["points"] if p["phase"] == "in_period"] == list(expected_values)
        assert current[BACK]["series_id"] != current[CHEST]["series_id"]
        chest_dates = {p["date"] for p in current[CHEST]["points"] if p["phase"] == "in_period"}
        assert chest_dates == {p["date"] for p in current[BACK]["points"] if p["phase"] == "in_period"}
    support = {target: [p for body in fact["body"]["physiology"] for p in body["support"]]
               for target, fact in current.items()}
    if scenario in {"joint", "single_target", "divergent_target"}:
        assert {p["to_date"] for p in support[CHEST]} == {"2026-11-21", "2026-11-25"}
    if scenario in {"opposite_body", "missing_body", "one_body_point", "source_changed", "protocol_changed"}:
        assert not any(support.values())
    if scenario == "joint":
        assert {(p["from_date"], p["to_date"], tuple(p["source_protocol"])) for p in support[CHEST]} == {
            (p["from_date"], p["to_date"], tuple(p["source_protocol"])) for p in support[BACK]}
        assert {tuple(map(tuple, p["body_refs"])) for p in support[CHEST]} == {
            tuple(map(tuple, p["body_refs"])) for p in support[BACK]}
    if scenario == "missing_protocol":
        assert [p["value"] for p in result["seeded"]["body"]] == list(JOINT_RHR)
        assert all(p["protocol"] is None for p in result["seeded"]["body"])
        physiology = [body for fact in current.values() for body in fact["body"]["physiology"]]
        assert physiology and all(body["source_protocol"][2] is None for body in physiology)
    summary = result["report"]["multi_period"]["observation_summary"]
    assert {t["target_id"] for t in summary["targets"]} == expected
    assert {a["exercise_id"] for a in summary["actions"]} == {f["exercise_id"] for f in current.values()}
    assert all(a["plan_status"] == "selected" for a in summary["actions"])
    actual_ids = {ref for session in result["seeded"]["sessions"].values() for ref in session["originals"].values()}
    assert {p["id"] for p in summary["records"]} <= actual_ids


def test_joint_body_scope_changes_overall_review_priority_without_changing_training(reports):
    joint = _projection(reports["joint"]["report"])
    opposite = _projection(reports["opposite_body"]["report"])
    missing = _projection(reports["missing_body"]["report"])
    missing_protocol = _projection(reports["missing_protocol"]["report"])
    for other in (opposite, missing, missing_protocol):
        assert [{k: p[k] for k in ("date", "exercise_id", "set_position", "value", "load")}
                for p in joint["summary"]["records"]] == [
                    {k: p[k] for k in ("date", "exercise_id", "set_position", "value", "load")}
                    for p in other["summary"]["records"]]
    assert joint["body"] != opposite["body"] != missing["body"]
    assert "overall_review" in joint["summary"], json.dumps({
        "missing_requirement": "Cross-target supported cochange must visibly increase overall-arrangement review priority",
        "joint": joint, "opposite": opposite, "missing": missing}, ensure_ascii=False)


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_overall_priority_requires_joint_body_and_distinguishable_target_tasks(reports, scenario):
    report = reports[scenario]["report"]
    summary = report["multi_period"]["observation_summary"]
    overall = summary["overall_review"]
    assert overall["version"] == "cross-target-body-observations-1"
    if scenario in {"joint", "third_target_counterexample"}:
        assert overall["status"] == ("mixed_observations" if scenario == "third_target_counterexample"
                                     else "cochange_observed")
        assert overall["priority"] == "day_state_and_overall_arrangement"
        assert set(overall["target_ids"]) == {CHEST, BACK}
        assert set(overall["exercise_ids"]) == {BENCH, PULLDOWN}
        assert len(overall["pairs"]) == 1
        pair = overall["pairs"][0]
        assert (pair["from_date"], pair["to_date"]) == ("2026-11-21", "2026-11-25")
        assert pair["metric"] == "resting_heart_rate_bpm"
        assert pair["source_protocol"] == ["Synthetic same-source RHR", "synthetic-watch",
                                           "synthetic-morning-rhr-1", "synthetic-v1"]
        assert (pair["body_before"], pair["body_after"]) == (68, 70)
        originals = reports[scenario]["seeded"]
        assert pair["body_refs"] == [["health_sample:" + str(p["id"])] for p in originals["body"][-2:]]
        assert len(pair["supports"]) == 2
        for support in pair["supports"]:
            exercise = support["exercise_id"]
            assert support["target_id"] == TARGETS[exercise]
            assert support["from_ref"] == originals["sessions"]["2026-11-21"]["originals"][exercise]
            assert support["to_ref"] == originals["sessions"]["2026-11-25"]["originals"][exercise]
            assert (support["outcome_before"], support["outcome_after"], support["outcome_unit"]) == (10, 8, "repetitions")
        assert "整体安排" in "".join(overall["reading"])
        assert "不同动作" in "".join(overall["reading"])
        next_step = report["markdown"].split("## 下一步", 1)[1]
        assert all(line in next_step for line in overall["reading"])
        assert any("不证明全身或局部恢复" in line for line in overall["limitations"])
        assert any("不增加独立身体样本" in line for line in overall["limitations"])
    else:
        assert overall["status"] == "not_established"
        assert overall["priority"] == "individual_task_review"
        assert overall["target_ids"] == overall["exercise_ids"] == overall["pairs"] == overall["reading"] == []


def test_third_target_improvement_is_kept_as_counterexample_in_shared_body_pair(reports):
    result = reports["third_target_counterexample"]
    summary = result["report"]["multi_period"]["observation_summary"]
    pair, = summary["overall_review"]["pairs"]
    counter, = pair["counterexamples"]
    assert (counter["target_id"], counter["exercise_id"]) == (SHOULDER, PRESS)
    assert (counter["outcome_before"], counter["outcome_after"]) == (11, 12)
    assert counter["from_ref"] == result["seeded"]["sessions"]["2026-11-21"]["originals"][PRESS]
    assert counter["to_ref"] == result["seeded"]["sessions"]["2026-11-25"]["originals"][PRESS]
    shoulder = next(t for t in summary["targets"] if t["target_id"] == SHOULDER)
    assert any("增加" in line for line in shoulder["findings"])
    assert any("坐姿哑铃推举" in line and "相反观察" in line for line in summary["overall_review"]["reading"])
    assert all(a["plan_status"] == "selected" for a in summary["actions"])
    assert all(a["plan"]["targets"]["sets"][0]["reps_min"] == 8 and
               a["plan"]["targets"]["sets"][0]["reps_max"] == 12 for a in summary["actions"])
