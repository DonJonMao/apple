"""Separate per-record strategy calculations from a direct edit to a particular work set."""

from collections import Counter

from healthzip.science.contracts import finite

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


def bind_confirmations(groups, instance, session, history, check):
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
            elif (
                not source_position
                or not position
                or ambiguous
                or (len(same_instances) > 1 and instance["position"] != source_instance)
                or source.get("condition", {}).get("reference_protocol")
                != condition.get("reference_protocol")
                or source["load_basis"] != condition.get("load_basis")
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
                binding.update(
                    reached_upper=planned == actual
                    and upper is not None
                    and reps is not None
                    and reps >= upper,
                    status="check_plan" if planned is not None and planned != actual else "direct",
                    from_history=option["load"] - actual,
                    from_plan=option["load"] - planned if planned is not None else None,
                )
