"""Separate per-record strategy calculations from a direct edit to a particular work set."""

from collections import Counter

from healthzip.science.contracts import canonical_hash, finite
from healthzip.science.strength import _plan_equipment_steps

from .semantics import numeric


def work_positions(rows):
    """Preserve holes and skipped work, discount only unambiguous non-work slots."""
    from healthzip.workflows.longitudinal import with_work_positions

    rows = [row for row in rows if not row.get("deleted_at")]
    slots = Counter((row.get("session_exercise_id"), row.get("set_number")) for row in rows)
    return {
        row["set_uuid"]: position
        for row in with_work_positions(rows)
        if row.get("set_type") == "work"
        and row.get("session_exercise_id")
        and row.get("set_uuid")
        and slots[row["session_exercise_id"], row.get("set_number")] == 1
        and type(position := row.get("set_position", row.get("set_number"))) is int
        and position > 0
    }


def option_plan(original, option, condition):
    """Compose the exact payload that will be saved. Unrelated fields survive."""
    updated = {
        **original,
        "load_value": option["load"],
        "load_unit": option["load_unit"],
        "reps_min": option["reps"],
        "reps_max": option["reps"],
    }
    # A repetitions-only target gains its first load here. Persist the already
    # verified convention of this instance so refresh can compare the full plan.
    if original.get("load_value") is None and condition.get("load_basis_confirmed"):
        updated.setdefault("load_basis", condition["load_basis"])
    if option.get("rir") is not None or "rir" in original:
        updated["rir"] = option.get("rir")
    return updated


def _normalized(target):
    # Stored plans normally went through TrainingService._targets. Legacy numbers
    # can be strings. An omitted optional field and null both mean unspecified.
    result = dict(target)
    for key in (
        "load_value",
        "reps_min",
        "reps_max",
        "rir",
        "rest_seconds",
        "duration_s",
        "distance_m",
    ):
        if key in result:
            result[key] = numeric(result[key], key, integer=key.startswith("reps"))
    return {key: value for key, value in result.items() if value is not None}


def same_plan(left, right):
    return _normalized(left) == _normalized(right)


def _plan_checks(target, proposed, source, source_instance, instance, historical_plan):
    """Keep the ordinary earned step direct, flag changes to the agreed task."""
    reasons = []
    actual, planned = finite(source["load_value"]), finite(target.get("load_value"))
    lo, hi = finite(target.get("reps_min")), finite(target.get("reps_max"))
    reps = finite(source.get("reps"))
    if planned is not None and planned != actual:
        reasons.append("今天已换负荷")
    if reps is not None and ((lo is not None and reps < lo) or (hi is not None and reps > hi)):
        reasons.append("上次实绩在本次范围外")
    if proposed["load_value"] == actual and (lo != proposed["reps_min"] or hi != proposed["reps_max"]):
        reasons.append("次数要求改为固定值")
    if source_instance is not None and source_instance != instance["position"]:
        reasons.append("动作顺序有变")
    for key, name in (("rir", "计划余力"), ("rest_seconds", "计划休息")):
        if (historical_plan.get(key) is not None and historical_plan[key] != target.get(key)
                or target.get(key) != proposed.get(key)):
            reasons.append(name + "有变")
    rest = target.get("rest_seconds")
    agreement = (instance["condition"].get("reference_protocol") or {}).get("rest_protocol")
    if (rest is not None and isinstance(agreement, str) and agreement.endswith("s")
            and agreement[:-1].isdigit() and rest != int(agreement[:-1])):
        reasons.append("计划休息与约定不一致")
    return reasons


def equipment_refusal(settings, condition, target, option):
    """Check the exact resulting load, without converting units or rounding."""
    equipment = condition.get("equipment_instance_id")
    confirmed = settings.get("condition") or {}
    basis = condition.get("load_basis")
    if (not equipment or settings.get("equipment_id", confirmed.get("equipment_instance_id")) != equipment
            or (confirmed and confirmed != condition) or not settings.get("provenance")
            or not condition.get("condition_key") or not condition.get("load_basis_confirmed")
            or not basis or basis != settings.get("load_basis") or target.get("load_basis", basis) != basis):
        return "请核对本场器械和计划的重量口径"
    unit = option.get("load_unit")
    if not unit or unit != settings.get("load_unit") or target.get("load_unit", unit) != unit:
        return "请核对本场器械档位与计划的单位"
    load = finite(option.get("load"))
    steps = _plan_equipment_steps(settings)
    if load is None or not steps:
        return "请确认本场器械的可用档位"
    if load not in steps:
        return f"本场器械没有 {load:g} {unit} 这一档"
    return None


def bind_confirmations(groups, instance, session, history, check, settings):
    """Freeze an independent decision for each evaluated source → target pair."""
    source_slots = history.get("work_positions")
    ambiguous = history.get("ambiguous_source", False)
    source_instance = history.get("instance_position")
    if source_slots is None:
        # The read-only daily selector carries every instance of the latest
        # exercise. Avoid promoting an arbitrary one to a plan suggestion.
        source_slots = work_positions(history["records"])
        matching = {
            row["session_exercise_id"]: row.get("instance_position")
            for row in history["records"]
            if row.get("set_uuid") in source_slots
            and row.get("completion_state") == "completed"
            and row.get("daily_comparability", {}).get("comparable")
        }
        ambiguous = len(matching) != 1
        source_instance = next(iter(matching.values()), None)
    prior_plans = {r["set_uuid"]: r.get("planned") or {} for r in history["records"]}
    target_slots = work_positions(instance["sets"])
    condition = instance["condition"]
    same_instances = [
        item
        for item in session.get("exercises", ())
        if not item.get("deleted_at")
        and not item.get("replaced_by_instance_id")
        and item.get("catalog_id") == instance["catalog_id"]
        and item["condition"].get("condition_key") == condition.get("condition_key")
    ]
    for group in groups:
        target = group["original_target"]["target"]
        position = target_slots.get(group["set_uuid"])
        for option in group["options"]:
            if option["load"] is None or option["reps"] is None:
                continue
            source = option["basis"]["source_observation"]
            source_position = source_slots.get(source["set_uuid"])
            binding = {"source_position": source_position, "target_position": position}
            option["confirmation"] = binding
            if not check["candidate_permitted"]:
                binding["status"] = "state_review"
            elif reason := equipment_refusal(settings, condition, target, option):
                binding.update(status="equipment_unavailable", reason=reason)
            elif (
                not source_position
                or not position
                or ambiguous
                or (len(same_instances) > 1 and instance["position"] != source_instance)
                or source.get("condition", {}).get("reference_protocol")
                != condition.get("reference_protocol")
                or source["load_basis"] != condition.get("load_basis")
                or source["load_unit"] != option["load_unit"]
                or condition.get("measurement_mode") != "repetitions"
                or target.get("load_basis", source["load_basis"]) != source["load_basis"]
                or target.get("set_type", "work") != "work"
                or (
                    target.get("load_value") is not None
                    and (
                        not target.get("load_basis")
                        or target.get("load_unit") != option["load_unit"]
                    )
                )
            ):
                binding["status"] = "conditions_unconfirmed"
            elif source_position != position:
                binding["status"] = "other_group"
            elif same_plan(target, option_plan(target, option, condition)):
                binding["status"] = "already_planned"
            else:
                actual = finite(source["load_value"])
                planned = finite(target.get("load_value"))
                if actual is None:
                    binding["status"] = "conditions_unconfirmed"
                    continue
                upper, reps = finite(target.get("reps_max")), finite(source.get("reps"))
                proposed = option_plan(target, option, condition)
                reasons = _plan_checks(target, proposed, source, source_instance, instance,
                                       prior_plans.get(source["set_uuid"], {}))
                binding.update(
                    plan_scope=canonical_hash(["plan-check-1", group["original_target"], proposed, condition,
                                               source["revision"], source_position, position, reasons]),
                    checks=reasons, proposed=proposed,
                    reps_change=option["reps"] - reps if reps is not None else None,
                    reached_upper=planned == actual
                    and upper is not None
                    and reps is not None
                    and reps >= upper,
                    status="check_plan" if reasons else "direct",
                    from_history=option["load"] - actual,
                    from_plan=option["load"] - planned if planned is not None else None,
                )
