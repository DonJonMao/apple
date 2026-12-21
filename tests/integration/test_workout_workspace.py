"""Synthetic SQL and Streamlit coverage for the current Workout workspace."""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from healthzip.analytics.workouts import summarize_workouts, workout_inventory
from healthzip.db.repository import Repository


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = Repository(tmp_path / "synthetic-workouts.sqlite3")
    result.create_batch(file_sha256="synthetic-workouts", file_name="synthetic", file_size=0,
                        xml_member_path="")
    yield result
    result.close()


def _workout(repo, identity, start, *, energy=100, unit="kcal", duration=1800,
             status="active", end=None, activity="HKWorkoutActivityTypeRunning"):
    row_id, _ = repo.insert_workout(1, {
        "fingerprint": identity, "activity_type": activity, "start_utc": start,
        "end_utc": end or start, "local_date": "1999-01-01",
        "duration_seconds": duration, "energy_value": energy, "energy_unit": unit,
        "source_name": "Synthetic Watch", "record_status": status,
    })
    return row_id


def _stat(repo, row_id, start, end, value, unit="kcal"):
    repo.insert_workout_stat(row_id, {
        "raw_type": "HKQuantityTypeIdentifierActiveEnergyBurned", "start": start,
        "end": end, "sum": value, "unit": unit,
    })


def _summary(repo, period="week", zone="UTC", start=date(2020, 1, 1), end=date(2025, 12, 31)):
    inventory = workout_inventory(repo, zone)
    return summarize_workouts(inventory["rows"], period, start, end)


def test_iso_week_year_and_partial_date_range_use_actual_local_start(repo):
    for identity, start in (("monday", "2020-12-28T12:00:00Z"),
                            ("sunday", "2021-01-03T12:00:00Z"),
                            ("next", "2021-01-04T12:00:00Z")):
        _workout(repo, identity, start)
    result = _summary(repo, start=date(2020, 12, 29), end=date(2021, 1, 4))
    periods = result["periods"]
    assert [item["period_label"] for item in periods] == ["2020年第53周", "2021年第01周"]
    assert [item["workout_count"] for item in periods] == [1, 1]
    assert periods[0]["period_start"] == date(2020, 12, 28)
    assert periods[0]["selected_start"] == date(2020, 12, 29)
    assert periods[0]["selected_end"] == date(2021, 1, 3)
    assert all(item["partial_period"] for item in periods)


def test_timezone_moves_record_between_calendar_month_and_year(repo):
    _workout(repo, "boundary", "2024-12-31T17:30:00Z")
    _workout(repo, "older", "2024-01-01T00:00:00Z")
    local = _summary(repo, "month", "Asia/Shanghai")
    assert [item["period_label"] for item in local["periods"]] == ["2024年01月", "2025年01月"]
    utc = _summary(repo, "year", "UTC")
    assert [(item["period_label"], item["workout_count"]) for item in utc["periods"]] == [("2024年", 2)]
    shanghai = _summary(repo, "year", "Asia/Shanghai")
    assert [(item["period_label"], item["workout_count"]) for item in shanghai["periods"]] == [
        ("2024年", 1), ("2025年", 1)]


def test_missing_values_stay_unknown_zero_stays_zero_and_kj_converts(repo):
    _workout(repo, "missing", "2024-01-01T12:00:00Z", energy=None, duration=None)
    _workout(repo, "zero", "2024-01-02T12:00:00Z", energy=0, duration=0)
    _workout(repo, "kj", "2024-01-03T12:00:00Z", energy=418.4, unit="kJ", duration=60)
    _workout(repo, "unknown", "2024-01-04T12:00:00Z", energy=10, unit="unknown", duration=-1)
    result = _summary(repo)
    assert result["totals"]["workout_count"] == 4
    assert result["totals"]["energy_kcal"] == pytest.approx(100)
    assert result["totals"]["duration_seconds"] == 60
    assert result["totals"]["missing_energy_count"] == 2
    assert result["totals"]["missing_duration_count"] == 2
    only_missing = _summary(repo, start=date(2024, 1, 1), end=date(2024, 1, 1))["totals"]
    assert only_missing["energy_kcal"] is None and only_missing["duration_seconds"] is None
    only_zero = _summary(repo, start=date(2024, 1, 2), end=date(2024, 1, 2))["totals"]
    assert only_zero["energy_kcal"] == 0 and only_zero["duration_seconds"] == 0


def test_current_status_unknown_time_and_suspected_duplicates_are_explicit(repo):
    _workout(repo, "active", "2024-01-01T12:00:00Z")
    _workout(repo, "deleted", "2024-01-01T12:00:00Z", status="deleted")
    _workout(repo, "superseded", "2024-01-01T12:00:00Z", status="superseded")
    _workout(repo, "undated", None)
    duplicate = _workout(repo, "possible-duplicate", "2024-01-02T12:00:00Z")
    repo.conn.execute("UPDATE workout SET suspected_duplicate=1 WHERE id=?", (duplicate,))
    inventory = workout_inventory(repo)
    assert inventory["undated_count"] == 1
    result = summarize_workouts(inventory["rows"], "year", date(2024, 1, 1), date(2024, 12, 31))
    assert result["totals"]["workout_count"] == 2
    assert result["totals"]["energy_kcal"] == 200
    assert result["totals"]["suspected_duplicate_count"] == 1


def test_energy_uses_one_whole_workout_statistic_without_adding_header_or_samples(repo):
    start, end = "2024-01-01T12:00:00Z", "2024-01-01T13:00:00Z"
    header = _workout(repo, "header", start, end=end, energy=200)
    _stat(repo, header, start, end, 900)
    fallback = _workout(repo, "modern", start, end=end, energy=None)
    # Equivalent instants in Apple's offset syntax, including an identical repeated stat.
    for _ in range(2):
        _stat(repo, fallback, "2024-01-01 20:00:00 +0800", "2024-01-01 21:00:00 +0800", 418.4, "kJ")
    repo.conn.execute("INSERT INTO health_sample(fingerprint,import_batch_id,raw_type,canonical_type,"
                      "raw_value,raw_unit,created_at) VALUES('unrelated',1,"
                      "'HKQuantityTypeIdentifierActiveEnergyBurned','active_energy_kcal',"
                      "'9999','kcal',?)", (start,))
    queries = []
    repo.conn.set_trace_callback(queries.append)
    result = _summary(repo)
    repo.conn.set_trace_callback(None)
    assert result["totals"]["energy_kcal"] == pytest.approx(300)
    assert result["totals"]["missing_energy_count"] == 0
    assert {row["energy_source"] for row in result["rows"]} == {
        "Workout 总能量字段", "Workout 整场活动能量统计"}
    assert not any("health_sample" in query.lower() for query in queries)


def test_ambiguous_subinterval_or_unverified_statistics_stay_missing(repo):
    start, end = "2024-01-01T12:00:00Z", "2024-01-01T13:00:00Z"
    conflict = _workout(repo, "conflict", start, end=end, energy=None)
    _stat(repo, conflict, start, end, 100)
    _stat(repo, conflict, start, end, 200)
    partial = _workout(repo, "partial", start, end=end, energy=None)
    _stat(repo, partial, start, "2024-01-01T12:30:00Z", 50)
    _stat(repo, partial, "2024-01-01T12:30:00Z", end, 50)
    unit = _workout(repo, "unit", start, end=end, energy=None)
    _stat(repo, unit, start, end, 100, "unknown")
    result = _summary(repo)
    assert result["totals"]["energy_kcal"] is None
    assert result["totals"]["missing_energy_count"] == 3
    assert all(row["energy_reason"] for row in result["rows"])


def test_unknown_activity_keeps_raw_metadata_and_inventory_reads_during_another_writer(repo):
    _workout(repo, "known", "2024-01-01T12:00:00Z", activity="running")
    _workout(repo, "unknown", "2024-01-02T12:00:00Z", activity="SyntheticUnmappedType")
    repo.conn.commit()
    observer = Repository(repo.path)
    try:
        repo.conn.execute("BEGIN IMMEDIATE")
        _workout(repo, "pending", "2024-01-03T12:00:00Z")
        changes = observer.conn.total_changes
        inventory = workout_inventory(observer)
        assert observer.conn.total_changes == changes and not observer.conn.in_transaction
        assert len(inventory["rows"]) == 2
        assert inventory["rows"][0]["activity_name"] == "未识别运动类型"
        assert inventory["rows"][0]["raw_activity_type"] == "SyntheticUnmappedType"
        assert inventory["rows"][1]["activity_name"] == "跑步"
        repo.conn.commit()
        assert len(workout_inventory(observer)["rows"]) == 3
    finally:
        repo.conn.rollback()
        observer.close()


def _app(repo, timezone_name="Asia/Shanghai", *, start="2019-01-01T00:00:00+00:00",
         cutoff="2035-01-01T00:00:00+00:00", end=None):
    from streamlit.testing.v1 import AppTest

    repo.conn.commit()
    return AppTest.from_string(
        "import streamlit as st\n"
        "from healthzip.db.repository import Repository\n"
        "from healthzip.ui.workout_page import render_workouts\n"
        f"repo=Repository({str(repo.path)!r})\n"
        f"render_workouts(repo, timezone_name={timezone_name!r}, window_start={start!r}, "
        f"window_end={end!r}, cutoff_time={cutoff!r})\n"
        "repo.close()", default_timeout=30,
    ).run()


def test_real_streamlit_wrapper_uses_one_scope_for_cards_and_folded_history(repo):
    _workout(repo, "old", "2020-12-31T12:00:00Z", energy=None, duration=None)
    _workout(repo, "new-jan", "2021-01-03T12:00:00Z", activity="HKWorkoutActivityTypeTraditionalStrengthTraining")
    _workout(repo, "new-feb", "2021-02-01T12:00:00Z")
    app = _app(repo, start="2021-01-01T00:00:00+08:00")
    assert not app.exception
    assert app.metric[0].value == "2 次"
    details = next(item.value for item in app.dataframe if "运动类型" in item.value.columns)
    assert "传统力量训练" in details["运动类型"].tolist()
    assert "2020-12-31" not in details.to_string()
    assert "id" not in " ".join(details.columns).lower()
    assert all(not expander.proto.expanded for expander in app.expander)
    assert not app.date_input
    assert {item.label for item in app.expander} == {"原始明细", "分析依据与范围"}
    full = _app(repo)
    assert full.metric[0].value == "3 次"


def test_real_streamlit_wrapper_keeps_unknown_totals_and_does_not_invent_chart_points(repo):
    _workout(repo, "missing", "2020-01-01T12:00:00Z", energy=None, duration=None)
    app = _app(repo)
    assert not app.exception
    assert [metric.value for metric in app.metric] == ["1 次", "未记录", "1 天"]
    assert any("TEE" in caption.value for caption in app.caption)
    assert any("时长缺失 1 次；能量缺失 1 次" in caption.value for caption in app.caption)
    app.selectbox(key="workout_chart").select("记录能量（kcal）").run()
    assert not app.exception
    assert any("没有可绘制" in item.value for item in app.info)
    assert not app.get("plotly_chart")


def test_activity_window_uses_local_instant_boundaries_and_excludes_future(repo):
    _workout(repo, "before-local-midnight", "2026-11-18T15:30:00Z")
    _workout(repo, "after-local-midnight", "2026-11-18T17:00:00Z")
    _workout(repo, "future", "2036-12-01T12:00:00Z")
    app = _app(repo, start="2026-11-19T00:00:00+08:00")
    assert not app.exception
    assert app.metric[0].value == "1 次"
    details = next(item.value for item in app.dataframe if "运动类型" in item.value.columns)
    assert "2026-11-19" in details.iloc[0]["开始时间（本地）"]
    assert "2036" not in details.to_string()


@pytest.mark.parametrize("zone,day", [
    ("Asia/Shanghai", "2026-12-20"),
    ("UTC", "2026-12-20"),
    ("Asia/Kathmandu", "2026-11-09"),
    ("America/New_York", "2026-03-08"),
    ("America/New_York", "2026-11-01"),
])
def test_folded_workout_dates_only_include_days_touched_by_half_open_range(repo, zone, day):
    local = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo(zone))
    first = local.astimezone(timezone.utc)
    midnight = (local + timedelta(days=1)).astimezone(timezone.utc)
    tick = timedelta(microseconds=1)
    for name, when, minutes in [
        ("before", first - tick, 1),
        ("start", first, 2),
        ("overnight", midnight - tick, 4),
        ("next", midnight, 8),
        ("later", midnight + tick, 16),
    ]:
        _workout(repo, name, when.isoformat(), duration=minutes * 60,
                 end=(when + timedelta(minutes=minutes)).isoformat())
    for end, count, minutes, last in [
        (midnight + tick, 3, 14, (local.date() + timedelta(days=1)).isoformat()),
        (midnight - tick, 1, 2, day),
        (midnight, 2, 6, day),
    ]:
        app = _app(repo, zone, start=local.isoformat(), end=end.isoformat())
        assert not app.exception
        assert [m.value for m in app.metric[:2]] == [f"{count} 次", f"{minutes:.1f} 分钟"]
        details, summary = [frame.value for frame in app.dataframe]
        assert len(details) == count and details["记录时长（分钟）"].sum() == minutes
        assert summary["运动次数"].tolist() == [count]
        assert summary["记录时长（分钟）"].tolist() == [minutes]
        assert summary["实际筛选日期"].tolist() == [f"{day} 至 {last}"]
