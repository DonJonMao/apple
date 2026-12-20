"""Counterexamples test conclusions against independent recorded trajectories."""
from contextlib import closing
from datetime import datetime, timedelta

import pytest

from healthzip.db.repository import Repository
from healthzip.workflows.multi_period import build_multi_period, calendar_windows
from tests.product_refresh_fixture import (
    CONDITION,
    TRAJECTORIES,
    health_point,
    make_trajectory,
    training_session,
)
from tests.synthetic_arrival import fixture_sql


def facts(path, fields, period="week", count=None):
    with closing(Repository(path)) as repo:
        return build_multi_period(repo, fields, period=period, display_count=count)


@pytest.mark.parametrize("period", ["week", "month"])
def test_same_latest_delta_has_three_different_recorded_trajectories(tmp_path, period):
    codes = []
    for name, values in TRAJECTORIES.items():
        path = tmp_path / (name + ".sqlite3")
        fields = make_trajectory(path, values, period=period)
        result = facts(path, fields, period, count=8)
        first = next(s for s in result["strength"] if s["position"] == 1)
        assert first["comparison"]["current"] == 10
        assert first["comparison"]["previous"] == 11
        assert first["comparison"]["difference"] == -1
        assert first["record_count"] == (8 if period == "week" else 24)
        assert len(first["periods"][-1]["records"]) == (1 if period == "week" else 3)
        assert all(p["rir"] == 2 and float(p["recorded_load"]) == 30 for p in first["points"])
        assert "单边片重" in first["title"]
        assert all(p["date"] < result["window"]["reference_end"][:10]
            for p in first["points"] if p["record_id"] in first["comparison"]["reference"]["record_refs"])
        codes.append(first["trajectory"]["code"])
    assert codes == ["fluctuating", "rise_with_fluctuation", "falling"]


def test_body_same_rhr_difference_distinguishes_old_range_from_accumulating_rise(tmp_path):
    conclusions = []
    for name, values in (("range", [64, 64, 64, 64, 64, 64, 60, 64]),
                         ("rise", [52, 54, 56, 58, 60, 62, 60, 64])):
        path = tmp_path / (name + ".sqlite3")
        fields = make_trajectory(path, body_values=values)
        heart = next(s for s in facts(path, fields)["body"] if s["metric"] == "resting_heart_rate_bpm")
        assert heart["comparison"]["difference"] == 4
        conclusions.append(heart["trajectory"]["code"])
    assert conclusions == ["fluctuating", "rise_with_fluctuation"]


def test_reversal_keeps_both_predeclared_calendar_segments(tmp_path):
    path = tmp_path / "turn.sqlite3"
    fields = make_trajectory(path, [14, 13, 12, 11, 10, 11, 12, 13])
    first = next(s for s in facts(path, fields)["strength"] if s["position"] == 1)
    assert first["trajectory"]["code"] == "turning"
    assert [s["direction"] for s in first["trajectory"]["stages"]] == ["falling", "rising"]
    assert "分两段看" in first["summary"] and "逐次回落" in first["summary"] and "逐次抬升" in first["summary"]


@pytest.mark.parametrize("values", [[17, 16, 15, 14, 13, 12, 13, 14], [5, 6, 7, 8, 9, 10, 9, 8]])
def test_turn_away_from_midpoint_still_describes_both_actual_runs(tmp_path, values):
    path = tmp_path / "off-midpoint.sqlite3"
    fields = make_trajectory(path, values)
    first = next(s for s in facts(path, fields)["strength"] if s["position"] == 1)
    assert first["trajectory"]["code"] == "turning"
    assert [run["changes"] for run in first["trajectory"]["ordered_runs"]] == [5, 2]
    assert "分两段看" in first["summary"]


def test_low_frequency_missing_weeks_and_all_sets_stay_actual(tmp_path):
    path = tmp_path / "sparse.sqlite3"
    fields = make_trajectory(path, missing=(1, 2, 3, 4, 5))
    result = facts(path, fields)
    assert len(result["periods"]) == 8
    assert result["coverage"]["actual_completed_sessions"] == 3
    for group in result["strength"]:
        assert len(group["points"]) == 3
        assert sum(p["value"] is None for p in group["periods"]) == 5
        assert group["comparable_session_count"] == 3
    assert len(result["raw_training_records"]) == 9


def test_load_increase_lower_reps_stays_a_transition_not_decline(tmp_path):
    path = tmp_path / "load.sqlite3"
    fields = make_trajectory(path, [10, 10])
    with closing(Repository(path)) as repo:
        from healthzip.training.service import TrainingService
        at = datetime.fromisoformat(fields["cutoff_time"]) - timedelta(hours=2)
        training_session(TrainingService(repo), at, 8, load=32.5, extra_sets=False)
    result = facts(path, fields)
    transition = result["load_transitions"][-1]
    assert float(transition["before"]["recorded_load"]) == 30
    assert float(transition["after"]["recorded_load"]) == 32.5
    assert "不据次数下降宣布退步" in transition["summary"]
    assert len({s["load"] for s in result["strength"]}) == 2


def test_missing_rir_and_unknown_conditions_preserve_observations(tmp_path):
    path = tmp_path / "unknown.sqlite3"
    fields = make_trajectory(path, [10, 9])
    with closing(Repository(path)) as repo:
        from healthzip.training.service import TrainingService
        at = datetime.fromisoformat(fields["cutoff_time"]) - timedelta(hours=2)
        training_session(TrainingService(repo), at, 8, rir=None, condition={**CONDITION, "equipment_instance_id": None})
    groups = facts(path, fields)["strength"]
    unknown = [s for s in groups if not s["condition_known"]]
    assert unknown and all(s["points"] and s["comparable_session_count"] == 0 for s in unknown)
    assert all("未能唯一配对" in s["summary"] for s in unknown)


def test_month_is_from_underlying_days_and_single_low_session_is_not_month_level(tmp_path):
    path = tmp_path / "month.sqlite3"
    fields = make_trajectory(path, [10, 11, 12, 13, 14, 15], period="month")
    with closing(Repository(path)) as repo:
        from healthzip.training.service import TrainingService
        at = datetime.fromisoformat("2026-11-26T17:00:00+08:00")
        training_session(TrainingService(repo), at, 3, extra_sets=False)
        # 10 high-valued valid days vs one low-valued day, despite equal number
        # of weekly summaries. Monthly value must come from all eleven days.
        for index in range(11):
            day = datetime.fromisoformat("2026-11-01T08:00:00+08:00") + timedelta(days=index)
            health_point(repo, 1000 + index, day, 80 if index < 10 else 30, source="合成日等权")
        repo.conn.commit()
    result = facts(path, fields, "month")
    group = next(s for s in result["strength"] if s["position"] == 1)
    assert group["periods"][-1]["value"] == 15
    assert [p["value"] for p in group["periods"][-1]["records"]] == [15, 16, 15, 3]
    heart = next(s for s in result["body"] if s["source"] == "合成日等权")
    assert heart["periods"][-1]["value"] == 80
    assert len(heart["periods"][-1]["daily_points"]) == 11


def test_one_low_monthly_session_does_not_stand_for_the_whole_month(tmp_path):
    path = tmp_path / "one-low-month.sqlite3"
    fields = make_trajectory(path, [10, 11, 12, 13, 14], period="month")
    with closing(Repository(path)) as repo:
        from healthzip.training.service import TrainingService
        training_session(TrainingService(repo), datetime.fromisoformat("2026-12-15T17:00:00+08:00"), 4, extra_sets=False)
    result = facts(path, {**fields, "cutoff_time": "2026-12-29T23:00:00+08:00"}, "month")
    first = next(s for s in result["strength"] if s["position"] == 1)
    assert first["periods"][-1]["session_count"] == 1
    assert first["comparison"]["current"] == 4
    assert "本期只有 1 场可比训练" in first["summary"]
    assert "不能概括整期水平" in first["summary"]


def test_fifth_week_asof_and_frozen_report_do_not_gain_sixth_week(tmp_path):
    path = tmp_path / "asof.sqlite3"
    fields = make_trajectory(path, [5, 6, 7, 8, 9, 10, 11, 10])
    fifth_cutoff = "2026-11-08T23:00:00+08:00"
    fifth_fields = {**fields, "cutoff_time": fifth_cutoff}
    original = facts(path, fifth_fields)
    first = next(s for s in original["strength"] if s["position"] == 1)
    assert [p["value"] for p in first["points"]] == [5, 6, 7, 8, 9]
    with closing(Repository(path)) as repo:
        from healthzip.workflows.period_report import create_report
        frozen = create_report(repo, fifth_fields, period="week", knowledge_root=tmp_path / "missing")
    with closing(Repository(path)) as repo:
        from healthzip.training.service import TrainingService
        training_session(TrainingService(repo), datetime.fromisoformat("2026-12-06T17:00:00+08:00"), 4)
    assert facts(path, fifth_fields) == original
    with closing(Repository(path)) as repo:
        from healthzip.workflows.period_report import load_report
        assert load_report(repo, frozen["report_id"]) == frozen


def test_future_corrections_deletion_and_source_date_move_cannot_rewrite_asof(tmp_path):
    import json

    path = tmp_path / "revisions.sqlite3"
    fields = make_trajectory(path)
    old = facts(path, fields)
    with closing(Repository(path)) as repo:
        for rid, changes in ((1, {"normalized_value": 200}), (11, {"record_status": "deleted"}),
                             (21, {"end_utc": "2027-01-01T08:00:00+08:00", "start_utc": "2027-01-01T08:00:00+08:00"})):
            row = json.loads(repo.one("SELECT payload_json FROM source_revision WHERE record_id=?", (rid,))[0])
            fixture_sql(repo.conn, "INSERT INTO source_revision(table_name,record_id,available_at,payload_json,temporal_provenance) VALUES('health_sample',?,?,?,'synthetic_late_correction')",
                (rid, "2026-12-01T10:00:00+08:00", json.dumps({**row, **changes})))
        repo.conn.commit()
    assert facts(path, fields) == old
    later = facts(path, {**fields, "cutoff_time": "2026-12-02T23:00:00+08:00"})
    heart = next(s for s in later["body"] if s["metric"] == "resting_heart_rate_bpm")
    refs = {rid for p in heart["points"] for rid in p["record_refs"]}
    assert "health_sample:11" not in refs and "health_sample:21" not in refs


def test_partial_calendar_fair_counts_dst_and_month_lengths():
    windows = calendar_windows("2026-03-11T12:00:00-04:00", "America/New_York", "week")
    assert windows[-1]["fair_observable_days"] == windows[-2]["fair_observable_days"] == 3
    assert windows[-2]["fair_end"].startswith("2026-03-04T12:00:00-05:00")
    months = calendar_windows("2024-03-31T12:00:00+08:00", "Asia/Shanghai", "month")
    assert months[-2]["calendar_days"] == 29 and months[-1]["calendar_days"] == 31
    assert months[-2]["fair_observable_days"] == 29 and months[-1]["fair_observable_days"] == 31


def test_source_filter_applies_to_all_periods_and_default_window_counts(tmp_path):
    path = tmp_path / "sources.sqlite3"
    fields = make_trajectory(path)
    result = facts(path, {**fields, "source_filter": ["不存在的合成来源"]})
    assert result["body"] == []
    assert len(result["periods"]) == 8
    assert len(facts(path, fields, "month")["periods"]) == 6
