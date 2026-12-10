"""Formal versioned review coverage for planned actions, history and comparative directions."""
from contextlib import closing
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from healthzip.db.repository import Repository
from healthzip.training import service as training_service
from healthzip.training import session_review
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from tests.f1f4_target_fixture import (
    BACK,
    BENCH,
    CHEST,
    SECOND,
    THIRD,
    issue_target_review,
    seed_target_history,
    two_action_history,
)

CUTOFF = datetime.fromisoformat("2026-11-22T22:00:00+08:00")


def issue(tmp_path, input_history, **kwargs):
    database = tmp_path / "synthetic.sqlite3"
    template, originals = seed_target_history(database, CUTOFF, input_history, **kwargs)
    return issue_target_review(database, template, CUTOFF), originals


def coverage(target):
    return (target["declared_exercise_count"], target["historical_exercise_count"],
            target["comparable_exercise_count"], target["status"])


def test_f4_within_one_action_stays_separate_from_single_observation(tmp_path):
    review, originals = issue(tmp_path, two_action_history())
    target, = review["target_performance"]["targets"]
    bench, second = target["exercises"]
    assert coverage(target) == (2, 2, 1, "single_exercise_only")
    assert target["attribution_basis"] == "declared_training_target"
    assert review["muscle_coverage"]["status"] == "unavailable"
    assert [action["exercise_id"] for action in review["actions"]] == [BENCH, SECOND]
    assert [datetime.fromisoformat(action["cutoff_time"]) for action in review["actions"]] == [CUTOFF] * 2
    assert bench["direction"] == "mixed" and second["direction"] == "insufficient"
    tracks = {str(track["points"][0]["recorded_load"]): track for track in bench["tracks"]}
    assert {load: (track["direction"], [point["value"] for point in track["points"]]) for load, track in tracks.items()} == {
        "40": ("higher", [8, 12]), "60": ("lower", [10, 8])}
    single, = second["tracks"]
    original, = [item for item in originals if item["exercise_id"] == SECOND]
    point, = single["points"]
    assert point["value"] == 7 and point["record_refs"] == [original["record_ref"]]
    assert point["revision"] == original["revision"] and single["direction"] == "insufficient"
    assert single["comparable_session_count"] == 1
    assert [item["exercise_id"] for item in review["muscle_coverage"]["comparable_exercises"]] == [BENCH, SECOND]
    assert [item["exercise_id"] for item in review["muscle_coverage"]["directional_exercises"]] == [BENCH]


@pytest.mark.parametrize("histories,expected", [
    (two_action_history((7, 9), mixed=False), (2, 2, 2, "concordant")),
    (two_action_history((9, 7), mixed=False), (2, 2, 2, "mixed")),
    (two_action_history((7, 9)), (2, 2, 2, "within_exercise_mixed")),
    ([(-5, 18, BENCH, 60, (8,)), (-4, 18, SECOND, 60, (7,))], (2, 2, 0, "insufficient")),
    ([(-5, 9, BENCH, 60, (8,)), (-5, 18, BENCH, 60, (10,))], (2, 1, 0, "insufficient")),
], ids=["same-direction", "opposite", "mixed-within-first", "single-each", "same-day-multiple"])
def test_f4_direction_requires_independent_eligible_exercise_histories(tmp_path, histories, expected):
    review, original = issue(tmp_path, histories)
    target, = review["target_performance"]["targets"]
    assert coverage(target) == expected
    if len({item["at"][:10] for item in original}) == 1:
        track, = target["exercises"][0]["tracks"]
        assert track["comparable_session_count"] == 2 and track["direction"] == "insufficient"
        assert {ref for point in track["points"] for ref in point["record_refs"]} == {item["record_ref"] for item in original}


def test_f4_repeated_instances_and_two_set_positions_count_one_exercise(tmp_path):
    review, _ = issue(tmp_path, [(-5, 18, BENCH, 60, (8, 10)), (-2, 18, BENCH, 60, (10, 8))],
                      plan=(BENCH, BENCH, SECOND))
    target, = review["target_performance"]["targets"]
    assert coverage(target) == (2, 1, 1, "single_exercise_only")
    bench = target["exercises"][0]
    assert len(bench["instance_ids"]) == 2
    assert {(track["position"], track["direction"]) for track in bench["tracks"]} == {(1, "higher"), (2, "lower")}


@pytest.mark.parametrize("mode,unit", [("duration", "s"), ("distance", "m")])
def test_f4_targets_count_timed_or_measured_actions_and_keep_unassigned_ambiguous(tmp_path, mode, unit):
    review, _ = issue(tmp_path, two_action_history((30, 45), mixed=False), plan=(BENCH, SECOND, THIRD),
                      split_targets=True, second_mode=mode)
    summary = review["target_performance"]
    targets = {target["target_id"]: target for target in summary["targets"]}
    assert {target: coverage(row) for target, row in targets.items()} == {
        CHEST: (1, 1, 1, "single_exercise_only"), BACK: (1, 1, 1, "single_exercise_only")}
    track, = targets[BACK]["exercises"][0]["tracks"]
    assert track["unit"] == unit and [point["value"] for point in track["points"]] == [30, 45]
    unassigned, = summary["unassigned_actions"]
    assert unassigned["status"] == "ambiguous" and set(unassigned["possible_target_ids"]) == {CHEST, BACK}


@pytest.mark.parametrize("legacy_version", ["session-pretraining-review-1.0.0", "session-pretraining-review-1.3.0",
                                           "session-pretraining-review-1.4.0"])
def test_f4_review_schema_upgrade_retains_request_replay_and_first_work_binding(tmp_path, legacy_version):
    database = tmp_path / "synthetic.sqlite3"
    template, _ = seed_target_history(database, CUTOFF, two_action_history())
    clock = CUTOFF

    def stamp(value=None):
        return timestamp(value) if value is not None else clock.isoformat()

    with (closing(Repository(database)) as repo, patch.object(training_service, "timestamp", stamp),
          patch.object(session_review, "timestamp", stamp)):
        svc = TrainingService(repo)
        session = svc.start_session(template_id=template)
        root = tmp_path / "knowledge"

        def capture(identity, *, session_id=session["id"]):
            return session_review.capture_request(repo, session_id, request_id=identity, knowledge_root=root)

        version = session_review.VERSION
        assert version == "session-pretraining-review-1.5.0"
        with patch.object(session_review, "VERSION", legacy_version):
            request = capture("original-request")
            old = session_review.issue_review(repo, request)["review"]
        assert old["schema_version"] == legacy_version
        assert session_review.review_state(repo, session["id"], knowledge_root=root)["review"] == old
        assert capture("original-request") == request
        assert session_review.issue_review(repo, request)["review"] == old
        clock += timedelta(minutes=1)
        new = session_review.issue_review(repo, capture("new-schema-request"))["review"]
        assert new["schema_version"] == version and new["review_id"] != old["review_id"]
        assert session_review.load_review(repo, session["id"], old["review_id"]) == old
        clock += timedelta(minutes=1)
        first_target = session["exercises"][0]["sets"][0]
        svc.edit_set(first_target["set_uuid"], {"completion_state": "in_progress", "started_at": stamp()},
                     base_revision=first_target["revision"])
        view = session_review.review_state(repo, session["id"], knowledge_root=root)
        assert view["status"] == "locked" and view["review"]["review_id"] == new["review_id"]
        clock += timedelta(minutes=1)
        started = session_review.issue_review(repo, capture("after-work"))
        assert started["status"] == "started" and started["review_id"] == new["review_id"]
