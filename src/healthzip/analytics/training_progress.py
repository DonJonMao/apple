"""The versioned Phase 2 analysis fact shared by calendar reports and analyses."""

import sqlite3
from bisect import bisect_left
from collections import Counter, defaultdict
from contextlib import closing, nullcontext
from statistics import median
from zoneinfo import ZoneInfo

from healthzip.science.contracts import Window, canonical_hash, finite, instant
from healthzip.science.semantics import flatten_record
from healthzip.training.ontology import muscle_target_registry, outcome_domain_registry
from healthzip.training.service import TrainingService

VERSION = "training-longitudinal-profile-1.1.0"


# A chart/request revision cannot rename a physical track. Historical model
# packets use its stable ID to bind the same original groups and positions.
SERIES_IDENTITY = "calendar-multi-period-1.4"


def _stats(points):
    values = [p["value"] for p in points if p.get("value") is not None]
    return {"value": median(values) if values else None, "n": len(values),
            "min": min(values) if values else None, "max": max(values) if values else None}


def _direction(values):
    changes = [b - a for a, b in zip(values, values[1:])]
    if not changes:
        return "level"
    if all(x > 0 for x in changes):
        return "rising"
    if all(x < 0 for x in changes):
        return "falling"
    nonzero = [x for x in changes if x]
    if not nonzero:
        return "level"
    if all(x > 0 for x in nonzero):
        return "single_rise" if len(nonzero) == 1 else "stepwise_rising"
    if all(x < 0 for x in nonzero):
        return "single_fall" if len(nonzero) == 1 else "stepwise_falling"
    return "fluctuating"


def _trajectory_observation(period, index):
    records = period.get("records") or period.get("daily_points") or []
    dates = sorted({str(p.get("date") or p.get("day") or p.get("occurred_at") or "")[:10]
        for p in records} - {""})
    return {"period_index": index, "start": period["start"], "end": period["end"],
        "value": period.get("value"), "record_dates": dates,
        "record_count": period.get("n", len(records)),
        "comparison_date": dates[0] if dates else period["start"][:10]}


def _trajectory_pairs(observations):
    valid = [p for p in observations if p["value"] is not None]
    pairs = []
    for left, right in zip(valid, valid[1:]):
        delta = right["value"] - left["value"]
        missing = right["period_index"] - left["period_index"] - 1
        pairs.append({"from_period_index": left["period_index"], "to_period_index": right["period_index"],
            "from_period_start": left["start"], "to_period_start": right["start"],
            "from_date": left["comparison_date"], "to_date": right["comparison_date"],
            "from_record_dates": left["record_dates"], "to_record_dates": right["record_dates"],
            "from_value": left["value"], "to_value": right["value"], "difference": delta,
            "direction": "rising" if delta > 0 else "falling" if delta < 0 else "level",
            "calendar_adjacent": missing == 0, "missing_periods": missing,
            "elapsed_days": (instant(right["comparison_date"] + "T00:00:00+00:00")
                - instant(left["comparison_date"] + "T00:00:00+00:00")).days,
            "observation_unit": "adjacent_observed_calendar_period_representatives"})
    return pairs


def _trajectory_runs(pairs, *, include_level):
    runs = []
    for pair_index, pair in enumerate(pairs):
        direction = pair["direction"]
        if direction == "level" and not include_level:
            continue
        if runs and runs[-1]["direction"] == direction and pair["calendar_adjacent"]:
            skipped_equal = pair_index - runs[-1]["last_transition_index"] - 1
            runs[-1].update(end=pair["to_date"], changes=runs[-1]["changes"] + 1,
                last_value=pair["to_value"], last_period_index=pair["to_period_index"],
                level_changes=runs[-1]["level_changes"] + skipped_equal,
                last_transition_index=pair_index)
        else:
            runs.append({"direction": direction, "start": pair["from_date"], "end": pair["to_date"],
                "first_value": pair["from_value"], "last_value": pair["to_value"], "changes": 1,
                "first_period_index": pair["from_period_index"], "last_period_index": pair["to_period_index"],
                "calendar_adjacent": pair["calendar_adjacent"], "level_changes": 0,
                "last_transition_index": pair_index})
    return runs


def describe_trajectory(periods, *, label, unit, format_value=None):
    """Describe every observed transition, preserving ties and calendar gaps."""
    valid = [p for p in periods if p.get("value") is not None]
    split = len(periods) // 2
    stages = []
    for title, items in (("早段", periods[:split]), ("近段", periods[split:])):
        values = [p["value"] for p in items if p.get("value") is not None]
        stages.append({"title": title, "start": items[0]["start"] if items else None,
            "end": items[-1]["end"] if items else None,
            "effective_periods": len(values), "values": values,
            "median": median(values) if values else None,
            "direction": _direction(values) if len(values) > 1 else "insufficient"})
    values = [p["value"] for p in valid]
    formatted = format_value or (lambda value: f"{value:g} {unit}")
    observations = [_trajectory_observation(p, i) for i, p in enumerate(periods)]
    pairs = _trajectory_pairs(observations)
    counts = {direction: sum(p["direction"] == direction for p in pairs)
        for direction in ("rising", "falling", "level")}
    missing = sum(p["missing_periods"] for p in pairs)
    runs = _trajectory_runs(pairs, include_level=True)
    movement_runs = _trajectory_runs(pairs, include_level=False)
    full = _direction(values) if len(values) > 1 else "insufficient"
    a, b = stages
    terms = {"rising": "逐次抬升", "falling": "逐次回落", "fluctuating": "反复波动",
        "stepwise_rising": "分步上移", "stepwise_falling": "分步下降",
        "single_rise": "仅一次升到另一水平", "single_fall": "仅一次降到另一水平",
        "level": "保持同一水平", "insufficient": "只有零星记录，方向不足以判断"}
    if missing:
        code = "gapped"
        parts = []
        for pair in pairs:
            delta = pair["difference"]
            parts.append(f"{pair['from_date']} 的 {formatted(pair['from_value'])} → {pair['to_date']} 的 {formatted(pair['to_value'])}"
                f"（{'+' if delta >= 0 else '−'}{formatted(abs(delta))}，相隔 {pair['elapsed_days']} 天，中间 {pair['missing_periods']} 个空期）")
        text = f"{label}按有记录的日期比较：" + "；".join(parts) + "。缺期没有观测，不推断其间走势或连续变化。"
    elif len(values) < 3:
        code, text = "sparse", f"{label}仅有 {len(values)} 个有效周期，按实际日期查看，尚不足以概括多期走势。"
        if pairs:
            pair = pairs[0]
            text += f"{pair['from_date']} {formatted(pair['from_value'])} → {pair['to_date']} {formatted(pair['to_value'])}。"
    elif full == "level":
        code = full
        text = f"{label}已记录的 {len(values)} 个有效周期代表值均为 {formatted(values[0])}，{counts['level']} 次相邻比较全部持平。"
    elif full in {"rising", "falling"}:
        code = full
        action = "上升" if full == "rising" else "下降"
        text = f"{label}在已记录的 {len(values)} 个有效周期中{terms[full]}，共有 {counts[full]} 次相邻{action}、0 次持平；{formatted(values[0])} → {formatted(values[-1])}。"
    elif full in {"single_rise", "single_fall"}:
        code = full
        pair = next(p for p in pairs if p["direction"] != "level")
        prefix = pair["from_period_index"] - next(o["period_index"] for o in observations if o["value"] is not None) + 1
        tail = len(values) - prefix
        action = "升" if full == "single_rise" else "降"
        if tail == 1:
            latest = "本期" if pair["to_period_index"] == len(periods) - 1 else f"最近有记录的 {pair['to_date']}"
            text = f"{label}前 {prefix} 个有效周期均为 {formatted(values[0])}；{latest}首次{action}至 {formatted(values[-1])}，{'多' if action == '升' else '少'} {formatted(abs(pair['difference']))}。"
        else:
            text = f"{label}从 {formatted(values[0])} {action}到 {formatted(values[-1])} 一次；此前 {prefix} 个有效周期保持原值，换到新水平后连续 {tail} 个有记录的日历期均为 {formatted(values[-1])}。"
        text += f"只观察到 1 次相邻{'上升' if action == '升' else '下降'}，其余 {counts['level']} 次持平，没有观察到反复{'上升' if action == '升' else '下降'}。"
    elif full in {"stepwise_rising", "stepwise_falling"}:
        code = full
        action, opposite = ("上升", "下降") if full == "stepwise_rising" else ("下降", "上升")
        count = counts["rising" if action == "上升" else "falling"]
        text = f"{label}从 {formatted(values[0])} 分步{'上移' if action == '上升' else '下降'}至 {formatted(values[-1])}；{len(pairs)} 次相邻比较中有 {count} 次{action}、{counts['level']} 次持平，没有相邻{opposite}。"
    elif len(movement_runs) == 2 and all(run["changes"] == 1 for run in movement_runs):
        code = "fluctuating"
        first, last = movement_runs
        text = f"{label}在 {formatted(min(values))}–{formatted(max(values))} 之间出现一次往返变化：{first['start']}—{first['end']} {formatted(first['first_value'])} → {formatted(first['last_value'])}，随后 {last['end']} 为 {formatted(last['last_value'])}。其余 {counts['level']} 次相邻比较持平，不能概括为持续升降。"
    elif len(movement_runs) == 2:
        first, last = movement_runs
        # A latest single reversal remains one observed change. The labels below
        # describe that structure, without a minimum duration for bodily change.
        if last["changes"] == 1 and first["changes"] > 1:
            code = "rise_with_fluctuation" if first["direction"] == "rising" else "fall_with_fluctuation"
            text = f"{label}{first['start']}—{first['end']} {formatted(first['first_value'])} → {formatted(first['last_value'])}；末次 {last['start']} → {last['end']} {formatted(last['first_value'])} → {formatted(last['last_value'])}。前段与这一次反向变化分别看，不能将单次变化概括为持续走势。"
        else:
            code = "turning"
            text = f"{label}分两段看：" + "；".join(
                f"{run['start']}—{run['end']} {formatted(run['first_value'])} → {formatted(run['last_value'])}，{terms['stepwise_' + run['direction']] if run['level_changes'] else terms[run['direction']]}"
                for run in movement_runs) + "。这是实际记录中的转向，不能据此确认长期恢复或衰退。"
        if counts["level"]:
            text += f"全段另有 {counts['level']} 次相邻持平，未作为升降忽略。"
    elif (a["direction"] in {"rising", "stepwise_rising"} and b["median"] is not None and a["median"] is not None
          and b["median"] > a["median"]):
        code, text = "rise_with_fluctuation", f"{label}早段{terms[a['direction']]}，近段有波动；近段中位数 {formatted(b['median'])} 高于早段 {formatted(a['median'])}。"
    elif (a["direction"] in {"falling", "stepwise_falling"} and b["median"] is not None and a["median"] is not None
          and b["median"] < a["median"]):
        code, text = "fall_with_fluctuation", f"{label}早段{terms[a['direction']]}，近段有波动；近段中位数 {formatted(b['median'])} 低于早段 {formatted(a['median'])}。"
    else:
        code, text = "fluctuating", f"{label}在 {formatted(min(values))}–{formatted(max(values))} 之间反复波动，单次升降不能概括为持续变化。"
    return {"code": code, "summary": text, "stages": stages,
        "ordered_runs": runs, "effective_periods": len(valid),
        "calendar_observations": observations, "adjacent_comparisons": pairs,
        "transition_counts": counts, "missing_periods_between_observations": missing,
        "rule": "calendar_representatives_all_observed_transitions_ties_and_gaps_fixed_halves_2",
        "limitations": ["方向仅描述这些记录；不代表超出测量误差、生理改善或统计显著。"]}


def _comparison(periods, points, current_start):
    prior_points = [p for p in points if p["date"] < current_start[:10]]
    current = periods[-1]
    previous_bounds = periods[-2] if len(periods) > 1 else None
    previous = (previous_bounds.get("fair") or previous_bounds) if previous_bounds else {}
    a, b = current.get("value"), previous.get("value")
    value = _stats(prior_points)
    return {"current": a, "previous": b,
        "current_period": {"start": periods[-1]["start"], "end": periods[-1]["observed_end"]},
        "previous_period": {"start": previous_bounds["start"], "end": previous_bounds["fair_end"]}
            if previous_bounds else None,
        "previous_scope": "same_elapsed_local_calendar_length_capped_at_prior_end",
        "difference": a - b if a is not None and b is not None else None,
        "reference": {**value, "end_exclusive": current_start,
            "start": min((p["date"] for p in prior_points), default=None),
            "record_refs": [r for p in prior_points for r in p.get("record_refs", [])]},
        "position": ("within_prior_range" if value["min"] <= a <= value["max"] else
            "above_prior_range" if a > value["max"] else "below_prior_range")
            if a is not None and value["n"] else "unavailable"}


def _period_text(comparison, unit, *, kind=None):
    a, b, delta = (comparison[k] for k in ("current", "previous", "difference"))
    if delta is None:
        return "本期或上期没有可比记录，环比留空。"
    position = {"within_prior_range": "仍在本期之前的记录范围内",
        "above_prior_range": "高于本期之前的记录范围", "below_prior_range": "低于本期之前的记录范围",
        "unavailable": "此前参照不足"}[comparison["position"]]
    if kind:
        from healthzip.analytics.display_format import format_measurement
        def formatted(value):
            return format_measurement(value, unit, kind=kind)
        return f"上期 {formatted(b)} → 本期 {formatted(a)}（{'+' if delta >= 0 else '−'}{formatted(abs(delta))}），{position}。"
    return f"上期 {b:g} → 本期 {a:g} {unit}（{delta:+g}），{position}。"


def _training_context(events, rows):
    instances = {}
    for event in events:
        value = event.get("after")
        if event.get("status") != "applied" or not isinstance(value, dict):
            continue
        if event.get("entity_type") == "session":
            instances.update({i["id"]: i for i in value.get("exercises", [])})
        elif event.get("entity_type") == "session_exercise":
            instances[value["id"]] = value
    work_entries = Counter(row["session_id"] for row in rows if row.get("set_type") == "work"
                           and (row.get("completion_state") in {"completed", "aborted"} or row.get("conflicted")))
    by_session, details = defaultdict(list), {}
    for row in rows:
        if row.get("completion_state") == "completed" and not row.get("conflicted"):
            by_session[row["session_id"]].append(row)
    for items in by_session.values():
        items.sort(key=lambda r: (instant(r["ended_at"]), str(r["set_uuid"])))
        ended = [instant(r["ended_at"]) for r in items]
        work_prefix = [0]
        for row in items:
            work_prefix.append(work_prefix[-1] + (row.get("set_type") == "work"))
        for row in items:
            # End order is visible in the ledger even when start order is unknown.
            count = bisect_left(ended, instant(row.get("started_at") or row["ended_at"]))
            instance = instances.get(row.get("session_exercise_id"), {})
            slots = (instance.get("planned") or {}).get("sets") or ()
            work = [s for s in slots if s.get("set_type", "work") == "work"]
            position = row.get("set_position", row.get("set_number"))
            plan = row.get("planned") or {}
            # A recorded work slot keeps its original ordinal, including holes.
            # Never substitute an exercise-wide prescription or the next draft.
            if (not plan and instance.get("revision") and row.get("set_type") == "work"
                    and type(position) is int and 0 < position <= len(work)):
                plan = work[position - 1]
            details[row["set_uuid"]] = {
                "body_mass_kg": finite(row.get("body_mass_kg")),
                "plan_revision": instance.get("revision") if work or plan else None,
                "planned_reps_min": plan.get("reps_min"), "planned_reps_max": plan.get("reps_max"),
                "planned_load": finite(plan.get("load_value")), "planned_load_unit": plan.get("load_unit"),
                "planned_load_basis": plan.get("load_basis"),
                "only_work_set": work_entries[row["session_id"]] == 1 and row.get("set_type") == "work",
                "planned_work_sets": sum(s.get("set_type", "work") == "work" for s in slots) or None,
                "exercise_position": instances.get(row.get("session_exercise_id"), {}).get("position"),
                "prior_work_boundary": "set_start" if row.get("started_at") else "recorded_end",
                "prior_completed_work_sets": work_prefix[count],
                "prior_set_refs": [p["set_uuid"] for p in items[:count]],
                "training_started_at": row.get("session_started_at"),
                "set_started_at": row.get("started_at"), "set_ended_at": row.get("ended_at")}
    return details


def strength_facts(rows, events, windows, cutoff_time, *, separate_protocols=False):
    """Reuse canonical physical identity and all original set positions."""
    from .display_format import (
        load_basis_text,
        outcome_unit_label,
        rir_label,
        rir_present,
        within_period_outcome,
    )
    from .training_performance import ENDPOINTS, _series, ordinary_review, with_work_positions
    from .weekly_observations import missing_slot_barriers

    positioned = with_work_positions(rows)
    ordinary = ordinary_review([r for r in positioned if not r.get("conflicted")],
        {"start": windows[0]["start"], "end": windows[-1]["observed_end"]}, separate_protocols=separate_protocols)
    context = _training_context(events, positioned)
    raw_by_ref = {row["set_uuid"]: row for row in rows}
    output, transitions = [], []
    # Determine neighbours before splitting by load, protocol or equipment.
    # An intervening actual attempt also stops a comparison on return.
    moments = defaultdict(lambda: defaultdict(set))
    visits = []
    for group in ordinary["series"]:
        key = group["exercise_id"], group["position"], group["set_type"]
        for point in group["points"]:
            moments[key][instant(point["date"])].add(point["session_id"])
            if group["set_type"] == "work":
                visits.append((key[0], point.get("session_exercise_id"), point["date"], key[1], point["record_id"]))
    for raw in positioned:
        if raw.get("completion_state") != "aborted" and not raw.get("conflicted"):
            continue
        row = flatten_record(raw)
        when = row.get("ended_at") or row.get("started_at")
        if when and not row.get("deleted_at"):
            moments[row.get("exercise_id"), row.get("set_position"), row.get("set_type")][instant(when)].add(row.get("session_id"))
            if row.get("set_type") == "work":
                visits.append((row.get("exercise_id"), row.get("session_exercise_id"), when,
                               row.get("set_position"), row.get("set_uuid")))
    interrupted = missing_slot_barriers(visits)
    order = {key: {at: i for i, at in enumerate(sorted(times))} for key, times in moments.items()}
    for group in ordinary["series"]:
        by_load = defaultdict(list)
        key = group["exercise_id"], group["position"], group["set_type"]
        # Distinct conditions in one session keep their own observations.
        # Equal times across sessions, or within this series, cannot be ordered.
        times = Counter(instant(point["date"]) for point in group["points"])
        for at in times:
            times[at] = max(times[at], len(moments[key][at]))
        rank = order[key]
        for p in group["points"]:
            raw_point = raw_by_ref.get(p["record_id"], {})
            mode = p["physical_condition"].get("measurement_mode") or "repetitions"
            field, _ = ENDPOINTS.get(mode, (None, None))
            point = {**p, **{key: raw_point.get(key) for key in ("rpe", "rpe_scale", "effort_protocol",
                "condition", "revision", "stop_reason", "quality_status", "rest_recorded_method", "rir_qualifier")},
                **context.get(p["record_id"], {}), "occurred_at": p["date"],
                "rest_planned": finite((raw_point.get("planned") or {}).get("rest_seconds")),
                "rest_inferred": finite(raw_point.get("rest_actual_s")) if raw_point.get("rest_derivation") else None,
                "date": instant(p["date"]).astimezone(ZoneInfo(windows[0]["timezone"])).date().isoformat(),
                "value": finite(p.get(field)), "record_refs": [p["record_id"]],
                "comparison_eligible": p["record_id"] not in group["unpaired_record_ids"]}
            if times[instant(p["date"])] > 1:
                point["comparison_eligible"] = False
                point["comparison_limitations"] = [*p.get("comparison_limitations", ()), "ambiguous_time"]
            if mode != "repetitions":
                _, outcome = _series(flatten_record(raw_point))
                reasons = outcome["reason_codes"]
                if reasons:
                    point.update(comparison_eligible=False, outcome_limitations=reasons)
            point["prior_work_exercises"] = sorted({raw_by_ref[ref].get("exercise_name") or raw_by_ref[ref].get("exercise_id") or "名称未记录"
                for ref in point.get("prior_set_refs", []) if ref in raw_by_ref and raw_by_ref[ref].get("set_type") == "work"})
            by_load[(p["load"], p["unit"], mode)].append(point)
        for left, right in zip(group["points"], group["points"][1:]):
            if (right["record_id"] not in interrupted and left["load"] != right["load"] and all(times[instant(p["date"])] == 1 for p in (left, right))
                    and rank[instant(right["date"])] == rank[instant(left["date"])] + 1):
                mode = left["physical_condition"].get("measurement_mode") or "repetitions"
                field, endpoint_unit = ENDPOINTS.get(mode, (None, None))
                display_unit = outcome_unit_label(endpoint_unit)
                old, new = left.get(field), right.get(field)
                explanation = ("不据次数下降宣布退步" if mode == "repetitions" else "仅在同负荷和相同条件下比较表现")
                transitions.append({"exercise": group["exercise"], "position": group["position"],
                    "load_basis": group["load_basis"], "before": left, "after": right,
                    "summary": f"{group['exercise']}：{left['recorded_load']} {left['recorded_unit']} × {old if old is not None else '未记录'} → {right['recorded_load']} {right['recorded_unit']} × {new if new is not None else '未记录'} {display_unit}；RIR {rir_label(left)} → {rir_label(right)}。负荷已变，继续核对新负荷的重复完成情况，{explanation}。"})
        for (load, unit, mode), points in by_load.items():
            for left, right in zip(points, points[1:]):
                if (right["record_id"] in interrupted
                        or rank[instant(right["occurred_at"])] != rank[instant(left["occurred_at"])] + 1):
                    right["interrupted"] = True
            outcome_unit = "次" if mode == "repetitions" else ENDPOINTS.get(mode, (None, None))[1]
            display_unit = outcome_unit_label(outcome_unit)
            eligible = [p for p in points if p["comparison_eligible"] and p["value"] is not None]
            periods = []
            for bounds in windows:
                chosen = [p for p in eligible if instant(bounds["start"]) <= instant(p["occurred_at"]) < instant(bounds["observed_end"])]
                fair_chosen = [p for p in chosen if instant(p["occurred_at"]) < instant(bounds["fair_end"])]
                periods.append({**bounds, **_stats(chosen), "fair": _stats(fair_chosen),
                    "session_count": len({p["session_id"] for p in chosen}),
                    "records": [{k: p.get(k) for k in ("date", "occurred_at", "value", "rir", "rir_interval", "session_id", "record_refs")} for p in chosen]})
            basis = load_basis_text(group["load_basis"])
            label = f"{group['exercise']}（{basis} {load:g} {unit}，原第 {group['position']} 组）" if load is not None else f"{group['exercise']}（原第 {group['position']} 组）"
            if group["load_basis"] == "machine_setting" and unit == "level" and load is not None:
                label = f"{group['exercise']}（第 {load:g} 档，原第 {group['position']} 组）"
            protocol = group.get("protocol") or {}
            if protocol.get("tempo"):
                label += f" · 节奏 {protocol['tempo']}"
            trajectory = describe_trajectory(periods, label=label, unit=display_unit)
            comparison = _comparison(periods, eligible, windows[-1]["start"])
            limits = list(group["limitations"])
            if mode != "repetitions":
                limits.extend(dict.fromkeys(reason for p in points for reason in p.get("outcome_limitations", [])))
            elif any(not rir_present(p) for p in points):
                limits.append("缺 RIR 仍可报告同重量次数，无法确定努力程度相同。")
            summary = ((trajectory["summary"] if mode == "repetitions" else f"{label}。" + within_period_outcome(chosen, outcome_unit))
                       + _period_text(comparison, display_unit))
            if periods[-1]["session_count"] == 1:
                summary += "按本组的同期统计口径，本期只有 1 场可比训练，这个值只代表该场，不能概括整期水平。"
            if not eligible and mode == "repetitions":
                summary = f"{label}保留 {len(points)} 条真实记录；器械、条件或同场组位未能唯一配对，不判断长期方向。"
            output.append({"series_id": canonical_hash([SERIES_IDENTITY, group["series_id"], load, unit]),
                "title": label, "exercise": group["exercise"], "exercise_id": group["exercise_id"], "condition_key": group["condition_key"],
                "position": group["position"], "set_type": group["set_type"], "load": load,
                "load_basis": group["load_basis"], "unit": outcome_unit, "summary": summary,
                **({"measurement_mode": mode} if mode != "repetitions" else {}),
                **({"protocol": protocol} if separate_protocols else {}),
                "points": points, "periods": periods, "comparison": comparison, "trajectory": trajectory,
                "condition_known": group["condition_known"], "session_count": len({p["session_id"] for p in points}),
                "record_count": len(points), "comparable_session_count": len({p["session_id"] for p in eligible}),
                "limitations": [limit for limit in limits if limit != "rir_missing_effort_unknown" or any(not rir_present(p) for p in points)],
                "rir_missing_n": sum(not rir_present(p) for p in points),
                "rir_bounded_n": sum(bool(p.get("rir_interval")) and p.get("rir") is None for p in points),
                "observation_unit": "one_original_set_position_per_actual_session_not_independent_tests"})
    return output, transitions


def build_training_longitudinal_profile(
    repo, *, cutoff_time, window_start, window_end, timezone_name="Asia/Shanghai",
    knowledge_root=None, source_filter=(), protocol_reliability=None,
    history=None, training_events=None, sessions=(), strength=None, sleep_strength=None, session_context=None,
    include_goal_index=False, workout_revisions=None,
):
    """Build a bounded as-of fact from the existing private workspace ledgers."""
    from .muscle_exposure import build_muscle_exposure
    from .training_associations import build_body_training_associations
    from .training_performance import build_performance_profiles
    from .workouts import build_activity_profiles

    window = Window(window_start, window_end, cutoff_time, timezone_name)
    service = TrainingService(repo)
    if history is None:
        training_events = service.events_as_of(cutoff_time=cutoff_time, window_start=window_start,
                                               window_end=window_end, _replay_only=True)
        history = service.history_as_of(cutoff_time=cutoff_time, include_incomplete=True,
                                        include_source_events=True, _events=training_events)
        sessions = service.sessions_as_of(cutoff_time=cutoff_time, _events=training_events)
    start, end = instant(window_start), instant(window_end)
    window_rows = [row for row in history
                   if (when := row.get("ended_at") or row.get("started_at") or row.get("session_started_at"))
                   and start <= instant(when) < end]
    scope = {"window_start": window_start, "window_end": window_end, "cutoff_time": cutoff_time}
    exposure = build_muscle_exposure(repo, **scope, knowledge_root=knowledge_root, history=history)
    library = nullcontext()
    if window_rows and knowledge_root is not None:
        from healthzip.knowledge.store import Libraries

        try:
            library = closing(Libraries(knowledge_root, readonly=True))
        except (OSError, sqlite3.Error):
            pass
    with library as source_library:
        if protocol_reliability is None and source_library is not None:
            from healthzip.knowledge.measurement_reliability import available_contracts

            protocol_reliability = available_contracts(source_library, instant(cutoff_time))
        performance = build_performance_profiles(
            service, window_rows, window=window, protocol_reliability=protocol_reliability,
            reference_inventory=history, training_events=training_events, source_library=source_library,
            include_goal_index=include_goal_index,
        )
    activity = build_activity_profiles(repo, **scope, source_filter=source_filter, revisions=workout_revisions)
    if strength is None and performance["reference_observations"] and start < min(end, instant(cutoff_time)):
        observed_end = min(end, instant(cutoff_time)).isoformat()
        bounds = {"start": window_start, "end": window_end, "observed_end": observed_end, "fair_end": observed_end,
                  "timezone": timezone_name}
        strength, _ = strength_facts(history, training_events or (), [bounds], observed_end, separate_protocols=True)
    associations = build_body_training_associations(
        repo, **scope, timezone_name=timezone_name, source_filter=source_filter,
        sessions=sessions, strength=() if strength is None else strength,
        sleep_strength=sleep_strength, session_context=session_context,
        reference_observations=performance["reference_observations"],
        action_profiles=performance["action_performance_profiles"],
        activity_profiles=activity["profiles"], muscle_exposures=exposure["profiles"],
    )
    association_facts = associations["associations"]
    payload = {
        **scope, "timezone": timezone_name, "algorithm_version": VERSION,
        "action_performance_profiles": performance["action_performance_profiles"],
        "ordinary_performance_descriptions": performance["ordinary_descriptions"],
        "user_intent_target_profiles": performance["user_intent_target_profiles"],
        **({"goal_bindings": performance["goal_bindings"]} if include_goal_index else {}),
        "muscle_exposure_profiles": exposure["profiles"],
        "muscle_exposure_status": exposure["status"],
        "muscle_exposure_parent_sets": exposure["parent_set_observations"],
        "legacy_muscle_exposure": exposure.get("legacy"),
        "body_training_associations": association_facts,
        "competing_explanations": associations["competing_explanations"],
        "non_strength_activity_profiles": activity["profiles"],
        "coverage": {"exposure": exposure["coverage"], "performance": performance["coverage"],
                     "activity": activity["coverage"]},
        "missingness": {"mapping": exposure["reason_codes"],
                        "associations": {fact["relationship_id"]: fact["reason_codes"]
                                         for fact in association_facts if fact["reason_codes"]}},
        "exclusions": {"performance": performance["exclusions"], "activity": activity["exclusions"],
                       "exposure": exposure.get("exclusions", [])},
        "source_bindings": {
            "training_records": [{"set_uuid": row["set_uuid"], "revision": row.get("revision"),
                                  "source_event_id": row.get("source_training_event_id"),
                                  "source_event_available_at": row.get("source_training_event_at"),
                                  "available_at": row.get("available_at")} for row in window_rows],
            "workout_revisions": [obs["source_revision_id"] for profile in activity["profiles"]
                                  for obs in profile["observations"]],
            "association_fact_ids": [fact["fact_id"] for fact in association_facts],
        },
        "mapping_versions": exposure["mapping_version_bindings"],
        "target_registry_version": muscle_target_registry()["registry_version"],
        "outcome_domain_versions": performance.get("outcome_domain_versions") or
        [outcome_domain_registry()["registry_version"]],
        "limitations": ["recorded_performance_only", "local_adaptation_not_measured",
                        "observational_associations_only", "no_prescription_or_cross_modality_load"],
        "reason_codes": exposure.get("reason_codes", []),
    }
    return {**payload, "fact_id": canonical_hash(payload)}
