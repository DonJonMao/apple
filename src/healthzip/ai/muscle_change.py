"""Derive the change between signed judgments on a comparable outcome."""

CHANGE_BASES = (
    "new_observations", "condition_explanation_weakened", "condition_explanation_supported",
    "revised_coverage", "different_window",
)

_DIRECTIONS = {"improving", "declining", "stable", "indeterminate"}
_CONFIDENCE = {"limited": 0, "moderate": 1, "strong": 2}


def _scope_boundary(prior, scope, exercise_ids):
    previous = prior.get("judgment_scope")
    if previous in (None, "insufficient") or scope in (None, "insufficient"):
        return None
    if previous != scope:
        return "judgment_scope_changed"
    prior_exercises = set(prior.get("exercise_ids") or ())
    if previous == "single_action" and prior_exercises and prior_exercises != set(exercise_ids):
        return "judged_exercise_changed"
    return None


def direction_change(prior, direction, confidence, *, scope=None, exercise_ids=()):
    """The workflow supplies a prior only after checking target and outcome compatibility."""
    previous = prior["direction"]
    if boundary := _scope_boundary(prior, scope, exercise_ids):
        return {"status": "incomparable", "boundary": boundary, "previous_direction": previous,
                "direction": direction, "previous_confidence": prior.get("confidence"),
                "confidence": confidence, "confidence_change": None}
    if previous == direction:
        status = "unchanged"
    elif {previous, direction} == {"improving", "declining"}:
        status = "reversed"
    elif previous == "indeterminate":
        status = "first_determined"
    elif direction == "indeterminate":
        status = "no_longer_determined"
    else:
        status = "changed"
    before = prior.get("confidence")
    confidence_change = None
    if before in _CONFIDENCE and confidence in _CONFIDENCE:
        difference = _CONFIDENCE[confidence] - _CONFIDENCE[before]
        confidence_change = "increased" if difference > 0 else "decreased" if difference < 0 else "unchanged"
    return {"status": status, "previous_direction": previous, "direction": direction,
            "previous_confidence": before, "confidence": confidence, "confidence_change": confidence_change}


def valid_direction_change(value, prior, direction, confidence, *, scope, exercise_ids):
    if prior.get("direction") not in _DIRECTIONS:
        return value is None
    if value is None:
        return False
    return all(value.get(key) == expected for key, expected in direction_change(prior, direction, confidence, scope=scope, exercise_ids=exercise_ids).items())
