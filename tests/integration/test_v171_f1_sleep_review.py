"""Trace report sleep comparisons to exact trained groups and visible source versions."""
from contextlib import closing
from copy import deepcopy
from datetime import datetime

import pytest

from healthzip.analytics.training_associations import build_body_training_associations
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_catalog import trajectory_detail
from healthzip.workflows.report_objects import read_multi_period
from tests.f1_sleep_review_fixture import CUTOFF, issue_f1_reports, seed_f1_sleep
from tests.sleep_strength_fixture import import_sleep


def details(repo, report):
    frozen = read_multi_period(repo, report)
    longitudinal = frozen["training_longitudinal_profile"]
    fact = next(item for item in longitudinal["body_training_associations"] if item["relationship_id"] == "sleep_before_strength")
    explanation = next(item for item in longitudinal["competing_explanations"] if item["candidate_id"] == "sleep_before_strength")
    return frozen, longitudinal, fact, explanation


def test_signed_periods_pair_stable_work_groups_and_identify_both_counterexample_endpoints(tmp_path):
    with closing(Repository(tmp_path / "synthetic.sqlite3")) as repo:
        originals = seed_f1_sleep(repo)
        for report in issue_f1_reports(repo, tmp_path / "knowledge").values():
            frozen, longitudinal, fact, explanation = details(repo, report)
            stream, = fact["series"]
            assert fact["coverage"]["candidate_outcomes"] == fact["coverage"]["distinct_paired_outcomes"] == 3
            assert fact["coverage"]["distinct_paired_exposure_facts"] == 3
            assert stream["distinct_outcomes"] == 3
            sleep_group, = frozen["sleep_strength"]["value"]["groups"]
            chart, = frozen["strength"]
            assert chart["unit"] == "次" and sleep_group["paired_session_count"] == 3
            for pair, original in zip(stream["pairs"], originals, strict=True):
                outcome, sleep = pair["outcome"], pair["exposure"]
                expected = original["set_uuid"]
                assert outcome["record_id"] == expected and str(outcome["source_record_id"]) != expected
                assert (outcome["source_record_id"], outcome["revision"], outcome["value"], outcome["rir"]) == (
                    original["source_record_id"], original["revision"], original["reps"], 2)
                assert outcome["source_event_id"] and sleep["source_revisions"]
                assert sleep["value"] == original["sleep_minutes"] and pair["available_before_outcome"] is True
                stored, = trajectory_detail(repo, report["report_id"], chart["series_id"], record_ref=expected)["items"]
                assert stored["record_ref"] == expected and stored["row"]["revision"] == original["revision"]
                assert stored["row"]["session_id"] == original["session_id"] and stored["row"]["reps"] == original["reps"]
            earlier, shorter, lowered = [item["set_uuid"] for item in originals]
            assert explanation["relevant_training_facts"] == [earlier, shorter, lowered]
            counter_by_record = {pair["outcome"]["record_id"]: pair for pair in explanation["contradictory_observations"]}
            assert set(counter_by_record) == {shorter, lowered}
            for row in counter_by_record.values():
                assert row["comparison_previous"]["outcome"]["record_id"] == earlier
            assert counter_by_record[shorter]["comparison_counterexample"] == "shorter_sleep_without_lower_performance"
            assert counter_by_record[lowered]["comparison_counterexample"] == "lower_performance_with_same_sleep_duration"
            assert not explanation["supporting_observations"] and explanation["evidence_level"] == "co_occurrence"
            assert not fact["inference_method"] and {"causality", "load_or_set_prescription"} <= set(fact["limitations"])
            performance, = longitudinal["action_performance_profiles"]
            outcome_series, = performance["outcome_series"]
            assert (outcome_series["normalized_load"], outcome_series["normalized_unit"]) == (60, "kg")
            lines = frozen["training_report_summary"]["explanations"]
            assert any("本期有 3 场" in line for line in lines)
            for flag, expected_value in (("次数未减少", "2026-11-18 睡眠 350 分钟，固定条件实际 10 次"),
                                         ("两次睡眠时长相同", "2026-11-19 睡眠 480 分钟，固定条件实际 8 次")):
                line, = [item for item in lines if flag in item]
                assert expected_value in line and "2026-11-17 睡眠 480 分钟，固定条件实际 10 次" in line
                assert "上次" not in line and line in report["markdown"]


@pytest.mark.parametrize("case", ["conflicts", "protocol", "late"])
def test_signed_periods_preserve_reference_exclusions_protocol_boundaries_and_late_version(tmp_path, case):
    with closing(Repository(tmp_path / "synthetic.sqlite3")) as repo:
        originals = seed_f1_sleep(repo, late_day=18 if case == "late" else None,
                                  other_protocol_day=18 if case == "protocol" else None,
                                  conflict_day=18 if case == "conflicts" else None)
        changing_ids = {item["set_uuid"] for item in originals if item["day"] == "2026-11-18"}
        old = issue_f1_reports(repo, tmp_path / "knowledge")
        for report in old.values():
            frozen, longitudinal, fact, explanation = details(repo, report)
            assert [pair["comparison_counterexample"] for pair in explanation["contradictory_observations"]] == [
                "lower_performance_with_same_sleep_duration"]
            if case == "conflicts":
                excluded = {row["record_id"] for row in longitudinal["exclusions"]["performance"]
                            if "multiple_prospective_references_for_exercise_session" in row["reason_codes"]}
                assert excluded == changing_ids and len(excluded) == 2
                assert fact["coverage"]["candidate_outcomes"] == fact["coverage"]["distinct_paired_outcomes"] == 2
            elif case == "protocol":
                assert fact["coverage"]["distinct_paired_outcomes"] == 3 and len(fact["series"]) == 2
                short, = [pair for s in fact["series"] for pair in s["pairs"] if pair["outcome"]["record_id"] in changing_ids]
                assert short["outcome"]["protocol"]["tempo"] == "altered-tempo" and not short["comparison_support"]
                assert not short.get("comparison_counterexample")
            else:
                assert fact["coverage"]["candidate_outcomes"] == 3 and fact["coverage"]["distinct_paired_outcomes"] == 2
                assert any(row["reason"] == "no_sleep_event_ended_in_pretraining_24_elapsed_hours" for row in fact["exclusions"])
                assert len(frozen["sleep_strength"]["value"]["groups"][0]["rows"]) == 2
        if case != "late":
            return
        import_sleep(repo, datetime.fromisoformat("2026-11-18T00:00:00+08:00"), 350,
                     available_at="2026-11-22T23:30:00+08:00")
        recent = issue_f1_reports(repo, tmp_path / "knowledge", "2026-11-22T23:45:00+08:00")
        for period, report in recent.items():
            _, _, fact, explanation = details(repo, report)
            assert fact["coverage"]["distinct_paired_outcomes"] == 3
            short, = [pair for pair in explanation["contradictory_observations"]
                      if pair["comparison_counterexample"] == "shorter_sleep_without_lower_performance"]
            assert short["available_before_outcome"] is False
            assert short["outcome"]["record_id"] in changing_ids and short["exposure"]["value"] == 350
            original = load_report(repo, old[period]["report_id"])
            assert original["markdown"].encode() == old[period]["markdown"].encode()
            _, _, previous_fact, _ = details(repo, original)
            assert not any(pair["outcome"]["record_id"] in changing_ids for series in previous_fact["series"]
                           for pair in series["pairs"])


@pytest.mark.parametrize(("change", "reason"), [
    ({"training_started_at": "2026-11-18T17:00:00+08:00"}, "sleep_episode_did_not_end_strictly_before_training"),
    ({"sleep_available_at": "2026-11-18T19:00:00+08:00"}, "sleep_exposure_visibility_does_not_match_cutoff"),
    ({"sleep_available_at": "2026-11-23T02:00:00+08:00", "known_before_training": False}, "sleep_exposure_visibility_does_not_match_cutoff"),
    ({"source_record_id": 999}, "sleep_work_set_revision_mismatch"),
    ({"revision": 999}, "sleep_work_set_revision_mismatch"),
    ({"record_refs": []}, "sleep_work_set_reference_missing"),
])
def test_sleep_reference_validation_reports_mismatched_original_provenance(tmp_path, change, reason):
    with closing(Repository(tmp_path / "synthetic.sqlite3")) as repo:
        seed_f1_sleep(repo)
        frozen, longitudinal, _, _ = details(repo, issue_f1_reports(repo, tmp_path / "knowledge")["week"])
        snapshot = deepcopy(frozen["sleep_strength"])
        snapshot["value"]["groups"][0]["rows"][1].update(change)
        action, = longitudinal["action_performance_profiles"]
        series, = action["outcome_series"]
        result = build_body_training_associations(repo, window_start="2026-11-16T00:00:00+08:00",
            window_end=CUTOFF, cutoff_time=CUTOFF, reference_observations=series["points"], sleep_strength=snapshot)
        fact = next(item for item in result["associations"] if item["relationship_id"] == "sleep_before_strength")
        assert fact["coverage"]["candidate_outcomes"] == 3 and fact["coverage"]["distinct_paired_outcomes"] == 2
        rejected, = [row for row in fact["exclusions"] if row.get("session_id") == 2]
        assert rejected["reason"] == reason
