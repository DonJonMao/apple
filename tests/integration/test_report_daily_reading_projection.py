"""Frozen daily reading stays small and resolves every original measurement."""
import json
from contextlib import closing
from copy import deepcopy

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.ui.review_page import (
    body_point_coverage_label,
    body_point_records_label,
    frozen_body_point_details,
)
from healthzip.workflows.multi_period import build_multi_period
from healthzip.workflows.period_report import REPORT_VERSION, create_report, load_report
from healthzip.workflows.report_objects import (
    DAILY_PROJECTION,
    PUBLICATION_PROJECTION,
    audit_bundle,
    compact_multi_period,
    read_multi_period,
    reconstruct_report,
)
from tests.integration.test_multi_period_boundaries import revision
from tests.product_repair_body_fixture import CUTOFF, NIGHT_METRICS, condition_records

FIELDS = {"cutoff_time": CUTOFF, "timezone": "Asia/Shanghai"}


def heart_records(repo):
    for identity, day, hour, value in ((1, 28, 8, 60), (2, 28, 9, 90), (3, 28, 10, 120),
                                     (4, 29, 8, 70), (5, 29, 9, 110)):
        revision(repo, identity, "heart_rate_bpm", value, f"2026-11-{day}T{hour:02d}:00:00+08:00")
    repo.conn.commit()


def test_daily_median_resolves_all_same_date_raw_values_and_full_reconstruction(tmp_path):
    with closing(Repository(tmp_path / "daily.sqlite3")) as repo:
        heart_records(repo)
        before = build_multi_period(repo, FIELDS, period="week", knowledge_root=tmp_path / "missing", with_calendar_facts=True)
        before.pop("calendar_facts")
        saved = deepcopy(before)
        preview = compact_multi_period(before)["body"][0]
        assert before == saved
        assert preview["point_projection"] == DAILY_PROJECTION
        assert [(p["date"], p["value"], p["n"], p["complete_day"]) for p in preview["points"]] == [
            ("2026-11-28", 90, 3, True), ("2026-11-29", 90, 2, False)]
        assert all(p["fact_id"] and "source_ids" not in p and "record_refs" not in p for p in preview["points"])
        selected = frozen_body_point_details(before, preview, 1)
        assert [p["value"] for p in selected["original_points"]] == [70, 110]
        assert [p["value"] for p in selected["observations"]] == [70, 110]
        assert selected["record_refs"] == ["health_sample:4", "health_sample:5"]
        report = create_report(repo, FIELDS, period="week", knowledge_root=tmp_path / "missing")
        assert report["version"] == REPORT_VERSION
        assert report["reading_view"]["version"] == "report-reading-view-12"
        summary = report["multi_period"]["observation_summary"]
        assert summary["period"] == "week" and summary["coverage"]["recorded_work_sets"] == 0
        assert "心率" in summary["brief"]["body"]
        full = load_report(repo, report["report_id"], include_details=True)
        assert full["multi_period"]["observation_summary"]["brief"] == summary["brief"]
        assert full["multi_period"]["focus"] == summary["brief"]["action"]
        saved.update(observation_summary=full["multi_period"]["observation_summary"], focus=summary["brief"]["action"])
        assert full["multi_period"] == saved
        assert reconstruct_report(json.loads(json.dumps(audit_bundle(repo, report["report_id"])))) == full
        repo.conn.execute("DELETE FROM source_revision")
        repo.conn.commit()
        assert load_report(repo, report["report_id"]) == report
        assert read_multi_period(repo, report) == saved


def test_legacy_raw_projection_keeps_original_index_and_saved_body(tmp_path):
    with closing(Repository(tmp_path / "legacy.sqlite3")) as repo:
        heart_records(repo)
        multi = build_multi_period(repo, FIELDS, period="week")
        source = multi["body"][0]
        legacy = {"series_id": source["series_id"], "points": [{"date": p["date"], "value": p["value"]} for p in source["points"]]}
        for version in ("joint-period-report-4.0.0", "joint-period-report-4.1.1"):
            TrainingService(repo)
            old = {"version": version, "period": "week", "reading_view": {"version": "report-reading-view-3", "multi_period": {"body": [legacy]}},
                "multi_period": {"body": [legacy]}}
            text = "历史冻结正文 原样 60→90→120"
            repo.conn.execute("INSERT INTO joint_period_report VALUES(?,?,?,?,?)", (version, "local", CUTOFF, json.dumps(old), text))
            repo.conn.commit()
            original = tuple(repo.one("SELECT payload_json,markdown FROM joint_period_report WHERE report_id=?", (version,)))
            loaded = load_report(repo, version)
            assert loaded == {**old, "markdown": text}
            selected = frozen_body_point_details(multi, loaded["multi_period"]["body"][0], 1)
            assert [p["value"] for p in selected["original_points"]] == [90]
            assert selected["point"]["date"] == "2026-11-28" and not selected["daily"]
            assert tuple(repo.one("SELECT payload_json,markdown FROM joint_period_report WHERE report_id=?", (version,))) == original


@pytest.mark.parametrize("metric", list(NIGHT_METRICS))
def test_night_metric_day_values_keep_conditions_all_observations_and_partial_days(tmp_path, metric):
    with closing(Repository(tmp_path / "night.sqlite3")) as repo:
        condition_records(repo, metrics=[metric])
        multi = build_multi_period(repo, FIELDS, period="week")
    original = deepcopy(multi)
    compact = compact_multi_period(multi)
    groups = [series for series in compact["body"] if series["metric"] == metric]
    assert len(groups) == 2
    for group in groups:
        expected = NIGHT_METRICS[metric][0 if group["measurement_condition"]["sleep_overlap"] else 1]
        assert [p["value"] for p in group["points"]] == [expected] * 3
        selected = frozen_body_point_details(multi, group, 1)
        count = 2 if group["measurement_condition"]["sleep_overlap"] else 1
        assert len(selected["observations"]) == count
        assert all(bool(obs["sleep_episode_ids"]) == group["measurement_condition"]["sleep_overlap"] for obs in selected["observations"])
        assert all("sleep_interval_match" in obs for obs in selected["observations"])
    rhr = next(series for series in compact["body"] if series["metric"] == "resting_heart_rate_bpm")
    assert [(p["value"], p["complete_day"]) for p in rhr["points"]] == [(60, True), (61, True), (99, False)]
    assert multi == original


def test_event_daily_count_and_estimate_publications_keep_their_own_units(tmp_path):
    with closing(Repository(tmp_path / "event-estimate.sqlite3")) as repo:
        for identity, day, hour in ((1, 28, 8), (2, 28, 9), (3, 29, 8)):
            row = revision(repo, identity, "high_hr_event", 1, f"2026-11-{day}T{hour:02d}:00:00+08:00", unit="category")
            row["category_value"] = "HKCategoryValueNotApplicable"
            repo.conn.execute("UPDATE source_revision SET payload_json=? WHERE record_id=?", (json.dumps(row), identity))
        for identity, hour in ((11, 8), (12, 9)):
            at = f"2026-11-29T{hour:02d}:00:00+08:00"
            revision(repo, identity, "six_minute_walk_m", 450, at, unit="m", metadata={"method": "passive_estimate",
                "algorithm_version": "synthetic", "published_at": at, "support_start": "2026-11-01T00:00:00+08:00",
                "support_end": "2026-11-28T00:00:00+08:00"})
        repo.conn.commit()
        multi = build_multi_period(repo, FIELDS, period="week")
    compact = compact_multi_period(multi)
    event = next(series for series in compact["body"] if series["metric"] == "high_hr_event")
    assert [(p["value"], p["n"], p["complete_day"]) for p in event["points"]] == [(2, 2, True), (1, 1, False)]
    assert len(frozen_body_point_details(multi, event, 0)["observations"]) == 2
    estimate = next(series for series in compact["body"] if series["metric"] == "six_minute_walk_m")
    full_estimate = next(series for series in multi["body"] if series["metric"] == "six_minute_walk_m")
    assert estimate["point_projection"] == PUBLICATION_PROJECTION
    assert len(estimate["points"]) == 2 and estimate["points"][0]["date"] == estimate["points"][1]["date"]
    assert [p["estimate_support"] for p in estimate["points"]] == [p["estimate_support"] for p in full_estimate["points"]]
    assert all(p["complete_day"] is None and p["published_at"] for p in estimate["points"])
    assert frozen_body_point_details(multi, estimate, 1)["record_refs"] == ["health_sample:12"]


def test_strength_actual_session_points_are_not_aggregated(tmp_path):
    from tests.product_refresh_fixture import make_trajectory
    path = tmp_path / "strength.sqlite3"
    fields = make_trajectory(path, period="month")
    with closing(Repository(path)) as repo:
        multi = build_multi_period(repo, fields, period="month")
    reading = compact_multi_period(multi)
    for original, preview in zip(multi["strength"], reading["strength"]):
        assert [(p["date"], p["value"], p["session_id"], p["rir"]) for p in preview["points"]] == [
            (p["date"], p["value"], p["session_id"], p["rir"]) for p in original["points"]]
        assert "point_projection" not in preview


def test_unknown_legacy_day_marker_remains_unknown():
    point = {"date": "2026-11-28", "value": 60, "record_refs": ["health_sample:1"]}
    multi = {"body": [{"series_id": "old", "kind": "samples", "points": [point]}]}
    detail = frozen_body_point_details(multi, {"series_id": "old", "points": [point]}, 0)
    assert "未单列" in body_point_coverage_label(detail)
    assert "部分日" not in body_point_coverage_label(detail)
    assert "0 条" not in body_point_records_label(detail)


def test_source_estimate_marker_never_becomes_completed_day_comparison():
    point = {"date": "2026-11-28", "value": 450, "complete_day": True,
        "estimate_support": {"start": "2026-11-01", "end": "2026-11-27"}, "record_refs": ["health_sample:1"]}
    multi = {"body": [{"series_id": "estimate", "kind": "estimate", "points": [point]}]}
    detail = frozen_body_point_details(multi, {"series_id": "estimate", "points": [point]}, 0)
    assert detail["kind"] == "estimate"
    assert "来源发布点" in body_point_coverage_label(detail)
    assert "不等同新增独立测量" in body_point_coverage_label(detail)
    assert "完整日" not in body_point_coverage_label(detail)


def test_sleep_episode_without_observations_keeps_real_event_and_references():
    episode = {"episode_id": "observed-sleep:test", "source_record_ids": ["health_sample:7"],
        "value": 420, "unit": "min", "event_start": "2026-11-27T23:00:00+08:00", "event_end": "2026-11-28T06:00:00+08:00"}
    point = {"date": "2026-11-28", "value": 420, "n": 1, "episodes": [episode], "record_refs": ["health_sample:7"]}
    multi = {"body": [{"series_id": "sleep", "kind": "sleep", "points": [point]}]}
    detail = frozen_body_point_details(multi, {"series_id": "sleep", "points": [point]}, 0)
    assert detail["kind"] == "sleep" and detail["observations"] == [episode]
    assert detail["record_refs"] == ["health_sample:7"] and detail["original_points"][0]["episodes"] == [episode]
    assert "1 条原观测或记录事件" in body_point_records_label(detail)
