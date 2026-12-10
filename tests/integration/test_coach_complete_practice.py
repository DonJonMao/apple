"""Complete recorded inputs must change the report's practical follow-up."""

from contextlib import closing
from copy import deepcopy

import pytest

from healthzip.db.repository import Repository
from healthzip.workflows.coach_practice import body_practice_context
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period, read_muscle_judgment
from tests.training.coach_complete_data_probe import CHEST, CUTOFF, VARIANTS, ZONE, seed


@pytest.fixture(scope="module")
def complete_reports(tmp_path_factory):
    root = tmp_path_factory.mktemp("complete-report-practice")
    results = {}
    for variant in VARIANTS:
        folder = root / variant
        seed(folder, variant)
        with closing(Repository(folder / "healthzip.sqlite3")) as repo:
            report = create_report(repo, {"cutoff_time": CUTOFF, "timezone": ZONE}, period="month",
                                   display_count=2, knowledge_root=folder / "absent")
            saved = load_report(repo, report["report_id"])
            assert saved["coach_summary"] == report["coach_summary"]
            entry = read_muscle_judgment(repo, report, CHEST)
            results[variant] = (saved["coach_summary"],
                                {row["fact_id"]: row for row in entry["body_observations"]},
                                read_multi_period(repo, report, fields=("body_deviations", "body_source_revisions")))
    return results


def test_same_complete_training_changes_followup_with_observed_body(complete_reports):
    expected = {"all-body-usual": ("measured_body_usual", "都在个人通常范围内"),
                "multiple-body-worse": ("body_and_fatigue", "安排休息"),
                "sleep-only-shorter": ("short_sleep", "给睡眠留出")}
    first = complete_reports["all-body-usual"][0]
    for variant, (kind, wording) in expected.items():
        summary, facts, _ = complete_reports[variant]
        assert summary["track_facts"] == first["track_facts"]
        assert summary["next_observation"] == first["next_observation"]
        assert all(row["comparison_status"] == "recorded_conditions_agree"
                   for row in summary["track_facts"].values())
        practice = summary["practice_reading"]
        assert practice["condition_to_check"] is None
        assert practice["body_context"]["kind"] == kind
        text = "\n".join(practice["lines"])
        assert wording in text and "180 秒" in text and "还能做 2 次" in text
        assert "记录不全" not in text and "照原计划练" not in text
        assert set(practice["body_context"]["fact_ids"]) <= facts.keys()
        assert practice["body_context"]["pair_ids"]
        assert practice["body_context"]["daily_fact_ids"]


def test_late_fatigue_does_not_drive_rest_advice(complete_reports):
    summary, facts, multi = deepcopy(complete_reports["multiple-body-worse"])
    for fact in facts.values():
        if fact["metric"] == "subjective_fatigue":
            for pair in fact["pairs"]:
                pair["timing"] = "late_record"
    context = body_practice_context(summary["next_observation"], summary["track_facts"], facts, multi)
    assert context is not None and context["kind"] != "body_and_fatigue"
    assert "subjective_fatigue" not in context["metrics"]
    assert "安排休息" not in context["statement"]


def test_wrong_original_revision_cannot_supply_body_advice(complete_reports):
    summary, facts, multi = deepcopy(complete_reports["multiple-body-worse"])
    for fact in facts.values():
        for pair in fact["pairs"]:
            pair["revision"] += 1
    assert body_practice_context(summary["next_observation"], summary["track_facts"], facts, multi) is None


def test_reference_from_another_sleep_revision_cannot_supply_sleep_advice(complete_reports):
    summary, facts, multi = deepcopy(complete_reports["sleep-only-shorter"])
    for day in multi["body_deviations"]["daily_facts"].values():
        if day["metric"] == "sleep_stage":
            for record in day["records"]:
                record["revision"] += 1
    context = body_practice_context(summary["next_observation"], summary["track_facts"], facts, multi)
    assert context is None


def test_changed_sleep_value_without_changed_identity_does_not_supply_sleep_advice(complete_reports):
    summary, facts, multi = deepcopy(complete_reports["sleep-only-shorter"])
    for day in multi["body_deviations"]["daily_facts"].values():
        if day["metric"] == "sleep_stage":
            day["value"] += 1
    assert body_practice_context(summary["next_observation"], summary["track_facts"], facts, multi) is None
