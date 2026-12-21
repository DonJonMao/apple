"""Match a prior observation per task even if the most recent issue omits it."""
from contextlib import closing
from copy import deepcopy
from datetime import timedelta

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.observation_followup import bind_observation_followups
from tests.integration.test_followup_conditions import _week
from tests.integration.test_highlight_scope_4292 import _write
from tests.integration.test_observation_followup_index import (
    _observation_entry,
    _save_observation_review,
)
from tests.muscle_judgment_fixture import BENCH, CHEST, FLY, training_clock


@pytest.mark.parametrize("other_exercise, position", [(FLY, 1), (BENCH, 2)])
def test_newer_review_of_another_task_cannot_hide_bench(tmp_path, other_exercise, position):
    with closing(Repository(tmp_path / "tasks.db")) as repo:
        bench = _observation_entry("completed")
        _save_observation_review(repo, "bench", bench)
        other = deepcopy(bench)
        other["scope"]["cutoff_time"] = "2026-12-01T18:00:00+08:00"
        fact, = other["descriptive_facts"]
        action, = other["observation_actions"]
        for row in (action, fact):
            row.update(condition_key="different", exercise_id=other_exercise, set_position=position)
        fact["points"][0]["id"] = action["baseline"]["id"] = "different-set"
        _save_observation_review(repo, "other", other, at="2026-12-01T19:00:00+08:00")
        current = deepcopy(bench)
        current["scope"]["cutoff_time"] = "2026-12-03T18:00:00+08:00"
        points = current["descriptive_facts"][0]["points"]
        points.append(dict(points[0], id="third", session_id=3, date="2026-12-02",
                           occurred_at="2026-12-02T18:00:00+08:00", value=12))
        current["observation_actions"][0]["baseline"] = points[-1]
        bind_observation_followups(repo, [current])
        result = next(a for a in current["observation_actions"] if a["condition_key"] == "same-condition")
        assert result["prior_observation"]["source_id"] == "bench"
        assert result["prior_observation"]["baseline"]["id"] == "old-set"
        assert result["followup"]["record_ids"] == ["third"]
        assert result["status"] == "observed_rise"


@pytest.mark.parametrize("fly", ["absent", "after", "before"])
def test_bench_followup_uses_actual_preceding_work(tmp_path, monkeypatch, fly):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "actuals.db")) as repo:
        service = TrainingService(repo)
        with training_clock("2026-10-01T12:00:00+08:00"):
            for exercise in (BENCH, FLY):
                key = "sim-" + exercise
                service.create_equipment(key, service.get_exercise(exercise)["equipment_type"],
                                         equipment_id=key)
        originals = {}
        for day, reps in ((11, 12), (18, 15)):
            with training_clock(f"2026-11-{day}T17:00:00+08:00") as clock:
                sid = service.start_session(session_goals={"muscle_target_ids": [CHEST]})["id"]
                exercises = [BENCH]
                if day == 18 and fly != "absent":
                    exercises.insert(int(fly == "after"), FLY)
                for ex in exercises:
                    bench = ex == BENCH
                    groups = list(_write(service, sid, clock, ex, 60 if bench else 4,
                                         [reps] * 3 if bench else [8], primary=bench,
                                         limited=False, shared=False, targets=None))
                    if bench:
                        originals[day] = [key for key, _ in groups]
                clock[0] += timedelta(minutes=2)
                service.end_session(sid, ended_at=clock[0].isoformat())
            if day == 11:
                issue, _ = _week(repo, 9)
        _, summary = _week(repo, 16)
        actions = {a["set_position"]: a for a in summary["actions"] if a["exercise_id"] == BENCH}
        assert set(actions) == {1, 2, 3}
        for i in range(3):
            item = actions[i+1]
            prior = item["prior_observation"]
            assert prior["source_id"] == issue
            assert prior["baseline"]["id"] == originals[11][i]
            assert item["followup"]["record_ids"][-1] == originals[18][i]
            if fly == "before":
                assert item["status"] == "observed_under_changed_conditions"
            else:
                assert item["status"] == "observed_rise"
                assert (item["followup"]["before"], item["followup"]["after"]) == (12, 15)


@pytest.mark.parametrize("reverse", [False, True])
def test_conflicting_anchors_at_same_horizon_are_not_chosen_by_insert_order(tmp_path, reverse):
    with closing(Repository(tmp_path / "tie.db")) as repo:
        first = _observation_entry("completed")
        other = deepcopy(first)
        other["descriptive_facts"][0]["points"][0]["id"] = "another-set"
        other["observation_actions"][0]["baseline"]["id"] = "another-set"
        other["observation_actions"][0]["finding_refs"] = ["another-set"]
        entries = [("first", first), ("other", other)]
        for identity, entry in reversed(entries) if reverse else entries:
            _save_observation_review(repo, identity, entry)
        current = deepcopy(first)
        current["scope"]["cutoff_time"] = "2026-12-03T18:00:00+08:00"
        bind_observation_followups(repo, [current])
        assert current["unverified_history"]
        assert "prior_observation" not in current["observation_actions"][0]
