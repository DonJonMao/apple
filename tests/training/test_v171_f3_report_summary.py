"""Formal weekly reports must select the original trajectories used this period."""

from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from test_v171_phase1_governance import observation_condition

from healthzip.db.repository import Repository
from healthzip.training import service as training_service
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report
from healthzip.workflows.report_catalog import (
    report_finding_links,
    trajectory_detail,
    trajectory_page,
)
from healthzip.workflows.report_objects import read_multi_period
from healthzip.workflows.report_reading import build_training_report_summary
from tests.integration.test_v171_phase2_performance import BENCH, PROTOCOL

ZONE = "Asia/Shanghai"
CUTOFF = "2026-11-22T12:00:00+08:00"
OBSERVATIONS = ((3, 40, 8), (6, 40, 12), (17, 60, 10), (20, 60, 8))
NAME = "杠铃平板卧推"


def seed_report(workspace: Path, *, observations=OBSERVATIONS, periods=("week", "month")):
    path = workspace / ".local/healthzip.sqlite3"
    clock = datetime.fromisoformat("2026-11-02T09:00:00+08:00")

    def now(value=None):
        return timestamp(value) if value is not None else clock.isoformat()

    originals = {}
    with closing(Repository(path)) as repo, patch.object(training_service, "timestamp", now):
        service = TrainingService(repo)
        condition = {**observation_condition(service), "reference_protocol": PROTOCOL}
        for day, load, reps in observations:
            clock = datetime.fromisoformat(f"2026-11-{day:02d}T18:00:00+08:00")
            session = service.start_session()
            action = service.add_exercise(session["id"], BENCH, condition)
            draft = service.add_set(action["id"], {"completion_state": "draft", "reference_set": True})
            start = clock + timedelta(minutes=1)
            clock = start + timedelta(minutes=2)
            actual = service.edit_set(draft["set_uuid"], {
                "completion_state": "completed", "load_value": load, "load_unit": "kg",
                "reps": reps, "rir": 2, "quality_status": "acceptable", "pain_flag": False,
                "started_at": start.isoformat(), "ended_at": clock.isoformat(),
            }, base_revision=draft["revision"])
            originals[day] = {
                "record_ref": actual["set_uuid"], "session_id": session["id"],
                "revision": actual["revision"], "load": load, "value": reps,
            }
            service.end_session(session["id"], ended_at=clock.isoformat())
        reports = {
            period: create_report(repo, {"cutoff_time": CUTOFF, "timezone": ZONE},
                                  period=period, knowledge_root=workspace / ".local/knowledge")
            for period in periods
        }
    return path, reports, originals


def action_lines(summary):
    return [line for line in summary["training"] if line.startswith(NAME + " · 本期") and "原第" in line]


def assert_anchor(repo, report, line, original, day):
    link, = [row for row in report_finding_links(repo, report) if row["statement"] == line]
    assert link["date"] == f"2026-11-{day:02d}"
    assert link["session_id"] == original["session_id"]
    assert link["record_ref"] == original["record_ref"]
    series_id, = link["series_ids"]
    anchor = trajectory_detail(repo, report["report_id"], series_id, date=link["date"],
                               session_id=link["session_id"], record_ref=link["record_ref"])
    item, = anchor["items"]
    assert item["record_ref"] == original["record_ref"]
    assert item["row"]["load_value"] == str(original["load"])
    assert item["row"]["reps"] == original["value"]
    assert item["row"]["revision"] == original["revision"]


@pytest.mark.parametrize("reverse", [False, True])
def test_signed_summary_uses_current_groups_and_keeps_each_load_track(tmp_path, reverse):
    observations = OBSERVATIONS[::-1] if reverse else OBSERVATIONS
    path, reports, originals = seed_report(tmp_path, observations=observations)
    with closing(Repository(path)) as repo:
        report = reports["week"]
        full = read_multi_period(repo, report)
        summary = full["training_report_summary"]
        line, = action_lines(summary)
        assert "60 kg" in line and "10→8 次" in line and "观察值下降" in line
        assert "2026-11-17 至 2026-11-20" in line and line in report["markdown"]
        assert set(report["calendar_facts"]["periods"][-1]["training"]["work_set_ids"]) == {
            originals[17]["record_ref"], originals[20]["record_ref"]}
        assert_anchor(repo, report, line, originals[20], 20)
        reference, = [row for row in summary["findings"] if row["statement"] == line]
        assert reference["reference_group_ids"] == [originals[day]["record_ref"] for day in (17, 20)]
        historical, = [row for row in trajectory_page(repo, report["report_id"], query=NAME)["items"]
                       if "40 kg" in row["label"]]
        detail = trajectory_detail(repo, report["report_id"], historical["series_id"])
        assert [(row["record_ref"], row["row"]["reps"]) for row in detail["items"]] == [
            (originals[day]["record_ref"], originals[day]["value"]) for day in (3, 6)]

        month = reports["month"]
        month_details = read_multi_period(repo, month)
        frozen_summary = month_details["training_report_summary"]
        summaries = action_lines(frozen_summary)
        assert len(summaries) == 2 and all(text in month["markdown"] for text in summaries)
        for day, trajectory, direction in ((6, "8→12 次", "观察值上升"), (20, "10→8 次", "观察值下降")):
            match, = [text for text in summaries if trajectory in text]
            assert direction in match and f"{originals[day]['load']} kg" in match
            assert_anchor(repo, month, match, originals[day], day)
        profile = month_details["training_longitudinal_profile"]
        action, = profile["action_performance_profiles"]
        reordered = {**action, "outcome_series": [
            {**series, "points": series["points"][::-1]} for series in action["outcome_series"][::-1]]}
        rebuilt = build_training_report_summary(month["calendar_facts"], month_details["periods"],
            {**profile, "action_performance_profiles": [reordered]}, month_details["strength"][::-1])
        assert rebuilt["training"] == frozen_summary["training"]
        assert rebuilt["findings"] == frozen_summary["findings"]


def test_one_current_point_does_not_inherit_direction_from_other_load(tmp_path):
    prior_week = ((10, 40, 8), (12, 40, 12), (13, 60, 7), OBSERVATIONS[2])
    path, reports, originals = seed_report(tmp_path, observations=prior_week, periods=("week",))
    with closing(Repository(path)) as repo:
        report = reports["week"]
        line, = action_lines(read_multi_period(repo, report)["training_report_summary"])
        assert "60 kg" in line and "2026-11-17 10 次" in line
        assert "可比日期或场次不足" in line and "观察值上升" not in line and "40 kg" not in line
        assert_anchor(repo, report, line, originals[17], 17)
