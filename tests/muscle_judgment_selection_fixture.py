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


def _transition(case, records):
    for track in case["tracks"].values():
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


def _allows_item(rule, evidence):
    for option in rule.get("anyOf", (rule,)):
        properties = option.get("properties")
        if properties and all(value in properties[key]["enum"] for key, value in evidence.items()):
            return True
    return False


def controlled_selection_response(request, *, direction="improving", confidence="moderate", action=None,
                                  mode="valid", candidate=None):
    """Supply a controlled response for the same browser paths as the prose fixture."""
    packet = json.loads(request["messages"][1]["content"])
    case, sources = packet["case"], packet["sources"]
    response_fields = request["response_format"]["json_schema"]["schema"]["properties"]
    schema = response_fields["evidence"]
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

    def evidence(row, role):
        topic = _NEEDED_TOPIC.get(row.weight, "specificity")
        weight = row.weight if topic in methods else "limited"
        item = {"comparison": row.alias, "pattern": row.pattern, "weight": weight,
                "method": methods.get(topic, fallback)}
        return item if has_primary else {**item, "role": role}

    opposing = {"up": "down", "down": "up", "steady": "mixed"}.get(expected)
    alternatives = [row for row in options if row.pattern == opposing or row.weight in {"equipment", "order", "effort"}]
    if has_primary:
        alternatives = [row for row in alternatives if any(
            _allows_item(shape["properties"]["exception"], evidence(row, "counter")) for shape in evidence_shapes
        )]
    counter = max(alternatives, key=lambda row: (row.weight == "equipment", row.exercise == exercise, row.recent, row.days),
                  default=None)
    if has_primary:
        permitted = [
            (row, shape) for row in supports
            for shape in evidence_shapes if _allows_item(shape["properties"]["primary"], evidence(row, "support"))
        ]
        primary, shape = next((pair for pair in permitted if pair[0] != counter), permitted[0])
        if primary == counter:
            counter = None
        secondary = shape["properties"]["secondary"]
        selected = {}
        for row in supports:
            if (row != counter and row.exercise != primary.exercise and (expected is None or row.pattern in {expected, "steady"})
                    and _allows_item(secondary["items"], evidence(row, "support"))):
                selected.setdefault(row.exercise, row)
        chosen = [primary, *list(selected.values())[:secondary["maxItems"]]]
    else:
        selected = {}
        for row in supports:
            if row != counter and (counter is None or row.exercise != counter.exercise or row.weight in _MATCHED):
                selected.setdefault(row.exercise, row)
        chosen = list(selected.values())[:3] or supports[:1]
    observations = [evidence(row, "support") for row in chosen]
    exception = evidence(counter, "counter") if counter and counter not in chosen else None
    covered = {row.exercise for row in chosen if row.days > 0}
    if not has_primary and counter and counter.days > 0:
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

    probe = None
    if exception and exception["weight"] == "order":
        probes = case["comparisons"][exception["comparison"]].get("planned_order_probe", {})
        if probes:
            action_ref = action_ref if action_ref in probes else next(iter(probes))
            plan = actions[action_ref]
            exercise = plan["exercise"]
            probe = probes[action_ref]
    originals = [ref for ref, row in records.items() if row.get("action") == exercise
                 and row.get("comparable") is not False and row.get("relative_day") is not None]
    originals.sort(key=lambda ref: records[ref]["relative_day"])
    order_baselines = plan.get("order_baseline_options", ())
    restoring_order = probe or (order_baselines and
                               any(row.exercise == exercise and row.weight == "order" for row in alternatives))
    baseline = order_baselines[0] if restoring_order and order_baselines else (originals[-1] if originals else None)
    recent_allowed = response_fields["recent"]["items"].get("enum", case["recent_originals"])
    recent = [ref for ref in case["recent_originals"] if ref in recent_allowed][-3:]
    if probe:
        baseline = probe["new_original"]
        if baseline not in recent:
            recent = [*recent[-2:], baseline]
    prior = case.get("prior_judgment")
    change = None
    if prior:
        new_records = prior.get("new_records") or []
        original = baseline if probe else next(
            (ref for ref in reversed(new_records) if ref in originals), new_records[-1] if new_records else None
        )
        status = ("unchanged" if direction == prior["direction"] else "reversed"
                  if {direction, prior["direction"]} == {"improving", "declining"} else "weakened")
        change = {"status": status, "original": original}
    turns = case["comparisons"][chosen[0].alias].get("turning_points") if chosen[0].pattern != "steady" else None
    transition = turns[0] if turns else _transition(case, records) if mode == "turning_month" else None
    result = {"evidence": observations, "recent": recent, "transition": transition,
              "change": change, "sensitivity": chosen[0].alias, "direction": direction, "confidence": confidence,
              "observe": {"action_ref": action_ref,
                          "kind": "review_existing_candidate" if candidate else "repeat_original_conditions",
                          "record": [plan.get("result_field") or "reps", "rir", "exercise_position"],
                          "focus": "order" if restoring_order else "repeatability", "baseline": baseline,
                          "candidate_ref": candidate}}
    if "judgment_scope" in response_fields:
        result["judgment_scope"] = scope
    return result
