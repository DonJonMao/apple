"""Read and compare newly signed reviews for independent equipment and protocol scopes."""
from datetime import datetime

import pytest

from tests.equipment_review_fixture import CUTOFF, issue_equipment_review, seed_equipment_review
from tests.f1f4_target_fixture import BENCH, CHEST


def _signed_orders(tmp_path, **fixture_args):
    database = tmp_path / "synthetic.sqlite3"
    fixture = seed_equipment_review(database, **fixture_args)
    reviews = {order: issue_equipment_review(database, template) for order, template in fixture["templates"].items()}
    assert len({review["review_id"] for review in reviews.values()}) == len(reviews)
    for order, review in reviews.items():
        assert datetime.fromisoformat(review["cutoff_time"]) == CUTOFF
        assert [action["position"] for action in review["actions"]] == list(range(len(order)))
        assert [action["exercise_id"] for action in review["actions"]] == [BENCH] * len(order)
        assert [action["condition"]["equipment_instance_id"] for action in review["actions"]] == [
            fixture["equipment"][side] for side in order]
        assert [action["condition"]["reference_protocol"]["tempo"] for action in review["actions"]] == [
            fixture["condition"][side]["reference_protocol"]["tempo"] for side in order]
    return fixture, reviews


def _target(review, expected):
    target, = review["target_performance"]["targets"]
    assert target["target_id"] == CHEST
    assert target["attribution_basis"] == "declared_training_target"
    actual = tuple(target[key] for key in ("declared_exercise_count", "historical_exercise_count",
                                           "comparable_exercise_count", "status"))
    assert actual == expected
    exercise, = target["exercises"]
    assert exercise["instance_ids"] == [action["instance_id"] for action in review["actions"]]
    return exercise


def _valid_points(tracks):
    return [point for track in tracks for point in track["points"] if point["comparison_eligible"]]


def _trace_point(point, original):
    assert point["record_refs"] == [original["record_ref"]]
    assert (point["source_record_id"], point["revision"], point["session_id"]) == (
        original["row_id"], original["revision"], original["session_id"])
    assert (point["date"], int(point["recorded_load"]), point["recorded_unit"], point["value"]) == (
        original["at"][:10], original["load"], "kg", original["value"])


def _pairs(action, originals, sleeps):
    clues = [clue for clue in action["clues"] if clue["kind"] == "prior_sleep_pairs"]
    eligible = [(group, sleep) for group, sleep in zip(originals, sleeps) if sleep["case"] == "known"]
    if not eligible:
        assert clues == []
        return
    clue, = clues
    assert clue["distinct_sessions"] == len(eligible)
    for stream in clue["series"]:
        assert stream["equipment_instance_id"] == action["condition"]["equipment_instance_id"]
        assert stream["training_protocol"] == action["condition"]["reference_protocol"]
        assert stream["position"] == 1
    observations = [row for stream in clue["series"] for row in stream["observations"]]
    assert len(observations) == len(eligible)
    points = {ref: point for point in _valid_points(action["comparison_trajectories"]) for ref in point["record_refs"]}
    for row, (group, sleep) in zip(sorted(observations, key=lambda row: row["date"]), eligible):
        assert row["date"] == sleep["date"]
        assert (row["session_id"], row["reps"], row["sleep_minutes"]) == (group["session_id"], group["value"], sleep["minutes"])
        ref, = row["record_refs"]
        _trace_point(points[ref], group)
        assert (row["source_record_id"], row["revision"], int(row["recorded_load"]), row["recorded_unit"]) == (
            group["row_id"], group["revision"], group["load"], "kg")
        assert row["sleep_episode_id"].startswith("observed-sleep:")
        assert row["sleep_source_record_ids"] == [sleep["source_record_ref"]]
        source, = row["sleep_source_revisions"]
        assert source["record_ref"] == sleep["source_record_ref"]
        assert source["source_record_id"] == "synthetic-sleep-exporter:" + sleep["source_item_id"]
        assert source["available_at"] == sleep["available_at"] and len(source["revision_sha256"]) == 64


@pytest.mark.parametrize("history_side", ["A", "B"])
def test_equipment_review_target_direction_is_independent_of_plan_order(tmp_path, history_side):
    fixture, reviews = _signed_orders(tmp_path, a=(8, 10) if history_side == "A" else (),
                                      b=(8, 10) if history_side == "B" else ())
    for review in reviews.values():
        exercise = _target(review, (1, 1, 1, "single_exercise_only"))
        directional, = [track for track in exercise["tracks"] if track["direction"] != "insufficient"]
        assert (directional["direction"], directional["comparable_session_count"], directional["position"]) == ("higher", 2, 1)
        for point, original in zip(directional["points"], fixture["originals"][history_side], strict=True):
            _trace_point(point, original)
    assert reviews["AB"]["target_performance"]["targets"][0]["exercises"][0]["tracks"] == (
        reviews["BA"]["target_performance"]["targets"][0]["exercises"][0]["tracks"])


@pytest.mark.parametrize("history_side", ["A", "B"])
def test_equipment_review_card_sleep_pairs_require_its_own_qualified_groups(tmp_path, history_side):
    fixture, reviews = _signed_orders(tmp_path, a=(8, 10) if history_side == "A" else (),
                                      b=(8, 10) if history_side == "B" else ())
    for order, review in reviews.items():
        for side, action in zip(order, review["actions"], strict=True):
            _pairs(action, fixture["originals"][side], fixture["sleep"][side])
            if side == history_side:
                continue
            track, = action["comparison_trajectories"]
            assert track["comparable_session_count"] == 0
            assert not _valid_points([track])
            for point, original in zip(track["points"], fixture["originals"][history_side], strict=True):
                _trace_point(point, original)
                assert "review_physical_condition_incompatible" in point["comparison_limitations"]
            assert action["history"]["status"] == "history_not_comparable"
            assert fixture["originals"][history_side][-1]["record_ref"] in {
                row["set_uuid"] for row in action["history"]["records"]}


@pytest.mark.parametrize("protocol_only", [False, True], ids=["equipment", "tempo-with-same-equipment"])
def test_equipment_review_keeps_opposite_condition_directions_and_sleep_sources_separate(tmp_path, protocol_only):
    fixture, reviews = _signed_orders(tmp_path, b=(12, 9), protocol_only=protocol_only,
                                      history_dates={"A": (17, 18), "B": (20, 21)})
    expected = {tuple(row["record_ref"] for row in fixture["originals"][side]): direction
                for side, direction in {"A": "higher", "B": "lower"}.items()}
    for order, review in reviews.items():
        exercise = _target(review, (1, 1, 1, "single_exercise_only"))
        assert exercise["direction"] == "mixed"
        tracks = {tuple(point["record_refs"][0] for point in _valid_points([track])): track["direction"]
                  for track in exercise["tracks"] if track["comparable_session_count"]}
        assert tracks == expected
        for side, action in zip(order, review["actions"], strict=True):
            _pairs(action, fixture["originals"][side], fixture["sleep"][side])


@pytest.mark.parametrize("protocol_only", [False, True], ids=["equipment", "tempo-with-same-equipment"])
def test_interleaved_history_keeps_original_values_but_plan_cannot_bridge_conditions(tmp_path, protocol_only):
    fixture, reviews = _signed_orders(tmp_path, b=(12, 9), protocol_only=protocol_only, orders=("A", "AB", "BA"))
    originals = fixture["originals"]
    actual = sorted(originals["A"] + originals["B"], key=lambda row: row["at"])
    previous = {row["record_ref"]: prior["record_ref"] for prior, row in zip(actual, actual[1:])}
    for order, review in reviews.items():
        exercise = _target(review, (1, 1, 0, "insufficient"))
        assert exercise["direction"] == "insufficient"
        for side, action in zip(order, review["actions"], strict=True):
            _pairs(action, originals[side], fixture["sleep"][side])
            track, = [t for t in action["comparison_trajectories"] if t["comparable_session_count"]]
            assert track["direction"] == "insufficient"
            assert track["qualified_start"] == 1
            assert "review_interrupted_sequence" in track["comparison_limitations"]
            for point, original in zip(track["points"], originals[side], strict=True):
                _trace_point(point, original)
                assert point["previous_actual_ref"] == previous.get(original["record_ref"])


def test_equipment_review_does_not_pool_two_single_session_conditions(tmp_path):
    fixture, reviews = _signed_orders(tmp_path, a=(8,), b=(10,))
    for order, review in reviews.items():
        exercise = _target(review, (1, 1, 0, "insufficient"))
        assert exercise["direction"] == "insufficient"
        tracks = [track for track in exercise["tracks"] if track["comparable_session_count"]]
        assert len(tracks) == 2
        assert all((track["direction"], track["comparable_session_count"]) == ("insufficient", 1) for track in tracks)
        assert {point["record_refs"][0] for point in _valid_points(tracks)} == {
            groups[0]["record_ref"] for groups in fixture["originals"].values()}
        for side, action in zip(order, review["actions"], strict=True):
            _pairs(action, fixture["originals"][side], fixture["sleep"][side])


def test_equipment_review_identical_planned_instances_count_each_original_group_once(tmp_path):
    fixture, reviews = _signed_orders(tmp_path, orders=("AA",), corrected_a_reps=9)
    assert [(row["revision"], row["value"]) for row in fixture["originals"]["A"]] == [(2, 9), (1, 10)]
    review = reviews["AA"]
    exercise = _target(review, (1, 1, 1, "single_exercise_only"))
    track, = exercise["tracks"]
    assert (track["comparable_session_count"], track["comparable_day_count"], track["observed_session_count"]) == (2, 2, 2)
    for point, original in zip(track["points"], fixture["originals"]["A"], strict=True):
        _trace_point(point, original)
    for action in review["actions"]:
        _pairs(action, fixture["originals"]["A"], fixture["sleep"]["A"])


@pytest.mark.parametrize("case", ["unknown", "late", "incomplete"])
def test_equipment_review_excludes_unqualified_sleep_but_keeps_training_original(tmp_path, case):
    fixture, reviews = _signed_orders(tmp_path, sleep_cases={("A", 0): case})
    for order, review in reviews.items():
        _target(review, (1, 1, 1, "single_exercise_only"))
        first, second = (review["actions"][order.index(side)] for side in "AB")
        points = _valid_points(first["comparison_trajectories"])
        assert len(points) == 2
        _trace_point(points[0], fixture["originals"]["A"][0])
        _pairs(first, fixture["originals"]["A"], fixture["sleep"]["A"])
        _pairs(second, [], [])


def test_equipment_review_without_history_or_without_eligible_sleep_has_no_fake_pairs(tmp_path):
    for name, args, coverage in (
        ("empty", {"a": (), "b": ()}, (1, 0, 0, "insufficient")),
        ("no-pair", {"sleep_cases": {("A", 0): "late", ("A", 1): "incomplete"}}, (1, 1, 1, "single_exercise_only")),
    ):
        root = tmp_path / name
        root.mkdir()
        _, reviews = _signed_orders(root, **args)
        for review in reviews.values():
            _target(review, coverage)
            assert all(not any(clue["kind"] == "prior_sleep_pairs" for clue in action["clues"]) for action in review["actions"])
