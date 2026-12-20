"""Seventeen distinct real training histories and seventeen body streams."""
from contextlib import closing
from datetime import datetime, timedelta

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from tests.integration.test_multi_period_boundaries import clock, revision
from tests.product_refresh_fixture import CONDITION


def make_catalog(path):
    expected = {"strength": {}, "body": {}}
    with closing(Repository(path)) as repo:
        service = TrainingService(repo)
        catalog_at = "2026-11-01T12:00:00+08:00"
        with clock(catalog_at):
            service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        for index in range(1, 18):
            name = f"轨迹动作{index:02d}"
            with clock(catalog_at):
                exercise = service.create_exercise(name, "repetitions", "smith", "plates_per_side_kg",
                    exercise_id=f"custom.catalog.{index:02d}")
            rows = []
            for day in (3, 17):
                at = datetime.fromisoformat(f"2026-11-{day:02d}T18:00:00+08:00")
                with clock((at + timedelta(hours=1)).isoformat()):
                    session = service.start_session(name, started_at=at.isoformat())
                    instance = service.add_exercise(session["id"], exercise["exercise_id"], CONDITION)
                    row = service.add_set(instance["id"], actual={"completion_state": "completed",
                        "set_type": "work", "load_value": 30, "load_unit": "kg", "reps": 10, "rir": 2,
                        "started_at": at.isoformat(), "ended_at": (at + timedelta(seconds=40)).isoformat()})
                    service.end_session(session["id"], ended_at=(at + timedelta(minutes=40)).isoformat())
                rows.append({"date": at.date().isoformat(), "set_uuid": row["set_uuid"],
                    "session_id": session["id"], "reps": 10})
            expected["strength"][name] = rows
            source = f"合成身体{index:02d}"
            points = []
            for day in (3, 17):
                identity = index * 100 + day
                value = 50 + index
                revision(repo, identity, "resting_heart_rate_bpm", value,
                    f"2026-11-{day:02d}T08:00:00+08:00", source=source)
                points.append({"date": f"2026-11-{day:02d}", "value": value,
                    "record_ref": f"health_sample:{identity}"})
            expected["body"][source] = points
            # Finish this source import before starting another synthetic
            # session. A nested training service cannot commit our outer SQL.
            repo.conn.commit()
    return {"cutoff_time": "2026-11-22T23:00:00+08:00", "timezone": "Asia/Shanghai",
            "expected": expected}
