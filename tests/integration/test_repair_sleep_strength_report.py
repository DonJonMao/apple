"""Normal imports, original Goal numbers, frozen reading and ordinary text."""
import json
from contextlib import closing
from datetime import datetime, timedelta

import pytest

from healthzip.db.repository import Repository
from healthzip.importers.incremental import import_json_payload
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period
from tests.repair_sleep_strength_fixture import GOAL_FLAT, GOAL_SIX, make_goal_fixture
from tests.synthetic_arrival import fixture_sql


def independent_reference(scenario):
    first = datetime.fromisoformat("2026-11-01T00:00:00+08:00")
    specials = {day: minutes for day, minutes, _ in scenario}
    history = {(first + timedelta(days=i)).date(): (specials.get((first + timedelta(days=i)).day,
        430 + (i + 28) % 5 * 10) if (first + timedelta(days=i)).month == 11 else 430 + (i + 28) % 5 * 10)
        for i in range(-28, 22)}
    result = []
    for day, _, _ in scenario:
        evaluated = first.replace(day=day).date()
        values = sorted(value for date, value in history.items() if evaluated - timedelta(days=28) <= date < evaluated)
        quartiles = []
        for numerator in (1, 2, 3):
            index, remainder = divmod((len(values) - 1) * numerator, 4)
            quartiles.append(values[index] + remainder * (values[min(index + 1, len(values) - 1)] - values[index]) / 4)
        result.append(quartiles)
    return result


@pytest.mark.parametrize("period", ["week", "month"])
@pytest.mark.parametrize("flat", [False, True])
def test_original_goal_values_use_normal_import_events_and_frozen_reports(tmp_path, period, flat):
    path = tmp_path / "goal.sqlite3"
    fields = make_goal_fixture(path, flat=flat)
    scenario = GOAL_FLAT if flat else GOAL_SIX
    expected_quartiles = independent_reference(scenario)
    with closing(Repository(path)) as repo:
        report = create_report(repo, fields, period=period, knowledge_root=tmp_path / "missing")
        full = read_multi_period(repo, report)
        group, = full["sleep_strength"]["value"]["groups"]
        assert group["candidate_session_count"] == group["paired_session_count"] == group["complete_main_sleep_count"] == (3 if flat else 6)
        assert group["groups"]["shorter"]["reps"] == ([10, 10] if flat else [8, 9, 10])
        assert group["groups"]["typical"]["reps"] == ([10] if flat else [10, 10, 10])
        assert group["groups"]["shorter"]["median_reps"] == (10 if flat else 9)
        assert group["groups"]["typical"]["median_reps"] == 10
        assert group["median_difference"] == (0 if flat else -1)
        assert [r["date"] for r in group["counterexamples"]] == (["2026-11-03", "2026-11-17"] if flat else ["2026-11-17"])
        assert [r["reference"]["quartiles"] for r in group["rows"]] == expected_quartiles
        assert [r["sleep_minutes"] for r in group["rows"]] == [s[1] for s in scenario]
        assert [r["reps"] for r in group["rows"]] == [s[2] for s in scenario]
        for row, expected_set in zip(group["rows"], fields["sets"]):
            assert row["record_refs"] == [expected_set] and row["rir"] == 2
            assert row["sleep_protocol"] and row["sleep_available_at"] and row["sleep_source_revisions"]
            assert row["reference"]["recorded_days"] == row["reference"]["window_days"] == 28
            assert all(p["episode_complete"] is True and p["event_end"] < row["sleep_end"] and p["available_at"]
                for p in row["reference"]["daily_points"])
        if period == "week":
            current, = full["sleep_strength_current"]["value"]["groups"]
            assert current["paired_session_count"] == (1 if flat else 2)
            assert [r["date"] for r in current["rows"]] == (["2026-11-17"] if flat else ["2026-11-17", "2026-11-21"])
        if flat:
            assert "其中 2 场前夜完整主睡眠比本人同口径已记录参考短，这些场次也都做了 10 次" in report["markdown"]
        assert load_report(repo, report["report_id"])["markdown"].encode() == report["markdown"].encode()


@pytest.mark.parametrize("period", ["week", "month"])
@pytest.mark.parametrize("complete", [False, None])
def test_imported_fragment_is_visible_in_frozen_ordinary_text_without_whole_night_claim(tmp_path, period, complete):
    path = tmp_path / "fragment.sqlite3"
    fields = make_goal_fixture(path, complete=complete)
    with closing(Repository(path)) as repo:
        report = create_report(repo, fields, period=period, knowledge_root=tmp_path / "missing")
        groups = read_multi_period(repo, report)["sleep_strength"]["value"]["groups"]
        fragment = next(g for g in groups if any(row["date"] == "2026-11-17" for row in g["rows"]))
        row, = fragment["rows"]
        assert row["sleep_classification"] == "main" and row["sleep_episode_complete"] is complete
        assert row["reps"] == 10 and row["sleep_minutes"] == 355
        assert fragment["distinct_sleep_nights"] == 0 and not fragment["counterexamples"]
        assert sum(g["complete_main_sleep_count"] for g in groups) == 5
        assert "该次主睡眠记录到 355 分钟，整夜时长未知" in report["markdown"]
        assert "2026-11-17 睡眠相对较短" not in report["markdown"]
        assert "前28日：有效28日／28日" in report["markdown"]
        saved = json.dumps(read_multi_period(repo, report), sort_keys=True)
        repo.conn.execute("DELETE FROM source_revision WHERE table_name='health_sample'")
        repo.conn.commit()
        assert json.dumps(read_multi_period(repo, report), sort_keys=True) == saved
        assert load_report(repo, report["report_id"])["markdown"] == report["markdown"]


def test_month_rhr_uses_four_daily_values_without_averaging_week_medians(tmp_path):
    with closing(Repository(tmp_path / "rhr.sqlite3")) as repo:
        for day, value in ((3, 50), (10, 70), (17, 70), (24, 70)):
            at = f"2026-11-{day:02d}T08:00:00+08:00"
            imported = import_json_payload({"samples": [{"id": f"synthetic-rhr-{day}", "type": "HKQuantityTypeIdentifierRestingHeartRate",
                "value": value, "unit": "count/min", "start": at, "end": at,
                "sourceName": "合成月参考手表", "device": "synthetic-watch"}]}, repo,
                source_name="synthetic-month-import", source_kind="canonical")
            assert imported.status == "completed" and imported.invalid == 0
            fixture_sql(repo.conn, "UPDATE source_revision SET available_at=? WHERE table_name='health_sample' AND available_at>?", (at, "2026-12-01"))
            repo.conn.commit()
        report = create_report(repo, {"cutoff_time": "2026-11-30T23:00:00+08:00", "timezone": "Asia/Shanghai"},
            period="month", knowledge_root=tmp_path / "missing")
        full = read_multi_period(repo, report)
        heart, = [s for s in full["body"] if s["metric"] == "resting_heart_rate_bpm"]
        assert heart["periods"][-1]["value"] == 70
        assert heart["periods"][-1]["recorded_days"] == 4
        assert [p["value"] for p in heart["points"]] == [50, 70, 70, 70]


def test_six_complete_strength_sessions_remain_visible_when_sleep_is_absent(tmp_path):
    path = tmp_path / "no-sleep.sqlite3"
    fields = make_goal_fixture(path, sleep=False)
    with closing(Repository(path)) as repo:
        report = create_report(repo, fields, period="month", knowledge_root=tmp_path / "missing")
        full = read_multi_period(repo, report)
        metric = full["sleep_strength"]
        group, = metric["value"]["groups"]
        assert metric["total_n"] == 6 and metric["valid_n"] == 0
        assert group["candidate_session_count"] == 6 and group["paired_session_count"] == 0
        assert group["complete_main_sleep_count"] == group["partial_sleep_session_count"] == 0
        assert len(group["exclusions"]) == len(group["comparable_training_sessions"]) == 6
        assert len(full["raw_training_records"]) == 6
        assert [p["value"] for p in full["strength"][0]["points"]] == [8, 10, 9, 10, 10, 10]
        assert "尚无可配对原值" in report["markdown"]
