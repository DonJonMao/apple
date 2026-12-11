"""Selected months retain half-open allocation and a separate visibility clock."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from healthzip.db.repository import Repository
from healthzip.science.contracts import instant
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from healthzip.workflows.calendar_facts import month_window
from healthzip.workflows.multi_period import calendar_windows
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_catalog import report_history_page
from tests.product_refresh_fixture import CONDITION, EXERCISE

ZONE = "Asia/Shanghai"
END = "2026-12-01T00:00:00+08:00"


def _training(repo, ended_at, *, available=None, reps=8):
    ended = datetime.fromisoformat(ended_at)
    recorded = available or ended_at
    service = TrainingService(repo)
    with patch("healthzip.training.service.timestamp", side_effect=lambda value=None: timestamp(value) if value else recorded):
        session = service.start_session("合成月边界", started_at=(ended - timedelta(minutes=15)).isoformat())
        action = service.add_exercise(session["id"], EXERCISE, CONDITION)
        actual = service.add_set(action["id"], {"completion_state": "completed", "set_type": "work",
            "load_value": 30, "load_unit": "kg", "reps": reps, "rir": 2,
            "started_at": (ended - timedelta(seconds=40)).isoformat(), "ended_at": ended_at})
        service.end_session(session["id"], ended_at=ended_at)
    return actual


def _report(repo, tmp_path, cutoff=END, **kwargs):
    return create_report(repo, {"cutoff_time": cutoff, "timezone": ZONE}, period="month",
        report_month="2026-11", display_count=2, knowledge_root=tmp_path / "missing",
        include_details=True, **kwargs)


def test_selected_complete_month_at_next_month_midnight_keeps_november(tmp_path):
    windows = calendar_windows(END, ZONE, "month", 2, report_month="2026-11")
    assert windows[-1]["start"] == "2026-11-01T00:00:00+08:00"
    assert windows[-1]["end"] == END
    assert windows[-1]["observed_end"] == END
    assert windows[-1]["complete"] is True
    with closing(Repository(tmp_path / "november.sqlite3")) as repo:
        TrainingService(repo).create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        _training(repo, "2026-11-25T18:00:00+08:00")
        report = _report(repo, tmp_path)
        assert report["report_month"] == "2026-11"
        assert instant(report["current"]["window_start"]) == instant("2026-11-01T00:00:00+08:00")
        assert instant(report["current"]["window_end"]) == instant(END)
        assert report["report_window"]["complete"] is True
        assert report["record_coverage"]["last_training_date"] == "2026-11-25"
        assert report["calendar_facts"]["periods"][-1]["training"]["actual_session_count"] == 1
        assert "2026-11" in report["markdown"]
        assert "资料可见截止" in report["markdown"]
        assert report_history_page(repo, date_from="2026-11-01", date_to="2026-11-30")["items"][0]["report_month"] == "2026-11"


def test_last_second_and_subsecond_included_but_next_midnight_excluded(tmp_path):
    with closing(Repository(tmp_path / "boundary.sqlite3")) as repo:
        TrainingService(repo).create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        last = _training(repo, "2026-11-30T23:59:59+08:00")
        micro = _training(repo, "2026-11-30T23:59:59.999999+08:00")
        following = _training(repo, END)
        report = _report(repo, tmp_path, cutoff="2026-12-02T00:00:00+08:00")
        current = report["calendar_facts"]["periods"][-1]["training"]
        assert set(current["work_set_ids"]) == {last["set_uuid"], micro["set_uuid"]}
        assert following["set_uuid"] not in {ref for series in report["multi_period"]["strength"]
                                            for point in series["points"] for ref in point["record_refs"]}
        assert report["multi_period"]["window"]["end"] == END
        assert report["cutoff_time"] == "2026-12-02T00:00:00+08:00"


def test_later_visible_november_record_only_enters_new_version(tmp_path):
    with closing(Repository(tmp_path / "late.sqlite3")) as repo:
        TrainingService(repo).create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        _training(repo, "2026-11-25T18:00:00+08:00")
        first = _report(repo, tmp_path)
        original_bytes = first["markdown"].encode()
        late = _training(repo, "2026-11-29T18:00:00+08:00", available="2026-12-02T09:00:00+08:00", reps=9)
        _training(repo, "2026-12-01T18:00:00+08:00")
        later = _report(repo, tmp_path, cutoff="2026-12-03T00:00:00+08:00")
        assert later["report_month"] == first["report_month"] == "2026-11"
        assert later["report_window"] == first["report_window"]
        assert later["record_coverage"]["last_training_date"] == "2026-11-29"
        refs = later["calendar_facts"]["periods"][-1]["training"]["work_set_ids"]
        assert late["set_uuid"] in refs and len(refs) == 2
        assert load_report(repo, first["report_id"], include_details=True) == first
        assert load_report(repo, first["report_id"])["markdown"].encode() == original_bytes
        replay = _report(repo, tmp_path)
        assert replay["record_coverage"] == first["record_coverage"]


def test_month_and_visibility_are_both_request_identity_inputs(tmp_path):
    with closing(Repository(tmp_path / "identity.sqlite3")) as repo:
        first = _report(repo, tmp_path, request_id="same-month-request")
        assert _report(repo, tmp_path, request_id="same-month-request") == first
        with pytest.raises(ValueError, match="reused_with_different_inputs"):
            create_report(repo, {"cutoff_time": END, "timezone": ZONE}, period="month", report_month="2026-10",
                          display_count=2, knowledge_root=tmp_path / "missing", request_id="same-month-request")
        with pytest.raises(ValueError, match="reused_with_different_inputs"):
            _report(repo, tmp_path, cutoff="2026-12-02T00:00:00+08:00", request_id="same-month-request")


def test_partial_month_remains_partial_and_invalid_months_rejected():
    cutoff = "2026-11-16T12:00:00+08:00"
    partial = month_window("2026-11", cutoff, ZONE)
    assert partial["observed_end"] == cutoff
    assert partial["complete"] is False
    assert partial["end"] == END
    for invalid in (True, "2026-1", "2026-13", "2026-11-01"):
        with pytest.raises(ValueError):
            month_window(invalid, cutoff, ZONE)
    with pytest.raises(ValueError, match="after_cutoff"):
        month_window("2026-12", cutoff, ZONE)
    with pytest.raises(ValueError, match="only_for_month"):
        calendar_windows(cutoff, ZONE, "week", report_month="2026-11")


def test_selected_month_preserves_calendar_zone_across_dst():
    windows = calendar_windows("2026-04-02T12:00:00-04:00", "America/New_York", "month", 2,
                               report_month="2026-03")
    assert windows[-1]["start"] == "2026-03-01T00:00:00-05:00"
    assert windows[-1]["end"] == "2026-04-01T00:00:00-04:00"
    assert windows[-1]["observed_end"] == windows[-1]["end"]
    assert windows[-1]["calendar_days"] == 31


def test_review_month_entry_passes_selected_month_to_formal_job(tmp_path, monkeypatch):
    from datetime import date

    from streamlit.testing.v1 import AppTest

    from healthzip.analytics import workspaces
    from healthzip.ui import report_jobs

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 11, 12, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(workspaces, "datetime", FixedClock)
    monkeypatch.chdir(tmp_path)
    database = tmp_path / "month-entry.sqlite3"
    Repository(database).close()
    captured = []

    def submit(database, **options):
        captured.append(options)
        return "period-report:" + "a" * 64

    monkeypatch.setattr(report_jobs, "submit_report", submit)
    monkeypatch.setattr(report_jobs, "poll_report", lambda *args, **kwargs: {"status": "expired"})
    script = ("from healthzip.db.repository import Repository\n"
        "from healthzip.ui.review_page import render_review\n"
        f"repo=Repository({str(database)!r})\n"
        "render_review(repo, timezone_name='Asia/Shanghai')\nrepo.close()\n")
    app = AppTest.from_string(script).run(timeout=30)
    app.radio(key="review_period").set_value("本月").run(timeout=30)
    app.date_input(key="review_report_month").set_value(date(2026, 11, 20)).run(timeout=30)
    assert not app.exception
    app.button(key="generate_period_report").click().run(timeout=30)
    assert not app.exception
    assert captured[-1]["report_month"] == "2026-11"
    assert captured[-1]["plan_session_id"] is None
    assert instant(captured[-1]["cutoff_time"]) > instant(END)
