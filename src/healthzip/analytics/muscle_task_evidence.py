"""Describe all examined tasks independently of the model's signing budget."""

from collections import defaultdict
from datetime import date

from healthzip.science.contracts import canonical_hash, finite, instant

MATCH_FIELDS = ("mode", "unit", "load", "load_unit", "load_basis", "normalized_load", "normalized_unit",
                "set_position", "exercise_position", "prior_completed_work_sets", "rir", "rir_interval",
                "rpe", "rpe_scale", "rest_seconds")

# These are observable movement tasks for the listed definition versions.
# They carry no anatomy claim or conversion across exercises and loads.
TASK_CLASS_VERSION = "training-task-classes-1"
TASK_CLASSES = {
    "horizontal_press": ("水平推举", ("barbell_bench_press", "dumbbell_incline_press", "smith_incline_press",
                                      "machine_chest_press", "push_up")),
    "vertical_pull": ("垂直拉", ("pull_up", "assisted_pull_up", "weighted_pull_up", "lat_pulldown")),
    "horizontal_row": ("水平划船", ("seated_cable_row", "barbell_bent_over_row", "single_arm_dumbbell_row",
                                     "elastic_band_row")),
}
_MOVEMENTS = {f"psa.ex.{exercise}": task for task, (_, exercises) in TASK_CLASSES.items() for exercise in exercises}


def task_class(exercise, definition_version):
    return _MOVEMENTS.get(exercise) if definition_version == 1 else None


def attribution_role(point):
    basis = point.get("attribution") or {}
    if basis.get("basis") == "declared_training_target":
        return "declared"
    return basis.get("role") if basis.get("role") in {"direct", "indirect"} else "unassigned"


def _reference(point):
    return {field: point.get(field) for field in (
        "id", "revision", "source_record_id", "source_event_id", "session_id", "date", "value", "unit",
        "load", "load_unit", "load_basis", "set_position", "exercise_position",
    )}


def _within_repeatability(points, values):
    bounds = points[0].get("same_task_repeatability") or {}
    lower, upper = finite(bounds.get("lower")), finite(bounds.get("upper"))
    return (bounds.get("fact_id") and lower is not None and upper is not None and lower < 0 < upper
            and all(point.get("same_task_repeatability") == bounds and point.get("unit") == bounds.get("unit")
                    for point in points) and max(values) - min(values) <= min(-lower, upper))


def _comparison(points, period):
    dates, sessions, originals = set(), set(), []
    for point in points:
        if point["date"] not in dates and point["session_id"] not in sessions:
            dates.add(point["date"])
            sessions.add(point["session_id"])
            originals.append(point)
    if len(originals) < 2 or period == "with_reference" and originals[-1]["phase"] != "in_period":
        return None
    values = [point["value"] for point in originals]
    rises = any(right > left for left, right in zip(values, values[1:]))
    falls = any(right < left for left, right in zip(values, values[1:]))
    if len(values) >= 3 and _within_repeatability(originals, values):
        pattern = "steady"
    else:
        pattern = "mixed" if rises and falls else "up" if rises else "down" if falls else "steady"
    if pattern == "steady" and len(values) < 3:
        return None
    return {"scope": period, "series_id": originals[0]["series_id"], "pattern": pattern,
            "independent_sessions": len(sessions), "span_days": (date.fromisoformat(originals[-1]["date"])
                - date.fromisoformat(originals[0]["date"])).days,
            "predeclared_reference": any(point["is_reference"] for point in originals),
            "originals": [_reference(point) for point in originals]}


def examined_actions(rows, plans, *, kind, presented_ids):
    """Keep action membership and full opposing evidence when details are sampled."""
    groups = defaultdict(list)
    names = {row["exercise_id"]: row["exercise"] for row in plans}
    for row in rows:
        groups[row["exercise_id"]].append(row)
        names[row["exercise_id"]] = row["exercise"]
    result = []
    for exercise_id, name in sorted(names.items()):
        points = sorted(groups[exercise_id], key=lambda row: (instant(row["occurred_at"]), str(row["id"])))
        period = points if kind == "pretraining" else [row for row in points if row["phase"] == "in_period"]
        roles = sorted({attribution_role(row) for row in points})
        direct = [row for row in points if attribution_role(row) in {"direct", "declared"}]
        tracks = defaultdict(list)
        for row in direct:
            if row["comparison_eligible"] and row.get("value") is not None and row.get("condition"):
                signature = canonical_hash([row["condition"], *(row.get(field) for field in MATCH_FIELDS)])
                tracks[(row["series_id"], signature)].append(row)
        comparisons = []
        for track in tracks.values():
            current = [row for row in track if row["phase"] == "in_period"]
            if kind == "pretraining":
                options = (_comparison(track, "before_session"),)
            elif not current:
                options = (_comparison(track, "reference_only"),)
            else:
                options = (_comparison(current, "in_period"),
                           _comparison(track, "with_reference") if len(current) != len(track) else None)
            comparisons.extend(option for option in options if option is not None)
        comparisons.sort(key=lambda row: (row["scope"] == "in_period", row["predeclared_reference"],
                                          row["independent_sessions"], row["span_days"], row["series_id"]), reverse=True)
        current_direct = [row for row in period if attribution_role(row) in {"direct", "declared"}]
        if not period:
            state = "no_record"
        elif not current_direct:
            state = "exposure_only"
        elif any(item["scope"] != "reference_only" for item in comparisons):
            state = "comparable"
        elif (any(not row["comparison_eligible"] for row in current_direct)
              or len({row["session_id"] for row in direct if row["comparison_eligible"]}) > 1):
            state = "conditions_limited"
        else:
            state = "no_comparable_history"
        classes = {task_class(exercise_id, (row.get("condition") or {}).get("definition_version")) for row in period}
        result.append({"exercise_id": exercise_id, "exercise": name, "state": state, "roles": roles,
                       "task_class": next(iter(classes)) if len(classes) == 1 else None,
                       "period_records": len(period), "period_sessions": len({row["session_id"] for row in period}),
                       "omitted_records": sum(row["id"] not in presented_ids for row in points),
                       "limitations": sorted({reason for row in period for reason in row["limitations"]}),
                       "comparisons": comparisons,
                       "originals": [_reference(row) if kind == "pretraining" else
                                     {**_reference(row), "attribution_role": attribution_role(row)} for row in points]})
    return result
