"""Synthetic calendar distributions for the November product refresh."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from unittest.mock import patch

from healthzip.db.repository import Repository
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from tests.synthetic_arrival import fixture_sql, publication_at

EXERCISE = "psa.ex.smith_incline_press"
CONDITION = {"equipment_instance_id": "synthetic-smith", "load_basis": "plates_per_side_kg",
    "load_basis_confirmed": True, "side": "bilateral", "repetition_semantics": "full_repetitions",
    "rom_protocol": "synthetic-full-rom", "settings": {"bench": 30}, "settings_confirmed": True}
TRAJECTORIES = {
    "fluctuating": [10, 11, 10, 11, 10, 11, 11, 10],
    "progressing": [5, 6, 7, 8, 9, 10, 11, 10],
    "declining": [17, 16, 15, 14, 13, 12, 11, 10],
}


def health_point(repo, record_id, day, value, *, kind="resting_heart_rate_bpm", source="合成手表", metadata=None):
    at = day.replace(hour=8)
    unit = "ms" if kind == "hrv_sdnn_ms" else "kg" if kind == "body_mass_kg" else "count/min"
    row = {"id": record_id, "canonical_type": kind, "raw_type": kind, "raw_value": str(value),
        "normalized_value": value, "raw_unit": unit, "normalized_unit": unit,
        "source_name": source, "device": "synthetic-watch", "source_version": "synthetic-v1",
        "start_utc": at.isoformat(), "end_utc": at.isoformat(),
        "metadata_json": json.dumps(metadata or {"protocol_id": "synthetic-morning"}), "record_status": "active"}
    fixture_sql(repo.conn, "INSERT INTO source_revision(table_name,record_id,available_at,payload_json,temporal_provenance) VALUES('health_sample',?,?,?,'synthetic_product_acceptance')",
        (record_id, at.isoformat(), json.dumps(row)))


def training_session(service, at, reps, *, load=30, rir=2, extra_sets=True, condition=None):
    recorded = (at + timedelta(hours=1)).isoformat()
    with patch("healthzip.training.service.timestamp", side_effect=lambda value=None: timestamp(value) if value else recorded), publication_at(recorded):
        session = service.start_session("胸 A", started_at=at.isoformat())
        instance = service.add_exercise(session["id"], EXERCISE, CONDITION if condition is None else condition)
        sets = []
        for index, repetitions in enumerate([reps, max(0, reps - 1), max(0, reps - 2)] if extra_sets else [reps]):
            started = at + timedelta(minutes=3 + 4 * index)
            sets.append(service.add_set(instance["id"], actual={"completion_state": "completed", "set_type": "work",
                "load_value": load, "load_unit": "kg", "reps": repetitions, "rir": rir,
                "started_at": started.isoformat(), "ended_at": (started + timedelta(seconds=40)).isoformat()}))
        service.end_session(session["id"], ended_at=(at + timedelta(minutes=45)).isoformat())
    return session, sets


def make_trajectory(path, values=None, *, period="week", body_values=None, missing=(), extra_sets=True):
    values = values or TRAJECTORIES["progressing"]
    cutoff = datetime.fromisoformat("2026-11-29T23:00:00+08:00")
    repo = Repository(path)
    service = TrainingService(repo)
    service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
    sessions, dates = [], []
    for i, value in enumerate(values):
        if period == "week":
            at = (cutoff - timedelta(weeks=len(values) - i - 1)).replace(hour=17)
            days = [at]
        else:
            # Genuine month-within-session distributions: three dates in each
            # month; a single low outlier is not selected as its representative.
            ordinal = cutoff.year * 12 + cutoff.month - 1 - (len(values) - i - 1)
            at = cutoff.replace(year=ordinal // 12, month=ordinal % 12 + 1, day=6, hour=17)
            days = [at, at.replace(day=15), at.replace(day=24)]
        if i in missing:
            continue
        for j, day in enumerate(days):
            repetitions = value + (1 if j == 1 else 0)
            session, _ = training_session(service, day, repetitions, extra_sets=extra_sets)
            sessions.append(session["id"])
            dates.append(day.date().isoformat())
        heart = body_values[i] if body_values else 59 + i
        for d in range(3):
            health_point(repo, 1 + i * 10 + d, at - timedelta(days=d), heart)
        # Finish this period's manual observations before the next simulated
        # training clock. Do not leave all later sessions in today's outer commit.
        repo.conn.commit()
    repo.close()
    return {"cutoff_time": cutoff.isoformat(), "timezone": "Asia/Shanghai", "period": period,
        "data": "synthetic_only", "sessions": sessions, "training_dates": dates}
