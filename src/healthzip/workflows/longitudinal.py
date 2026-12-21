"""Descriptive component comparisons, independent of statistical plateau inference."""
from datetime import timedelta
from statistics import median

from healthzip.analytics.training_performance import (
    _rir_difference,
)
from healthzip.analytics.training_performance import (
    ordinary_review as ordinary_review,
)
from healthzip.analytics.training_performance import (
    with_work_positions as with_work_positions,
)
from healthzip.science.contracts import Window, instant, select_as_of
from healthzip.science.state import sleep_intervals, stream_key

from .report_inputs import report_value, source_snapshot


def _compare(first, later):
    reps = later["value"] - first["value"]
    load = later["normalized_load"] - first["normalized_load"]
    difficulty = -load if first["load_basis"] == "assistance_setting" else load
    low, high = _rir_difference(first, later)
    if difficulty >= 0 and reps >= 0 and low is not None and low >= 0 and (difficulty > 0 or reps > 0 or low > 0):
        status = "recorded_joint_improvement"
    elif difficulty <= 0 and reps <= 0 and high is not None and high <= 0:
        status = "unchanged_or_lower_recorded_vector"
    elif low is None or high is None:
        status = "effort_not_exactly_comparable"
    else:
        status = "repetition_effort_tradeoff"
    return {"anchor_record_id": first["record_id"], "record_id": later["record_id"],
        "observed_at": later["date"], "load_change": load, "load_unit": first["normalized_unit"],
        "load_difficulty_change": difficulty, "repetitions_change": reps,
        "rir_change": low if low is not None and low == high else None,
        "rir_change_bounds": {"lower": low, "upper": high},
        "rir_recorded": any(p.get("rir") is not None or p.get("rir_interval") is not None for p in (first, later)),
        "identity": status}


def _summarize(rows):
    rows = sorted(rows, key=lambda p: instant(p["date"]))
    first = rows[0]
    comparisons = [_compare(first, later) for later in rows[1:]]
    improved = any(p["identity"] == "recorded_joint_improvement" for p in comparisons)
    observed_no_improvement = bool(comparisons) and all(
        p["identity"] == "unchanged_or_lower_recorded_vector" for p in comparisons)
    work_not_increased = bool(comparisons) and all(
        p["load_difficulty_change"] <= 0 and p["repetitions_change"] <= 0 for p in comparisons)
    incomplete = any(p["identity"] == "effort_not_exactly_comparable" for p in comparisons)
    trigger = observed_no_improvement or (work_not_increased and incomplete and not improved)
    return {"anchor": first, "last": rows[-1], "n": len(rows),
        "span_days": (instant(rows[-1]["date"]) - instant(first["date"])).total_seconds() / 86400,
        "comparisons": comparisons, "observed_joint_improvement": improved if comparisons else None,
        "recorded_work_not_increased": work_not_increased if comparisons else None,
        "rir_used_n": sum(p["rir_change"] is not None for p in comparisons),
        "rir_bounded_comparison_n": sum(p["rir_change"] is None and any(v is not None for v in p["rir_change_bounds"].values()) for p in comparisons),
        "status": "recorded_no_improvement_in_selected_period" if observed_no_improvement else
            "work_not_increased_effort_comparison_incomplete" if trigger else
            "recorded_improvement_present" if improved else "mixed_or_insufficient_comparison",
        "start_long_term_review": bool(trigger), "record_ids": [p["record_id"] for p in rows]}


def review(points, window):
    eligible = [p for p in points if p["comparable"]]
    series = [{"outcome_series_id": identity, **_summarize([p for p in eligible if p["stream"] == identity])}
              for identity in dict.fromkeys(p["stream"] for p in eligible)]
    tasks = [{"task_id": identity, **_summarize([p for p in eligible if p["task_id"] == identity])}
             for identity in dict.fromkeys(p["task_id"] for p in eligible)]
    return {"version": "joint-record-review-1.6.1", "window": window,
        "comparison_anchor": "first_visible_predesignated_reference_within_requested_window",
        "series": series, "tasks": tasks, "start_long_term_review": any(t["start_long_term_review"] for t in tasks),
        "excluded_record_ids": [p["record_id"] for p in points if not p["comparable"]],
        "identity": "descriptive_record_fact_not_statistical_or_physiological_plateau",
        "limitations": ["仅说明所选周期相对起点的记录分量；每次变化单列，不能据此判定生理或统计停滞。",
                        "负荷、次数、RIR 分别比较，不相加成能力分数；增重降次数等取舍保持不可判定。",
                        "固定负荷分层保留；其他负荷已有明确改善时，不把旧负荷序列概括成整个任务未改善。",
                        "比较需要起点和后续记录，这是差值定义，不是生理停滞的次数或天数阈值。",
                        "已记录 RIR 或区间参与比较，缺失不补零；自报差值不是已校准的容量变化。"]}


def body_context(repo, cutoff_time, request, selection=None):
    """One shared background calculation for real training starts and advice.

    This creates no training/reference record. The caller labels the actual
    time being described; product lookback is not a recovery threshold.
    """
    return report_value(repo, "body_context_v2", [cutoff_time, request["mode"], request["timezone"],
        request.get("baseline_days", 28), selection, request.get("review_baselines", False)],
        lambda: _body_context(repo, cutoff_time, request, selection))


def _body_context(repo, cutoff_time, request, selection=None):
    cutoff = instant(cutoff_time)
    start = cutoff - timedelta(days=request.get("baseline_days", 28))
    canonical_types = ["sleep_stage", "resting_heart_rate_bpm", "hrv_sdnn_ms", "body_mass_kg"]
    if request.get("review_baselines"):
        canonical_types.append("hrv_rmssd_ms")
    records, inherited = source_snapshot(repo, cutoff.isoformat(), window_start=start.isoformat(), window_end=cutoff.isoformat(),
        retrospective=request["mode"] == "retrospective",
        canonical_types=canonical_types, include_training=False,
        source_filter=(selection or {}).get("source_filter", ()))
    context = {**inherited, "timezone": request["timezone"], "retrospective": request["mode"] == "retrospective"}
    if (selection or {}).get("primary_sleep_stream"):
        context["primary_sleep_stream"] = selection["primary_sleep_stream"]
    from healthzip.science.engine import evaluate_subset
    metrics = evaluate_subset((
        "STATE-SLEEP-MAIN", "STATE-SLEEP-24H", "STATE-SLEEP-COVERAGE", "STATE-SLEEP-STAGE", "STATE-SLEEP-TIMING",
        "STATE-RHR", "STATE-SDNN", "STATE-REFERENCE-MEDIAN", "STATE-REFERENCE-MAD", "STATE-DEVIATION",
        "STATE-FATIGUE", "STATE-SORENESS", "STATE-PAIN", "BODY-MASS-DAILY", "BODY-MASS-TREND"), records,
        cutoff_time=cutoff.isoformat(), window_start=start.isoformat(), window_end=cutoff.isoformat(), context=context)
    window = Window(start.isoformat(), cutoff.isoformat(), cutoff.isoformat(), request["timezone"])
    if (selection or {}).get("sleep_selection"):
        from healthzip.analytics.sleep_selection import selected_sleep_metrics
        sleep, _ = selected_sleep_metrics(records, window, selection["sleep_selection"])
        metrics.update({mid: value for mid, value in sleep.items() if mid in metrics})
        binding = sleep["STATE-SLEEP-24H"].get("sleep_selection_binding", {})
        if binding.get("accepted"):
            context["primary_sleep_stream"] = binding["source"]["stream_key"]
    visible, _ = select_as_of(records, window, retrospective=request["mode"] == "retrospective", overlap=True)
    asleep, _ = sleep_intervals(visible, cutoff - timedelta(hours=24), cutoff, context)
    sleep_streams = list(dict.fromkeys(stream_key(p["row"]) for p in asleep))
    return {"metrics": metrics, "sleep_streams": [list(s) for s in sleep_streams],
            "cutoff_time": cutoff.isoformat(), "visibility": request["mode"],
            "baseline_days": request.get("baseline_days", 28),
            "baseline_kind": "product_display_window_not_recovery_threshold",
            **({"review_baselines": _review_baselines(repo, visible, window, context)}
               if request.get("review_baselines") else {})}


def _review_baselines(repo, rows, window, context):
    from zoneinfo import ZoneInfo

    from healthzip.analytics.sleep_selection import saved_main_sleep_episodes
    from healthzip.analytics.sleep_strength import _reference
    from healthzip.science.state import daily_values, observed_sleep_episodes

    cutoff = instant(window.cutoff_time).astimezone(ZoneInfo(window.timezone))
    local_start = instant(window.start).astimezone(cutoff.tzinfo)
    episodes, _ = saved_main_sleep_episodes(repo, rows, window, observed_sleep_episodes(rows, window))
    recent = [row for row in episodes if cutoff - timedelta(hours=24) < instant(row["event_end"]) <= cutoff
              and row["classification"] == "main" and not row.get("conflicts")]
    if context.get("primary_sleep_stream"):
        recent = [row for row in recent if row["protocol"] == list(context["primary_sleep_stream"])]
    if len(recent) == 1:
        episode = recent[0]
        first = instant(episode["event_end"]).astimezone(cutoff.tzinfo).date()
        days = max(0, (first - local_start.date()).days - int(local_start.time().isoformat() != "00:00:00"))
        reference = _reference(episode, episodes, window.timezone, days)
        points = reference.get("daily_points", [])
        known = all(episode["protocol"]) and not str(episode["protocol"][0]).startswith("unknown_source:")
        # Saving a main-sleep fragment identifies it, but does not establish
        # whether the source missed part of the night.
        complete = (None if episode.get("completeness_basis") == "user_confirmation_identifies_fragment_not_complete_night"
                    else episode["episode_complete"])
        enough = complete is True and known and len(points) >= 2
        sleep = {"status": "available" if enough else
                 "incomplete_episode" if complete is not True else
                 "unknown_protocol" if not known else "insufficient_same_stream_days",
                 "value": episode["value"], "date": episode["date"], "at": episode["event_end"],
                 "episode_complete": complete,
                 "protocol": episode["protocol"], "current_source_ids": episode["source_record_ids"],
                 "baseline_median": reference["value"] if enough else None,
                 "baseline_dates": [point["date"] for point in points], "baseline_daily_n": len(points),
                 "baseline_source_ids": [ref for point in points for ref in point["source_ids"]],
                 "baseline_window": reference["window"], "baseline_window_days": reference["window_days"]}
    else:
        sleep = {"status": "ambiguous_main_sleep" if recent else "main_sleep_not_available"}
    rmssd = []
    for points in daily_values(rows, "hrv_rmssd_ms", window.timezone).values():
        current = points[-1]
        past = [point for point in points[:-1] if point["date"] > local_start.date().isoformat()
                or point["date"] == local_start.date().isoformat() and local_start.time().isoformat() == "00:00:00"]
        protocol = current["protocol"]
        known = (all(protocol) and not str(protocol[0]).startswith("unknown_source:")
                 and not str(protocol[2]).startswith("context:"))
        sufficient = known and len(past) >= 2
        rmssd.append({"status": "available" if sufficient else
                      "unknown_protocol" if not known else "insufficient_same_stream_days",
                      "value": current["value"], "date": current["date"], "protocol": protocol,
                      "current_source_ids": current["source_ids"], "baseline_daily_n": len(past),
                      "baseline_median": median(point["value"] for point in past) if sufficient else None,
                      "baseline_dates": [point["date"] for point in past],
                      "baseline_source_ids": [ref for point in past for ref in point["source_ids"]],
                      "baseline_window": {"start": window.start, "end": current["date"]},
                      "baseline_window_days": (instant(current["date"] + "T00:00:00+00:00").date()
                                               - local_start.date()).days})
    return {"main_sleep": sleep, "rmssd": rmssd}


def pretraining_contexts(repo, points, request, selection=None):
    """Each reference's context ends at its actual training start, including middle observations."""
    available = sorted((p for p in points if p.get("training_started_at")
                        and instant(p["training_started_at"]) <= instant(p["date"])), key=lambda p: instant(p["date"]))
    results, cache = [], {}
    for point in available:
        cutoff = instant(point["training_started_at"])
        if point["session_id"] not in cache:
            cache[point["session_id"]] = body_context(repo, cutoff.isoformat(), request, selection)
        results.append({"reference_record_id": point["record_id"], "session_id": point["session_id"],
            "training_started_at": cutoff.isoformat(), **cache[point["session_id"]],
            "visibility": request["mode"], "baseline_days": request.get("baseline_days", 28), "baseline_kind": "product_display_window_not_recovery_threshold"})
    return results
