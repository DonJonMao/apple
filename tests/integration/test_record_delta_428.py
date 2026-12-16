"""Raw arithmetic is not retest authority or an implied zero."""

import pytest

from healthzip.workflows.observation_execution import recorded_delta


def originals():
    a = dict(
        id="a",
        revision=2,
        comparison_eligible=True,
        exercise_id="row",
        session_id="s1",
        session_exercise_id="row-1",
        set_position=2,
        unit="repetitions",
        value=6,
        occurred_at="2026-12-03T10:00:00+08:00",
        condition={"side": "left", "equipment": "machine-1"},
        exercise_position=1,
        mode="repetitions",
        load=45,
        load_unit="kg",
        load_basis="external_total_kg",
    )
    return a, dict(
        a,
        id="b",
        session_id="s2",
        session_exercise_id="row-2",
        occurred_at="2026-12-03T14:00:00+08:00",
        value=8,
        previous_actual_ref="a",
    )


@pytest.mark.parametrize(
    "invalid",
    [
        dict(value=None),
        dict(occurred_at="2026-12-03T02:00:00Z"),
        dict(previous_actual_ref="elsewhere"),
        dict(previous_uncertain=True),
        dict(comparison_eligible=False),
        dict(set_position=1),
        dict(exercise_position=0),
        dict(session_id="s1"),
        dict(unit="s"),
        dict(condition={"side": "right", "equipment": "machine-1"}),
        dict(revision=None),
        dict(load=50),
        dict(load_basis="per_dumbbell_kg"),
        dict(session_exercise_id=None),
    ],
)
def test_no_arithmetic_across_different_or_uncertain_originals(invalid):
    first, second = originals()
    assert recorded_delta(first, second) == 2
    assert recorded_delta(first, dict(second, **invalid)) is None
    assert recorded_delta(second, first) is None
