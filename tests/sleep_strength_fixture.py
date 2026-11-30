"""Synthetic source imports and actual training events for sleep/reps acceptance."""
from __future__ import annotations

from datetime import datetime, timedelta

from healthzip.db.repository import Repository
from healthzip.importers.incremental import import_json_payload
from healthzip.training.service import TrainingService
from tests.product_refresh_fixture import training_session

SIX = [(3, 345, 9), (6, 455, 10), (10, 350, 8), (13, 455, 11), (17, 355, 10), (20, 455, 10)]
FLAT = [(3, 345, 10), (10, 455, 10), (17, 350, 10)]
START = "2026-11-01T00:00:00+08:00"
CUTOFF = "2026-11-22T23:00:00+08:00"


def import_sleep(repo, day, minutes, *, available_at=None, source="合成主睡眠手表", duplicate=False,
                 declaration=True, classification="main", time_precision="instant",
                 namespace="synthetic-sleep-exporter", device="synthetic-watch"):
    end = day.replace(hour=7, minute=0, second=0, microsecond=0)
    start = end - timedelta(minutes=minutes)
    declared = end + timedelta(minutes=1)
    item = {"id": "sleep-" + day.date().isoformat(), "type": "HKCategoryTypeIdentifierSleepAnalysis",
        "value": "HKCategoryValueSleepAnalysisAsleep", "start": start.isoformat(), "end": end.isoformat(),
        "sourceName": source, "sourceVersion": "synthetic-v1", "device": device,
        "protocol_id": "synthetic-confirmed-main-v1", "event_time_precision": time_precision}
    if declaration:
        item["sleep_episode"] = {"id": "night-" + day.date().isoformat(), "start": start.isoformat(),
            "end": end.isoformat(), "classification": classification, "complete": True,
            "origin": "source_session", "declared_at": declared.isoformat()}
    before = repo.one("SELECT COALESCE(MAX(revision_id),0) AS n FROM source_revision")["n"]
    payload = {"samples": [item]}
    imported = import_json_payload(payload, repo, source_name=namespace, source_kind="canonical")
    assert imported.status == "completed" and imported.invalid == 0
    # SQLite's locally-observed clock belongs to today's test execution. This
    # synthetic fixture supplies an independent historical arrival time only
    # for revisions created by this normal import (never real user data).
    arrival = available_at or (end + timedelta(minutes=5)).isoformat()
    repo.conn.execute("UPDATE source_revision SET available_at=? WHERE revision_id>?", (arrival, before))
    repo.conn.commit()
    if duplicate:
        repeated = import_json_payload(payload, repo, source_name=namespace, source_kind="canonical")
        assert repeated.duplicate == 1 and repeated.new == 0
    return item


def make_sleep_strength(path, *, flat=False, extra_sets=False, training_hour=18):
    repo = Repository(path)
    service = TrainingService(repo)
    service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
    scenario = FLAT if flat else SIX
    special = {day: minutes for day, minutes, _ in scenario}
    first = datetime.fromisoformat(START)
    for index in range(-28, 22):
        day = first + timedelta(days=index)
        minutes = special.get(day.day, 430 + ((index + 28) % 5) * 10) if day.month == 11 else 430 + ((index + 28) % 5) * 10
        import_sleep(repo, day, minutes, duplicate=index == -28)
    sessions, sets = [], []
    for day, _, reps in scenario:
        at = first.replace(day=day, hour=training_hour)
        session, actuals = training_session(service, at, reps, extra_sets=extra_sets)
        sessions.append(session["id"])
        sets.extend(p["set_uuid"] for p in actuals)
    repo.close()
    return {"cutoff_time": CUTOFF, "timezone": "Asia/Shanghai", "sessions": sessions,
        "sets": sets, "window_start": START, "data": "synthetic_only",
        "manual_expected": {"candidate_sessions": len(scenario), "paired_sessions": len(scenario),
            "distinct_nights": len(scenario), "shorter_reps": [10, 10] if flat else [9, 8, 10],
            "typical_reps": [10] if flat else [10, 11, 10],
            "shorter_median": 10 if flat else 9, "typical_median": 10,
            "median_difference": 0 if flat else -1,
            "counterexample_dates": ["2026-11-03", "2026-11-17"] if flat else ["2026-11-17"]}}
