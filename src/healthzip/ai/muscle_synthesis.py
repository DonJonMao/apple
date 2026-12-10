"""Validate the scope of a model judgment against the complete exercise inventory."""

from healthzip.analytics.muscle_task_evidence import TASK_CLASS_VERSION, TASK_CLASSES

BASES = ("concordant", "longer_repeated_evidence", "predeclared_representative", "balanced_conflict", "limited_scope")
_EXPOSURE_STATES = {"exposure_only", "no_record"}
_PATTERN = {"improving": "up", "declining": "down", "stable": "steady"}


def wire_inventory(examined, aliases):
    return {aliases[row["exercise_id"]]: {
        "state": row["state"], "task_class": row["task_class"], "roles": row["roles"],
        "period_sessions": row["period_sessions"], "omitted_records": row["omitted_records"],
        "compared": [{key: item[key] for key in ("scope", "pattern", "independent_sessions", "span_days",
                                                "predeclared_reference")} for item in _relevant(row)],
    } for row in examined}


def _relevant(row):
    options = row["comparisons"]
    primary = [item for item in options if item["scope"] in {"in_period", "before_session"}]
    reference = "reference_only" if row["state"] == "no_record" else "with_reference"
    return primary or [item for item in options if item["scope"] == reference]


def request_synthesis(case):
    return sum(row["state"] not in _EXPOSURE_STATES or bool({"declared", "direct"}.intersection(row["roles"]))
               for row in case.get("examined_actions", {}).values()) > 1


def _advantage(lead, counter, basis):
    if basis == "predeclared_representative":
        return (lead["predeclared_reference"] and not counter["predeclared_reference"]
                and lead["independent_sessions"] >= 3)
    return (basis == "longer_repeated_evidence"
            and lead["independent_sessions"] > counter["independent_sessions"]
            and lead["span_days"] > counter["span_days"]
            and (not counter["predeclared_reference"] or lead["predeclared_reference"]))


def _possible_synthesis(lead_evidence, member_evidence, pattern):
    if len(member_evidence) < 2 or not lead_evidence or any(not evidence for evidence in member_evidence):
        return []
    contrary = [item for group in member_evidence for item in group if item["pattern"] != pattern]
    if not contrary:
        return ["concordant"]
    if pattern == "steady":
        return []
    return [basis for basis in ("longer_repeated_evidence", "predeclared_representative")
            if any(all(_advantage(lead, rival, basis) for rival in contrary) for lead in lead_evidence)]


def available_scopes(case, comparisons):
    """Give the provider only scopes for which some legal evidence selection exists."""
    assessed = case.get("examined_actions", {})
    if not assessed:
        return {}
    from .muscle_selection import _DIRECTION_SUPPORT

    active = {ref: item for ref, item in assessed.items() if item["state"] not in _EXPOSURE_STATES}
    by_class = {key: [row["compared"] for row in active.values() if row["task_class"] == key]
                for key in {row["task_class"] for row in active.values()} - {None}}
    patterns = {point["pattern"] for row in active.values() for point in row["compared"]}
    uncertain = ["balanced_conflict", "limited_scope"] if len(patterns) > 1 else ["limited_scope"]
    result = {"indeterminate": {"insufficient": uncertain}}
    if any({"direct", "declared"}.intersection(row["roles"]) for row in assessed.values()):
        result["indeterminate"]["single_action"] = uncertain
    for direction, pattern in _PATTERN.items():
        options = {}
        for comparison in comparisons.values():
            ref = comparison["exercise"]
            if (ref not in assessed or not comparison["matched"]
                    or ref in active and comparison.get("in_period_present") is False
                    or not _DIRECTION_SUPPORT[direction].intersection(comparison["pattern_options"])):
                continue
            options.setdefault("single_action", {"limited_scope"})
            if ref not in active:
                continue
            lead = active[ref]
            candidates = [item for item in lead["compared"] if item["pattern"] == pattern]
            for scope, coverage in (("target_tasks", [row["compared"] for row in active.values()]),
                                    ("task_class", by_class.get(lead["task_class"], ()))):
                if bases := _possible_synthesis(candidates, coverage, pattern):
                    options.setdefault(scope, set()).update(bases)
        if options:
            result[direction] = {scope: sorted(bases) for scope, bases in options.items()}
    return result


def _weighted_statement(basis, lead):
    name = lead["exercise"]
    return {
        "concordant": "所引可比任务方向一致。",
        "longer_repeated_evidence": f"{name}在较长时间内有更多独立场次重复，较短的不同实绩会降低把握。",
        "predeclared_representative": f"{name}是事先指定的代表动作，且有重复实绩，其他方向仍需复核。",
        "balanced_conflict": "有可比任务呈不同方向，当前记录不足以决定部位方向。",
        "limited_scope": "当前结论仅覆盖条件与实绩足以判断的任务。",
    }[basis]


def target_assessment(examined, *, scope, direction, primary_exercise=None, primary_originals=(), synthesis=None,
                      signed=False):
    """Return one overall answer and separately preserve the signed task scope."""
    if not examined:
        return None
    by_id = {row["exercise_id"]: row for row in examined}
    lead = by_id.get(primary_exercise)
    current = [row for row in examined if row["state"] not in _EXPOSURE_STATES]
    eligible = {row["exercise_id"] for row in examined if row in current or row["state"] == "no_record" and row["originals"]}
    empty = "exposure_only" if any(row["state"] == "exposure_only" for row in examined) else "no_record"
    status = ("signed" if signed else "unissued") if current else empty
    base = {"status": status, "direction": "indeterminate",
            "scope": scope if signed else "insufficient", "scoped_direction": direction if signed else "indeterminate",
            "exercise_ids": [primary_exercise] if signed and scope == "single_action" else []}
    if not signed:
        return base
    if scope == "single_action" and primary_exercise not in eligible:
        raise ValueError("signed_action_outside_target_performance")
    if synthesis is None:
        if scope in {"target_tasks", "task_class"}:
            raise ValueError("missing_scope_synthesis")
        return base
    if not lead or synthesis not in BASES:
        raise ValueError("invalid_scope_synthesis")
    comparisons = {row["exercise_id"]: _relevant(row) for row in current}
    pattern = _PATTERN.get(direction)
    chosen = {point["id"] for point in primary_originals}
    primaries = [item for item in comparisons.get(primary_exercise, ()) if item["pattern"] == pattern
                 and len(chosen.intersection(point["id"] for point in item["originals"])) >= 2]
    if scope == "task_class" and lead["task_class"]:
        members = [row for row in current if row["task_class"] == lead["task_class"]]
    else:
        members = current
    decisions = {row["exercise_id"]: {item["pattern"] for item in comparisons[row["exercise_id"]]} for row in members}
    if scope in {"target_tasks", "task_class"} and pattern:
        if len(members) < 2 or not primaries or any(not patterns for patterns in decisions.values()):
            raise ValueError("scope_without_comparable_coverage")
        if scope == "task_class" and lead["task_class"] is None:
            raise ValueError("unregistered_task_class")
        if synthesis not in _possible_synthesis(primaries, [comparisons[exercise] for exercise in decisions], pattern):
            raise ValueError("scope_conflict_requires_dominant_verified_evidence")
        base["exercise_ids"] = sorted(decisions)
        if scope == "task_class":
            base.update(task_class=lead["task_class"], task_class_version=TASK_CLASS_VERSION,
                        scope_label=TASK_CLASSES[lead["task_class"]][0])
        else:
            base["direction"] = direction
    elif synthesis == "balanced_conflict":
        observed = {item["pattern"] for items in comparisons.values() for item in items}
        if direction != "indeterminate" or len(observed) < 2:
            raise ValueError("scope_conflict_not_verified")
    elif synthesis != "limited_scope":
        raise ValueError("unsupported_scope_synthesis")
    base.update(basis=synthesis, reason=_weighted_statement(synthesis, lead))
    if scope == "task_class" and (outside := [row["exercise"] for row in current if row not in members]):
        base["reason"] += "这项判断限定在同类任务，其他动作另读，包括" + "、".join(outside) + "。"
    return base


def assign_task_roles(examined, assessment, direction):
    pattern = _PATTERN.get(direction)
    members = set(assessment.get("exercise_ids") or ())
    annotated = []
    for row in examined:
        observations = _relevant(row)
        facts = [{**item, "role": ("supports" if item["pattern"] == pattern else "counterevidence")
                   if pattern and row["exercise_id"] in members else "observation"}
                 for item in observations]
        annotated.append({**row, "reviewed_comparisons": facts})
    return annotated
