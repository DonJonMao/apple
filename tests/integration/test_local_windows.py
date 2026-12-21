"""P3. Independent local dates and elapsed-time controls on real revision histories."""

import json
from contextlib import closing
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

from healthzip.analytics import all_analysis, core, p1, persist_analysis, v13
from healthzip.db.repository import Repository
from healthzip.strength_log import save_strength_log
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from healthzip.ui.training_bridge import calendar_sessions
from tests.integration.test_import_and_analysis import FrozenClock
from tests.synthetic_arrival import fixture_sql
from tests.unit.test_v13_legacy_regressions import sample


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for module in (core, p1, v13):
        monkeypatch.setattr(module, "datetime", FrozenClock)
    with closing(Repository(tmp_path / "clock.db")) as repo:
        yield repo


def record(repo, start, *ends, recorded=None):
    svc = TrainingService(repo)
    with patch("healthzip.training.service.timestamp",
               side_effect=lambda value=None: timestamp(value) if value else recorded or ends[-1]):
        session = svc.start_session("A", started_at=start)
        exercise = svc.add_exercise(session["id"], "psa.ex.smith_incline_press",
                                    {"load_basis": "external_total_kg", "load_basis_confirmed": True})
        rows = [svc.add_set(exercise["id"], actual={
            "completion_state": "completed", "set_type": "work", "load_value": 60,
            "load_unit": "kg", "reps": 8, "ended_at": end,
        }) for end in ends]
        svc.end_session(session["id"], ended_at=ends[-1])
    return rows


def rhr(repo, observed, published):
    sample(repo, "resting_heart_rate_bpm", 64, datetime.fromisoformat(observed))
    fixture_sql(repo.conn, "UPDATE source_revision SET available_at=? WHERE table_name='health_sample'",
                (published,))
    repo.conn.commit()


def daily(repo):
    return [(row["local_date"], row["value"], json.loads(row["source_ids_json"]))
            for row in repo.rows("SELECT * FROM daily_feature WHERE metric='strength_volume' ORDER BY local_date")]


@pytest.mark.parametrize("start, end", [
    ("2026-12-07T06:30:00+08:00", "2026-12-07T06:32:00+08:00"),
    ("2026-12-06T22:30:00+00:00", "2026-12-06T22:32:00+00:00"),
    ("2026-12-06T22:30:00Z", "2026-12-06T22:32:00Z"),
    ("2026-12-06T17:30:00-05:00", "2026-12-06T17:32:00-05:00"),
])
def test_same_instant_local_week_pretraining_and_daily_cache(db, start, end):
    rhr(db, "2026-12-07T06:00:00+08:00", "2026-12-07T06:10:00+08:00")
    (row,) = record(db, start, end)
    view = all_analysis(db, 7, include_periods=True)
    assert calendar_sessions(TrainingService(db), "2026-12")[0]["date"] == "2026-12-07"
    for detail in (view["strength_quality"], view["week_report"]["strength"],
                   view["month_report"]["strength"], p1.strength_quality(db, "2026-12-07", "2026-12-07")):
        assert [(s["date"], s["set_uuid"], s["revision"], s["volume_kg"]) for s in detail["sets"]] == [
            ("2026-12-07", row["set_uuid"], row["revision"], 480)]
    assert not p1.strength_quality(db, "2026-12-06", "2026-12-06")["sets"]
    for body in (view["body_state_strength"], view["week_report"]["association"],
                 p1.body_state_strength(db, "2026-12-07", "2026-12-07")):
        (join,) = body["joins"]
        assert join["body_state"]["resting_heart_rate_bpm"] == 64
        assert join["body_state"]["source_ids"] == ["health_sample:1"]
    for zone, expected in [("Asia/Shanghai", "2026-12-07"), ("UTC", "2026-12-06"),
                           ("Asia/Shanghai", "2026-12-07")]:
        cached = all_analysis(db, 7, include_periods=True, timezone_name=zone)
        persist_analysis(db, cached)
        assert daily(db) == [(expected, 480, [f"strength_set:{row['id']}",
                                               f"strength_session:{row['session_id']}"])]
    assert db.one("SELECT started_at FROM strength_session")[0] == start.replace("Z", "+00:00")


def test_rolling_boundary_is_not_seven_calendar_dates(db):
    before, first, middle, excluded = record(db, "2026-12-01T11:00:00+08:00",
        "2026-12-01T11:59:59.999999+08:00", "2026-12-01T12:00:00+08:00",
        "2026-12-02T10:00:00+08:00", "2026-12-08T12:00:00+08:00")
    view = all_analysis(db, 7)
    quality = view["strength_quality"]
    assert [r["id"] for r in quality["sets"]] == [first["id"], middle["id"]]
    assert view["v13"]["metrics"]["STR-01"]["value"]["completed_work_parent_sets"] == 2
    window = quality["card"]["window"]
    assert window["start"] == "2026-12-01" and window["end"] == "2026-12-08"
    assert window["start_at"] == "2026-12-01T12:00:00+08:00"
    assert window["end_at"] == "2026-12-08T12:00:00+08:00"
    assert window == view["body_state_strength"]["card"]["window"]
    natural = p1.strength_quality(db, "2026-12-02", "2026-12-08")
    assert [r["id"] for r in natural["sets"]] == [middle["id"], excluded["id"]]
    assert before["id"] not in {s["id"] for s in natural["sets"]}


def test_midnight_session_is_one_exposure_but_has_two_execution_days(db, tmp_path):
    from healthzip.workflows.period_report import create_report, open_month

    first, second = record(db, "2025-12-31T23:50:00+08:00", "2025-12-31T23:59:59+08:00",
                           "2025-12-31T16:00:00Z")
    view = all_analysis(db, 365)
    assert [(s["date"], s["sets"]) for s in view["strength_quality"]["sessions"]] == [
        ("2025-12-31", 2)]
    persist_analysis(db, view)
    assert [(d, v, ids[0]) for d, v, ids in daily(db)] == [
        ("2025-12-31", 480, f"strength_set:{first['id']}"),
        ("2026-01-01", 480, f"strength_set:{second['id']}")]
    for day, row in [("2025-12-31", first), ("2026-01-01", second)]:
        direct = p1.strength_quality(db, day, day)
        assert [(r["set_uuid"], r["date"]) for r in direct["sets"]] == [(row["set_uuid"], day)]
        signed = create_report(db, {"cutoff_time": "2026-02-05T00:00:00+08:00", "timezone": "Asia/Shanghai"},
                               period="month", report_month=day[:7], knowledge_root=tmp_path / "missing")
        assert signed["calendar_facts"]["periods"][-1]["training"]["work_set_ids"] == [row["set_uuid"]]
        assert open_month(db, day[:7])["markdown"].encode() == signed["markdown"].encode()


def test_individual_publication_cutoffs_and_unknown_session_time(db):
    rhr(db, "2026-12-06T22:00:00Z", "2026-12-07T08:00:00+08:00")
    record(db, "2026-12-06T22:30:00Z", "2026-12-06T22:32:00Z")
    record(db, "2026-12-07T09:00:00+08:00", "2026-12-07T09:02:00+08:00")
    for started in ("", "2026-12-07T10:00:00"):
        save_strength_log(db, session_date="2026-12-07", started_at=started, name="legacy", notes="",
                          sets=[{"exercise_name": "press", "weight_kg": 60, "reps": 8}])
    joins = all_analysis(db, 7)["body_state_strength"]["joins"]
    assert len(joins) == 4
    paired = [(r["date"], r["session"]["started_at"], r["body_state"]["date"])
              for r in joins if r["body_state"]]
    assert paired == [("2026-12-07", "2026-12-07T09:00:00+08:00", "2026-12-07")]


@pytest.mark.parametrize("day, hours", [("2026-03-08", 23), ("2026-11-01", 25)])
def test_natural_day_observes_dst_and_rolling_is_elapsed(db, day, hours):
    zone = ZoneInfo("America/New_York")
    start = datetime.fromisoformat(day).replace(tzinfo=zone)
    end = start + timedelta(days=1)
    assert end.timestamp() - start.timestamp() == hours * 3600

    def to_utc(t):
        return t.astimezone(timezone.utc).isoformat()

    included, excluded = record(db, to_utc(start), to_utc(start), to_utc(end))
    quality = p1.strength_quality(db, day, day, timezone_name=zone.key)
    assert [r["id"] for r in quality["sets"]] == [included["id"]]
    following = str(end.date())
    assert [r["id"] for r in p1.strength_quality(db, following, following, timezone_name=zone.key)["sets"]] == [excluded["id"]]
    seven = v13.analyze(db, 7, cutoff_time=to_utc(end), timezone_name=zone.key)
    assert end.timestamp() - datetime.fromisoformat(seven["window_start"]).timestamp() == 168 * 3600


def test_calendar_keeps_submillisecond_boundary_and_explicit_legacy_day(db):
    svc = TrainingService(db)
    svc.start_session("year-end", started_at="2025-12-31T15:59:59.999999Z")
    svc.start_session("new-year", started_at="2025-12-31T16:00:00Z")
    save_strength_log(db, session_date="2025-12-31", started_at="2025-12-31T16:00:00Z",
                      name="explicit", notes="", sets=[{"exercise_name": "press", "weight_kg": 60, "reps": 8}])
    save_strength_log(db, session_date="2026-01-01", started_at="", name="date only", notes="",
                      sets=[{"exercise_name": "press", "weight_kg": 60, "reps": 8}])
    assert {r["name"]: r["date"] for r in calendar_sessions(svc, "2025-12")} == {
        "year-end": "2025-12-31", "explicit": "2025-12-31"}
    assert {r["name"]: r["date"] for r in calendar_sessions(svc, "2026-01")} == {
        "new-year": "2026-01-01", "date only": "2026-01-01"}
    assert {r["name"] for r in calendar_sessions(svc, "2026-01", "America/New_York")} == {"date only"}


def test_health_endpoints_and_visible_revisions_share_the_observed_window(db):
    for at, bpm in [("2026-12-01T11:59:59+08:00", 98), ("2026-12-01T12:00:00+08:00", 63),
                    ("2026-12-08T11:00:00+08:00", 65), ("2026-12-08T12:00:00+08:00", 88)]:
        sample(db, "resting_heart_rate_bpm", bpm, datetime.fromisoformat(at))
    fixture_sql(db.conn, "UPDATE source_revision SET available_at='2026-12-08T11:59:59+08:00'")
    db.conn.commit()
    first = all_analysis(db, 7)
    assert [(r["date"], r["resting_heart_rate_bpm"]) for r in first["body_state"]] == [
        ("2026-12-01", 63), ("2026-12-08", 65)]
    db.conn.execute("UPDATE health_sample SET normalized_value=85 WHERE id=3")
    fixture_sql(db.conn, "UPDATE source_revision SET available_at='2026-12-09T08:00:00+08:00' "
                         "WHERE revision_id=(SELECT max(revision_id) FROM source_revision)")
    db.conn.commit()
    assert all_analysis(db, 7)["body_state"] == first["body_state"]
    persist_analysis(db, first)
    assert not db.one("SELECT 1 FROM daily_feature WHERE metric='resting_heart_rate_bpm'")


def test_generated_instants_natural_month_membership(db):
    """Generator 1. Render a fixed UTC sequence with independent session and set offsets."""
    from random import Random

    rng = Random(20261221838)
    origin = datetime(2026, 3, 1, tzinfo=timezone.utc)
    expected = []
    for edge in (0, 31):
        for _ in range(8):
            at = origin + timedelta(days=edge, seconds=rng.randrange(-50000, 50000))
            duration = timedelta(minutes=rng.randrange(1, 90))

            def render(t):
                return t.astimezone(timezone(timedelta(hours=rng.randrange(-12, 15)))).isoformat()

            (actual,) = record(db, render(at - duration), render(at))
            expected.append((at, actual["id"]))
    for name in ("Asia/Shanghai", "America/New_York", "UTC", "Australia/Adelaide"):
        oracle = {key: str(at.astimezone(ZoneInfo(name)).date()) for at, key in expected}
        selected = {key: day for key, day in oracle.items() if day.startswith("2026-03")}
        assert 0 < len(selected) < len(expected)
        quality = p1.strength_quality(db, "2026-03-01", "2026-03-31", timezone_name=name)
        assert {s["id"]: s["date"] for s in quality["sets"]} == selected
        assert quality["card"]["facts"][1]["value"] == len(selected)


def test_cached_analysis_does_not_write_to_another_workspace(db, tmp_path):
    record(db, "2026-12-06T22:30:00Z", "2026-12-06T22:32:00Z")
    view = all_analysis(db, 7)
    with closing(Repository(tmp_path / "other.db")) as other:
        record(other, "2026-12-06T22:30:00Z", "2026-12-06T22:32:00Z")
        with pytest.raises(ValueError, match="workspace"):
            persist_analysis(other, view)
        for table in ("analysis_run", "insight", "daily_feature"):
            assert not other.one(f"SELECT 1 FROM {table}")
