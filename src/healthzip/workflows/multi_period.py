"""One as-of read, calendar allocation and descriptive report facts.

The fixed calendar halves are product display rules, not physiological tests.
No best-set selection, window search, interpolation or capacity score is used.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from datetime import date as calendar_date
from datetime import timedelta
from statistics import median
from zoneinfo import ZoneInfo

from healthzip.analytics.body_metrics import (
    _daily_summary,
    _points,
    _rows,
    bind_recorded_sleep_intervals,
    recorded_sleep_condition,
    workout_heart_rows,
)
from healthzip.db.publication import training_visibility
from healthzip.science.body_catalog import METRIC_CATALOG
from healthzip.science.contracts import Window, canonical_hash, finite, instant
from healthzip.science.semantics import flatten_record
from healthzip.science.state import local_date_domain, observed_sleep_episodes
from healthzip.training.service import TrainingService

from .longitudinal import ordinary_review
from .report_versions import MULTI_VERSION as VERSION

# A chart/request revision cannot rename a physical track. Historical model
# packets use its stable ID to bind the same original groups and positions.
SERIES_IDENTITY = "calendar-multi-period-1.4"


def _shift(start, period, count):
    if period == "week":
        return start + timedelta(weeks=count)
    ordinal = start.year * 12 + start.month - 1 + count
    return start.replace(year=ordinal // 12, month=ordinal % 12 + 1, day=1)


def selected_monday(cutoff_time, timezone_name, week_start=None):
    today = instant(cutoff_time).astimezone(ZoneInfo(timezone_name)).date()
    if week_start is None:
        return today - timedelta(days=today.weekday())
    if not isinstance(week_start, str):
        raise ValueError("week_start_requires_iso_monday")
    monday = calendar_date.fromisoformat(week_start)
    if monday.isoformat() != week_start or monday.weekday() or monday > today:
        raise ValueError("week_start_requires_visible_monday")
    return monday


def calendar_windows(cutoff_time, timezone_name, period, display_count=None, *, report_month=None, week_start=None):
    """Include this calendar period and a fair elapsed-length prior window."""
    if period not in {"week", "month"}:
        raise ValueError("calendar_week_or_month_required")
    if report_month is not None and period != "month":
        raise ValueError("report_month_only_for_month")
    count = display_count if display_count is not None else (8 if period == "week" else 6)
    if isinstance(count, bool) or not isinstance(count, int) or not 2 <= count <= (52 if period == "week" else 24):
        raise ValueError("display_count_outside_calendar_range")
    cutoff = instant(cutoff_time).astimezone(ZoneInfo(timezone_name))
    start = cutoff.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "week":
        monday = selected_monday(cutoff_time, timezone_name, week_start)
        start = start.replace(year=monday.year, month=monday.month, day=monday.day, fold=0)
    else:
        if week_start is not None:
            raise ValueError("week_start_only_for_week")
        start = start.replace(day=1)
    if report_month is not None:
        from .calendar_facts import month_window

        start = instant(month_window(report_month, cutoff_time, timezone_name)["start"]).astimezone(ZoneInfo(timezone_name))
    # Wall-clock elapsed days ensure Wednesday is compared with Wednesday even
    # across DST. Calendar month lengths are capped and explicitly reported.
    observation_end = min(_shift(start, period, 1), cutoff)
    elapsed = observation_end.replace(tzinfo=None) - start.replace(tzinfo=None)
    windows = []
    for offset in range(1 - count, 1):
        a, b = _shift(start, period, offset), _shift(start, period, offset + 1)
        observed_end = min(b, cutoff)
        fair_end = observed_end if offset == 0 else min(b, a + elapsed)
        windows.append({"start": a.isoformat(), "end": b.isoformat(),
            "observed_end": observed_end.isoformat(), "fair_end": fair_end.isoformat(),
            "timezone": timezone_name, "complete": b <= cutoff,
            "calendar_days": (b.date() - a.date()).days,
            "observable_days": len(local_date_domain(a, observed_end, timezone_name)),
            "fair_observable_days": len(local_date_domain(a, fair_end, timezone_name))})
    return windows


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
    from healthzip.analytics.training_performance import ENDPOINTS, _series
    from healthzip.analytics.weekly_observations import missing_slot_barriers

    from .longitudinal import with_work_positions
    from .report_reading import (
        load_basis_text,
        outcome_unit_label,
        rir_label,
        rir_present,
        within_period_outcome,
    )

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


def body_facts(rows, windows, cutoff_time, *, workouts=()):
    bounds = Window(windows[0]["start"], windows[-1]["observed_end"], cutoff_time, windows[0]["timezone"])
    first, last = instant(bounds.start), instant(bounds.end)
    period_starts = [instant(p["start"]) for p in windows]
    period_ends = [instant(p["end"]) for p in windows]
    episodes = observed_sleep_episodes(rows, bounds)
    output, exclusions = [], []
    grouped = defaultdict(list)
    for row in bind_recorded_sleep_intervals(rows, episodes):
        grouped[row.get("canonical_type")].append(row)
    grouped["workout_heart_rate_bpm"].extend(workout_heart_rows(rows, workouts))
    for key, items in grouped.items():
        if key not in METRIC_CATALOG:
            continue
        spec = METRIC_CATALOG[key]
        streams = _points(key, items, bounds, exclusions, episodes)
        for identity, original in streams.items():
            selected, buckets = [], [[] for _ in windows]
            # Calendar windows are ordered and disjoint. Preserve point order,
            # allocating the true instant (including midnight adjustments) once.
            for point in original:
                at = instant(point.get("allocation_at", point["observed_at"]))
                if first <= at < last:
                    selected.append(point)
                    index = bisect_right(period_starts, at) - 1
                    if index >= 0 and at < period_ends[index]:
                        buckets[index].append(point)
            original = selected
            if not original:
                continue
            periods = []
            for period, bucket in zip(windows, buckets):
                summary = _daily_summary(bucket, period, cutoff_time, spec["unit"], spec["kind"])
                fair = _daily_summary(bucket, {**period, "end": period["fair_end"]}, cutoff_time, spec["unit"], spec["kind"])
                periods.append({**period, **summary, "fair": fair})
            complete_dates = {day for p in periods for day in p.get("dates", [])} if spec["kind"] != "estimate" else set()
            points = [{**p, "record_refs": p["source_record_ids"],
                "complete_day": p["date"] in complete_dates if spec["kind"] != "estimate" else None,
                "day_status": ("complete_local_day" if p["date"] in complete_dates else "partial_local_day")
                    if spec["kind"] != "estimate" else "source_estimate_publication"} for p in original]
            comparison = _comparison(periods, points, windows[-1]["start"])
            from healthzip.analytics.display_format import format_measurement
            trajectory = describe_trajectory(periods, label=spec["title"], unit=spec["unit"],
                format_value=lambda value: format_measurement(value, spec["unit"], kind=key))
            summary = trajectory["summary"] + _period_text(comparison, spec["unit"], kind=key)
            current_days = periods[-1].get("recorded_days", 0)
            partial_days = periods[-1].get("partial_recorded_days", 0)
            if partial_days:
                summary += f"本期 {current_days} 个完整记录日用于比较，另有 {partial_days} 个部分日已有记录；部分日原值保留，不进入完整日比较。"
            elif current_days and current_days < periods[-1].get("observed_window_days", 0):
                summary += f"本期仅有 {current_days} 个完整记录日用于比较，不代表其余日期。"
            if spec["kind"] == "estimate":
                summary = f"{spec['title']}保留实际发布/记录点及支持窗口；重复或重叠窗口不构成新增独立测量。" + _period_text(comparison, spec["unit"], kind=key)
            output.append({"series_id": canonical_hash([SERIES_IDENTITY, key, identity]), "metric": key,
                "title": spec["title"], "unit": spec["unit"], "source": identity[0],
                "source_identity": list(identity), "kind": spec["kind"],
                "measurement_condition": recorded_sleep_condition(original),
                "coverage": periods[-1].get("coverage", {"comparison_basis": "source_estimate_publications",
                    "observed_recorded_days": periods[-1].get("recorded_days", 0)}),
                "summary": summary, "points": points, "periods": periods, "comparison": comparison,
                "trajectory": trajectory, "limitations": [spec["note"],
                    "只描述实际有效日或来源估计；未知日期不补零，稀疏日期不代表完整周期。"],
                "observation_unit": "source_estimate_publication" if spec["kind"] == "estimate" else "comparable_valid_local_day"})
    return output, episodes, exclusions


def common_context(strength, episodes, subjective, timezone_name, *, body=(), sessions=(),
                   include_order_counterexamples=False):
    """Each actual session's background is frozen once, with per-set references."""
    from .longitudinal import _rir_difference
    from .report_reading import action_key, rir_label, rir_present
    zone = ZoneInfo(timezone_name)
    sleep_by_day, fatigue_by_day, physiology_by_day = defaultdict(list), defaultdict(list), defaultdict(list)
    for event in episodes:
        sleep_by_day[event["date"]].append(event)
    for row in subjective:
        day = row.get("day")
        if not day and row.get("observed_at"):
            day = instant(row["observed_at"]).astimezone(zone).date().isoformat()
        fatigue_by_day[day].append(row)
    for series in body:
        if series["metric"] not in {"resting_heart_rate_bpm", "hrv_sdnn_ms"}:
            continue
        for point in series["points"]:
            for observation in point.get("observations", []):
                physiology_by_day[point["date"]].append({**observation,
                    "metric": series["metric"], "source_identity": series["source_identity"]})
    session_rows = {s["id"]: s for s in sessions}
    contexts, paired, unmatched, clues = {}, [], [], []

    def known_before(observed_at, available_at, started):
        if not observed_at or not available_at or not started:
            return None
        return instant(observed_at) <= instant(started) and instant(available_at) <= instant(started)

    def session_context(point):
        sid = point["session_id"]
        if sid in contexts:
            return contexts[sid]
        session = session_rows.get(sid, {})
        started = session.get("started_at") or point.get("training_started_at")
        ended = session.get("ended_at")
        day = instant(started).astimezone(zone).date().isoformat() if started else point["date"]
        end_day = instant(ended).astimezone(zone).date().isoformat() if ended else day
        source_events = defaultdict(list)
        for event in sleep_by_day.get(day, []):
            if started and instant(event["event_end"]) <= instant(started):
                source_events[tuple(event["protocol"])].append({**event,
                    "known_before_training": known_before(event["event_end"], event.get("available_at"), started)})
        sleep = [{"source_identity": list(k), "events": v,
            "classification": "observed_sleep_events_ended_before_training_not_confirmed_whole_night"}
            for k, v in source_events.items()]
        fatigue = [{"record_ref": r["id"], "value": r.get("fatigue"),
            "observed_at": r.get("observed_at"), "available_at": r.get("available_at"),
            "known_before_training": known_before(r.get("observed_at"), r.get("available_at"), started)}
            for r in fatigue_by_day.get(day, [])]
        physiology = []
        for date in sorted({day, end_day}):
            for obs in physiology_by_day.get(date, []):
                at = obs.get("end") or obs.get("event_end")
                physiology.append({**obs, "known_before_training": known_before(at, obs.get("available_at"), started),
                    "timing": ("before_training" if at and started and instant(at) <= instant(started)
                        else "after_training" if at and ended and instant(at) >= instant(ended)
                        else "during_or_session_end_unknown")})
        context = {"session_id": sid, "date": day, "training_started_at": started,
            "training_ended_at": ended, "sleep": sleep, "physiology": physiology, "fatigue": fatigue}
        contexts[sid] = context
        if not sleep:
            unmatched.append({"session_id": sid, "date": day,
                "reason": "no_same_date_sleep_event_ended_before_known_training_start"})
        return context

    for series in strength:
        for point in series["points"]:
            ctx = session_context(point)
            paired.append({"series_id": series["series_id"], "record_refs": point["record_refs"],
                "date": point["date"], "session_id": point["session_id"], "session_context_ref": str(ctx["session_id"]),
                "exercise_position": point.get("exercise_position"),
                "prior_completed_work_sets": point.get("prior_completed_work_sets") if point.get("set_started_at") else None,
                "prior_set_refs": point.get("prior_set_refs", []) if point.get("set_started_at") else []})
        if series.get("measurement_mode", "repetitions") != "repetitions":
            continue
        contrasts = []
        # Repeated instances within one visit cannot supply an endpoint.
        # Keep a descriptive comparison of the two uniquely matched visits,
        # without claiming they were adjacent actual attempts.
        candidates = [(index, p) for index, p in enumerate(series["points"]) if series["condition_known"]
                      and (p.get("comparison_eligible") or p.get("interrupted")
                           or "ambiguous_time" in p.get("comparison_limitations", ()))]
        for (i, a), (j, b) in zip(candidates, candidates[1:]):
            if b.get("interrupted") or not all(p.get("comparison_eligible") and p.get("value") is not None for p in (a, b)):
                continue
            contrasts.append({"previous": a["record_refs"], "current": b["record_refs"],
                **({"intervening_unpaired": True} if j > i + 1 else {}),
                "session_id": b["session_id"], "previous_session_id": a["session_id"], "previous_date": a["date"], "date": b["date"],
                "reps_change": b["value"] - a["value"],
                "prior_work_sets_before": a.get("prior_completed_work_sets") if a.get("set_started_at") else None,
                "prior_work_sets_now": b.get("prior_completed_work_sets") if b.get("set_started_at") else None,
                "exercise_order_before": a.get("exercise_position"), "exercise_order_now": b.get("exercise_position"),
                "rir_before": a["rir"], "rir_now": b["rir"],
                "rir_before_label": rir_label(a), "rir_now_label": rir_label(b),
                "rir_before_present": rir_present(a), "rir_now_present": rir_present(b),
                "rir_change_bounds": dict(zip(("lower", "upper"), _rir_difference(a, b))),
                "rir_comparison": "exact" if a["rir"] is not None and b["rir"] is not None else "bounded_cannot_compare_exactly" if rir_present(a) and rir_present(b) else "missing",
                "prior_work_exercises_before": a.get("prior_work_exercises", []) if a.get("set_started_at") else [],
                "prior_work_exercises_now": b.get("prior_work_exercises", []) if b.get("set_started_at") else []})
        weak = [p for p in contrasts if p["reps_change"] < 0]
        extra = [p for p in weak if p["prior_work_sets_before"] is not None
                 and p["prior_work_sets_now"] is not None and p["prior_work_sets_now"] > p["prior_work_sets_before"]]
        counter = [p for p in contrasts if p["reps_change"] >= 0 and p["prior_work_sets_before"] is not None
                   and p["prior_work_sets_now"] is not None and p["prior_work_sets_now"] > p["prior_work_sets_before"]]
        if weak or (include_order_counterexamples and contrasts):
            clues.append({"series_id": series["series_id"], "action_key": action_key(series),
                "fact_id": canonical_hash(["joint-observation-2", series["series_id"],
                    [{key: value for key, value in pair.items() if key not in {"prior_work_exercises_before", "prior_work_exercises_now"}} for pair in contrasts]]),
                "position": series["position"], "title": series["title"], "exercise": series["exercise"],
                "contrasts": contrasts, "lower_count": len(weak), "contrast_count": len(contrasts),
                "extra_prior_work_count": len(extra), "counterexample_count": len(counter),
                "missing_rir_contrasts": sum(not p["rir_before_present"] or not p["rir_now_present"] for p in contrasts),
                "support_dates": [p["date"] for p in extra], "counterexample_dates": [p["date"] for p in counter],
                "summary": f"{series['exercise']}的 {len(contrasts)} 对同组位实记对照中，{len(weak)} 次次数较低；其中 {len(extra)} 次此前完成工作组更多，另有 {len(counter)} 次此前组数更多但次数未降低。记录线索不能确定原因。"})
    lower_by_session = defaultdict(dict)
    for clue in clues:
        for contrast in clue["contrasts"]:
            # Cross-order contrasts describe a change of context. They do
            # not establish a same-task decline in the session summary.
            if (contrast["reps_change"] < 0 and not contrast.get("intervening_unpaired")
                    and contrast["exercise_order_before"] == contrast["exercise_order_now"]
                    and contrast["prior_work_sets_before"] == contrast["prior_work_sets_now"]):
                lower_by_session[contrast["session_id"]].setdefault(clue["exercise"], []).extend(contrast["current"])
    patterns = [{"session_id": sid, "date": contexts[sid]["date"], "exercises": list(exercises),
        "record_refs": [rid for ids in exercises.values() for rid in ids],
        "scope": "multiple_exercises" if len(exercises) > 1 else "one_exercise",
        "summary": f"{contexts[sid]['date']} 同一场中，{'、'.join(exercises)}的同负荷原组位次数低于各自上次；其他动作没有相同结论时不扩展为全身回落。"}
        for sid, exercises in lower_by_session.items()]
    grouped = defaultdict(list)
    for clue in clues:
        # Merge only the same actual session pairs and identical observed pattern.
        signature = [(p["previous_session_id"], p["session_id"], p["reps_change"],
            p["prior_work_sets_before"], p["prior_work_sets_now"], p["rir_before_label"], p["rir_now_label"]) for p in clue["contrasts"]]
        # Prior counts include earlier groups within the same action: constant
        # offsets do not change whether preceding work increased between sessions.
        normalized = [(a, b, c, None if d is None or e is None else e-d, f, g) for a, b, c, d, e, f, g in signature]
        if include_order_counterexamples:
            normalized = [(value, pair["exercise_order_before"], pair["exercise_order_now"])
                          for value, pair in zip(normalized, clue["contrasts"])]
        if any(p.get("intervening_unpaired") for p in clue["contrasts"]):
            normalized = [(value, p.get("intervening_unpaired", False))
                          for value, p in zip(normalized, clue["contrasts"])]
        grouped[(clue["action_key"], canonical_hash(normalized))].append(clue)
    grouped_clues = []
    for members in grouped.values():
        members.sort(key=lambda clue: clue["position"])
        first = members[0]
        merged = {**first, "series_ids": [clue["series_id"] for clue in members],
            "positions": [clue["position"] for clue in members],
            "fact_id": canonical_hash(["joint-observation-group-2", sorted(clue["fact_id"] for clue in members)])}
        # A group still counts actual adjacent session pairs, never set positions.
        merged["contrasts"] = [{**pair,
            "previous": [ref for member in members for ref in member["contrasts"][i]["previous"]],
            "current": [ref for member in members for ref in member["contrasts"][i]["current"]]}
            for i, pair in enumerate(first["contrasts"])]
        positions = "、".join(str(clue["position"]) for clue in members)
        prior_scope = "、".join(sorted({name for pair in first["contrasts"] for field in ("prior_work_exercises_before", "prior_work_exercises_now") for name in pair.get(field, [])})) or "动作范围未记录"
        merged["prior_work_scope"] = prior_scope
        pairing = ("可配对场次（中间有重复实例，不能连成走势）"
                   if any(p.get("intervening_unpaired") for p in merged["contrasts"]) else "相邻实际场次")
        merged["summary"] = (f"{first['exercise']}（同负荷原第 {positions} 组）的 {first['contrast_count']} 对{pairing}中，"
            f"{first['lower_count']} 场这些组位均次数较低；其中 {first['extra_prior_work_count']} 场此前完成工作组更多，"
            f"另有 {first['counterexample_count']} 场此前组数更多但次数未降低。"
            f"此前工作组范围：{prior_scope}；统计该组开始前全场已完成的工作组，含本动作较早组。原组引用见明细；记录线索不能确定原因。")
        grouped_clues.append(merged)
    source_coverage = []
    for metric, identity in sorted({(obs["metric"], tuple(obs["source_identity"])) for ctx in contexts.values() for obs in ctx["physiology"]}, key=str):
        matched = [ctx for ctx in contexts.values() if any(o["metric"] == metric and tuple(o["source_identity"]) == identity for o in ctx["physiology"])]
        source_coverage.append({"metric": metric, "source_identity": list(identity), "matched_sessions": len(matched),
            "session_denominator": len(contexts), "dates": [ctx["date"] for ctx in matched],
            "unmatched_sessions": len(contexts) - len(matched),
            "known_before_training_samples": sum(o["known_before_training"] is True for ctx in matched
                for o in ctx["physiology"] if o["metric"] == metric and tuple(o["source_identity"]) == identity)})
    return {"pairs": paired, "sessions": {str(k): value for k, value in contexts.items()},
        "unmatched": unmatched, "clues": clues, "grouped_clues": grouped_clues, "scope_patterns": patterns, "source_coverage": source_coverage,
        "paired_sessions_with_sleep": sum(bool(ctx["sleep"]) for ctx in contexts.values()),
        "observed_sessions": len(contexts), "pairing_rule": "actual_local_dates_event_timing_and_available_at_sources_separate",
        "summary": [p["summary"] for p in patterns] + [c["summary"] for c in grouped_clues] or
            ["当前共同记录有限，保留实际睡眠事件、生理采样、训练次序和已填疲劳；不足以解释表现变化的原因。"],
        "limitations": ["疲劳是主观记录，不构成设备事件或周期推断。",
            "同日共同出现、实际发生在练前和练前已可见分别标记；未配对不代表未睡眠。",
            "RIR 缺失或不同不能确定努力相同；相邻对照未控制所有生活因素，不给个人疾病、损伤风险或原因排序。"]}


def build_multi_period(repo, current, *, period, display_count=None, knowledge_root=None, with_calendar_facts=False,
                       with_judgment_history=False, week_start=None, report_month=None):
    return _build_multi_period(repo, current, period=period, display_count=display_count,
        knowledge_root=knowledge_root, with_calendar_facts=with_calendar_facts,
        with_judgment_history=with_judgment_history, report_month=report_month, week_start=week_start)


def _build_multi_period_for_freeze(repo, current, *, _freeze_owner, **kwargs):
    _freeze_owner.require_active()
    return _build_multi_period(repo, current, _freeze_owner=_freeze_owner, **kwargs)


def _build_multi_period(repo, current, *, period, display_count=None, knowledge_root=None, with_calendar_facts=False,
                        with_judgment_history=False, week_start=None, report_month=None, _freeze_owner=None):
    windows = calendar_windows(current["cutoff_time"], current["timezone"], period, display_count,
                               report_month=report_month, week_start=week_start)
    start, end, cutoff = instant(windows[0]["start"]), instant(windows[-1]["observed_end"]), current["cutoff_time"]
    observed_end = windows[-1]["observed_end"]
    history_start = min(start, end - timedelta(days=42)) if with_judgment_history else start
    if period == "week" and with_judgment_history:
        # Calendar chart length is not a search limit for the last visit.
        # Nominate using event metadata, then replay all visible revisions as
        # usual. Do not infer the prior visit from today's mutable set table.
        visible, args = training_visibility(repo.conn, cutoff)
        earliest = repo.one(f"""SELECT COALESCE(json_extract(after_json,'$.ended_at'),
            json_extract(after_json,'$.started_at')) AS at FROM training_event
            WHERE user_id='local' AND entity_type='set' AND status='applied'
            AND julianday(recorded_at)<=julianday(?) AND julianday(at) IS NOT NULL
            AND healthzip_instant_us(recorded_at)<=healthzip_instant_us(?) AND {visible}
            ORDER BY julianday(at) LIMIT 1""", (cutoff, cutoff, *args))
        if earliest:
            history_start = min(history_start, instant(earliest[0]).astimezone(
                ZoneInfo(current["timezone"])).replace(hour=0, minute=0, second=0, microsecond=0))
    sources = current.get("source_filter") or current.get("selection_context", {}).get("source_filter") or ()
    rows = []
    for table in ("health_sample", "body_measurement"):
        rows.extend(_rows(repo, table, tuple(METRIC_CATALOG), start - timedelta(days=2), end, cutoff, sources,
                          include_revision_ids=True))
    workouts = (_rows(repo, "workout", None, start - timedelta(days=2), end, cutoff, ())
        if any(r.get("canonical_type") == "heart_rate_bpm" for r in rows) else [])
    body, episodes, exclusions = body_facts(rows, windows, cutoff, workouts=workouts)
    service = TrainingService(repo)
    # These request-local event snapshots are consumed read-only. History makes
    # independent row headers; the source scope ends before the report escapes.
    events = service.events_as_of(cutoff_time=cutoff, window_start=history_start.isoformat(), window_end=observed_end,
        _replay_only=True, _share_report_readonly=True)
    # The bounded event query nominates relevant sessions and already includes
    # all their visible revisions. Preserve whole selected sessions for point
    # drilldown and prior-work context, including groups before the display
    # boundary; ordinary_review and period counts still clip actual endpoints.
    history = service.history_as_of(cutoff_time=cutoff, include_incomplete=True,
                                    include_source_events=True, _events=events)
    strength, transitions = strength_facts(history, events, windows, cutoff, separate_protocols=True)
    sessions = service.sessions_as_of(cutoff_time=cutoff, _events=events)
    actual_session_ids = {r["session_id"] for r in history if r.get("completion_state") == "completed"
        and not r.get("conflicted")}
    for bounds in windows:
        a, b, fair = (instant(bounds[k]) for k in ("start", "observed_end", "fair_end"))
        active = [s for s in sessions if a <= instant(s["started_at"]) < b]
        completed = [s for s in sessions if s["id"] in actual_session_ids
            and s.get("session_status") == "completed" and s.get("ended_at")
            and a <= instant(s["ended_at"]) < b]
        actuals = [r for r in history if r.get("completion_state") == "completed" and not r.get("conflicted")
            and a <= instant(r["ended_at"]) < b]
        fair_actuals = [r for r in actuals if instant(r["ended_at"]) < fair]
        fair_sessions = [s for s in completed if instant(s["ended_at"]) < fair]
        bounds["training"] = {"started_sessions": len(active), "completed_sessions": len(completed),
            "completed_work_sets": sum(r.get("set_type") == "work" for r in actuals),
            "work_sessions": len({r["session_id"] for r in actuals if r.get("set_type") == "work"}),
            "work_dates": sorted({instant(r["ended_at"]).astimezone(ZoneInfo(current["timezone"])).date().isoformat()
                                  for r in actuals if r.get("set_type") == "work"}),
            "actual_training_dates": sorted({instant(r["ended_at"]).astimezone(ZoneInfo(current["timezone"])).date().isoformat() for r in actuals}),
            "fair_completed_sessions": len(fair_sessions), "fair_completed_work_sets": sum(r.get("set_type") == "work" for r in fair_actuals),
            "completed_sessions_per_observable_day": len(completed) / bounds["observable_days"] if bounds["observable_days"] else None,
            "session_refs": [s["id"] for s in active],
            "scope": "recorded_actual_opportunities_unknown_missing_days_not_rest"}
    from healthzip.db.temporal_schema import samples_as_of
    subjective = samples_as_of(repo, cutoff, "subjective_log", window_start=start.isoformat(), window_end=observed_end,
                                include_revision_ids=True)
    context = common_context(strength, episodes, subjective, current["timezone"], body=body, sessions=sessions)
    from healthzip.analytics.sleep_strength import (
        _build_sleep_strength_for_freeze,
        build_sleep_strength,
    )
    sleep_args = {"sessions": sessions, "window_end": observed_end, "cutoff_time": cutoff,
        "timezone_name": current["timezone"], "source_filter": sources}
    if _freeze_owner is not None:
        sleep_args["_freeze_owner"] = _freeze_owner
    sleep_builder = _build_sleep_strength_for_freeze if _freeze_owner is not None else build_sleep_strength
    sleep_strength = sleep_builder(repo, strength, window_start=windows[0]["start"], **sleep_args)
    elapsed_current = instant(windows[-1]["start"]) < end
    sleep_strength_current = (sleep_builder(repo, strength, window_start=windows[-1]["start"], **sleep_args)
        if elapsed_current else None)
    from healthzip.analytics.training_progress import build_training_longitudinal_profile
    from healthzip.analytics.workouts import calendar_workouts, workout_revisions_as_of

    workout_window = {"cutoff_time": cutoff, "window_start": windows[0]["start"], "window_end": observed_end}
    workout_revisions = workout_revisions_as_of(repo, **workout_window) if with_calendar_facts else None
    longitudinal = build_training_longitudinal_profile(
        repo, **workout_window,
        timezone_name=current["timezone"], knowledge_root=knowledge_root, source_filter=sources,
        history=history, training_events=events, sessions=sessions, strength=strength,
        sleep_strength=sleep_strength, session_context=context, include_goal_index=True,
        workout_revisions=workout_revisions,
    )
    priority = {"resting_heart_rate_bpm": 0, "hrv_sdnn_ms": 1, "sleep_stage": 2, "body_mass_kg": 3}
    body.sort(key=lambda s: (priority.get(s["metric"], 10), s["title"], str(s["source_identity"])))
    from .report_reading import (
        action_key,
        focus_from_facts,
        strength_findings,
        strength_groups,
        strength_record_order,
    )

    strength.sort(key=lambda s: (s["position"] != 1, not s["condition_known"], s["exercise"],
                                 str(s["load"]), strength_record_order(s)))
    findings = strength_findings(strength) + [s["summary"] for s in body]
    if not findings:
        def subjective_date(row):
            at = row.get("observed_at") or row.get("end_utc") or row.get("recorded_at")
            return row.get("day") or (instant(at).astimezone(ZoneInfo(current["timezone"])).date().isoformat() if at else "")
        recent_subjective = [r for r in subjective if r.get("fatigue") is not None and
            subjective_date(r) >= windows[-1]["start"][:10]]
        findings = [f"{subjective_date(r)} 已填疲劳 {r['fatigue']}；这是主观记录，现有资料不足以判断原因。" for r in recent_subjective[-2:]] or [
            "所选截止前没有可用的身体日值或已完成训练；请核对日期、来源和已有导入记录。"]
    focus, focus_fact = focus_from_facts(strength, body, context)
    payload = {"version": VERSION, "window": {"start": windows[0]["start"], "end": observed_end,
        "cutoff_time": cutoff, "timezone": current["timezone"], "display_count": len(windows), "period": period,
        "reference_end": windows[-1]["start"], "source_filter": list(sources),
        "visibility": "retrospective" if current.get("retrospective") else "as_of_available_at"},
        "periods": windows, "findings": findings, "strength": strength, "body": body,
        # Reading sentences resolve to their original groups in the full audit;
        # compact_multi_period deliberately keeps this mapping off the first view.
        "reading_strength_groups": [{"statement": strength_findings(items)[0],
            "action_key": action_key(items[0]), "series_ids": [item["series_id"] for item in items],
            "positions": [item["position"] for item in items]} for items in strength_groups(strength)],
        "context": context, "sleep_strength": sleep_strength, "sleep_strength_current": sleep_strength_current,
        "training_longitudinal_profile": longitudinal,
        "sleep_strength_current_scope": {"start": windows[-1]["start"], "end": observed_end,
            "status": "elapsed_observation_window" if elapsed_current else "no_elapsed_current_period"},
        "focus": focus, "focus_fact": focus_fact, "load_transitions": transitions,
        "coverage": {"effective_training_periods": sum(p["training"]["completed_work_sets"] > 0 for p in windows),
            "actual_completed_sessions": sum(p["training"]["completed_sessions"] for p in windows),
            "started_sessions": sum(p["training"]["started_sessions"] for p in windows),
            "body_sources": len({tuple(s["source_identity"]) for s in body}),
            "excluded_body_records": exclusions, "conflicted_set_refs": [r["set_uuid"] for r in history if r.get("conflicted")]},
        "raw_training_records": [{k: v for k, v in row.items() if k not in {
            "source_training_event_id", "source_training_event_at"}} for row in history],
        "raw_body_records": [{key: value for key, value in row.items() if key != "source_revision_id"} for row in rows],
        "body_source_revisions": {str(row["id"]): row["source_revision_id"] for row in (*rows, *subjective)
                                  if row.get("source_revision_id") is not None},
        "raw_subjective_records": [{key: value for key, value in row.items()
                                     if key != "source_revision_id"} for row in subjective],
        "raw_workout_records": workouts,
        "limitations": ["显示范围是产品选择，不是医学最低观察期；缺周不补零。",
            "本期前的个人参照严格排除本期；同一截止之后的资料不参与历史判断。",
            "次数、负荷、RIR 与身体指标分别解释，不合成全身力量分数或个人精确 1RM。",
            "累计训练按相同已过日历长度另列，完整期与部分期、月长和实际记录机会均保留。"]}
    if with_calendar_facts:
        from .calendar_facts import build_calendar_facts
        from .report_reading import build_training_report_summary

        activity = calendar_workouts(repo, **workout_window, source_filter=sources, revisions=workout_revisions)
        payload["calendar_facts"] = build_calendar_facts(
            repo, service, windows=windows, cutoff_time=cutoff, timezone_name=current["timezone"], period=period,
            history=history, events=events, sessions=sessions, body=rows, workouts=activity, subjective=subjective,
            exposure_rows=longitudinal["muscle_exposure_parent_sets"],
            exposure_versions={"profile_version": longitudinal["algorithm_version"],
                               "target_registry_version": longitudinal["target_registry_version"]})
        payload["training_report_summary"] = build_training_report_summary(payload["calendar_facts"], windows,
                                                                           longitudinal, strength)
    payload["fact_id"] = canonical_hash({k: v for k, v in payload.items() if k != "calendar_facts"})
    if with_judgment_history:
        from healthzip.training.target_attribution import target_attribution_corrections

        # Kept separately from the actual group inventory and read once by the associated judgment.
        payload["target_attribution_corrections"] = target_attribution_corrections(service, cutoff_time=cutoff,
            set_ids={row["set_uuid"] for row in history if row.get("set_uuid")})
    if history_start < start:
        # The additional context uses the same replayed rows. Its observations
        # never extend the dates or denominators of the displayed calendar.
        evidence_window = {**windows[0], "start": history_start.isoformat(), "end": observed_end,
                           "observed_end": observed_end, "fair_end": observed_end}
        earlier_strength, _ = strength_facts(history, events, [evidence_window], cutoff, separate_protocols=True)
        earlier_sleep = sleep_builder(repo, earlier_strength, window_start=history_start.isoformat(), **sleep_args)
        from healthzip.analytics.muscle_judgment import extended_judgment_bindings

        extended = extended_judgment_bindings(service, history, events, window_start=history_start.isoformat(),
            window_end=start.isoformat(), cutoff_time=cutoff, timezone_name=current["timezone"], knowledge_root=knowledge_root)
        extra = {"strength": earlier_strength, "sleep_strength": earlier_sleep,
                 "start": history_start.isoformat(), "extended_bindings": extended}
        if period == "week":
            # Preserve pre-session observations for visits preceding the
            # display window. Keep them out of the displayed calendar counts.
            earlier_rows = _rows(repo, "health_sample", ("resting_heart_rate_bpm", "hrv_sdnn_ms"),
                                 history_start, start, cutoff, sources, include_revision_ids=True)
            extended_body, _, _ = body_facts(earlier_rows, [evidence_window], cutoff)
            extra["body_source_revisions"] = {**payload["body_source_revisions"], **{
                str(row["id"]): row["source_revision_id"] for row in earlier_rows if row.get("source_revision_id")}}
            extra["body"] = [*extended_body, *body]
            extra["context"] = common_context(earlier_strength, episodes, subjective, current["timezone"],
                                              body=extra["body"], sessions=sessions)
        payload["judgment_history"] = extra
    return payload
