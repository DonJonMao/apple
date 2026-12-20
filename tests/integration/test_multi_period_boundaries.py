"""Independent calendar/report edge cases using synthetic source revisions."""
from __future__ import annotations

import json
from contextlib import closing
from datetime import datetime
from unittest.mock import patch

import pytest

from healthzip.db.repository import Repository
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from healthzip.workflows.multi_period import build_multi_period
from tests.product_refresh_fixture import CONDITION, EXERCISE, training_session
from tests.synthetic_arrival import fixture_sql


def revision(repo, identity, kind, value, at, *, start=None, source="合成手表 A", unit="count/min", metadata=None, available=None):
    row = {"id": identity, "canonical_type": kind, "raw_type": kind,
        "raw_value": str(value), "normalized_value": value if isinstance(value, (float, int)) else None,
        "raw_unit": unit, "normalized_unit": unit, "source_name": source,
        "source_version": "synthetic-boundaries-v1", "device": "synthetic-device",
        "start_utc": start or at, "end_utc": at, "record_status": "active",
        "metadata_json": json.dumps(metadata or {"protocol_id": "fixed-synthetic-protocol"})}
    if kind == "sleep_stage":
        row["category_value"] = value
    fixture_sql(repo.conn, "INSERT INTO source_revision(table_name,record_id,available_at,payload_json,temporal_provenance) "
        "VALUES('health_sample',?,?,?,'synthetic_boundary_validation')",
        (identity, available or at, json.dumps(row)))
    return row


def clock(at):
    return patch("healthzip.training.service.timestamp", side_effect=lambda value=None: timestamp(value) if value else at)


def result(repo, cutoff, *, zone="Asia/Shanghai", period="week", sources=()):
    repo.conn.commit()
    return build_multi_period(repo, {"cutoff_time": cutoff, "timezone": zone,
        "source_filter": list(sources)}, period=period)


@pytest.mark.parametrize("start,end,cutoff,expected_minutes", [
    ("2026-03-07T23:00:00-05:00", "2026-03-08T07:00:00-04:00", "2026-03-09T12:00:00-04:00", 420),
    ("2026-10-31T23:00:00-04:00", "2026-11-01T07:00:00-05:00", "2026-11-02T12:00:00-05:00", 540),
])
def test_cross_midnight_sleep_uses_real_elapsed_time_across_dst(tmp_path, start, end, cutoff, expected_minutes):
    with closing(Repository(tmp_path / "sleep-dst.sqlite3")) as repo:
        revision(repo, 1, "sleep_stage", "asleepcore", end, start=start, unit="category")
        data = result(repo, cutoff, zone="America/New_York")
    sleep = next(s for s in data["body"] if s["metric"] == "sleep_stage")
    assert len(sleep["points"]) == 1
    assert sleep["points"][0]["date"] == end[:10]
    assert sleep["points"][0]["value"] == expected_minutes
    assert next(p for p in sleep["periods"] if p["recorded_days"])["value"] == expected_minutes
    observation = sleep["points"][0]["observations"][0]
    assert observation["episode_complete"] is None
    assert observation["actual_wake_time"] is None
    assert sleep["points"][0]["record_refs"] == ["health_sample:1"]


def test_overlapping_sleep_stages_and_sources_do_not_make_a_mosaic_night(tmp_path):
    with closing(Repository(tmp_path / "sleep-sources.sqlite3")) as repo:
        revision(repo, 1, "sleep_stage", "asleepcore", "2026-11-24T06:00:00+08:00",
                 start="2026-11-23T23:00:00+08:00", unit="category")
        revision(repo, 2, "sleep_stage", "asleepcore", "2026-11-24T06:00:00+08:00",
                 start="2026-11-23T23:00:00+08:00", unit="category")
        revision(repo, 3, "sleep_stage", "asleepdeep", "2026-11-24T07:00:00+08:00",
                 start="2026-11-24T02:00:00+08:00", source="合成手表 B", unit="category")
        data = result(repo, "2026-11-25T12:00:00+08:00")
        filtered = result(repo, "2026-11-25T12:00:00+08:00", sources=["合成手表 B"])
    sleeps = {s["source"]: s for s in data["body"] if s["metric"] == "sleep_stage"}
    assert set(sleeps) == {"合成手表 A", "合成手表 B"}
    assert sleeps["合成手表 A"]["points"][0]["value"] == 420
    assert sleeps["合成手表 B"]["points"][0]["value"] == 300
    assert len(filtered["body"]) == 1 and filtered["body"][0]["source"] == "合成手表 B"
    assert set(filtered["body"][0]["points"][0]["record_refs"]) == {"health_sample:3"}


def test_estimate_republications_preserve_points_without_independent_measurements(tmp_path):
    with closing(Repository(tmp_path / "estimate-support.sqlite3")) as repo:
        for identity, day, value, support_start in (
            (1, 24, 450, "2026-10-27T00:00:00+08:00"),
            (2, 25, 450, "2026-10-27T00:00:00+08:00"),
            (3, 26, 455, "2026-11-03T00:00:00+08:00")):
            at = f"2026-11-{day}T08:00:00+08:00"
            metadata = {"method": "passive_estimate", "algorithm_version": "synthetic-estimator-v1",
                "support_start": support_start, "support_end": "2026-11-24T00:00:00+08:00",
                "published_at": at}
            revision(repo, identity, "six_minute_walk_m", value, at, unit="m", metadata=metadata)
        data = result(repo, "2026-11-27T12:00:00+08:00")
    estimate = next(s for s in data["body"] if s["metric"] == "six_minute_walk_m")
    assert len(estimate["points"]) == 3
    support = [p["estimate_support"] for p in estimate["points"]]
    assert [s["repeated_publication"] for s in support] == [False, True, False]
    assert [s["overlaps_prior_window"] for s in support] == [False, True, True]
    period = estimate["periods"][-1]
    assert period["publication_count"] == 3
    assert period["distinct_known_support_windows"] == 2
    assert period["independent_measurement_count"] is None
    assert period["daily_points"] == []
    assert period["value"] == 455
    assert "不构成新增独立测量" in estimate["summary"]


def test_duplicate_same_task_position_in_one_session_cannot_enter_longitudinal_pairs(tmp_path):
    with closing(Repository(tmp_path / "duplicate-task.sqlite3")) as repo:
        service = TrainingService(repo)
        service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        training_session(service, datetime.fromisoformat("2026-11-10T17:00:00+08:00"), 9, extra_sets=False)
        with clock("2026-11-17T18:00:00+08:00"):
            session = service.start_session("同动作重复实例", started_at="2026-11-17T17:00:00+08:00")
            ambiguous = []
            for minute, reps in ((5, 10), (10, 6)):
                inst = service.add_exercise(session["id"], EXERCISE, CONDITION)
                row = service.add_set(inst["id"], {"completion_state": "completed", "load_value": 30,
                    "load_unit": "kg", "reps": reps, "rir": 2,
                    "ended_at": f"2026-11-17T17:{minute:02}:00+08:00"})
                ambiguous.append(row["set_uuid"])
            service.end_session(session["id"], ended_at="2026-11-17T17:45:00+08:00")
        training_session(service, datetime.fromisoformat("2026-11-24T17:00:00+08:00"), 8, extra_sets=False)
        data = result(repo, "2026-11-25T12:00:00+08:00")
    series = next(s for s in data["strength"] if s["position"] == 1)
    assert series["record_count"] == 4 and series["comparable_session_count"] == 2
    assert all(identity in {r for p in series["points"] for r in p["record_refs"]} for identity in ambiguous)
    assert not set(ambiguous) & set(series["comparison"]["reference"]["record_refs"])
    assert series["periods"][-2]["value"] is None
    assert len(data["context"]["clues"]) == 1
    assert data["context"]["clues"][0]["contrast_count"] == 1


def test_ended_copy_with_only_drafts_does_not_become_a_completed_training(tmp_path):
    with closing(Repository(tmp_path / "draft-count.sqlite3")) as repo:
        service = TrainingService(repo)
        service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        source, _ = training_session(service, datetime.fromisoformat("2026-11-17T17:00:00+08:00"), 10)
        with clock("2026-11-24T18:00:00+08:00"):
            copied = service.copy_session(source["id"], started_at="2026-11-24T17:00:00+08:00")
            service.end_session(copied["id"], ended_at="2026-11-24T17:45:00+08:00")
        data = result(repo, "2026-11-25T12:00:00+08:00")
    current = data["periods"][-1]["training"]
    assert current["started_sessions"] == 1
    assert current["completed_work_sets"] == 0
    assert current["completed_sessions"] == 0
    assert current["fair_completed_sessions"] == 0
    assert data["coverage"]["actual_completed_sessions"] == 1
    assert not [p for s in data["strength"] for p in s["points"] if p["session_id"] == copied["id"]]


def test_completion_after_calendar_boundary_is_attributed_to_actual_end(tmp_path):
    with closing(Repository(tmp_path / "cross-period-session.sqlite3")) as repo:
        service = TrainingService(repo)
        service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        with clock("2026-11-23T01:00:00+08:00"):
            session = service.start_session("周日开始周一结束", started_at="2026-11-22T23:45:00+08:00")
            inst = service.add_exercise(session["id"], EXERCISE, CONDITION)
            service.add_set(inst["id"], {"completion_state": "completed", "load_value": 30,
                "load_unit": "kg", "reps": 10, "rir": 2,
                "ended_at": "2026-11-23T00:05:00+08:00"})
            service.end_session(session["id"], ended_at="2026-11-23T00:15:00+08:00")
        data = result(repo, "2026-11-25T12:00:00+08:00")
    prior, current = [p["training"] for p in data["periods"][-2:]]
    assert prior["started_sessions"] == 1 and current["started_sessions"] == 0
    assert prior["completed_sessions"] == 0 and current["completed_sessions"] == 1
    assert prior["completed_work_sets"] == 0 and current["completed_work_sets"] == 1


def test_selected_session_keeps_prior_group_outside_display_boundary(tmp_path):
    from healthzip.workflows.multi_period import build_multi_period
    with closing(Repository(tmp_path / "session-straddles-display.sqlite3")) as repo:
        service = TrainingService(repo)
        service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        with clock("2026-11-16T01:00:00+08:00"):
            session = service.start_session("跨显示边界的训练", started_at="2026-11-15T23:45:00+08:00")
            inst = service.add_exercise(session["id"], EXERCISE, CONDITION)
            for at in ("2026-11-15T23:50:00+08:00", "2026-11-16T00:05:00+08:00"):
                service.add_set(inst["id"], {"completion_state": "completed", "set_type": "work",
                    "load_value": 30, "load_unit": "kg", "reps": 10, "rir": 2, "ended_at": at})
            service.end_session(session["id"], ended_at="2026-11-16T00:15:00+08:00")
        data = build_multi_period(repo, {"cutoff_time": "2026-11-25T12:00:00+08:00", "timezone": "Asia/Shanghai"},
            period="week", display_count=2)
    assert len(data["raw_training_records"]) == 2
    assert len(data["strength"]) == 1
    point = data["strength"][0]["points"][0]
    assert point["prior_completed_work_sets"] == 1
    assert sum(p["training"]["completed_work_sets"] for p in data["periods"]) == 1


def test_device_filter_is_applied_to_every_calendar_period_and_sleep_context(tmp_path):
    with closing(Repository(tmp_path / "source-filter.sqlite3")) as repo:
        service = TrainingService(repo)
        service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        training_session(service, datetime.fromisoformat("2026-11-24T17:00:00+08:00"), 10, extra_sets=False)
        for identity, source in ((1, "合成手表 A"), (2, "合成手表 B")):
            revision(repo, identity, "resting_heart_rate_bpm", 60 if identity == 1 else 90,
                     "2026-11-24T08:00:00+08:00", source=source)
            revision(repo, identity + 10, "sleep_stage", "asleepcore", "2026-11-24T07:00:00+08:00",
                     start="2026-11-23T23:00:00+08:00", source=source, unit="category")
        data = result(repo, "2026-11-25T12:00:00+08:00", sources=["合成手表 A"])
    assert {s["source"] for s in data["body"]} == {"合成手表 A"}
    assert all(r["source_name"] == "合成手表 A" for r in data["raw_body_records"])
    contexts = data["context"]["sessions"].values()
    assert all(sleep["source_identity"][0] == "合成手表 A" for c in contexts for sleep in c["sleep"])


def test_later_correction_and_reversion_do_not_change_earlier_cutoff(tmp_path):
    with closing(Repository(tmp_path / "revert-asof.sqlite3")) as repo:
        revision(repo, 1, "resting_heart_rate_bpm", 60, "2026-11-24T08:00:00+08:00")
        cutoff = "2026-11-25T08:00:00+08:00"
        original = result(repo, cutoff)
        revision(repo, 1, "resting_heart_rate_bpm", 64, "2026-11-24T08:00:00+08:00",
                 available="2026-11-25T09:00:00+08:00")
        corrected = result(repo, "2026-11-25T23:00:00+08:00")
        revision(repo, 1, "resting_heart_rate_bpm", 60, "2026-11-24T08:00:00+08:00",
                 available="2026-11-26T09:00:00+08:00")
        reverted = result(repo, "2026-11-26T23:00:00+08:00")
        assert result(repo, cutoff) == original
    assert original["body"][0]["periods"][-1]["value"] == 60
    assert corrected["body"][0]["periods"][-1]["value"] == 64
    assert reverted["body"][0]["periods"][-1]["value"] == 60


def test_recorded_before_training_is_distinct_from_known_before_training(tmp_path):
    with closing(Repository(tmp_path / "context-visibility.sqlite3")) as repo:
        service = TrainingService(repo)
        service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        session, sets = training_session(service, datetime.fromisoformat("2026-11-24T17:00:00+08:00"), 10)
        revision(repo, 1, "sleep_stage", "asleepcore", "2026-11-24T07:00:00+08:00",
            start="2026-11-23T23:00:00+08:00", unit="category", available="2026-11-24T20:00:00+08:00")
        revision(repo, 2, "resting_heart_rate_bpm", 60, "2026-11-24T08:00:00+08:00",
            available="2026-11-24T20:00:00+08:00")
        revision(repo, 3, "resting_heart_rate_bpm", 65, "2026-11-24T18:00:00+08:00")
        revision(repo, 4, "hrv_sdnn_ms", 40, "2026-11-24T09:00:00+08:00", unit="ms")
        fatigue = {"id": 1, "observed_at": "2026-11-23T22:00:00+00:00", "fatigue": 7}
        fixture_sql(repo.conn, "INSERT INTO source_revision(table_name,record_id,available_at,payload_json,temporal_provenance) "
            "VALUES('subjective_log',1,?,?,'synthetic_boundary_validation')",
            ("2026-11-24T08:00:00+08:00", json.dumps(fatigue)))
        data = result(repo, "2026-11-25T12:00:00+08:00")
    context = data["context"]["sessions"][str(session["id"])]
    assert len(data["context"]["sessions"]) == 1
    assert len(context["sleep"]) == 1
    assert context["sleep"][0]["events"][0]["known_before_training"] is False
    physiology = {o["source_record_id"]: o for o in context["physiology"]}
    assert physiology["health_sample:2"]["timing"] == "before_training"
    assert physiology["health_sample:2"]["known_before_training"] is False
    assert physiology["health_sample:3"]["timing"] == "after_training"
    assert physiology["health_sample:3"]["known_before_training"] is False
    assert physiology["health_sample:4"]["timing"] == "before_training"
    assert physiology["health_sample:4"]["known_before_training"] is True
    assert len(context["fatigue"]) == 1 and context["fatigue"][0]["known_before_training"] is True
    assert context["fatigue"][0]["value"] == 7
    pairs = [p for p in data["context"]["pairs"] if p["session_id"] == session["id"]]
    assert len(pairs) == len(sets) == 3
    assert all(p["session_context_ref"] == str(session["id"]) for p in pairs)
    assert all("sleep" not in p and "physiology" not in p for p in pairs)
