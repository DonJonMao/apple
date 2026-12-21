"""Repository adapters for the single v1.3 MetricResult computation path."""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from healthzip.analysis_settings import baseline_length, explicit_selections
from healthzip.db.temporal_schema import current_source_rows, samples_as_of
from healthzip.training.service import TrainingService


def _outcome(recommendation, latest, records, *, cutoff_time=None):
    """Evaluate exactly the frozen task; matching repetitions alone is insufficient."""
    from healthzip.analytics.followup import (
        execution_details,
        followup_observations,
        load_at_target_unit,
    )
    from healthzip.science.contracts import finite, instant
    from healthzip.science.semantics import flatten_record
    from healthzip.science.strength import reference_rows

    candidate = recommendation["candidate"]
    target = candidate.get("target_range") or {}
    change = candidate.get("proposed_change") or {}
    condition = recommendation["input_snapshot"].get("condition") or {}
    targets = {}
    for key in ("reps", "rir", "duration_s", "distance_m"):
        low, high = finite(target.get(key + "_min")), finite(target.get(key + "_max"))
        if low is not None and high is not None:
            targets[key] = {"min": low, "max": high}
    load = finite(change.get("load"))
    if load is not None:
        targets["load_value"] = {"min": load, "max": load}
    elif candidate.get("action_kind") == "collect_or_confirm_evidence":
        targets = {}  # an evidence request is not a numerical task success trial
    referenced = []
    for row in records:
        if row.get("set_uuid") not in latest.get("actual_record_ids", []):
            continue
        observed = flatten_record(row)
        try:
            boundary = max(instant(recommendation["cutoff_time"]), instant(recommendation.get("published_at") or recommendation["created_at"]))
            after_candidate = instant(observed.get("started_at") or observed.get("ended_at")) > boundary
            before_feedback = instant(observed.get("ended_at")) <= instant(latest["occurred_at"])
        except (ValueError, KeyError):
            continue
        target_session = candidate.get("target_session")
        target_exercise = recommendation["input_snapshot"].get("session_exercise_id")
        if (after_candidate and before_feedback and target_session and target_exercise
                and observed.get("session_uuid") == target_session
                and observed.get("session_exercise_id") == target_exercise
                and not observed.get("conflicted") and not observed.get("deleted_at")
                and observed.get("set_type", "work") == "work"):
            observed["_event_end"] = observed.get("ended_at")
            referenced.append(observed)
    reference = reference_rows(referenced, {})
    observed = reference[0] if len(reference) == 1 else {}
    def known_equal(first, second):
        return None if first in (None, "", "unknown") or second in (None, "", "unknown") else first == second
    checks = {"physical_condition": known_equal(observed.get("condition_key"), condition.get("condition_key"))}
    normalized_load = load_at_target_unit(observed, change)
    if load is not None:
        checks.update(load_unit=True if normalized_load["value"] is not None else None,
                      load_basis=known_equal(observed.get("load_basis"), change.get("load_basis")))
    checks.update(quality=known_equal(observed.get("quality_status"), "acceptable"),
                  completion=known_equal(observed.get("status"), "completed"))
    quality_comparable = False if False in checks.values() else None if None in checks.values() else True
    details = execution_details(targets, change, referenced, observed, quality_comparable=quality_comparable,
                                records=records, recommendation=recommendation)
    followup = followup_observations(recommendation, latest, records, observed,
        cutoff_time=cutoff_time or latest.get("recorded_at") or recommendation["created_at"])
    return {"recommendation_id": recommendation["candidate_id"],
            "strategy": recommendation["input_snapshot"].get("strategy"),
            "task_id": recommendation["input_snapshot"].get("advice_context", {}).get("task_id"),
            "rule_versions": [{"rule_id": p.get("rule_id", p.get("theory_id")), "version": p.get("version")}
                              for p in recommendation["input_snapshot"].get("theory_authority", {}).get("principles", [])] or None,
            "adoption": {"accepted": "adopted", "modified": "partially_adopted", "declined": "not_adopted"}.get(latest.get("user_choice")),
            "execution_state": latest.get("execution_state"), "nonexecution_reason": latest.get("nonexecution_reason"),
            "frozen_targets": targets, "actual": {k: normalized_load["value"] if k == "load_value" else finite(observed.get(k)) for k in targets},
            "quality_comparable": quality_comparable,
            "comparison_reason_codes": [key + ("_incompatible" if value is False else "_unknown")
                                        for key, value in checks.items() if value is not True],
            "created_at": recommendation["created_at"], "feedback_missing": not bool(latest),
            "available_at": (latest.get("published_at") or latest.get("recorded_at")
                             or recommendation.get("published_at") or recommendation["created_at"]),
            "event_end": latest.get("occurred_at") or recommendation["created_at"],
            "source_record_ids": latest.get("actual_record_ids", []), **details, "followup": followup}


def snapshot(repo, cutoff_time: str, *, retrospective=False, window_start=None, window_end=None,
             canonical_types=None, include_sources=True, include_training=True, training_session_ids=None,
             source_filter=()):
    service = TrainingService(repo)
    recommendations = (service.list_recommendations(cutoff_time=cutoff_time,
        window_start=window_start, window_end=window_end) if include_training else [])
    bound = datetime.fromisoformat(cutoff_time.replace("Z", "+00:00"))
    support_windows, required_set_ids = [], set()
    for recommendation in recommendations:
        feedback = [x for x in recommendation["feedback"]
                    if datetime.fromisoformat(x["recorded_at"]) <= bound and datetime.fromisoformat(x["occurred_at"]) <= bound]
        recommendation["feedback"] = feedback
        if feedback:
            required_set_ids.update(feedback[-1].get("actual_record_ids", []))
        reference_id = recommendation["input_snapshot"].get("reference_set_id")
        if reference_id:
            required_set_ids.add(reference_id)
        followup = recommendation["candidate"].get("followup_window")
        if isinstance(followup, dict) and followup.get("start") and followup.get("end"):
            # The follow-up evaluator validates the frozen declaration; invalid
            # declarations must not expand a query or become valid by omission.
            try:
                from healthzip.training.followup import validate_frozen_window
                validate_frozen_window(followup, created_at=recommendation.get("published_at") or recommendation["created_at"])
            except (ValueError, KeyError):
                pass
            else:
                support_windows.append((followup["start"], followup["end"]))
    events = service.events_as_of(cutoff_time=datetime.now(timezone.utc).isoformat() if retrospective else cutoff_time,
        window_start=window_start, window_end=window_end, support_windows=support_windows,
        required_set_ids=required_set_ids, _session_ids=training_session_ids,
        _share_report_readonly=True, _replay_only=True) if include_training else []
    session_ids = sorted({event["after"].get("id") if event["entity_type"] == "session"
                          else event["after"].get("session_id") for event in events
                          if isinstance(event.get("after"), dict)
                          and event["entity_type"] in {"session", "session_exercise", "set"}} - {None})
    records = []
    source_counts = {}
    for table in (("health_sample", "body_measurement", "subjective_log") if include_sources else ()):
        rows = (current_source_rows(repo, table, window_start=window_start, window_end=window_end,
                                    canonical_types=canonical_types if table == "health_sample" else None)
                if retrospective else samples_as_of(repo, cutoff_time, table, window_start=window_start,
                    window_end=window_end, canonical_types=canonical_types if table == "health_sample" else None))
        source_counts[table] = len(rows)
        for row in rows:
            if row.get("record_status", "active") != "active":
                continue
            row.update(record_kind=table, raw_id=row["id"], id=f"{table}:{row['id']}")
            # CSV body measurements preserve an explicit source column. It is
            # provenance, not an inferred scale or measurement protocol.
            row["source_name"] = row.get("source_name") or row.get("source_bundle_id") or row.get("source")
            if source_filter and table != "subjective_log" and row["source_name"] not in source_filter:
                continue
            row["event_end"] = row.get("end_utc") or row.get("measured_at") or row.get("observed_at")
            row["event_start"] = row.get("start_utc") or row["event_end"]
            if retrospective:
                row["temporal_provenance"] = row.get("temporal_provenance") or "retrospective_snapshot"
            records.append(row)
    sets = (([dict(r) for r in repo.rows("SELECT * FROM strength_set WHERE user_id=? AND deleted_at IS NULL "
                "AND (session_id IN (SELECT value FROM json_each(?)) OR set_uuid IS NULL)",
                (service.user_id, json.dumps(session_ids)))]
            if retrospective else service.history_as_of(cutoff_time=cutoff_time, include_incomplete=True, _events=events))
            if include_training else [])
    legacy = service.legacy_records() if include_training else []
    if not retrospective:
        sets.extend({**r, "source_available_at": r.get("available_at"), "available_at": None,
                     "temporal_provenance": "legacy_current_inventory_not_asof"} for r in legacy)
    for row in sets:
        row = dict(row)
        frozen_condition = row.get("condition") or json.loads(row.get("condition_json") or "{}")
        row["reviewed_anatomy_snapshot"] = frozen_condition.get("reviewed_anatomy_snapshot")
        row.update(record_kind="strength_set", raw_id=row["id"], id=f"strength_set:{row.get('set_uuid') or row['id']}")
        row["event_end"] = row.get("ended_at")
        row["event_start"] = row.get("started_at")
        row["is_reference"] = bool(row.get("reference_set"))
        records.append(row)
    sessions = (([dict(r) for r in repo.rows("SELECT * FROM strength_session WHERE user_id=? AND deleted_at IS NULL "
                    "AND (id IN (SELECT value FROM json_each(?)) OR session_uuid IS NULL)",
                    (service.user_id, json.dumps(session_ids)))]
                if retrospective else service.sessions_as_of(cutoff_time=cutoff_time, _events=events)) if include_training else [])
    # The original replay events are shared read-only within a report.
    sessions = [dict(session) for session in sessions]
    for session in sessions:
        session["session_id"] = session["id"]
        session["event_end"] = session.get("ended_at")
        session["srpe_protocol"] = session.get("session_rpe_scale")
        session["srpe_collected_at"] = session.get("session_rpe_collected_at")
    session_uuids = {s["id"]: s.get("session_uuid") for s in sessions}
    for row in records:
        if row.get("record_kind") == "strength_set":
            row["session_uuid"] = session_uuids.get(row.get("session_id"))
    # Capture original template-created set identities, including skipped/missing
    # sets. Later plan edits and extra sets cannot change this denominator.
    plans = []
    for event in events:
        if event.get("action") != "start_session" or event.get("status") != "applied":
            continue
        if datetime.fromisoformat(event["published_at"]) > bound:
            continue
        original = event.get("after") or {}
        if not original.get("plan_snapshot") or original.get("id") not in {s["id"] for s in sessions}:
            continue
        planned = [{"id": s["set_uuid"], "session_id": original["id"], "targets": s.get("planned", {}),
                    "measurement_mode": (s.get("condition") or {}).get("measurement_mode"),
                    "definition_version": s.get("definition_version")}
                   for s in original.get("sets", [])]
        slots = original["plan_snapshot"].get("client_plan_slots", [])
        if slots:
            # Offline slots follow the frozen template's set order. Never look
            # up today's exercise definition when restoring the original plan.
            slot_items = [item for item in original["plan_snapshot"].get("items", [])
                          for _ in item.get("targets", {}).get("sets", [])]
            planned = []
            for index, slot in enumerate(slots):
                item = slot_items[index] if index < len(slot_items) else {}
                mode = (item.get("condition") or {}).get("measurement_mode")
                if mode is None:
                    mode = (item.get("exercise_snapshot") or {}).get("recording_mode")
                planned.append({"id": slot["set_uuid"], "session_id": original["id"], "targets": slot["targets"],
                                "measurement_mode": mode, "definition_version": item.get("definition_version")})
        plans.append({"session_id": original["id"], "event_end": original["started_at"],
                      "available_at": event["published_at"], "sets": planned})
    planned_ids = {s["id"] for p in plans for s in p["sets"]}
    for row in records:
        if row.get("set_uuid") in planned_ids:
            row["planned_set_id"] = row["set_uuid"]
    outcomes = []
    for recommendation in recommendations:
        if datetime.fromisoformat(recommendation["created_at"]) > bound:
            continue
        latest = recommendation["feedback"][-1] if recommendation["feedback"] else {}
        outcomes.append(_outcome(recommendation, latest, records, cutoff_time=cutoff_time))
    from healthzip.science.semantics import flatten_record
    return records, {"sessions": sessions, "recommendation_outcomes": outcomes, "data_version": service.data_version(),
                     "reference_inventory": [flatten_record(r) for r in records if r.get("record_kind") == "strength_set"],
                     "query_plan": {"window_start": window_start, "window_end": window_end,
                                    "canonical_types": canonical_types, "source_rows_returned": source_counts,
                                    "training_included": include_training,
                                    "training_events_returned": len(events),
                                    "training_sets_returned": len(sets),
                                    "training_sessions_returned": len(sessions),
                                    "training_recommendations_returned": len(recommendations),
                                    "training_support_windows": support_windows,
                                    "training_required_set_ids": sorted(required_set_ids),
                                    "revision_order": "latest_visible_before_support_filter"},
                     "session_plans": plans, "retrospective": retrospective,
                     "legacy_unresolved_inventory": {"count": len(legacy), "record_ids": [r["id"] for r in legacy],
                        "scope": "current_inventory_not_asof; execution_and_historical_visibility_unknown"}}


def analyze(repo, window_days=30, *, cutoff_time=None, timezone_name="Asia/Shanghai",
            context=None, retrospective=False, period=None, use_cache=True, window_start=None, window_end=None,
            ordinary_task_metrics=None, include_training_longitudinal=False, longitudinal_knowledge_root=None,
            _strength_window=None):
    from healthzip.analytics.cache import WORKSPACE_CACHE_SECONDS, cached

    # Cold migration/seed markers are inputs to the revision identity. Finish
    # initialization before freezing the cache key and automatic cutoff.
    TrainingService(repo)
    # Automatic views keep their actual computed cutoff across minute changes.
    # Local date boundaries and a bounded TTL refresh time-dependent windows;
    # committed input revisions still invalidate immediately.
    now = datetime.now(timezone.utc)
    arguments = {"window_days": window_days, "cutoff": cutoff_time or now.astimezone(ZoneInfo(timezone_name)).date().isoformat(),
                 "mode": "explicit" if cutoff_time else "auto", "timezone": timezone_name,
                 "context": context, "retrospective": retrospective, "period": period,
                 "window_start": window_start, "window_end": window_end, "ordinary_task_metrics": ordinary_task_metrics}
    def compute():
        value = _analyze_uncached(repo, window_days, cutoff_time=cutoff_time or now.isoformat(),
                                  timezone_name=timezone_name, context=context, retrospective=retrospective, period=period,
                                  window_start=window_start, window_end=window_end, ordinary_task_metrics=ordinary_task_metrics,
                                  _strength_window=_strength_window)
        value["cutoff_mode"] = "explicit" if cutoff_time else "auto"
        value["cache_policy"] = {"automatic_refresh_seconds": WORKSPACE_CACHE_SECONDS if not cutoff_time else None, "parameter_kind": "product_parameter",
                                 "revision_invalidated": True}
        return value
    value = cached(repo, "canonical-current-training-1.9.0", arguments, compute,
                   max_age_seconds=None if cutoff_time else WORKSPACE_CACHE_SECONDS) if use_cache and _strength_window is None else compute()
    if not include_training_longitudinal:
        return value
    from healthzip.science.contracts import canonical_hash

    from .training_progress import build_training_longitudinal_profile

    profile = build_training_longitudinal_profile(
        repo, cutoff_time=value["cutoff_time"], window_start=value["window_start"],
        window_end=value["window_end"], timezone_name=timezone_name, knowledge_root=longitudinal_knowledge_root,
        source_filter=(context or {}).get("source_filter", ()),
    )
    return {**value, "training_longitudinal_profile": profile,
            "data_hash": canonical_hash([value["data_hash"], profile["fact_id"]])}


def analysis_window(window_days=30, *, cutoff_time=None, timezone_name="Asia/Shanghai",
                    period=None, window_start=None, window_end=None):
    """All rolling windows measure elapsed time. Calendar boundaries follow the workspace."""
    from healthzip.science.contracts import Window, instant

    cutoff = datetime.fromisoformat(cutoff_time.replace("Z", "+00:00")) if cutoff_time else datetime.now(timezone.utc)
    if cutoff.tzinfo is None:
        raise ValueError("cutoff_requires_timezone")
    start = cutoff-timedelta(days=max(1, int(window_days)))
    end = cutoff
    if window_start is not None or window_end is not None:
        if window_start is None or window_end is None or period:
            raise ValueError("explicit_window_requires_both_bounds_and_no_calendar_override")
        start, end = instant(window_start), instant(window_end)
        if start >= end:
            raise ValueError("explicit_window_must_be_nonempty")
    if period:
        local = cutoff.astimezone(ZoneInfo(timezone_name))
        if period == "month":
            start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            end = (start.replace(day=28)+timedelta(days=4)).replace(day=1)
        elif period == "week":
            start = (local-timedelta(days=local.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
            end = start+timedelta(days=7)
        else:
            raise ValueError("unknown_calendar_period")
    return Window(start.isoformat(), end.isoformat(), cutoff.isoformat(), timezone_name)


def _analyze_uncached(repo, window_days=30, *, cutoff_time=None, timezone_name="Asia/Shanghai",
            context=None, retrospective=False, period=None, window_start=None, window_end=None,
            ordinary_task_metrics=None, _strength_window=None):
    from healthzip.science import evaluate_all

    window = analysis_window(window_days, cutoff_time=cutoff_time, timezone_name=timezone_name,
                             period=period, window_start=window_start, window_end=window_end)
    start, end, cutoff = map(datetime.fromisoformat, (window.start, window.end, window.cutoff_time))
    # Calendar reports share the detail page's previous-period elapsed-time
    # comparison, while preserving an explicitly selected comparison interval.
    context = dict(context or {})
    if period and not context.get("comparison_window"):
        local_start = start.astimezone(ZoneInfo(timezone_name))
        local_end = min(cutoff, end).astimezone(ZoneInfo(timezone_name))
        if period == "week":
            prior_start, prior_end = local_start-timedelta(days=7), local_end-timedelta(days=7)
        else:
            prior_start = (local_start-timedelta(days=1)).replace(day=1)
            prior_end = min(prior_start + (local_end-local_start), local_start)
        context["comparison_window"] = {"start": prior_start.isoformat(), "end": prior_end.isoformat()}
    # Sleep24h declares its separate elapsed-time lookback. The query also reads
    # completed personal-reference days before the requested evaluation window.
    from healthzip.science.contracts import select_as_of
    from healthzip.science.state import comparison_windows
    comparison_bounds = comparison_windows(window,
        previous=(context or {}).get("comparison_window"), baseline_days=baseline_length(context))
    query_start = min(start, cutoff - timedelta(hours=24),
                      *(datetime.fromisoformat(bound["start"]) for bound in comparison_bounds.values())) - timedelta(days=1)
    if context and context.get("baseline_window"):
        query_start = min(query_start, datetime.fromisoformat(context["baseline_window"]["start"].replace("Z", "+00:00")))
    required_types = {"resting_heart_rate_bpm", "hrv_sdnn_ms", "sleep_stage", "body_mass_kg", "basal_energy_kcal", "active_energy_kcal"}
    if context and context.get("baseline_canonical_type"):
        required_types.add(context["baseline_canonical_type"])
    records, inherited = snapshot(repo, cutoff.isoformat(), retrospective=retrospective,
                                  window_start=query_start.isoformat(), window_end=end.isoformat(), canonical_types=sorted(required_types),
                                  source_filter=context.get("source_filter", ()))
    plans, _ = select_as_of(inherited["session_plans"], window)
    merged = {**inherited, "plan_snapshot": {"sets": [s for p in plans for s in p["sets"]]} if plans else None, **(context or {})}
    from healthzip.science.semantics import _analysis_task, flatten_record
    # snapshot has already normalized these exact strength rows, in record
    # order, for reference eligibility. Reuse only that request-local inventory;
    # an explicitly supplied reference context remains a separate declaration.
    normalized_strength = inherited["reference_inventory"]
    strength_inputs = iter(normalized_strength)
    normalized = [next(strength_inputs) if r.get("record_kind") == "strength_set" else flatten_record(r)
                  for r in records]
    visible, excluded = select_as_of(normalized_strength, window, retrospective=merged["retrospective"])
    if _strength_window is not None:
        # This call's compatibility views consume the same revision-resolved
        # facts as the engine. Keep event payloads out of persisted analysis runs.
        _strength_window.update(window=window, sessions=inherited["sessions"], selected=visible,
                                excluded=excluded, records=records)
    metrics = evaluate_all(records, cutoff_time=cutoff.isoformat(), window_start=start.isoformat(),
                           window_end=end.isoformat(), context={**merged, "timezone": timezone_name},
                           _normalized=normalized, _strength_selection=(visible, excluded))
    from healthzip.analytics.reference_selection import (
        reference_options,
        selected_reference_metrics,
    )
    options = reference_options(records, window)
    from healthzip.analytics.sleep_selection import selected_sleep_metrics, sleep_options
    sleep_choices = sleep_options(records, window)
    selections = explicit_selections(context)
    sleep_audit = None
    if "sleep_selection" in selections:
        sleep_metrics, sleep_audit = selected_sleep_metrics(records, window, context["sleep_selection"])
        metrics.update(sleep_metrics)
    selection_audit = None
    if "reference_selection" in selections:
        selected_metrics, selection_audit = selected_reference_metrics(
            records, window, context["reference_selection"], data_version=inherited["data_version"])
        metrics.update(selected_metrics)
    strength_tasks = {}
    for metric_id, metric in metrics.items():
        for task in metric.get("task_results", []):
            entry = strength_tasks.setdefault(task["task_id"], {k: v for k, v in task.items() if k != "metric"} | {"metrics": {}})
            entry["metrics"][metric_id] = task["metric"]
    # Task discovery is a record inventory, not a reference measurement. A new
    # task with ordinary actual sets must appear in current reports; its STR-11
    # and inference metrics still require genuinely designated references.
    from healthzip.science import evaluate
    from healthzip.science.contracts import canonical_hash
    from healthzip.science.engine import TASK_METRICS, _bounded_context, _ordinary_reference_result
    requested_task_metrics = TASK_METRICS if ordinary_task_metrics is None else set(ordinary_task_metrics)
    if not requested_task_metrics <= TASK_METRICS:
        raise ValueError("unknown_ordinary_task_metric")
    observed_tasks = {}
    for row in visible:
        if row.get("status") not in {"completed", "aborted", "in_progress"}:
            continue
        task = _analysis_task(row)
        observed_tasks.setdefault(task["task_id"], {"task": task, "rows": []})["rows"].append(row)
    ordinary_bound = None
    ordinary_templates = {}
    for identity, item in observed_tasks.items():
        if identity in strength_tasks:
            continue
        rows = item["rows"]
        task_context = {**merged, "timezone": timezone_name, "task_id": identity}
        task_context["data_snapshot_hash"] = canonical_hash({"records": rows, "window": window.as_dict(),
            "cutoff_time": cutoff.isoformat(), "data_version": str(inherited["data_version"])})
        if ordinary_bound is None:
            ordinary_bound = _bounded_context({**merged, "timezone": timezone_name}, window)
        task_bound = ({**ordinary_bound[0], "task_id": identity,
                       "data_snapshot_hash": task_context["data_snapshot_hash"]}, ordinary_bound[1])
        normalized_task = rows
        selections = {}
        strength_tasks[identity] = {**item["task"], "inventory_identity": "actual_records_no_reference_inferred",
            "data_snapshot_hash": task_context["data_snapshot_hash"], "input_data_hash": canonical_hash(rows),
            "source_record_ids": [row["_source_id"] for row in rows],
            "task_metrics_scope": "complete" if ordinary_task_metrics is None else "requested_only",
            "metrics": {
                mid: _ordinary_reference_result(normalized_task, window, task_context, task_bound, ordinary_templates)
                if mid == "STR-11" else evaluate(mid, cutoff_time=cutoff.isoformat(), window_start=start.isoformat(),
                              window_end=end.isoformat(), context=task_context, _normalized=normalized_task,
                              _context_bound=task_bound, _selection_cache=selections) for mid in requested_task_metrics}}
    if selection_audit and selection_audit.get("reference"):
        selected_task = strength_tasks.get(selection_audit["reference"]["task_id"])
        if selected_task:
            for metric_id in ("STR-30", "PRED-B0"):
                selected_task["metrics"][metric_id] = metrics[metric_id]
    from healthzip.analytics.observations import for_repository
    observations = for_repository(repo, cutoff_time=cutoff.isoformat(), window_start=start.isoformat(),
        window_end=end.isoformat(), timezone_name=timezone_name, retrospective=retrospective,
        source_filter=context.get("source_filter", ()))
    data_hash = hashlib.sha256(json.dumps({"records": records, "context": merged,
        "observation_input_hash": observations['input_hash']}, sort_keys=True, default=str).encode()).hexdigest()
    from healthzip.analytics.health_context import joint_health_context
    joint = joint_health_context(metrics, inherited.get("sessions", []),
        {"start": start.isoformat(), "end": end.isoformat(), "cutoff_time": cutoff.isoformat(), "timezone": timezone_name}, records=records)
    return {"metrics": metrics, "joint_health_context": joint, "strength_tasks": list(strength_tasks.values()), "cutoff_time": cutoff.isoformat(), "window_start": start.isoformat(),
            "window_days": window_days, "reference_options": options, "reference_selection": selection_audit,
            "sleep_options": sleep_choices, "sleep_selection": sleep_audit,
            "selection_context": {key: context[key] for key in ("reference_selection", "sleep_selection", "workflow_context_id", "source_filter", "baseline_days", "baseline_window", "baseline_canonical_type") if context and key in context},
            "cutoff_mode": "explicit" if cutoff_time is not None else "auto",
            "window_end": end.isoformat(), "period": period, "timezone": timezone_name, "data_hash": data_hash,
            "data_version": inherited["data_version"], "algorithm_version": "healthzip-v1.8.0",
            "observations": observations['metrics'], "observation_registry": observations['registry_version'],
            "observation_query_plan": observations['query_plan'],
            "query_plan": inherited["query_plan"],
            "legacy_unresolved_inventory": inherited["legacy_unresolved_inventory"],
            "retrospective": retrospective}


@contextmanager
def analysis_batch(repo, *, commit=True):
    """Keep the savepoint through commit so a failure spares unrelated edits."""
    savepoint = "analysis_run_" + uuid4().hex
    had_transaction = repo.conn.in_transaction
    if not commit and not had_transaction:
        raise ValueError("analysis_persistence_requires_caller_transaction")
    repo.conn.execute(f"SAVEPOINT {savepoint}")
    try:
        yield
        if commit:
            repo.conn.commit()
        else:
            repo.conn.execute(f"RELEASE SAVEPOINT {savepoint}")
    except BaseException:
        try:
            if repo.conn.in_transaction:
                repo.conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                repo.conn.execute(f"RELEASE SAVEPOINT {savepoint}")
        except BaseException:
            if not had_transaction:
                try:
                    repo.conn.rollback()
                except BaseException:
                    pass
        raise


def persist(repo, result, *, sleep_confirmation_saved_at=None, commit=True):
    payload = json.dumps(result, ensure_ascii=False, sort_keys=True, default=str)
    run_id = hashlib.sha256(payload.encode()).hexdigest()
    # Finish connection initialization before the first analysis write, so
    # compatibility migrations/seed checks do not extend its write lock.
    service = TrainingService(repo)
    with analysis_batch(repo, commit=commit):
        repo.conn.execute("INSERT OR IGNORE INTO analysis_run(run_id,cutoff_time,computed_at,algorithm_version,data_hash,result_json) VALUES(?,?,?,?,?,?)",
                          (run_id, result["cutoff_time"], datetime.now(timezone.utc).isoformat(),
                           result["algorithm_version"], result["data_hash"], payload))
        if sleep_confirmation_saved_at is not None:
            from healthzip.db.sleep_selection import save_confirmation
            save_confirmation(repo, result, run_id, saved_at=sleep_confirmation_saved_at)
        pending = service.pending_invalidations()
        if (pending and result["data_version"] == service.data_version()
                and all(datetime.fromisoformat(x["created_at"].replace("Z", "+00:00"))
                        <= datetime.fromisoformat(result["cutoff_time"].replace("Z", "+00:00")) for x in pending)):
            service.mark_recomputed(result["algorithm_version"], max(x["id"] for x in pending))
    return run_id


def view_task_interval(repo, analysis, task_id: str, *, family_id: str, alpha_total: float,
                       metric_id: str = "STR-20", context=None, outcome_series_id=None):
    """An explicit local view spends one registered look for this exact snapshot."""
    from healthzip.science import ParameterRegistry, evaluate
    from healthzip.science.contracts import Window, canonical_hash, select_as_of
    from healthzip.science.semantics import analysis_task, flatten_record, outcome_series

    if metric_id not in {"STR-20", "STR-22"} or not family_id.strip():
        raise ValueError("明确选择趋势区间或停滞复核，并填写共享分析家族标识")
    service = TrainingService(repo)
    if service.data_version() != analysis["data_version"]:
        raise ValueError("记录已变化，请重新生成分析后再查看区间")
    records, inherited = snapshot(repo, analysis["cutoff_time"], retrospective=analysis["retrospective"],
                                  window_start=analysis["window_start"], window_end=analysis["window_end"])
    window = Window(analysis["window_start"], analysis["window_end"], analysis["cutoff_time"], analysis["timezone"])
    available, _ = select_as_of([flatten_record(r) for r in records if r.get("record_kind") == "strength_set"],
                                window, retrospective=analysis["retrospective"])
    rows = [r for r in available if r.get("is_reference") and analysis_task(r)["task_id"] == task_id]
    if not rows:
        raise ValueError("所选任务没有已知参考记录")
    digest = canonical_hash({"records": rows, "window": window.as_dict(), "cutoff_time": analysis["cutoff_time"],
                             "data_version": str(analysis["data_version"])})
    task = next((task for task in analysis.get("strength_tasks", []) if task["task_id"] == task_id), None)
    if task is None or task["data_snapshot_hash"] != digest:
        raise ValueError("任务快照已变化，请重新生成分析")
    series = task["metrics"]["STR-19"].get("series_results", [])
    if len(series) > 1 and outcome_series_id is None:
        raise ValueError("该动作有多个负荷层，请明确选择要查看的同负荷描述序列")
    if outcome_series_id is not None:
        selected = next((s for s in series if s["outcome_series_id"] == outcome_series_id), None)
        if selected is None:
            raise ValueError("所选描述序列不属于本次任务快照")
        rows = [r for r in rows if outcome_series(r)["outcome_series_id"] == outcome_series_id]
        digest = canonical_hash({"records": rows, "window": window.as_dict(), "cutoff_time": analysis["cutoff_time"],
                                 "data_version": str(analysis["data_version"])})
        if digest != selected["data_snapshot_hash"]:
            raise ValueError("描述序列快照已变化，请重新生成分析")
    if repo.conn.in_transaction:
        raise ValueError("存在尚未完成的记录事务，请先保存记录")
    registry = ParameterRegistry(str(repo.path))
    try:
        old = registry.conn.execute("SELECT alpha_total FROM analysis_family WHERE family_id=?", (family_id,)).fetchone()
        if old is None:
            registry.register_family(family_id, alpha_total, {"declared_before": datetime.now(timezone.utc).isoformat(),
                "metrics": ["STR-20", "STR-22"], "scope": "shared_across_actions_and_trend_decisions",
                "origin": "explicit_local_analysis_view"})
        elif old["alpha_total"] != alpha_total:
            raise ValueError("该分析家族的总错误预算已冻结，不能修改")
        allocation = registry.allocate_look(family_id, digest, metric_id, data_version=analysis["data_version"],
                                           task_id=task_id, cutoff_time=analysis["cutoff_time"], outcome_series_id=outcome_series_id)
    finally:
        registry.close()
    bound = {**inherited, **(context or {}), "timezone": analysis["timezone"], "look_allocation": allocation,
             "look_registry_path": str(repo.path), "look_metric_id": metric_id, "task_id": task_id}
    if outcome_series_id is not None:
        bound["outcome_series_id"] = outcome_series_id
    arguments = {"cutoff_time": analysis["cutoff_time"], "window_start": window.start, "window_end": window.end, "context": bound}
    metric = evaluate(metric_id, rows, **arguments)
    metric["look_audit"] = evaluate("STR-24", rows, **arguments)
    return metric


def metric_card(metric):
    """Display/AI adapter consumes the calculated value without recalculation."""
    from healthzip.science import definitions
    title = definitions(include_observations=True)[metric["metric_id"]]["title"]
    unit = metric.get("unit")
    status = metric["data_status"]
    summary = (f"{title}：{metric['value']} {unit or ''}。"
               if metric["value"] is not None else f"{title}：当前无法判断。")
    return {"id": metric["metric_id"], "title": title,
            "status": status, "summary": summary, "window": metric["window"],
            "facts": [{"metric": metric["metric_id"], "value": metric["value"], "unit": unit,
                       "window": metric["window"], "n": metric["valid_n"]}],
            "limitations": metric.get("limitations", [])+metric["reason_codes"],
            "allowed_actions": ["review_records", "continue_observation"],
            "source_feature_ids": metric["source_record_ids"],
            "algorithm_version": metric["algorithm_version"], "evidence_refs": metric["evidence_refs"]}
