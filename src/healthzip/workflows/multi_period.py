"""One as-of read, calendar allocation and descriptive report facts.

The fixed calendar halves are product display rules, not physiological tests.
No best-set selection, window search, interpolation or capacity score is used.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from datetime import date as calendar_date
from datetime import time, timedelta
from zoneinfo import ZoneInfo

from healthzip.analytics.body_metrics import (
    INDIVIDUAL_POINT_KINDS,
    _allocation_time,
    _daily_summary,
    _points,
    _rows,
    bind_recorded_sleep_intervals,
    excluded_samples,
    recorded_sleep_condition,
    workout_heart_rows,
)
from healthzip.analytics.training_associations import common_context
from healthzip.analytics.training_progress import (
    SERIES_IDENTITY,
    _comparison,
    _period_text,
    describe_trajectory,
    strength_facts,
)
from healthzip.analytics.training_progress import (
    _training_context as _training_context,
)
from healthzip.db.publication import training_visibility
from healthzip.science.body_catalog import METRIC_CATALOG
from healthzip.science.contracts import Window, canonical_hash, instant, source_payload
from healthzip.science.state import local_date_domain, observed_sleep_episodes
from healthzip.training.service import TrainingService

from .report_versions import MULTI_VERSION as VERSION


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


def body_facts(rows, windows, cutoff_time, *, workouts=()):
    bounds = Window(windows[0]["start"], windows[-1]["observed_end"], cutoff_time, windows[0]["timezone"])
    first, last = instant(bounds.start), instant(bounds.end)
    period_starts = [instant(p["start"]) for p in windows]
    period_ends = [instant(p["end"]) for p in windows]
    # Earlier equal-duration periods can end partway through an otherwise
    # complete day. Keep the full point for history and reaggregate only the
    # affected dates for comparison, using the same allocation as the detail.
    zone = ZoneInfo(bounds.timezone)
    cutoffs = {}
    for period in windows:
        stop = instant(period["fair_end"]).astimezone(zone)
        if stop.time() != time.min and stop < instant(period["observed_end"]):
            cutoffs[stop.date().isoformat()] = instant(stop)

    def in_partial_day(at):
        stop = cutoffs.get(at.astimezone(zone).date().isoformat())
        return stop is not None and at < stop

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
        partial = {}
        if cutoffs and spec["kind"] not in INDIVIDUAL_POINT_KINDS:
            if spec["kind"] == "sleep":
                subset, nights = [], [ep for ep in episodes if in_partial_day(instant(ep["event_end"]))]
            else:
                subset, nights = [r for r in items if in_partial_day(_allocation_time(r, spec["kind"]))], []
            clipped = _points(key, subset, bounds, [], nights)
            partial = {(stream, p["date"]): p for stream, points in clipped.items() for p in points}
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
                day = period["fair_end"][:10]
                fair_bucket = bucket
                if day in cutoffs and spec["kind"] not in INDIVIDUAL_POINT_KINDS:
                    fair_bucket = [p for p in bucket if p["date"] < day]
                    if (identity, day) in partial:
                        fair_bucket.append(partial[identity, day])
                fair = _daily_summary(fair_bucket, {**period, "end": period["fair_end"]},
                                      cutoff_time, spec["unit"], spec["kind"])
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
    rows, pending = [], []
    for table in ("health_sample", "body_measurement"):
        rows.extend(_rows(repo, table, tuple(METRIC_CATALOG), start - timedelta(days=2), end, cutoff, sources,
                          include_revision_ids=True, excluded=pending))
    workouts = (_rows(repo, "workout", None, start - timedelta(days=2), end, cutoff, ())
        if any(r.get("canonical_type") == "heart_rate_bpm" for r in rows) else [])
    body, episodes, exclusions = body_facts(rows, windows, cutoff, workouts=workouts)
    exclusions.extend(excluded_samples(pending, sources, start, end))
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
        "raw_body_records": [source_payload(row) for row in rows],
        "body_sample_evidence": {row["id"]: row["sample_evidence"] for row in rows if row.get("sample_evidence")},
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
