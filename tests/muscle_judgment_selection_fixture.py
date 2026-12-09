"""Controlled selection replies using only the comparison aliases on the wire."""

from __future__ import annotations

import json
from dataclasses import dataclass

from tests.muscle_judgment_model_fixture import expand_timeline_records

_DIRECTION_PATTERN = {"improving": "up", "declining": "down", "stable": "steady"}
_NEEDED_TOPIC = {"order": "order", "effort": "effort"}
_MATCHED = {"representative", "matched"}


@dataclass(frozen=True)
class _Option:
    alias: str
    exercise: str
    days: int
    recent: bool
    pattern: str
    weight: str


def _observed_pattern(values):
    changes = {1 if later > earlier else -1 for earlier, later in zip(values, values[1:]) if later != earlier}
    if changes == {1}:
        return "up"
    if changes == {-1}:
        return "down"
    return "mixed" if changes else "steady"


def _varies(rows, *fields):
    return any(any(row.get(field) != rows[0].get(field) for row in rows[1:]) for field in fields)


def _comparison_options(case, records):
    recent = set(case["recent_originals"])
    options = []
    for alias, comparison in case["comparisons"].items():
        track = case["tracks"].get(comparison.get("track"), {})
        originals = comparison.get("originals", [row[0] for row in track.get("timeline", ())])
        daily = {}
        for ref in originals:
            row = records[ref]
            if isinstance(row.get("relative_day"), (int, float)) and isinstance(row.get("value"), (int, float)):
                daily[row["relative_day"]] = row
        ordered = [daily[day] for day in sorted(daily)]
        exercise = track.get("exercise") or records[originals[0]]["action"]
        pattern, weight = "incomparable", "limited"
        if comparison["scope"] == "setup_contrast":
            weight = "equipment"
        elif len(ordered) >= 2:
            pattern = _observed_pattern([row["value"] for row in ordered])
            if _varies(ordered, "exercise_position", "prior_completed_work_sets"):
                weight = "order"
            elif _varies(ordered, "rir", "rir_interval", "rpe"):
                weight = "effort"
            elif _varies(ordered, "condition", "load", "load_unit", "set_position"):
                weight = "limited"
            else:
                weight = "representative" if any(row.get("predeclared_reference") is True for row in ordered) else "matched"
            if pattern == "steady":
                if weight not in _MATCHED:
                    pattern = "incomparable"
                elif len(ordered) < 3:
                    continue
        options.append(_Option(alias, exercise, len(ordered), bool(recent.intersection(originals)), pattern, weight))
    return options


def _transition(case, records, exercise):
    for track in case["tracks"].values():
        if track["exercise"] != exercise:
            continue
        originals = [ref for ref, _, phase, *_ in track["timeline"] if phase == "in_period"]
        if len(originals) < 3:
            continue
        first, last = originals[0], originals[-1]
        endpoints = records[first]["value"], records[last]["value"]
        middle = originals[1:-1]
        peak = max(middle, key=lambda ref: records[ref]["value"])
        trough = min(middle, key=lambda ref: records[ref]["value"])
        if records[peak]["value"] > max(endpoints):
            return {"points": [first, peak, last], "kind": "peak"}
        if records[trough]["value"] < min(endpoints):
            return {"points": [first, trough, last], "kind": "trough"}
    return None


def controlled_selection_response(request, *, direction="improving", confidence="moderate", action=None,
                                  mode="valid", candidate=None):
    """Supply a controlled response for the same browser paths as the prose fixture."""
    packet = json.loads(request["messages"][1]["content"])
    case, sources = packet["case"], packet["sources"]
    schema = request["response_format"]["json_schema"]["schema"]["properties"]["evidence"]
    evidence_shapes = schema.get("anyOf", [schema])
    has_primary = any("primary" in shape.get("properties", {}) for shape in evidence_shapes)
    records = expand_timeline_records(case)
    actions = case["action_options"]
    action_ref = action or next(iter(actions))
    if action_ref not in actions:
        action_ref = next(ref for ref, plan in actions.items() if plan["exercise"] == action)
    plan = actions[action_ref]
    exercise = plan["exercise"]
    methods = {}
    for source in sources.values():
        for ref, method in source["method_claims"].items():
            methods.setdefault(method["topic"], ref)
    fallback = methods.get("specificity") or next(iter(methods.values()))

    if mode == "turning_month":
        direction = "indeterminate"
    expected = _DIRECTION_PATTERN.get(direction)
    options = _comparison_options(case, records)
    supports = sorted(options, key=lambda row: (row.pattern == expected, row.weight in _MATCHED, row.days, row.recent),
                      reverse=True)
    opposing = {"up": "down", "down": "up", "steady": "mixed"}.get(expected)
    alternatives = [row for row in options if row.pattern == opposing or row.weight in {"equipment", "order", "effort"}]
    counter = max(alternatives, key=lambda row: (row.weight == "equipment", row.exercise == exercise, row.recent, row.days),
                  default=None)
    selected = {}
    for row in supports:
        if row != counter and (counter is None or row.exercise != counter.exercise or row.weight in _MATCHED):
            selected.setdefault(row.exercise, row)
    if not selected:
        selected[supports[0].exercise] = supports[0]

    def evidence(row, role):
        topic = _NEEDED_TOPIC.get(row.weight, "specificity")
        weight = row.weight if topic in methods else "limited"
        item = {"comparison": row.alias, "pattern": row.pattern, "weight": weight,
                "method": methods.get(topic, fallback)}
        return item if has_primary else {**item, "role": role}

    chosen = list(selected.values())
    if has_primary:
        matched = [row for row in chosen if case["comparisons"][row.alias].get("matched", row.weight in _MATCHED)
                   and (expected is None or row.pattern in {expected, "steady"})]
        chosen = matched or chosen[:1]
    chosen = chosen[:3]
    observations = [evidence(row, "support") for row in chosen]
    exception = evidence(counter, "counter") if counter and counter not in chosen else None
    covered = {row.exercise for row in chosen if row.days > 0}
    if counter and counter.days > 0:
        covered.add(counter.exercise)
    scope = "target_tasks" if len(covered) > 1 else "single_action" if covered else "insufficient"
    if mode == "foreign":
        observations[0]["comparison"] = "T999"
    if has_primary:
        observations = {"primary": observations[0], "secondary": observations[1:], "exception": exception}
    else:
        if exception:
            observations.append(exception)
        if schema.get("type") == "object":
            keyed_evidence = dict.fromkeys(case["comparisons"])
            for row in observations:
                keyed_evidence[row["comparison"]] = {key: value for key, value in row.items() if key != "comparison"}
            observations = keyed_evidence

    originals = [ref for ref, row in records.items() if row.get("action") == exercise
                 and row.get("comparable") is not False and row.get("relative_day") is not None]
    originals.sort(key=lambda ref: records[ref]["relative_day"])
    restoring_order = originals and any(row.exercise == exercise and row.weight == "order" for row in alternatives)
    baseline = (originals[0] if restoring_order else originals[-1]) if originals else None
    prior = case.get("prior_judgment")
    change = None
    if prior:
        new_records = prior.get("new_records") or []
        original = next((ref for ref in reversed(new_records) if ref in originals), new_records[-1] if new_records else None)
        status = ("unchanged" if direction == prior["direction"] else "reversed"
                  if {direction, prior["direction"]} == {"improving", "declining"} else "weakened")
        change = {"status": status, "original": original}
    return {"evidence": observations, "recent": case["recent_originals"][-3:],
            "transition": _transition(case, records, exercise) if mode == "turning_month" else None,
            "change": change, "sensitivity": chosen[0].alias, "direction": direction, "confidence": confidence,
            "judgment_scope": scope,
            "observe": {"action_ref": action_ref,
                        "kind": "review_existing_candidate" if candidate else "repeat_original_conditions",
                        "record": [plan.get("result_field") or "reps", "rir", "exercise_position"],
                        "focus": "order" if restoring_order else "repeatability", "baseline": baseline,
                        "candidate_ref": candidate}}
