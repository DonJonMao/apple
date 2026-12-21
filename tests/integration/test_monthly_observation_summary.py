"""The full report path binds changes, body evidence and independent actions."""
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_muscle_judgment
from tests.monthly_report_v3_fixture import append_monthly_v3_followup, seed_monthly_v3
from tests.muscle_judgment_fixture import BENCH, INCLINE, report_clock


def generate(repo, seeded, **kwargs):
    with report_clock(seeded["analysis"]["cutoff_time"]):
        return create_report(repo, seeded["analysis"], period="month", report_month="2026-11",
                             knowledge_root=repo.path.parent / "no-knowledge", **kwargs)


def test_complete_month_summarizes_two_pushes_and_uses_two_october_references(tmp_path):
    with closing(Repository(tmp_path / "core.db")) as repo:
        seeded = seed_monthly_v3(repo)
        report = generate(repo, seeded)
        summary = report["multi_period"]["observation_summary"]
        entry, = report["muscle_judgments"]
        entry = read_muscle_judgment(repo, report, entry["target_id"])
        assert summary["coverage"] == {"sessions": 6, "recorded_work_sets": 18, "distinct_main_sleep_nights": 6}
        assert {a["exercise_id"] for a in summary["actions"]} == {BENCH, INCLINE}
        assert all(a["plan"]["session_id"] == seeded["plan_session_id"] for a in summary["actions"])
        facts = {f["exercise_id"]: f for f in entry["descriptive_facts"]}
        for key in (BENCH, INCLINE):
            assert facts[key]["in_period"]["median"] == 9.5
            assert facts[key]["in_period"]["trailing_decreases"] == 2
            assert facts[key]["reference"]["records"] == 2
            assert facts[key]["reference"]["median"] == 8
        assert "历史 2 条参照" in report["markdown"]
        assert "每只20 kg" in report["markdown"]
        assert "增至 12" not in "\n".join(summary["body"])
        assert "2026-11-21" in "\n".join(summary["body"])
        assert "这里估计条件关联" not in report["markdown"]
        assert "近 8 周探索性关联；尚无同条件配对日" not in report["markdown"]
        assert report["markdown"] == load_report(repo, report["report_id"])["markdown"]


def test_non_sleep_observations_change_explanation_without_changing_training(tmp_path):
    results = {}
    for case in ("M07", "M08", "M09"):
        with closing(Repository(tmp_path / (case + ".db"))) as repo:
            seeded = seed_monthly_v3(repo, case)
            report = generate(repo, seeded)
            results[case] = report["multi_period"]["observation_summary"]
            if case == "M08":
                entry = read_muscle_judgment(repo, report, report["muscle_judgments"][0]["target_id"])
                references = list(entry["body_reference_facts"].values())
                assert references and any(r["days"] >= 28 and r["median"] is not None for r in references)
    assert results["M07"]["targets"] == results["M08"]["targets"] == results["M09"]["targets"]
    assert "没有可用的练前身体配对" in "\n".join(results["M07"]["body"])
    assert "共同出现" in "\n".join(results["M08"]["body"])
    assert "限制了" in "\n".join(results["M09"]["body"])
    assert {a["exercise_id"] for a in results["M08"]["actions"]} == {BENCH, INCLINE}


def test_no_plan_does_not_relabel_historical_values_as_current_targets(tmp_path):
    with closing(Repository(tmp_path / "no-plan.db")) as repo:
        seeded = seed_monthly_v3(repo, with_plan=False)
        report = generate(repo, seeded)
        assert all(a["plan"] is None for a in report["multi_period"]["observation_summary"]["actions"])
        assert "未选择适用的当前计划" in report["markdown"]


def test_model_unavailable_still_updates_only_the_action_with_a_new_actual(tmp_path):
    with closing(Repository(tmp_path / "followup.db")) as repo:
        seeded = seed_monthly_v3(repo, with_plan=False)
        original = generate(repo, seeded)
        old_markdown = original["markdown"]
        append_monthly_v3_followup(repo, bench=10)
        later = {**seeded, "analysis": {**seeded["analysis"], "cutoff_time": "2026-12-03T00:00:00+08:00"}}
        report = create_report(repo, later["analysis"], period="month", report_month="2026-12",
                               knowledge_root=tmp_path / "no-knowledge")
        actions = {a["exercise_id"]: a for a in report["multi_period"]["observation_summary"]["actions"]}
        assert actions[BENCH]["status"] == "observed_rise"
        assert actions[BENCH]["followup"]["before"] == 8
        assert actions[BENCH]["followup"]["after"] == 10
        assert actions[INCLINE]["status"] == "awaiting_observation"
        assert actions[INCLINE]["baseline"]["date"] == "2026-11-25"
        assert old_markdown == load_report(repo, original["report_id"])["markdown"]


def test_level_followup_names_the_compatible_prior_higher_original_without_a_recovery_target(tmp_path):
    from healthzip.workflows.report_reading import observation_action_reading

    with closing(Repository(tmp_path / "level-below-prior-high.db")) as repo:
        seeded = seed_monthly_v3(repo)
        original = generate(repo, {**seeded, "analysis": {**seeded["analysis"], "selection_context": {}}})
        original_bytes = original["markdown"].encode()
        original_entry = read_muscle_judgment(repo, original, original["muscle_judgments"][0]["target_id"])
        originals = {p["id"]: p for fact in original_entry["descriptive_facts"] for p in fact["points"]}
        append_monthly_v3_followup(repo, bench=8, incline=8)
        analysis = {**seeded["analysis"], "cutoff_time": "2026-12-03T00:00:00+08:00"}
        later = create_report(repo, analysis, period="month", report_month="2026-12",
                              knowledge_root=tmp_path / "no-knowledge")
        actions = {a["exercise_id"]: a for a in later["multi_period"]["observation_summary"]["actions"]}
        for exercise in (BENCH, INCLINE):
            action = actions[exercise]
            assert action["status"] == "observed_level"
            assert action["followup"]["before"] == action["followup"]["after"] == 8
            higher = action["followup"]["prior_higher_record"]
            source = originals[higher["id"]]
            assert higher["revision"] == source["revision"]
            assert higher["date"] == source["date"] == "2026-11-16"
            assert higher["value"] == source["value"] == 12
            assert action["prior_observation"]["source_id"] == original["report_id"]
            reading = observation_action_reading(action)
            assert "仍低于 2026-11-16 原组的实际 12 次" in reading
            assert "不是恢复门槛或计划目标" in reading
            assert reading in later["markdown"]
        assert load_report(repo, original["report_id"])["markdown"].encode() == original_bytes
        assert load_report(repo, later["report_id"])["markdown"] == later["markdown"]


def test_later_explanation_request_reopens_the_immutable_original(tmp_path):
    with closing(Repository(tmp_path / "versions.db")) as repo:
        seeded = seed_monthly_v3(repo, with_plan=False)
        original = generate(repo, seeded, request_id="facts")
        later = generate(repo, seeded, request_id="later", preceding_fact_report_id=original["report_id"])
        assert original == later
        assert repo.one("SELECT count(*) FROM joint_period_report")[0] == 1
        assert repo.one("SELECT report_id FROM month_request")[0] == original["report_id"]
        assert load_report(repo, original["report_id"])["markdown"] == original["markdown"]
        with pytest.raises(ValueError, match="preceding_fact_report_scope_mismatch"):
            create_report(repo, {**seeded["analysis"], "cutoff_time": "2026-12-02T00:00:00+08:00"},
                          period="month", report_month="2026-11", preceding_fact_report_id=original["report_id"])


def test_restoring_order_records_new_conditions_without_claiming_same_condition_recovery(tmp_path):
    with closing(Repository(tmp_path / "order-followup.db")) as repo:
        seeded = seed_monthly_v3(repo, "M06", with_plan=False)
        original = generate(repo, seeded)
        append_monthly_v3_followup(repo, bench=9, incline=10)
        analysis = {**seeded["analysis"], "cutoff_time": "2026-12-03T00:00:00+08:00"}
        later = create_report(repo, analysis, period="month", report_month="2026-12", knowledge_root=tmp_path / "no-knowledge")
        action, = [a for a in later["multi_period"]["observation_summary"]["actions"] if a["exercise_id"] == INCLINE]
        assert action["status"] == "observed_under_changed_conditions"
        assert "exercise_position" in action["followup_condition_changes"]
        assert action["followup"]["before"] == 8 and action["followup"]["after"] == 10
        assert "不直接更新原条件走势" in later["markdown"]
        assert load_report(repo, original["report_id"])["markdown"] == original["markdown"]
