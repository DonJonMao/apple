"""Generate synthetic follow-up evidence through the actual monthly services.

No model is configured or requested. Socket and model transports fail before
outbound traffic. Use a fresh output directory; every original report and
actual generated follow-up is retained, including failures.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_muscle_judgment
from healthzip.workflows.report_reading import observation_action_reading
from tests.monthly_report_v3_fixture import (
    _actual_session,
    append_monthly_v3_followup,
    condition,
    plan_items,
    seed_monthly_v3,
)
from tests.muscle_judgment_fixture import BENCH, CHEST, FLY, INCLINE, report_clock, training_clock
from tools.monthly_report_v3_acceptance import source_tree_digest

CASES = (
    {"id": "F01_both_rise", "title": "两项回升", "bench": 10, "incline": 10,
     "expected": {BENCH: "observed_rise", INCLINE: "observed_rise"}},
    {"id": "F02_level_below_record_high", "title": "持平且仍低于月中记录", "bench": 8, "incline": 8,
     "expected": {BENCH: "observed_level", INCLINE: "observed_level"}},
    {"id": "F03_both_fall", "title": "两项继续减少", "bench": 7, "incline": 7,
     "expected": {BENCH: "observed_fall", INCLINE: "observed_fall"}},
    {"id": "F04_divergence", "title": "卧推回升而上斜继续减少", "bench": 10, "incline": 7,
     "expected": {BENCH: "observed_rise", INCLINE: "observed_fall"}},
    {"id": "F05_bench_only", "title": "只新增卧推", "bench": 10,
     "expected": {BENCH: "observed_rise", INCLINE: "awaiting_observation"}},
    {"id": "F06_changed_order_rise", "title": "顺序改变后回升", "changed_order": True,
     "expected": {BENCH: "observed_rise", INCLINE: "observed_under_changed_conditions"}},
    {"id": "F07_no_new_actual", "title": "没有新实际记录",
     "expected": {BENCH: "awaiting_observation", INCLINE: "awaiting_observation"}},
    {"id": "F08_correct_baseline_only", "title": "只订正旧卧推基线", "correct_baseline": True,
     "expected": {BENCH: "awaiting_observation", INCLINE: "awaiting_observation"}},
    {"id": "F09_later_generated_old_month", "title": "十一月后晚生成十月，再读十二月", "historical_month": True,
     "expected": {BENCH: "awaiting_observation", INCLINE: "awaiting_observation"}},
    {"id": "F10_same_month_late_actual", "title": "同一历史月晚录完成值", "late_actual": True,
     "expected": {BENCH: "observed_rise", INCLINE: "awaiting_observation"}},
)


def stamp():
    return datetime.now(timezone.utc).isoformat()


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def report_identity(report):
    return {key: report.get(key) for key in ("report_id", "version", "report_month", "cutoff_time", "created_at",
                                           "report_window", "record_coverage", "observation_index")}


def report(repo, seeded, month, cutoff, request_id):
    # Synthetic reports in this matrix were issued at their declared cutoffs.
    with report_clock(cutoff):
        return create_report(repo, {**seeded["analysis"], "cutoff_time": cutoff}, period="month", report_month=month,
                             knowledge_root=repo.path.parent / "no-knowledge", request_id=request_id)


def originals(entry):
    fields = ("id", "revision", "exercise_id", "session_id", "date", "occurred_at", "available_at", "value", "unit",
              "set_position", "exercise_position", "prior_completed_work_sets", "rir", "rir_interval", "rest_seconds",
              "comparison_eligible", "limitations")
    return {point["id"]: {key: point.get(key) for key in fields}
            for fact in entry["descriptive_facts"] for point in fact["points"]}


def prepare_late_actual(repo):
    service = TrainingService(repo)
    targets = next(item["targets"] for item in plan_items() if item["exercise_id"] == BENCH)
    with training_clock("2026-11-29T17:55:00+08:00"):
        session = service.start_session("合成晚录十一月训练", started_at="2026-11-29T18:00:00+08:00",
                                        session_goals={"muscle_target_ids": [CHEST]})
        action = service.add_exercise(session["id"], BENCH, condition(BENCH), targets, populate_sets=False)
        draft = service.add_set(action["id"], {"set_type": "work", "completion_state": "draft"})
    return session, draft


def complete_late_actual(repo, session, draft):
    service = TrainingService(repo)
    with training_clock("2026-12-02T09:00:00+08:00"):
        group = service.edit_set(draft["set_uuid"], {"set_type": "work", "completion_state": "completed",
            "load_value": 60, "load_unit": "kg", "reps": 9, "rir": 2, "quality_status": "acceptable",
            "pain_flag": False, "started_at": "2026-11-29T18:03:00+08:00", "ended_at": "2026-11-29T18:03:40+08:00"},
            base_revision=draft["revision"])
        service.end_session(session["id"], ended_at="2026-11-29T18:25:00+08:00")
    return group


def generate_case(folder, case):
    folder.mkdir()
    result = {"synthetic_only": True, "id": case["id"], "title": case["title"], "started_at": stamp(),
              "input": {key: value for key, value in case.items() if key != "expected"},
              "model_calls": 0, "independent_semantic_review": "not_automatically_granted_by_assertions"}
    with closing(Repository(folder / "synthetic.sqlite3")) as repo:
        fixture = seed_monthly_v3(repo, "M01")
        late = prepare_late_actual(repo) if case.get("late_actual") else None
        original = report(repo, fixture, "2026-11", "2026-12-01T00:00:00+08:00", case["id"] + ":original")
        original_bytes = original["markdown"].encode()
        (folder / "original-november.md").write_bytes(original_bytes)
        original_entry = read_muscle_judgment(repo, original, CHEST)
        before = originals(original_entry)
        result["original_report"] = {**report_identity(original), "markdown_sha256": sha256(original_bytes)}
        result["original_record_highs"] = [{"exercise_id": fact["exercise_id"], "set_position": fact["set_position"],
                                            "max": fact["in_period"]["max"], "max_refs": fact["in_period"]["max_refs"]}
                                           for fact in original_entry["descriptive_facts"]]
        if case.get("historical_month"):
            historical = report(repo, fixture, "2026-10", "2026-12-02T00:00:00+08:00", case["id"] + ":historical")
            raw = historical["markdown"].encode()
            (folder / "historical-october.md").write_bytes(raw)
            result["intermediate_historical_report"] = {**report_identity(historical), "markdown_sha256": sha256(raw)}
            assert all("prior_observation" not in action
                       for action in historical["multi_period"]["observation_summary"]["actions"])
        if case.get("correct_baseline"):
            actual = fixture["sessions"]["2026-11-25"]["records"][BENCH]
            with training_clock("2026-12-02T19:00:00+08:00"):
                TrainingService(repo).edit_set(actual["set_uuid"], {"reps": 9}, base_revision=actual["revision"])
        elif case.get("changed_order"):
            _actual_session(repo, "2026-12-02", {BENCH: 10, INCLINE: 10, FLY: 12}, (BENCH, FLY, INCLINE))
        elif late:
            complete_late_actual(repo, *late)
        elif case.get("bench") is not None or case.get("incline") is not None:
            append_monthly_v3_followup(repo, bench=case.get("bench"), incline=case.get("incline"))
        month = "2026-11" if late else "2026-12"
        current = report(repo, fixture, month, "2026-12-03T00:00:00+08:00", case["id"] + ":followup")
        current_bytes = current["markdown"].encode()
        (folder / "followup-month.md").write_bytes(current_bytes)
        current_entry = read_muscle_judgment(repo, current, CHEST)
        after = originals(current_entry)
        actions = {action["exercise_id"]: action for action in current["multi_period"]["observation_summary"]["actions"]}
        assert all(actions[exercise]["status"] == expected for exercise, expected in case["expected"].items())
        assert {actions[exercise]["prior_observation"]["source_id"] for exercise in (BENCH, INCLINE)} == {original["report_id"]}
        assert all(actions[exercise]["prior_observation"]["baseline"]["date"] == "2026-11-25" for exercise in (BENCH, INCLINE))
        if case.get("correct_baseline"):
            assert actions[BENCH]["baseline_revision_change"]["current"]["value"] == 9
            assert not actions[BENCH].get("followup")
        if case.get("changed_order"):
            assert "exercise_position" in actions[INCLINE]["followup_condition_changes"]
            assert not actions[INCLINE]["followup"].get("prior_higher_record")
        if case["id"] == "F02_level_below_record_high":
            assert all(actions[exercise]["followup"]["after"] == 8 for exercise in (BENCH, INCLINE))
            assert all(fact["in_period"]["max"] == 12 for fact in original_entry["descriptive_facts"]
                       if fact["exercise_id"] in (BENCH, INCLINE))
            for exercise in (BENCH, INCLINE):
                higher = actions[exercise]["followup"]["prior_higher_record"]
                source = before[higher["id"]]
                assert higher["revision"] == source["revision"]
                assert higher["date"] == source["date"] == "2026-11-16"
                assert higher["value"] == source["value"] == 12
                reading = observation_action_reading(actions[exercise])
                assert "仍低于 2026-11-16 原组的实际 12 次" in reading
                assert "不是恢复门槛或计划目标" in reading
                assert reading in current["markdown"]
        action_fields = ("id", "exercise_id", "exercise", "series_id", "condition_key", "set_position", "baseline",
                         "status", "plan_status", "plan_condition_changes", "prior_observation", "followup",
                         "baseline_revision_change", "followup_condition_changes", "conditions", "updates")
        result["actions"] = [{key: action[key] for key in action_fields if key in action} for action in actions.values()]
        result["originals_before"] = list(before.values())
        result["originals_after"] = list(after.values())
        result["new_actual_ids"] = sorted(after.keys() - before.keys())
        result["revised_actual_ids"] = sorted(identity for identity in before.keys() & after.keys()
                                              if before[identity]["revision"] != after[identity]["revision"])
        result["current_report"] = {**report_identity(current), "markdown_sha256": sha256(current_bytes)}
        reopened = load_report(repo, original["report_id"])["markdown"].encode()
        reopened_current = load_report(repo, current["report_id"])["markdown"].encode()
        assert reopened == original_bytes and reopened_current == current_bytes
        assert original_entry.get("audit", {}).get("model_calls", 0) == current_entry.get("audit", {}).get("model_calls", 0) == 0
        result.update(original_report_reopened_byte_identical=True, current_report_reopened_byte_identical=True,
                      original_reopened_sha256=sha256(reopened), current_reopened_sha256=sha256(reopened_current),
                      finished_at=stamp(), software_assertions_pass=True)
    write_json(folder / "receipt.json", result)
    return {key: result[key] for key in ("id", "title", "software_assertions_pass", "model_calls",
                                       "original_report_reopened_byte_identical", "current_report_reopened_byte_identical")}


def run(output):
    if output.exists():
        raise FileExistsError("Use a fresh output directory; follow-up evidence cannot be overwritten")
    output.mkdir(parents=True)
    script = Path(__file__)
    receipt = {"synthetic_only": True, "identity": "actual_fact_report_followups_not_model_generation",
               "started_at": stamp(), "code_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
               "source_tree_sha256_before": source_tree_digest(), "runner_sha256_before": sha256(script.read_bytes()),
               "model_calls": 0, "network_attempts": 0, "transport_guard": "raise_before_outbound",
               "cases": [], "independent_semantic_review": "pending", "acceptance_complete": False}
    write_json(output / "receipt.json", receipt)

    def no_model(*args, **kwargs):
        receipt["model_calls"] += 1
        raise AssertionError("Model transport forbidden for fact-only follow-up evidence")

    def no_network(*args, **kwargs):
        receipt["network_attempts"] += 1
        raise AssertionError("Network forbidden for synthetic fact-only evidence")

    try:
        with patch("healthzip.ai.muscle_judgment._send", no_model), patch("socket.socket.connect", no_network), \
                patch("socket.socket.connect_ex", no_network):
            for case in CASES:
                result = generate_case(output / case["id"], case)
                receipt["cases"].append(result)
                write_json(output / "receipt.json", receipt)
                print(json.dumps(result, ensure_ascii=False), flush=True)
        receipt["source_tree_sha256_after"] = source_tree_digest()
        receipt["runner_sha256_after"] = sha256(script.read_bytes())
        receipt["source_tree_unchanged_during_run"] = receipt["source_tree_sha256_before"] == receipt["source_tree_sha256_after"]
        receipt["runner_unchanged_during_run"] = receipt["runner_sha256_before"] == receipt["runner_sha256_after"]
        assert receipt["source_tree_unchanged_during_run"] and receipt["runner_unchanged_during_run"]
        assert receipt["model_calls"] == receipt["network_attempts"] == 0
        receipt["software_assertions_pass"] = True
    except Exception as exc:
        receipt.update(software_assertions_pass=False, error_type=type(exc).__name__, error=str(exc))
        raise
    finally:
        receipt["finished_at"] = stamp()
        write_json(output / "receipt.json", receipt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.output)


if __name__ == "__main__":
    main()
