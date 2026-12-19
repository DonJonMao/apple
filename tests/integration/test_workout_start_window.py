"""Workout allocation, physical completion and availability are separate checks."""
from contextlib import closing
from datetime import datetime, timedelta

import pytest

from healthzip.analytics.body_metrics import analyze_questions
from healthzip.analytics.workouts import (
    build_activity_profiles,
    calendar_workouts,
    scoped_workout_inventory,
)
from healthzip.db.repository import Repository
from tests.integration.test_v171_activity_progress import workout


@pytest.mark.parametrize("start,midnight,following,begin,finish,zone", [
    ("2026-11-01T00:00+08:00", "2026-11-02T00:00+08:00", "2026-11-03T00:00+08:00",
     "2026-11-01T23:57+08:00", "2026-11-02T00:05+08:00", "Asia/Shanghai"),
    ("2025-12-31T00:00+08:00", "2026-01-01T00:00+08:00", "2026-01-02T00:00+08:00",
     "2025-12-31T15:59:59.999999Z", "2025-12-31T16:15:00Z", "Asia/Shanghai"),
    ("2026-10-31T00:00-04:00", "2026-11-01T00:00-04:00", "2026-11-02T00:00-05:00",
     "2026-10-31T23:40-04:00", "2026-11-01T01:15-05:00", "America/New_York"),
    ("2025-12-31T00:00+08:00", "2026-01-01T00:00+08:00", "2026-01-02T00:00+08:00",
     "2025-12-31T09:00+08:00", "2025-12-31T09:15+08:00", "Asia/Shanghai"),
])
@pytest.mark.parametrize("delay", [-1, 1])
def test_workout_start_exclusive_end_with_inclusive_visibility(tmp_path, start, midnight, following, begin, finish, zone, delay):
    with closing(Repository(tmp_path / "db")) as repo:
        batch = repo.create_batch(file_sha256="test", file_name="synthetic", file_size=0, xml_member_path="")
        ended = datetime.fromisoformat(finish)
        visible = ended + timedelta(minutes=delay)
        identity = workout((repo, batch), 1, start=begin, end=finish, available=visible.isoformat())
        available = max(visible, ended)

        def check(first, last, at, expected):
            kwargs = dict(cutoff_time=at.isoformat(), window_start=first, window_end=last)
            records = [f"workout:{identity}"] if expected else []
            detail = scoped_workout_inventory(repo, **kwargs, timezone_name=zone)
            assert [f"workout:{r['id']}" for r in detail["rows"]] == records
            assert [r["record_id"] for r in calendar_workouts(repo, **kwargs)] == records
            profiles = build_activity_profiles(repo, **kwargs)["profiles"]
            assert [r["record_id"] for p in profiles for r in p["observations"]] == records
            question, = analyze_questions(repo, question_ids=["W3"], timezone_name=zone, **kwargs)
            assert [r["id"] for r in question["rows"] if r["type"] == "workout"] == records

        check(start, midnight, available - timedelta(microseconds=1), False)
        check(start, midnight, available, True)
        check(start, following, datetime.fromisoformat(following), True)
        check(midnight, following, datetime.fromisoformat(following), False)
