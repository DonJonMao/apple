from contextlib import closing
from datetime import datetime
from unittest.mock import patch

import pytest

from healthzip.db.repository import Repository
from healthzip.ui import report_jobs
from healthzip.workflows.multi_period import calendar_windows
from healthzip.workflows.report_objects import read_multi_period
from tests.integration.test_monthly_reader_routes import wait_for_report
from tests.weekly_fixture import END, ZONE, seed_week
from tools.weekly_replay import issue, probe


def test_dst_and_explicit_monday():
    args = ("2026-03-08T18:00:00-04:00", "America/New_York", "week")
    prev, this = calendar_windows(*args, 2)
    assert this["start"] == "2026-03-02T00:00:00-05:00"
    assert prev["fair_end"] == "2026-03-01T18:00:00-05:00"
    prior = calendar_windows(*args, 2, week_start="2026-02-23")[-1]
    assert prior["complete"] and prior["observed_end"] == prior["end"] == this["start"]
    for invalid in ("2026-02-24", "2026-03-09", "", "20260302"):
        with pytest.raises(ValueError):
            calendar_windows(*args, week_start=invalid)


def test_sunday_does_not_leak_into_monday(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    database = tmp_path / "week.db"
    opts = dict(timezone_name=ZONE, period="week", context_id=None, display_count=4)
    key = report_jobs.submit_report(database, **opts, cutoff_time=END, revision={})
    assert wait_for_report(database, key, None)["status"] == "ready"
    with patch("healthzip.analytics.workspaces.datetime") as clock:
        clock.now.return_value = datetime.fromisoformat("2026-11-30T08:00:00+08:00")
        assert not report_jobs.recent_report_job(database, **opts)
    opts["week_start"] = "2026-11-23"
    assert report_jobs.recent_report_job(database, **opts)["key"] == key
    report_jobs._OWNERS.pop(key)
    for changes in ({}, {"display_count": 8}, {"week_start": "2026-11-16"}, {"context_id": "other"},
                    {"plan_session_id": "other"}, {"timezone_name": "UTC"}):
        scope = report_jobs.request_scope(**{**opts, **changes})
        state = report_jobs.poll_report(key, database=database, request_scope=scope)
        assert state["status"] == ("expired" if changes else "ready")
    assert report_jobs.poll_report(key, database=database, judgment_authority="other")["status"] == "expired"


@pytest.mark.parametrize("case", ["week", "month", "order", "load", "copy"])
def test_earlier_signature_invalidates_cache_and_continuation(tmp_path, case):
    with closing(Repository(tmp_path / "cache.db")) as repo:
        result = probe(repo, case)
        assert result["same"] and result["cold"]
        assert result["refused"] == ("" if case == "copy" else "preceding_fact_report_snapshot_mismatch")
        if case in ("week", "month"):
            assert sum(status == "observed_fall" for _, _, status in result["cold"]) == 2


@pytest.mark.parametrize("case,median", [("W01", 12), ("W02", 11)])
def test_three_weekly_comparisons(tmp_path, case, median):
    with closing(Repository(tmp_path / "data.db")) as repo:
        analysis = seed_week(repo, case)
        for count in (2, 8, 52):
            result = issue(repo, analysis, display_count=count)
            summary = read_multi_period(repo, result, fields=("observation_summary",))["observation_summary"]
            assert summary["coverage"] == {"sessions": 1, "recorded_work_sets": 3, "distinct_main_sleep_nights": 1}
            first = summary["brief"]
            assert "少 2 次" in first["finding"] and "夹胸" in first["finding"]
            assert "21 日" in first["finding"] and "25 日" in first["finding"]
            assert "睡" in first["body"] and "上斜" in first["action"] and "平板" in first["action"]
            assert "本月" not in str(first)
            assert all(line in result["markdown"] for line in first.values())
            assert f"中位数 {median} 次" in result["markdown"]
            assert summary["actions"][0]["baseline"]["date"] == "2026-11-25"
            evidence = next(e for e in summary["evidence"] if e["role"] == "body")
            points = {p["id"]: p for p in summary["records"]}
            assert {points[k]["date"] for k in evidence["refs"]} == {"2026-11-21", "2026-11-25"}
            assert all(points[k]["revision"] for k in evidence["refs"])


def test_monthly_target_title_signed(tmp_path):
    with closing(Repository(tmp_path / "data.db")) as repo:
        result = issue(repo, seed_week(repo), "month")
        summary = result["multi_period"]["observation_summary"]
        assert "2 项先升后回落" in summary["brief"]["finding"]
        assert "1 项持平" in summary["brief"]["finding"]


def test_week_history_is_not_mislabeled_as_month():
    from healthzip.ui.review_page import report_history_labels

    row = {"period": "week", "report_date": "2026-11-23", "report_id": "a" * 64, "created_at": END,
           "history": {"completed_judgments": 0, "cutoff_time": END}}
    label = report_history_labels([row], ZONE)[row["report_id"]]
    assert "2026-11-23 周报" in label and "本周暂无" in label and "月报" not in label
