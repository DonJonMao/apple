"""Descriptive, full-sequence observations for the existing report facts.

These are record descriptions, never capacity tests, causal estimates or rules
for changing a training prescription. Model/display projections may be bounded;
the calculations here always consume the complete supplied series.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from statistics import median
from zoneinfo import ZoneInfo

from healthzip.science.contracts import canonical_hash, finite, instant

VERSION = "report-observations-11"  # Stable observation-action identity for historical follow-ups.
SLEEP_DIRECTION_VERSION = "sleep-outcome-directions-1"
_SLEEP_COUNTEREXAMPLES = {"shorter_rise", "shorter_level", "same_fall", "longer_fall"}


def _n(value):
    return f"{value:g}" if isinstance(value, (int, float)) else str(value)


def effort_direction(values):
    """Preserve reversals, including those separated by a level stretch."""
    directions = []
    for a, b in zip(values, values[1:]):
        if a != b and (not directions or directions[-1] != (a < b)):
            directions.append(a < b)
    if not directions:
        return "未见变化"
    if len(directions) == 1:
        return "增加" if directions[0] else "减少"
    turn = "先升后回落" if directions[0] else "先降后回升"
    if len(directions) > 2:
        turn = "多次波动，最近转升" if directions[-1] else "多次波动，最近转降"
    first, last = values[0], values[-1]
    return turn + (
        "，仍低于起点" if last < first else "，仍高于起点" if last > first else "，回到起点"
    )


def exact_reserve(point):
    value = finite(point.get("rir"))
    if (value is None or value < 0 or point.get("rir_interval")
            or point.get("rir_qualifier") not in (None, "exact") or point.get("rpe") is not None):
        return None
    return value


def direct_rir_series(points):
    """Exact self-reports only, on an already qualified run of equal reps.

    Callers bind the same work position, task, load and execution order.
    Missing or bounded observations break the comparison, including interior
    gaps. An RPE or the lower end of an interval is not an exact RIR.
    """
    if len(points) < 2 or prior_work_unknown(*points):
        return ()
    reps = finite(points[0].get("value"))
    if reps is None:
        return ()
    values = []
    for p in points:
        reserve = exact_reserve(p)
        if reserve is None or finite(p.get("value")) != reps:
            return ()
        values.append(reserve)
    return tuple(values)


def ambiguity(points):
    """Chronology spans conditions. Repeated tasks require the same known series."""
    times = Counter(instant(p["occurred_at"]) for p in points)
    # Missing/disputed instances can be present only as a chronology barrier.
    # Never infer a separate task from an unidentified or incomplete record.
    uncertain = {p["session_id"] for p in points if not p.get("series_id")
                 or not p.get("session_exercise_id") or "conditions_unknown" in p.get("limitations", ())}

    def task(p):
        return p["session_id"], None if p["session_id"] in uncertain else p["series_id"]

    sessions = Counter(map(task, points))
    return {p["id"]: ("ambiguous_time" if times[instant(p["occurred_at"])] > 1 else "repeated_session_instance")
            for p in points if times[instant(p["occurred_at"])] > 1 or sessions[task(p)] > 1}


def exposure_eligible(point):
    """A repeat can retain its own physical series without gaining a sleep or body pair."""
    return point.get("comparison_eligible", True) and not point.get("exposure_exclusion")


def comparison_fields(point, *, scope):
    """Keep the two signed views explicit wherever a task and exposure differ."""
    if not (reason := point.get("exposure_exclusion")):
        return {}
    eligibility = {"work_set": point["comparison_eligible"],
                   "pre_training": exposure_eligible(point), "reason": reason}
    fields = {"eligibility": eligibility, "comparison_scope": scope,
              "comparison_eligible": eligibility[scope]}
    if scope == "pre_training":
        fields["limitations"] = sorted({*point["limitations"], reason})
    return fields


def prior_work_unknown(*points):
    """Missing onset is not proof of equal prior work, even on two quick entries."""
    unknown = [p for p in points if "prior_completed_work_sets" in p and p["prior_completed_work_sets"] is None]
    # Independently verified single-work-set sessions have no other work
    # that could precede this set. Preserve their recorded-value comparison,
    # while keeping both timestamps and both prior counts genuinely missing.
    if len(unknown) == len(points) and all(p.get("only_work_set") is True for p in points):
        return False
    return bool(unknown)


def actual_neighbors(before, after):
    """Reject missing, ambiguous or interrupted linkage on actual training records."""
    if after.get("previous_uncertain") or after.get("interrupted_by_missing_slot"):
        return False
    if "previous_actual_ref" in after:
        return after["previous_actual_ref"] == before["id"]
    # Standalone value sequences have no instance or predecessor metadata.
    # A filtered historical track must never gain a link just by projection.
    return not any("session_exercise_id" in p or "previous_actual_ref" in p for p in (before, after))


def _connected(before, after, *, recorded_values=False):
    # Equal raw rep counts can still be reported in monthly distributions.
    # Do not extend that descriptive allowance to strict pairs or co-changes.
    return (actual_neighbors(before, after) and (recorded_values or not prior_work_unknown(before, after))
            and all(before.get(key) == after.get(key) for key in (
                "exercise_position", "prior_completed_work_sets", "condition", "load", "load_unit", "load_basis")))


def segment(points, *, recorded_values=False):
    points = sorted(points, key=lambda p: instant(p["occurred_at"]))
    ambiguous = ambiguity(points)
    eligible = [p for p in points if p.get("value") is not None
                and p.get("comparison_eligible", True) and p["id"] not in ambiguous]
    usable = {p["id"] for p in eligible}
    transitions, excluded, runs = [], [], []
    for before, after in zip(points, points[1:]):
        refs = {"from_ref": before["id"], "to_ref": after["id"]}
        if before["id"] not in usable or after["id"] not in usable or not _connected(before, after, recorded_values=recorded_values):
            excluded.append({**refs, "reason": "ambiguous_or_ineligible_conditions"})
            continue
        delta = after["value"] - before["value"]
        direction = "rise" if delta > 0 else "fall" if delta < 0 else "level"
        pair = {**refs, "from_date": before["date"], "to_date": after["date"],
                "before": before["value"], "after": after["value"], "delta": delta}
        transitions.append(pair)
        if not runs or runs[-1]["direction"] != direction or runs[-1]["end"] != before["id"]:
            runs.append({"direction": direction, "start": before["id"], "length": 0})
        runs[-1]["end"] = after["id"]
        runs[-1]["length"] += 1
    directions = {run["direction"] for run in runs}
    pattern = ("partly_incomparable" if excluded else "insufficient" if not transitions else
               "fluctuating" if {"rise", "fall"} <= directions else "rising" if "rise" in directions else
               "falling" if "fall" in directions else "recorded_equal")
    latest = points[-1] if points and ambiguous.get(points[-1]["id"]) != "ambiguous_time" else {}
    first = points[0] if points and ambiguous.get(points[0]["id"]) != "ambiguous_time" else {}
    final = runs[-1] if runs and runs[-1]["end"] == latest.get("id") else {}
    recent = transitions[-final["length"]:] if final else []
    tail = recent if final.get("direction") == "fall" else []
    values = [p["value"] for p in points if p.get("value") is not None]
    high, low = max(values, default=None), min(values, default=None)
    return {"pattern": pattern, "records": len(points), "runs": runs,
            "sessions": len({p["session_id"] for p in points}),
            "dates": sorted({p["date"] for p in points}),
            "first": first.get("value"), "last": latest.get("value"), "latest_ref": latest.get("id"),
            "last_eligible_ref": eligible[-1]["id"] if eligible else None,
            "ambiguous_refs": sorted(ambiguous), "recent_direction": final.get("direction"), "recent": recent,
            "median": median(values) if values else None, "max": high, "min": low,
            "max_refs": [p["id"] for p in points if high is not None and p["value"] == high],
            "min_refs": [p["id"] for p in points if low is not None and p["value"] == low],
            "transitions": transitions, "excluded_transitions": excluded, "trailing_decreases": len(tail),
            "tail": tail}


def _paired_changes(points, observations):
    """Pair one source/protocol with distinct successive training sessions."""
    from .cross_target_report import _known_protocol

    pairs, missing = [], []
    ambiguous = ambiguity(points)
    for before, after in zip(points, points[1:]):
        if before["session_id"] == after["session_id"] or before["date"] == after["date"]:
            missing.append({"from_ref": before["id"], "to_ref": after["id"], "reason": "same_day"})
            continue
        if (not _connected(before, after) or not exposure_eligible(before) or not exposure_eligible(after)
                or before["id"] in ambiguous or after["id"] in ambiguous
                or before.get("value") is None or after.get("value") is None):
            missing.append({"from_ref": before["id"], "to_ref": after["id"], "reason": "conditions_not_eligible"})
            continue
        left, right = observations(before), observations(after)
        if len(left) != 1 or len(right) != 1:
            reason = "ambiguous" if max(len(left), len(right)) > 1 else (
                "both_missing" if not left and not right else "left_missing" if not left else "right_missing")
            missing.append({"from_ref": before["id"], "to_ref": after["id"], "reason": reason})
            continue
        a, b = left[0], right[0]
        left_protocol, right_protocol = a.get("source_protocol") or a.get("protocol"), b.get("source_protocol") or b.get("protocol")
        if (not left_protocol or not right_protocol or left_protocol != right_protocol
                or a.get("unit") != b.get("unit")):
            missing.append({"from_ref": before["id"], "to_ref": after["id"], "reason": "source_protocol_changed"})
            continue
        if len(left_protocol) == 4 and not _known_protocol(left_protocol):
            missing.append({"from_ref": before["id"], "to_ref": after["id"], "reason": "protocol_unknown"})
            continue
        if (a.get("episode_id") and a.get("episode_id") == b.get("episode_id")) or (
                a.get("record_ref") and a.get("record_ref") == b.get("record_ref")):
            missing.append({"from_ref": before["id"], "to_ref": after["id"], "reason": "same_observation"})
            continue
        pairs.append({"from_ref": before["id"], "to_ref": after["id"],
                      "from_date": before["date"], "to_date": after["date"],
                      "outcome_before": before["value"], "outcome_after": after["value"],
                      "outcome_unit": after.get("unit"),
                      "from_revision": before.get("revision"), "to_revision": after.get("revision"),
                      "available_at": [a.get("available_at"), b.get("available_at")],
                      "body_revisions": [o.get("revisions", [o.get("revision")]) for o in (a, b)],
                      "body_before": a["value"], "body_after": b["value"],
                      "body_refs": [a.get("record_refs", [a.get("record_ref")]),
                                    b.get("record_refs", [b.get("record_ref")])],
                      "source_protocol": b.get("source_protocol") or b.get("protocol"),
                      "baseline": b.get("personal_reference")})
    return pairs, missing


def _sleep_direction(pair):
    """The cross-product of two observed signs, only after strict pairing."""
    duration = pair["body_after"] - pair["body_before"]
    outcome = pair["outcome_after"] - pair["outcome_before"]
    sleep = "shorter" if duration < 0 else "longer" if duration > 0 else "same"
    performance = "fall" if outcome < 0 else "rise" if outcome > 0 else "level"
    return f"{sleep}_{performance}"


def sleep_direction_label(direction, unit):
    outcome = {"repetitions": "次数", "s": "完成时长", "m": "完成距离"}.get(unit, "记录值")
    if direction in {"longer_rise", "same_level"}:
        return f"睡眠与{outcome}都" + ("增加" if direction == "longer_rise" else "持平")
    duration, performance = direction.split("_")
    left = {"shorter": "缩短", "same": "持平", "longer": "延长"}[duration]
    right = {"fall": "下降", "level": "持平", "rise": "增加"}[performance]
    join = "且" if direction == "shorter_fall" else "但"
    return f"睡眠{left}{join}{outcome}{right}"


def sleep_pair_reading(pair):
    """Include both original values on each signed evidence line."""
    unit = pair["outcome_unit"]
    label = sleep_direction_label(pair["sleep_outcome_direction"], unit)
    suffix = {"repetitions": "次", "s": "秒", "m": "米"}.get(unit, unit or "")
    return (f"{label}（{_n(pair['body_before'])}→{_n(pair['body_after'])} 分钟，"
            f"{_n(pair['outcome_before'])}→{_n(pair['outcome_after'])} {suffix}）")


def sleep_direction_reading(item, unit):
    """Explain the lower/lower hypothesis separately from other recorded signs."""
    counts = item["direction_counts"]
    parts = []
    if n := counts.get("shorter_fall"):
        outcome = sleep_direction_label("shorter_fall", unit).replace("且", "与")
        parts.append(f"{outcome}有 {n} 次共同出现")
    if k := len(item["counterexamples"]):
        labels = [sleep_direction_label(key, unit) for key in counts if key in _SLEEP_COUNTEREXAMPLES]
        parts.append(f"{k} 次反例（{'，'.join(labels)}）")
    for key, n in counts.items():
        if key != "shorter_fall" and key not in _SLEEP_COUNTEREXAMPLES:
            parts.append(f"{n} 次{sleep_direction_label(key, unit)}")
    return f"{len(item['pairs'])} 次相邻睡眠对照中，" + "，".join(parts) + "。"


def bind_declines(item, transitions):
    """The denominator belongs to performance, never to availability of body records."""
    if item.get("direction_version") == SLEEP_DIRECTION_VERSION:
        # Week readers can project one pair out of a longer run. Recount from
        # these endpoints, never from the parent series or number of sets.
        item["direction_counts"] = dict(Counter(p["sleep_outcome_direction"] for p in item["pairs"]))
    declines = [(p["from_ref"], p["to_ref"]) for p in transitions if p["delta"] < 0]
    paired = {(p["from_ref"], p["to_ref"]) for p in item["pairs"]}
    if item.get("direction_version") == SLEEP_DIRECTION_VERSION:
        # Keep dated edges, not just a tail count in the filtered list of falls.
        # Weekly projections must drop gaps that are outside their own window.
        item["unpaired_falls"] = [
            {k: edge[k] for k in ("from_ref", "to_ref", "from_date", "to_date")}
            for edge in transitions if edge["delta"] < 0 and (edge["from_ref"], edge["to_ref"]) not in paired
        ]
    missing_tail = 0
    for edge in reversed(declines):
        if edge in paired:
            break
        missing_tail += 1
    item["last_transition"] = transitions[-1]["delta"] if transitions else None
    item["coverage"] = {"falls": len(declines), "paired_falls": sum(e in paired for e in declines),
                        "recent_missing": missing_tail}


def post_gap_pairs(item):
    """The monthly text and the evidence picker use the same dated comparisons."""
    gaps = item.get("unpaired_falls")
    if not gaps:
        return []
    return [pair for pair in item["pairs"] if pair["from_date"] >= gaps[-1]["to_date"]]


def sleep_coverage(item, *, monthly_brief=False):
    """Describe a partial or absent comparison without extrapolating to the latest falls."""
    coverage = item.get("coverage") or {}
    n, k = coverage.get("falls"), coverage.get("paired_falls")
    if not n or k == n:
        return ""
    earlier = (item.get("last_transition") or 0) > 0
    text = f"{n} 次回落中" + (f"只有 {k} 次有睡眠对照。" if k else "没有可比的睡眠对照。")
    gaps = item.get("unpaired_falls", ())

    def dates(edge):
        return "→".join(edge[key][5:10].replace("-", "/") for key in ("from_date", "to_date"))

    if gaps:
        labels = "、".join(dates(edge) for edge in gaps)
        count = coverage["recent_missing"]
        if k and count == len(gaps) and (item.get("last_transition") or 0) < 0:
            text += f"这些回落中最近 {count} 次缺少睡眠对照（{labels}）。"
        else:
            text += f"{labels} 的回落缺少睡眠对照。"
        # Report the observed outcomes *after* the gap, including flat or
        # rebounding performances. Only strict pairs can be counted here.
        if monthly_brief and len(item["pairs"]) > 1:
            last_fall = next((p for p in reversed(item["pairs"])
                              if p["outcome_after"] < p["outcome_before"]), None)
            later = defaultdict(list)
            for pair in post_gap_pairs(item):
                if pair is last_fall:
                    continue
                delta = pair["outcome_after"] - pair["outcome_before"]
                change = "回落" if delta < 0 else "回升" if delta > 0 else "持平"
                later[change].append(dates(pair))
            for change, periods in later.items():
                text += f"之后 {'、'.join(periods)} 共 {len(periods)} 次实绩{change}，均有睡眠对照。"
    # A single comparison is already dated and measured in the month brief.
    show_pairs = not monthly_brief or len(item["pairs"]) > 1
    if k and show_pairs:
        p = next(p for p in reversed(item["pairs"]) if p["outcome_after"] < p["outcome_before"])
        def day(key):
            _, month, date = map(int, p[key].split("-"))
            return f"{month}/{date}"
        text += f"{day('from_date')}→{day('to_date')} 睡眠 {_n(p['body_before'])}→{_n(p['body_after'])} 分钟"
        if monthly_brief:
            unit = p["outcome_unit"]
            suffix = {"repetitions": "次", "s": "秒", "m": "米"}.get(unit, unit or "")
            text += f"，实绩 {_n(p['outcome_before'])}→{_n(p['outcome_after'])} {suffix}"
        text += "。"
    counter = next((p for p in reversed(item["counterexamples"]) if p["outcome_after"] > p["outcome_before"]), None)
    if counter and show_pairs:
        text += (f"{int(counter['to_date'][-2:])} 日睡眠缩至 {_n(counter['body_after'])} 分钟，"
                 f"表现反而从 {_n(counter['outcome_before'])} 增至 {_n(counter['outcome_after'])}。")
    return text + ("这些记录不能解释可比段内的回升。" if earlier else "不能用部分或缺失的记录概括这些回落。")


def training_edge(pair):
    """Directed original work sets and revisions, independent of the measured signal."""
    if "refs" in pair:
        refs, revisions = pair["refs"], pair.get("revisions") or ()
        if len(refs) != 2 or len(revisions) != 2:
            return ()
        return tuple(zip(refs, revisions, strict=True))
    return ((pair.get("from_ref"), pair.get("from_revision")), (pair.get("to_ref"), pair.get("to_revision")))


def shared_training_edges(sleep, pulse):
    """One measurement per signal on the same two directed, revision-bound originals."""
    def unique(rows):
        by_edge = {}
        for measurement in rows:
            edge = training_edge(measurement)
            if (len(edge) == 2 and edge[0][0] != edge[1][0]
                    and all(ref and revision is not None for ref, revision in edge)):
                by_edge[edge] = measurement if edge not in by_edge else None
        return by_edge

    heart = unique(pulse)
    return [(night, heart[edge]) for edge, night in unique(sleep).items() if night and heart.get(edge)]


def has_joint_decline(body):
    pulse = [p for s in body["physiology"] if s["metric"] == "resting_heart_rate_bpm" for p in s["pairs"]]
    return any(p["body_after"] > p["body_before"]
               for _, p in shared_training_edges(body["sleep"]["support"], pulse))


def body_observations(points, *, transitions=None):
    points = sorted(points, key=lambda p: instant(p["occurred_at"]))

    def sleep(p):
        return [{**s, "value": s["minutes"]} for s in p.get("sleep") or ()]

    sleep_pairs, missing = _paired_changes(points, sleep)
    # Preserve the existing shorter-sleep / lower-performance question.
    # Equal or longer sleep without a decline is neither support nor a rebuttal.
    for pair in sleep_pairs:
        pair["sleep_outcome_direction"] = _sleep_direction(pair)
    support = [p for p in sleep_pairs if p["sleep_outcome_direction"] == "shorter_fall"]
    contrary = [p for p in sleep_pairs if p["sleep_outcome_direction"] in _SLEEP_COUNTEREXAMPLES]
    result = {"sleep": {"status": "missing_or_unpaired" if not sleep_pairs else
                         "mixed_observations" if support and contrary else
                         "cochange_observed" if support else "not_supported_by_pairs" if contrary else "observed_pairs",
                         "direction_version": SLEEP_DIRECTION_VERSION,
                         "pairs": sleep_pairs, "support": support, "counterexamples": contrary,
                         "missing": missing}, "physiology": []}
    identities = {(o["metric"], tuple(o.get("source_protocol") or ()))
                  for p in points for o in p.get("physiology") or ()}
    for metric, protocol in sorted(identities, key=str):
        def matched(p):
            return [o for o in p.get("physiology") or () if o["metric"] == metric
                    and tuple(o.get("source_protocol") or ()) == protocol]
        pairs, absent = _paired_changes(points, matched)
        # For RHR only, increasing values and decreasing repetitions co-occur.
        # SDNN retains raw observations without assigning recovery meaning.
        supporting = [p for p in pairs if metric == "resting_heart_rate_bpm"
                      and p["outcome_after"] < p["outcome_before"] and p["body_after"] > p["body_before"]]
        counter = [p for p in pairs if metric == "resting_heart_rate_bpm" and
                   ((p["outcome_after"] < p["outcome_before"] and p["body_after"] <= p["body_before"])
                    or (p["body_after"] > p["body_before"] and p["outcome_after"] >= p["outcome_before"]))]
        result["physiology"].append({"metric": metric, "source_protocol": list(protocol),
            "status": "missing_or_unpaired" if not pairs else "mixed_observations" if supporting and counter else
                      "cochange_observed" if supporting else "not_supported_by_pairs" if counter else "observed_pairs",
            "pairs": pairs, "support": supporting, "counterexamples": counter, "missing": absent})
    if transitions is None:
        transitions = segment(points)["transitions"]
    for item in (result["sleep"], *result["physiology"]):
        bind_declines(item, transitions)
    return result


def bind_action_plan(action, plan, condition=None):
    """Keep duplicate plan instances and condition changes explicit."""
    candidates = [p for p in plan if p["exercise_id"] == action["exercise_id"]
                  and p.get("applicability") == "included_in_current_plan"]
    action.update(plan=None, plan_condition_changes=[])
    action.pop("local_applicability", None)
    scheduled = [p for p in plan if p.get("applicability") == "included_in_current_plan"]
    action["plan_status"] = "not_scheduled" if scheduled else "not_selected"
    if candidates and candidates[0].get("local_applicability"):
        # Multiple identical exercises may each carry their own check. Never
        # treat one favorable instance as clearance for the others.
        checks = [p["local_applicability"] for p in candidates if p.get("local_applicability")]
        action["local_applicability"] = next((c for c in checks if c["status"] == "restricted"),
            next((c for c in checks if c["status"] == "fatigue"), checks[0]))
    if len(candidates) != 1:
        if candidates:
            action["plan_status"] = "ambiguous_instances"
        return
    selected = candidates[0]
    position = action["set_position"]
    sets = (selected.get("targets") or {}).get("sets") or []
    if selected.get("has_explicit_targets") is False and not sets:
        action["plan_status"] = "not_selected"
        return
    if sets and (not position or position < 1 or position > len(sets)):
        action["plan_status"] = "group_not_scheduled"
        return
    if "work_sets" in selected and (not sets[position - 1] or selected["work_sets"][position - 1]["completion_state"] != "draft"):
        action["plan_status"] = "not_selected" if not sets[position - 1] else "group_not_scheduled"
        return
    changes = []
    before = condition or action.get("comparison_condition") or {}
    after = selected.get("condition") or {}
    for key, value in before.items():
        other = after.get("reference_protocol", after.get("protocol")) if key == "protocol" else after.get(key)
        if value is not None and other is not None and value != other:
            changes.append(key)
    target = sets[position - 1] if sets and position else {}
    if "work_sets" in selected:
        old_position = (action.get("baseline") or {}).get("exercise_position")
        if old_position is not None and selected.get("position") is not None and old_position != selected["position"]:
            changes.append("exercise_position")
    for key, previous in (("load_value", action.get("recorded_load")), ("load_unit", action.get("recorded_load_unit")),
                          ("load_basis", before.get("load_basis"))):
        if target.get(key) is not None and previous is not None and target[key] != previous:
            changes.append(key)
    action["plan"] = selected
    action["plan_status"] = "conditions_changed" if changes else "selected"
    action["plan_condition_changes"] = list(dict.fromkeys(changes))


def observation_condition_key(point):
    """Stable identity of the task, including the original load and working position."""
    return canonical_hash([point["exercise_id"], point["condition"], point["set_position"],
                           point["load"], point["load_unit"], point.get("mode"), point["unit"]])


def observation_anchor(action):
    """An invalidated baseline is a historical receipt, never the next question."""
    if action.get("restart"):
        return action["restart"]
    if action.get("status") not in {"baseline_ineligible", "baseline_not_in_current_evidence"}:
        return action.get("baseline")
    return None


def owns_observation_anchor(action, anchor, point):
    """Check the actual source revision, independently of display and follow-up selection."""
    return bool(point and point.get("revision") and anchor["id"] == point["id"]
                and anchor["revision"] == point["revision"]
                and action["series_id"] == point["series_id"]
                and action["exercise_id"] == point["exercise_id"]
                and action["set_position"] == point["set_position"]
                and action["comparison_condition"] == point["condition"]
                and action["recorded_load"] == point["load"]
                and action["recorded_load_unit"] == point["load_unit"]
                and action["condition_key"] == observation_condition_key(point)
                and all(anchor[k] == point.get(k) for k in (
                    "load", "load_unit", "load_basis", "condition", "exercise_id", "set_position",
                    "value", "unit", "occurred_at", "session_id", "session_exercise_id") if k in anchor))


def describe_case(rows, plan, scope):
    groups = defaultdict(list)
    for row in rows:
        groups[row["series_id"]].append(row)
    facts = []
    for sid, group in sorted(groups.items()):
        group.sort(key=lambda p: (instant(p["occurred_at"]), p["id"]))
        current = [p for p in group if p["phase"] == "in_period"]
        reference = [p for p in group if p["phase"] != "in_period"]
        selected = current if scope["kind"] != "pretraining" else group
        first = group[0]
        descriptive = scope["kind"] == "month"
        trajectory = segment(selected, recorded_values=descriptive)
        facts.append({"series_id": sid, "exercise_id": first["exercise_id"], "exercise": first["exercise"],
            "set_position": first["set_position"], "load": first["load"], "load_unit": first["load_unit"],
            "load_basis": first["load_basis"], "unit": first["unit"], "points": group,
            "condition_key": observation_condition_key(first),
            "in_period": trajectory, "reference": segment(reference, recorded_values=descriptive),
            "prior_work_unknown": prior_work_unknown(*selected),
            "body": body_observations(selected, transitions=trajectory["transitions"]),
            "order_changed": len({p["exercise_position"] for p in selected if p["exercise_position"] is not None}) > 1,
            "limitations": sorted({r for p in selected for r in p["limitations"]})})
    if scope["kind"] == "week" and scope.get("previous_progress"):
        from .weekly_observations import add_week_comparisons

        add_week_comparisons(facts, rows, scope)
    active = [f for f in facts if f["in_period"]["records"]]
    # Keep improving and declining tasks when they diverge. A moved but
    # unchanged auxiliary task cannot displace the task whose values changed.
    changed = [f for f in active if f["in_period"]["pattern"] not in {"recorded_equal", "insufficient"}
               and f["in_period"]["min"] != f["in_period"]["max"]]
    focus = changed or active
    # A previous load or device stays readable but does not generate a
    # competing instruction for the same position when conditions changed.
    if scope["kind"] == "month":
        by_task = defaultdict(list)
        for fact in active:
            by_task[(fact["exercise_id"], fact["set_position"], fact["unit"],
                     fact["points"][0]["condition"].get("side"))].append(fact)
        focus = []
        for variants in by_task.values():
            variants.sort(key=lambda f: instant(f["points"][0]["occurred_at"]))
            newest = max(instant(f["points"][-1]["occurred_at"]) for f in variants)
            for fact in variants:
                # Coexisting conditions remain separate even on the last day.
                if instant(fact["points"][-1]["occurred_at"]) == newest and (
                        len(variants) > 1 or not changed or fact in changed):
                    focus.append(fact)
    if scope["kind"] == "week":
        focus = [f for f in active if f.get("week", {}).get("latest_variant", True)]
    actions = []
    for fact in focus:
        points = [p for p in fact["points"] if p["phase"] == "in_period"] or fact["points"]
        last = points[-1]
        if (fact["in_period"]["latest_ref"] is None or last["id"] in fact["in_period"]["ambiguous_refs"]
                or (scope["kind"] == "week" and {"ambiguous_time", "repeated_session_instance"} & set(last["limitations"]))):
            continue
        action = {"id": canonical_hash([VERSION, fact["condition_key"], last["id"], last["revision"]]),
            "exercise_id": fact["exercise_id"], "exercise": fact["exercise"], "series_id": fact["series_id"],
            "set_position": fact["set_position"], "condition_key": fact["condition_key"],
            "baseline": {k: last.get(k) for k in ("id", "revision", "date", "value", "unit", "session_id", "occurred_at", "comparison_eligible",
                                                "exercise_position", "prior_completed_work_sets", "rir", "rir_interval", "rest_seconds")},
            "finding_refs": [p["id"] for p in points], "comparison_condition": last["condition"],
            "recorded_load": last["load"], "recorded_load_unit": last["load_unit"],
            "status": "awaiting_observation", "order_changed": fact["order_changed"],
            "conditions": ["usual_state_and_no_discomfort", "fatigue_or_unusual_warmup", "discomfort", "unknown_state", "not_scheduled"],
            "updates": ["rise", "level_below_prior_high", "fall", "divergent", "no_new_record", "incompatible_conditions"]}
        bind_action_plan(action, plan)
        actions.append(action)
    return facts, actions


def load_label(value, unit, basis):
    if basis == "bodyweight_no_external":
        return "徒手／无外加负荷"
    if value is None:
        return "负荷未记录"
    if unit in {"level", "stack_level"}:
        return ("助力" if basis == "assistance_setting" else "") + f"第 {_n(value)} 档"
    prefix = {"per_hand": "每只", "per_implement": "每只", "per_dumbbell_kg": "每只",
              "per_hand_kg": "每只", "total_external": "合计外重", "external_total_kg": "合计外重",
              "added_load_kg": "附重", "dumbbells_total_kg": "哑铃合计", "single_implement_kg": "单件",
              "plates_per_side_kg": "每侧片重", "assistance_setting": "助力"}.get(basis, "")
    return f"{prefix}{_n(value)} {unit or '单位未记录'}"


def change_reading(fact, *, short=False):
    """Describe only the most recent connected run, relative to this track's own history."""
    s = fact["in_period"]
    points = [p for p in fact["points"] if p["phase"] == "in_period"]
    if not points:
        return "本月没有已记录实际组，历史记录另列"
    unit = {"repetitions": "次", "s": "秒", "m": "米"}.get(fact["unit"], fact["unit"] or "")
    repeated_days = Counter(p["date"] for p in points)

    def when(p):
        label = f"{int(p['date'][-2:])} 日" if short else p["date"]
        if repeated_days[p["date"]] > 1:
            label += " " + (p.get("local_time") or p["occurred_at"][11:16])
        return label

    if not s["latest_ref"] or "ambiguous_time" in points[-1].get("limitations", ()):
        return f"{when(points[-1])} 有同时记录，先后不明，不能指定唯一末次"
    if s["last"] is None:
        return f"{when(points[-1])} 末次未填实际值，不能延续此前走势"
    last = f"{_n(s['last'])} {unit}"
    if not s["recent"]:
        text = f"{when(points[-1])} 记录 {last}"
        if s["last_eligible_ref"] != s["latest_ref"]:
            if fact["unit"] == "s" and set(points[-1].get("limitations", ())) == {
                    "outcome_series_condition_or_protocol_unknown"}:
                return text + "，仅记录时长，比较协议待确认"
            return text + "，末次受执行条件、质量或实例限制，不用于判升降"
        return text + ("，前后记录不能唯一比较" if s["excluded_transitions"] else "，跨场记录不足")
    if fact.get("order_changed") and s["pattern"] != "recorded_equal":
        # Monthly observations also retain raw transitions across a move.
        # Describe only the eligible tail in the latest position as a run.
        end = points[-1]
        start = len(points) - 1
        connected = {(pair["from_ref"], pair["to_ref"]) for pair in s["recent"]}
        while start:
            prev, curr = points[start - 1], points[start]
            if ((prev["id"], curr["id"]) not in connected or curr["exercise_position"] is None
                    or prev["exercise_position"] != curr["exercise_position"]
                    or prev.get("prior_completed_work_sets") != curr.get("prior_completed_work_sets")):
                break
            start -= 1
        text = f"{when(end)} 记录 {last}，新位置暂无连续对照"
        if start < len(points) - 1:
            text = (f"同一位置 {when(points[start])}至{when(end)}，"
                    f"{_n(points[start]['value'])}→{last}")
        previous = next((p for p in reversed(points[:start])
                         if p["exercise_position"] is not None and end["exercise_position"] is not None
                         and p["exercise_position"] != end["exercise_position"] and p["value"] is not None
                         and p["id"] not in s["ambiguous_refs"] and p.get("comparison_eligible", True)), None)
        if previous:
            text += f"，{when(previous)} 原位置 {_n(previous['value'])} {unit}另看"
        return text
    if s["pattern"] == "recorded_equal":
        return f"{s['sessions']} 场均为 {last}" + ("" if short else "，记录值未变不等于已测出能力持平")
    run = s["recent"]
    start = points[-len(run) - 1]
    motion = s["recent_direction"]
    count = len(run)
    uninterrupted = not s["excluded_transitions"]
    high = s["max"]
    parts = []
    if not uninterrupted:
        parts.append("部分组不可比，仅看最近可比段")
    elif s["pattern"] == "fluctuating" and not short:
        parts.append("月内有升有降")
    if uninterrupted and high > s["last"]:
        peaks = [p for p in points if p["id"] in s["max_refs"]]
        if len(peaks) > 2 and len(peaks) == len(points) - 1 and motion == "fall":
            parts.append(f"前 {len(peaks)} 场都是 {_n(high)} {unit}")
        elif len(peaks) > 1:
            parts.append(f"{when(peaks[0])}、{when(peaks[-1])} 等并列最高 {_n(high)} {unit}"
                         if len(peaks) > 2 else f"{when(peaks[0])}、{when(peaks[-1])} 并列最高 {_n(high)} {unit}")
        elif motion == "fall" and start["id"] == peaks[0]["id"]:
            if short and s["first"] < high:
                origin = "月初" if points[0]["date"].endswith("-01") else when(points[0])
                parts.append(f"{origin} {_n(s['first'])} {unit}")
            parts.append(f"{when(start)}达到高点 {_n(high)} {unit}")
    if motion == "level":
        if s["pattern"] == "falling":
            parts.append(f"月内从 {_n(s['first'])} {unit} 分步减少")
        elif s["pattern"] == "rising":
            parts.append(f"月内从 {_n(s['first'])} {unit} 分步增加")
        previous = s["runs"][-2] if len(s["runs"]) > 1 else {}
        phrase = f"最后 {count + 1} 场均为 {last}"
        if previous.get("direction") == "fall" and previous["end"] == s["runs"][-1]["start"]:
            phrase += "，暂未再降"
        parts.append(phrase)
    elif (uninterrupted and s["pattern"] in ("rising", "falling")
          and (count > 1 or len(s["runs"]) == 1 or len([r for r in s["runs"] if r["direction"] != "level"]) > 1)):
        verb = "增加" if motion == "rise" else "回落"
        parts = [f"{when(points[0])}至{when(points[-1])}，从 {_n(s['first'])} {unit}{verb}到 {last}"]
        if count > 1 and not short:
            if count == len(points) - 1:
                parts.append("各次记录逐次增加" if motion == "rise" else "各次记录逐次减少")
            else:
                parts.append(f"最近连续 {count} 次{'增加' if motion == 'rise' else '减少'}")
    else:
        verb = "回落" if motion == "fall" else "回升" if s["pattern"] == "fluctuating" else "增加"
        if count == 1:
            parts.append(f"末次从 {_n(start['value'])} {unit}{verb}至 {last}")
        else:
            sequence = "、".join(_n(p["after"]) for p in run) if count <= 3 else _n(s["last"])
            parts.append(f"连续 {count} 次{verb}至 {sequence} {unit}")
            if short and 1 < count <= 3 and all(repeated_days[p["date"]] == 1 for p in points[-count:]):
                parts[-1] += "（" + "、".join(when(p) for p in points[-count:]) + "）"
        if short and when(points[-1]) != when(start) and repeated_days[points[-1]["date"]] > 1:
            parts[-1] += f"（{when(points[-1])}）"
    if uninterrupted and motion != "fall" and s["last"] < high:
        parts.append(f"仍低于此前的 {_n(high)} {unit}")
    if uninterrupted and s["first"] == s["last"] and motion == "fall":
        parts.append("回到月初记录" if points[0]["date"].endswith("-01") else "回到本月首次记录")
    return "，".join(parts)


def fact_reading(fact):
    s = fact["in_period"]
    points = [p for p in fact["points"] if p["phase"] == "in_period"]
    if not points:
        return f"{fact['exercise']}：本月没有已记录实际组，历史记录另列。"
    unit = {"repetitions": "次", "s": "秒", "m": "米"}.get(fact["unit"], fact["unit"] or "")
    load = load_label(fact["load"], fact.get("load_unit"), fact.get("load_basis"))
    name = fact.get("display_exercise", fact["exercise"])
    prefix = f"{name}（{'' if load in name else load + '，'}第 {fact['set_position']} 个工作组）"
    text = change_reading(fact) + "。"
    if s["median"] is not None:
        text += f" 本期中位数 {_n(s['median'])} {unit}。"
    ref = fact["reference"]
    if ref["records"] and (ref["excluded_transitions"] or not ref["last_eligible_ref"]):
        text += " 历史记录中有不可比较的原组，不用这组历史中位数判升降。"
    elif ref["median"] is not None:
        text += f" 历史 {ref['records']} 条参照中位数 {_n(ref['median'])} {unit}"
        if (s["median"] is not None and not s["excluded_transitions"] and not ref["excluded_transitions"]
                and ref["last_eligible_ref"] and s["last_eligible_ref"] and s["records"] > 1):
            delta = s["median"] - ref["median"]
            if delta:
                text += f"，本期{'高' if delta > 0 else '低'} {_n(abs(delta))} {unit}，不能代替近期走势"
        text += "，不代表完整上月能力。"
    if fact["order_changed"]:
        text += " 动作顺序发生改变，应先核对对应日期与前序任务。"
    return prefix + "：" + text


def body_reading(fact):
    lines = []
    outcome = "次数" if fact["unit"] == "repetitions" else "完成时长" if fact["unit"] == "s" else "完成距离" if fact["unit"] == "m" else "记录值"
    sleep = fact["body"]["sleep"]
    if note := sleep_coverage(sleep):
        lines.append(note)
    if sleep["pairs"] and sleep.get("direction_counts"):
        lines.append(sleep_direction_reading(sleep, fact["unit"]))
    for pair in sleep["counterexamples"]:
        if pair["outcome_after"] < pair["outcome_before"]:
            lines.append(f"{pair['to_date']} {outcome}回落前主睡眠 {_n(pair['body_after'])} 分钟，未比前一场缩短。")
        else:
            change = (f"{outcome}反而从 {_n(pair['outcome_before'])} 增至 {_n(pair['outcome_after'])}" if pair["outcome_after"] > pair["outcome_before"] else
                      f"{outcome}仍为 {_n(pair['outcome_after'])}")
            lines.append(f"{pair['to_date']} 主睡眠缩短至 {_n(pair['body_after'])} 分钟，{change}。")
    if sleep["pairs"]:
        if sleep["support"]:
            lines.append(f"存在较短睡眠与{outcome}减少共同出现的记录，仍需核对相反观察及执行条件，不能确定原因。")
        elif any(p["outcome_after"] < p["outcome_before"] for p in sleep["pairs"]):
            lines.append("这些配对不支持直接将回落归因于前夜睡眠时长减少。")
        else:
            lines.append("这些配对只描述睡眠时长与实际表现共同出现的情况，不足以确定个人因果或恢复状态。")
    for item in fact["body"]["physiology"]:
        if item["metric"] == "STATE-FATIGUE":
            lines.append("已有训练前可见的主观疲劳记录；量表或协议未明确，不能把数值自动归类为明显疲劳，也不据此推断局部恢复。")
            continue
        if item["metric"] == "hrv_sdnn_ms" and item["pairs"]:
            pair = item["pairs"][-1]
            lines.append(f"{pair['to_date']} 练前同来源 SDNN 记录 {_n(pair['body_before'])}→{_n(pair['body_after'])} ms；"
                         "配对原值与个人参照保留，不能由其升降独立判断整体或局部恢复。")
            continue
        if item["metric"] != "resting_heart_rate_bpm":
            continue
        for pair in item["support"]:
            lines.append(f"{pair['to_date']} 练前静息心率 {_n(pair['body_before'])}→{_n(pair['body_after'])} bpm 与{outcome}减少共同出现；优先核对当日感受、热身及整体安排。")
            if baseline := pair.get("baseline"):
                if baseline.get("median") is not None:
                    lines.append(f"该时点此前同来源同协议有 {baseline['days']} 个已记录日，个人参照中位数 {_n(baseline['median'])} bpm；参照覆盖不是恢复阈值。")
        for pair in item["counterexamples"]:
            lines.append(f"{pair['to_date']} 静息心率 {_n(pair['body_before'])}→{_n(pair['body_after'])} bpm、{outcome} {_n(pair['outcome_before'])}→{_n(pair['outcome_after'])}，限制了用该指标直接解释回落。")
    late = [p["date"] for p in fact["points"] if p.get("late_body") and p["phase"] == "in_period"]
    if late:
        lines.append(f"{'、'.join(dict.fromkeys(late))} 有事后到达的身体记录，未用作训练前已知状态。")
    if not sleep["pairs"] and fact["body"]["physiology"] and not any(
            item["pairs"] for item in fact["body"]["physiology"]):
        lines.append("有练前记录，但来源、协议或配对点不足，缺少可比的身体对照。")
    if not sleep["pairs"] and not fact["body"]["physiology"]:
        lines.append("没有可用的练前身体配对，先核对已记录执行条件，并在训练当天确认状态。")
    return lines


def attach_report_plan(multi, repo, selection):
    """An explicitly selected unfinished session is a plan, never a template guess."""
    from healthzip.training.service import TrainingService

    identity = (selection or {}).get("report_plan_session_id")
    if identity is None:
        multi.pop("report_plan", None)
        return
    from healthzip.training.semantics import TrainingError

    service = TrainingService(repo)
    try:
        session = service.session_as_of(identity, cutoff_time=multi["window"]["cutoff_time"])
    except TrainingError as exc:
        raise ValueError("report_plan_session_not_visible_or_unfinished") from exc
    if session.get("session_status") not in {"in_progress", "draft", "paused"}:
        raise ValueError("report_plan_session_not_visible_or_unfinished")
    actions = []
    for action in session.get("exercises", ()):
        if action.get("deleted_at") or action.get("replaced_by_instance_id"):
            continue
        effective = service.targets_from_instance(action, session=session)
        work = [row for row in action["sets"] if row.get("set_type") == "work" and not row.get("deleted_at")]
        targets = {**(action.get("planned") or {}), "sets": [row.get("planned") or {} for row in work]}
        actions.append({"exercise_id": action["catalog_id"], "exercise": action["exercise"]["name"],
                        "instance_id": action["id"], "position": action["position"],
                        "condition": action["condition"], "targets": targets,
                        "target_version": effective["revision"], "has_explicit_targets": any(targets["sets"]),
                        "work_sets": [{k: row.get(k) for k in ("set_uuid", "revision", "set_number", "completion_state")}
                                      for row in work],
                        "applicability": "included_in_current_plan",
                        "session_id": session["id"], "template_id": session.get("template_id"),
                        "template_version": session.get("template_version"), "session_revision": session.get("revision")})

    started = session.get("started_at")
    local_date = (instant(started).astimezone(ZoneInfo(multi["window"]["timezone"])).date().isoformat()
                  if started else None)
    multi["report_plan"] = {"started_at": started, "local_date": local_date,
                            "status": "selected_unfinished_session", "session_id": session["id"],
                            "template_id": session.get("template_id"), "template_version": session.get("template_version"),
                            "available_at": session.get("available_at"), "actions": actions}
