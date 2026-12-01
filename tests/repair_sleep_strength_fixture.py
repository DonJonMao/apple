"""The original Goal's six sessions, independent of the retained older fixture."""
from contextlib import closing
from datetime import datetime, timedelta

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from tests.product_refresh_fixture import training_session
from tests.sleep_strength_fixture import import_sleep

GOAL_SIX = ((3, 345, 8), (7, 450, 10), (10, 350, 9), (14, 455, 10), (17, 355, 10), (21, 445, 10))
GOAL_FLAT = ((3, 345, 10), (10, 455, 10), (17, 350, 10))


def make_goal_fixture(path, *, complete=True, flat=False, sleep=True):
    scenario = GOAL_FLAT if flat else GOAL_SIX
    first = datetime.fromisoformat("2026-11-01T00:00:00+08:00")
    with closing(Repository(path)) as repo:
        service = TrainingService(repo)
        service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        if sleep:
            specials = {day: minutes for day, minutes, _ in scenario}
            for index in range(-28, 22):
                day = first + timedelta(days=index)
                minutes = specials.get(day.day, 430 + (index + 28) % 5 * 10) if day.month == 11 else 430 + (index + 28) % 5 * 10
                import_sleep(repo, day, minutes, complete=complete if day.date().isoformat() == "2026-11-17" else True,
                    duplicate=index == -28)
        sessions, records = [], []
        for day, _, reps in scenario:
            session, sets = training_session(service, first.replace(day=day, hour=18), reps, extra_sets=False)
            sessions.append(session["id"])
            records.extend(row["set_uuid"] for row in sets)
    return {"cutoff_time": "2026-11-22T23:00:00+08:00", "timezone": "Asia/Shanghai",
        "sessions": sessions, "sets": records, "window_start": first.isoformat()}
