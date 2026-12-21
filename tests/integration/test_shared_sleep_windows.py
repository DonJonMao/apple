"""Wake-date, training-edge and duration oracles for the public analysis views."""
import json
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

import pytest

from healthzip.analytics import all_analysis, core, p1, persist_analysis, v13
from healthzip.analytics.report_observations import shared_training_edges
from healthzip.db.repository import Repository
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.science import reports
from healthzip.temporal import sleep_nights
from tests.integration.test_import_and_analysis import FrozenClock, FrozenDate
from tests.integration.test_local_windows import record
from tests.synthetic_arrival import fixture_sql, publication_at


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for module in (core, p1, v13):
        monkeypatch.setattr(module, "datetime", FrozenClock)
    monkeypatch.setattr(core, "date", FrozenDate)
    with closing(Repository(tmp_path / "sleep.db")) as repo:
        yield repo


def ingest(db, *, sleep=(), workouts=(), known="2026-12-07T07:00:00+08:00"):
    data = Element("HealthData")
    for first, last, stage, device in sleep:
        def stamp(hours):
            at = datetime.fromisoformat("2026-12-06T22:00:00+08:00") + timedelta(hours=hours)
            return at.strftime("%Y-%m-%d %H:%M:%S %z")
        SubElement(data, "Record", type="HKCategoryTypeIdentifierSleepAnalysis", sourceName=device,
                   sourceVersion="1", device=device, value="HKCategoryValueSleepAnalysis" + stage,
                   startDate=stamp(first), endDate=stamp(last))
    for i, (day, minute, duration) in enumerate(workouts):
        started = datetime.fromisoformat(f"2026-{day}T11:00:00+08:00") + timedelta(minutes=minute)
        ended = started + timedelta(minutes=duration or 15)
        workout = SubElement(data, "Workout", sourceName="watch", device="synthetic", uuid=f"w{i}",
                             workoutActivityType="HKWorkoutActivityTypeRunning",
                             startDate=started.strftime("%Y-%m-%d %H:%M:%S %z"),
                             endDate=ended.strftime("%Y-%m-%d %H:%M:%S %z"))
        if duration is not None:
            workout.set("duration", str(duration))
            workout.set("durationUnit", "min")
    path = Path("synthetic.zip")
    with ZipFile(path, "w") as archive:
        archive.writestr("apple_health_export/export.xml", tostring(data))
    with publication_at(known):
        assert import_apple_zip(path, db).status == "completed"
    fixture_sql(db.conn, "UPDATE source_revision SET available_at=?", (known,))
    db.conn.commit()


def features(db, metric):
    return [(r["local_date"], r["value"], r["sample_count"], sorted(json.loads(r["source_ids_json"])))
            for r in db.rows("SELECT * FROM daily_feature WHERE metric=? ORDER BY local_date,value", (metric,))]


CORE = (0, 8, "AsleepCore", "watch")
SPLIT = [(0, 1.5, "AsleepCore", "watch"), (1.5, 8, "AsleepDeep", "watch")]


@pytest.mark.parametrize("parts,hours", [
    ([CORE], 8), (SPLIT, 8), (SPLIT[::-1], 8), (SPLIT + [CORE], 8),
    ([CORE, (4, 5, "Awake", "watch")], 7),
    ([(0, 2, "AsleepCore", "watch"), (2.5, 8, "AsleepDeep", "watch")], 7.5),
])
def test_sleep_wake_date_sources_agree_including_pre_training_and_cache(db, parts, hours):
    ingest(db, sleep=parts)
    record(db, "2026-12-07T12:00:00+08:00", "2026-12-07T12:05:00+08:00")
    view = all_analysis(db, 7, include_periods=True)
    persist_analysis(db, view)
    ids = [f"health_sample:{i+1}" for i in range(len(parts))]
    for rows in [view["sleep"]["nights"], view["body_state"],
                 [view["body_state_strength"]["joins"][0]["body_state"]],
                 view["week_report"]["association"]["body_state"],
                 core.sleep_analysis(db, 7)["nights"]]:
        assert [(r["date"], r["sleep_hours"], sorted(r["source_ids"])) for r in rows] == [
            ("2026-12-07", hours, ids)]
    assert features(db, "sleep_hours") == [("2026-12-07", hours, len(ids), ids)]
    assert len(view["sleep"]["nights"][0]["episodes"]) == (2 if hours == 7.5 else 1)


def test_gap_before_midnight_keeps_separate_events_and_wake_dates(db):
    ingest(db, sleep=[(0, 1.5, "AsleepCore", "watch"), (2.5, 8, "AsleepDeep", "watch")])
    view = all_analysis(db, 7)
    for rows in [view["body_state"], view["sleep"]["nights"], core.sleep_analysis(db, 7)["nights"]]:
        assert [(r["date"], r["sleep_hours"], r["source_ids"]) for r in rows] == [
            ("2026-12-06", 1.5, ["health_sample:1"]), ("2026-12-07", 5.5, ["health_sample:2"])]


def test_no_device_mosaic_or_ambiguous_mean(db):
    ingest(db, sleep=[(0, 5, "AsleepCore", "watch"), (3, 8, "AsleepDeep", "phone")])
    view = all_analysis(db, 7)
    persist_analysis(db, view)
    state, = view["body_state"]
    assert state.get("sleep_hours") is None
    assert sorted(n["sleep_hours"] for n in state["sleep_sources"]) == [5, 5]
    assert [r["sleep_hours"] for r in core.sleep_analysis(db, 7)["nights"]] == [5, 5]
    assert core.sleep_analysis(db, 7)["card"]["facts"][1]["value"] is None
    assert sorted(features(db, "sleep_hours")) == [
        ("2026-12-07", 5, 1, [f"health_sample:{i}"]) for i in (1, 2)]


def test_one_episode_owner_and_no_pretraining_backfill(db, monkeypatch):
    ingest(db, sleep=SPLIT, known="2026-12-07T12:00:00.000001+08:00")
    record(db, "2026-12-07T12:00:00+08:00", "2026-12-07T12:05:00+08:00")
    record(db, "2026-12-07T12:06:00+08:00", "2026-12-07T12:10:00+08:00")
    joins = p1.body_state_strength(db)["joins"]
    assert joins[0]["body_state"] is None
    assert joins[1]["body_state"]["sleep_hours"] == 8
    monkeypatch.setattr(reports, "observed_sleep_episodes", lambda rows, window: [])
    view = all_analysis(db, 7)
    assert not view["sleep"]["nights"] and not view["body_state"]
    assert not core.sleep_analysis(db, 7)["nights"]
    assert all(not j["body_state"] for j in view["body_state_strength"]["joins"])


def test_legacy_numeric_stage_and_duplicate_are_one_sleep_with_awake_removed():
    def row(i, stage, hours, end):
        return {"id": i, "category_value": stage, "utc_offset_minutes": 480, "source_name": "watch",
                "start_utc": f"2026-12-06T{hours:02}:00:00Z", "end_utc": f"2026-12-06T{end:02}:00:00Z"}
    asleep = row(1, 3, 14, 22)
    night, = sleep_nights([asleep, row(2, 2, 18, 19), asleep], "2026-12-07", "2026-12-07")
    assert (night["sleep_hours"], sorted(night["source_ids"])) == (7, ["health_sample:1", "health_sample:2"])


@pytest.mark.parametrize("days,minutes", [(1, []), (7, [40]), (30, [50, 40])])
def test_public_and_aggregate_use_same_elapsed_window(db, days, minutes):
    ingest(db, workouts=[("11-18", 0, 50), ("12-06", 0, 40)])
    public = core.workout_analysis(db, days)
    full = all_analysis(db, days)["workouts"]
    assert public == full
    assert [w["duration_minutes"] for w in full["weeks"]] == minutes


def test_exact_workout_start_and_completion(db):
    ingest(db, workouts=[("12-01", 59, 20), ("12-01", 60, 20), ("12-08", 20, 40),
                         ("12-08", 60, 30), ("12-08", 21, 40)])
    public = core.workout_analysis(db, 7)
    assert [r["duration_minutes"] for r in public["weeks"]] == [20, 40]
    assert public == all_analysis(db, 7)["workouts"]


@pytest.mark.parametrize("thursday", [40, None])
def test_daily_measurements_are_not_weekly_totals(db, thursday):
    ingest(db, workouts=[("12-01", 0, 50), ("12-03", 0, thursday)])
    view = all_analysis(db, 30)
    persist_analysis(db, view)
    expected = [("2026-12-01", 50, 1, ["workout:1"])]
    if thursday:
        expected.append(("2026-12-03", 40, 1, ["workout:2"]))
    assert features(db, "workout_duration") == expected
    week, = view["workouts"]["weeks"]
    assert (week["week"], week["period_end"], week["duration_minutes"], week["distance_m"]) == (
        "2026-11-30", "2026-12-06", 90 if thursday else 50, None)
    assert week["missing_duration_count"] == int(thursday is None)
    assert week["source_ids"] == ["workout:1", "workout:2"]


def test_no_duration_no_cache_and_no_fabricated_sample(db):
    ingest(db, workouts=[("12-03", 0, None)])
    view = all_analysis(db, 7)
    persist_analysis(db, view)
    assert view["workouts"]["weeks"][0]["duration_minutes"] is None
    assert "0 分钟" not in view["workouts"]["card"]["summary"]
    persist_analysis(db, {"sleep": {"nights": [{"date": "2026-12-05", "sleep_hours": 5}]}})
    assert not features(db, "workout_duration")
    assert not features(db, "sleep_hours")


def test_pairing_requires_one_original_edge_for_each_signal():
    a = {"from_ref": "set:a", "to_ref": "set:b", "from_revision": 2, "to_revision": 1}
    b = {"refs": ["set:a", "set:b"], "revisions": [2, 1]}
    assert shared_training_edges([a], [b]) == [(a, b)]
    for other in [{**a, "from_revision": 3}, {**a, "to_ref": "set:c"}, {**a, "to_revision": None}]:
        assert not shared_training_edges([a], [other])
    assert not shared_training_edges([a], [b, b])
    assert not shared_training_edges([a, a], [b])


@pytest.mark.parametrize("pair", [{"refs": [], "revisions": []}, {"refs": ["a"], "revisions": [1]},
                                  {"refs": ["a", "a"], "revisions": [1, 1]}])
def test_empty_or_degenerate_edge_is_never_a_joint_observation(pair):
    assert not shared_training_edges([pair], [pair])


def test_daily_pulse_does_not_inherit_hrv_or_sleep_sources(db):
    ingest(db, sleep=[CORE])
    from tests.unit.test_v13_legacy_regressions import sample

    when = datetime.fromisoformat("2026-12-07T08:00:00+08:00")
    sample(db, "resting_heart_rate_bpm", 63, when)
    sample(db, "hrv_sdnn_ms", 48, when)
    sample(db, "resting_heart_rate_bpm", 65, when + timedelta(minutes=2))
    fixture_sql(db.conn, "UPDATE source_revision SET available_at='2026-12-07T09:00:00+08:00'")
    db.conn.commit()
    persist_analysis(db, all_analysis(db, 7))
    assert features(db, "resting_heart_rate_bpm") == [
        ("2026-12-07", 64, 2, ["health_sample:2", "health_sample:4"])]
    assert features(db, "hrv_sdnn_ms") == [("2026-12-07", 48, 1, ["health_sample:3"])]
    assert features(db, "sleep_hours") == [("2026-12-07", 8, 1, ["health_sample:1"])]


def test_vo2_window_preserves_point_ids_and_excludes_late_data(db):
    batch = db.create_batch(file_sha256="v", file_name="synthetic", file_size=0, xml_member_path="")
    for i, (day, value) in enumerate([("12-07", 42), ("11-07", 38), ("12-07", 44), ("12-05", 48)]):
        at = f"2026-{day}T0{i}:00:00+08:00"
        db.insert_sample(batch, {"fingerprint": str(i), "raw_type": "vo2_max_ml_kg_min",
            "canonical_type": "vo2_max_ml_kg_min", "raw_value": str(value), "raw_unit": "mL/(kg*min)",
            "normalized_value": value, "normalized_unit": "mL/(kg*min)", "start_utc": at,
            "end_utc": at, "local_date": at[:10], "source_name": "synthetic", "created_at": at})
    fixture_sql(db.conn, "UPDATE source_revision SET available_at=CASE WHEN record_id=4 THEN "
                         "'2026-12-08T12:00:00.000001+08:00' ELSE '2026-12-07T09:00:00+08:00' END")
    db.conn.commit()
    view = all_analysis(db, 7)
    persist_analysis(db, view)
    assert [x["normalized_value"] for x in view["vo2"]["points"]] == [42, 44]
    assert [x["normalized_value"] for x in core.vo2_analysis(db)["points"]] == [42, 44]
    assert features(db, "vo2_max") == [("2026-12-07", 42, 1, ["health_sample:1"]),
                                       ("2026-12-07", 44, 1, ["health_sample:3"])]
