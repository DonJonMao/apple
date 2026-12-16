"""Read-only links between this plan revision and already qualified observations."""

from healthzip.analytics.report_observations import direct_rir_series, effort_direction
from healthzip.science.contracts import finite


def _evidence(action, selection, track):
    """Never transfer a physical record to a different instance or work slot."""
    position = track["position"]
    if (
        selection["ambiguous"]
        or position not in selection["allowed"]
        or track["measurement_mode"] != "repetitions"
        or position in selection.get("changes", {})
        # A lone valid set anchors a range, never a direction or a write.
        or (track["direction"] == "insufficient" and len(track["points"]) != 1)
        or track["load_basis"] in (None, "", "unknown", "assistance_setting")
    ):
        return None
    relevant = [o for o in selection["observations"] if o["set_position"] == position]
    if any(
        o.get("historical_additions")
        or o.get("interrupted")
        or o["status"]
        in {
            "baseline_ineligible",
            "baseline_not_in_current_evidence",
            "new_record_ineligible",
            "observed_under_changed_conditions",
            "descriptive_difference",
            "incompatible_conditions",
        }
        or o["plan_status"] != "selected"
        for o in relevant
    ):
        return None
    current_id = action["plan_work_set_ids"][position - 1]
    row = next((r for r in action["original_plan"] if r["set_uuid"] == current_id), None)
    if not row or row["completion_state"] not in {"draft", "in_progress"}:
        return None
    target = row.get("target") or {}
    condition = action["condition"]
    unit, load = target.get("load_unit"), finite(target.get("load_value"))
    if (
        load is None
        or unit in (None, "", "unknown")
        or target.get("set_type", "work") != "work"
        or target.get("load_basis") != track["load_basis"]
        or condition.get("load_basis") != track["load_basis"]
        or track["equipment_instance_id"] != condition.get("equipment_instance_id")
        or track["training_protocol"] != condition.get("reference_protocol")
    ):
        return None
    points = track["points"][track["qualified_start"] :][-3:]
    if not points or any(
        p.get("ambiguous")
        or not p["comparison_eligible"]
        or p.get("target_change")
        or p["position"] != position
        or p.get("exercise_position") != action["position"]
        or p.get("recorded_unit") != unit
        or finite(p.get("recorded_load")) != load
        or p.get("side") != condition.get("side")
        or finite(p["value"]) is None
        for p in points
    ):
        return None
    return {
        "instance_id": action["instance_id"],
        "exercise": action["exercise_name"],
        "set_position": position,
        "set_uuid": current_id,
        "revision": row["revision"],
        "series_id": track["series_id"],
        "equipment_instance_id": track["equipment_instance_id"],
        "side": condition.get("side"),
        "load_basis": track["load_basis"],
        "load_unit": unit,
        "load_value": load,
        "records": [
            {
                k: p.get(k)
                for k in (
                    "id",
                    "revision",
                    "source_event_id",
                    "session_exercise_id",
                    "date",
                    "occurred_at",
                    "value",
                    "rir",
                    "rest_recorded_s",
                    "rest_recorded_method",
                    "rir_interval",
                    "rir_qualifier",
                )
            }
            for p in points
        ],
        "source_question_ids": list(
            dict.fromkeys(
                o["prior_observation"]["source_id"] for o in relevant if o.get("prior_observation")
            )
        ),
    }


def bind_comparisons(action, selection):
    """The record identity is independent of the range, effort and next question."""
    targets = {r["set_uuid"]: r.get("target") or {} for r in action["original_plan"]}
    comparisons = {}
    for t in selection["tracks"]:
        if evidence := _evidence(action, selection, t):
            target = targets[evidence["set_uuid"]]
            evidence["lower"] = finite(target.get("reps_min"))
            evidence["upper"] = finite(target.get("reps_max"))
            evidence["planned_rir"] = finite(target.get("rir"))
            evidence["relation"] = (plan_comparison(evidence) or {}).get("relation")
            comparisons[t["position"]] = evidence
    return comparisons


def plan_comparison(evidence):
    if not evidence:
        return None
    lo, hi = evidence["lower"], evidence["upper"]
    if lo is None and hi is None or lo is not None and hi is not None and lo > hi:
        return None
    value = evidence["records"][-1]["value"]
    if lo is not None and value < lo:
        relation = "below"
    elif hi is not None and value > hi:
        relation = "above"
    elif lo == hi:
        relation = "exact"
    elif value == hi:
        relation = "ceiling"
    elif value == lo:
        relation = "floor"
    else:
        relation = "inside"
    return {**evidence, "relation": relation}


def range_label(comparison):
    lo, hi = comparison["lower"], comparison["upper"]
    if hi is None and lo is None:
        return ""
    if lo is None:
        return f"上限 {hi:g} 次"
    if hi is None:
        return f"下限 {lo:g} 次"
    return f"{lo:g} 次" if hi == lo else f"{lo:g}–{hi:g} 次"


def range_limit(evidence):
    """One prospective boundary for the signed action and every later reminder."""
    relation = evidence["relation"]
    previous = evidence["records"][-1]["value"]
    label = range_label(evidence)
    plan = f"今天{label}" if evidence["lower"] is None else f"今天 {label}"
    if not relation:
        return "今天未设次数目标，按实际情况记录。", "核对执行条件，不设额外任务。"
    if relation == "above":
        return (f"按{plan}的计划记录。"
                f"上次 {previous:g} 次仅作参考，不以超过上次为目标。",
                "按本次计划核对执行和实际休息，不用上次次数判断回升。")
    if relation in {"ceiling", "exact"}:
        return (f"按{plan}的计划记录，看能否保持，不追更高次数。",
                "在计划内核对执行和实际休息，保持次数本身不代表可以进阶。")
    return None


def range_text(comparison, *, plan=None):
    lo, hi = comparison["lower"], comparison["upper"]
    value = comparison["records"][-1]["value"]
    bounds = range_label(comparison)
    if lo is not None and hi is not None:
        bounds = " " + bounds
    prefix = f"第 {comparison['set_position']} 组今天计划{bounds}，"
    date = ""
    if plan:
        day = comparison["records"][-1]["date"]
        prefix = f"第 {comparison['set_position']} 组今天计划 {plan}。"
        date = f"（{int(day[5:7])} 月 {int(day[-2:])} 日）"
    relation = comparison["relation"]
    if relation == "below":
        return prefix + f"下限比上次的 {value:g} 次多 {lo - value:g} 次{date}。"
    if relation == "above":
        return prefix + f"上次 {value:g} 次，超出上限 {value - hi:g} 次{date}。"
    phrase = {
        "exact": "与计划相同",
        "floor": "恰到下限",
        "ceiling": "恰到上限",
        "inside": "在范围内",
    }
    return prefix + f"上次 {value:g} 次{phrase[relation]}{date}。"


def changed_efforts(comparisons):
    result = []
    for item in comparisons.values():
        records = item["records"]
        start = len(records) - 1
        while start and records[start - 1]["value"] == records[-1]["value"]:
            start -= 1
        records = records[start:]
        values = direct_rir_series(records)
        if values and len(set(values)) > 1:
            result.append({**item, "records": records, "values": list(values)})
    return result


def effort_text(efforts, *, reminder=True):
    """Name each task, even when the other tasks move in the opposite direction."""
    lines = []
    for item in efforts:
        values = item["values"]
        reps = item["records"][-1]["value"]
        sequence = "→".join(f"{v:g}" for v in values)
        label = item.get("label", item["exercise"])
        lines.append(
            f"{label}第 {item['set_position']} 组次数没变（均为 {reps:g} 次），"
            f"自报余力{effort_direction(values)}（{sequence} 次）。"
        )
    if reminder:
        lines.append("一起记余力和实际休息，看变化是否重复。")
    return "".join(lines)
