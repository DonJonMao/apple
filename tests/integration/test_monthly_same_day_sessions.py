"""The signed month preserves changes between actual sessions on one day."""
from contextlib import closing

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period, read_muscle_judgment
from tests.monthly_report_v3_fixture import _actual_session
from tests.muscle_judgment_fixture import BENCH, CHEST, EQUIPMENT, training_clock


def test_formal_month_retains_intraday_reversal_without_inflating_training_days(tmp_path):
    with closing(Repository(tmp_path / "intraday.db")) as repo:
        equipment, kind, *_ = EQUIPMENT[BENCH]
        with training_clock("2026-10-01T00:00:00+08:00"):
            TrainingService(repo).create_equipment(equipment, kind, equipment_id=equipment)
        for day, hour, value, suffix in (("2026-11-01", 8, 8, "-morning"),
                                        ("2026-11-01", 18, 12, "-evening"),
                                        ("2026-11-02", 8, 8, "-morning")):
            _actual_session(repo, day, {BENCH: value}, (BENCH,),
                started_at=f"{day}T{hour:02}:00:00+08:00", event_suffix=suffix)
        analysis = {"cutoff_time": "2026-12-01T00:00:00+08:00", "timezone": "Asia/Shanghai"}
        report = create_report(repo, analysis, period="month", report_month="2026-11",
                               knowledge_root=tmp_path / "no-knowledge")
        entry = read_muscle_judgment(repo, report, CHEST)
        fact, = entry["descriptive_facts"]
        assert fact["in_period"]["pattern"] == "fluctuating"
        assert [pair["delta"] for pair in fact["in_period"]["transitions"]] == [4, -4]
        assert fact["in_period"]["sessions"] == 3
        assert fact["in_period"]["dates"] == ["2026-11-01", "2026-11-02"]
        summary = report["multi_period"]["observation_summary"]
        assert summary["coverage"] == {"sessions": 3, "recorded_work_sets": 3, "distinct_main_sleep_nights": 0}
        assert report["record_coverage"]["training_dates"] == ["2026-11-01", "2026-11-02"]
        assert "月内有升有降" in summary["targets"][0]["findings"][0]
        assert "分步减少" not in summary["targets"][0]["findings"][0]
        original = report["markdown"].encode()
        _actual_session(repo, "2026-11-03", {BENCH: 9}, (BENCH,), event_suffix="-new-actual")
        reopened = create_report(repo, analysis, period="month", report_month="2026-11",
                                 knowledge_root=tmp_path / "no-knowledge")
        assert reopened == report and reopened["markdown"].encode() == original
        later = create_report(repo, analysis, period="month", report_month="2026-11",
                              mode="retrospective", knowledge_root=tmp_path / "no-knowledge")
        assert later["report_id"] != report["report_id"] and later["archive_kind"] == "custom"
        details = read_multi_period(repo, later, fields=("observation_summary",))
        assert len(details["observation_summary"]["records"]) == 4
        assert load_report(repo, report["report_id"])["markdown"].encode() == original
