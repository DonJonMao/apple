"""Read-only training review facts for a single, caller-captured cutoff."""

import json
from collections import Counter, defaultdict
from datetime import timedelta
from zoneinfo import ZoneInfo

from healthzip.analytics.muscle_exposure import build_muscle_exposure
from healthzip.analytics.sleep_strength import build_sleep_strength
from healthzip.db.publication import training_visibility
from healthzip.science.contracts import canonical_hash, instant
from healthzip.science.semantics import flatten_record
from healthzip.science.strength import _completed
from healthzip.workflows.longitudinal import with_work_positions
from healthzip.workflows.multi_period import common_context, strength_facts

from .daily_history import daily_identity
from .ontology import muscle_target_registry, outcome_domain_registry, resolve_review_goals
from .service import TrainingError, TrainingService
from .session_review_reading import attach_local_readings


def _valid_work(row, cutoff):
    return (row.get("completion_state") == "completed" and row.get("set_type") == "work"
            and not (row.get("conflicted") or row.get("deleted_at") or row.get("session_deleted_at"))
            and row.get("ended_at") and instant(row["ended_at"]) <= cutoff
            and row.get("available_at") and instant(row["available_at"]) <= cutoff)


def _prior_training(history, session_id, cutoff, start):
    sessions = {}
    for row in history:
        if (row.get("session_id") != session_id and _valid_work(row, cutoff)
                and start <= instant(row["ended_at"]) < cutoff):
            key = row["session_id"]
            observation = {"session_id": key, "ended_at": row["ended_at"], "set_uuid": row["set_uuid"]}
            if key not in sessions or instant(sessions[key]["ended_at"]) < instant(row["ended_at"]):
                sessions[key] = observation
    latest = max(sessions.values(), key=lambda entry: instant(entry["ended_at"]), default=None)
    return {"window_start": start.isoformat(), "cutoff_time": cutoff.isoformat(), "session_count": len(sessions),
            "latest": latest, "elapsed_hours": (cutoff - instant(latest["ended_at"])).total_seconds() / 3600
            if latest else None}


def _phase2_series(service, history, events, instances, start, cutoff, timezone_name):
    bounds = {"start": start.isoformat(), "end": cutoff.isoformat(), "observed_end": cutoff.isoformat(),
              "fair_end": cutoff.isoformat(), "timezone": timezone_name}
    strength, _ = strength_facts(history, events, [bounds], cutoff.isoformat(), separate_protocols=True)
    records = {row["set_uuid"]: row for row in history}
    session_events, positions = defaultdict(list), {}
    for event in events:
        row = event.get("after")
        if not isinstance(row, dict):
            continue
        if event["entity_type"] == "session":
            session_events[row.get("id")].append(event)
        elif event["entity_type"] == "session_exercise":
            session_events[row.get("session_id")].append(event)

    def observed_position(point):
        row = records[point["record_refs"][0]]
        start = row.get("started_at")
        if not start:
            return None
        key = (row["session_id"], start)
        if key not in positions:
            try:
                observed = service.session_as_of(key[0], cutoff_time=start, _events=session_events[key[0]])
            except TrainingError:
                positions[key] = {}
            else:
                positions[key] = {item["id"]: item["position"] for item in observed["exercises"]
                                  if not item.get("deleted_at") and not item.get("replaced_by_instance_id")}
        return positions[key].get(row.get("session_exercise_id"))
    identities = defaultdict(list)
    for instance in instances:
        condition = instance["condition"]
        identity = daily_identity(condition)
        identities[instance["catalog_id"]].append((instance, identity))
    selected = defaultdict(list)
    planned_scopes = {
        (catalog_id, identity["condition_key"], canonical_hash(instance["condition"].get("reference_protocol") or {}))
        for catalog_id, entries in identities.items() for instance, identity in entries if not identity["reason_codes"]}
    for series in strength:
        if series["set_type"] != "work":
            continue
        for instance, identity in identities[series["exercise_id"]]:
            protocol = instance["condition"].get("reference_protocol") or {}
            complete_protocol = all(protocol.get(key) not in (None, "", "unknown") for key in (
                "protocol_id", "version", "effort_protocol", "tempo", "rest_protocol"))
            matching = (series["condition_known"] and not identity["reason_codes"]
                        and series["condition_key"] == identity["condition_key"])
            points = []
            for point in series["points"]:
                recorded_protocol = (point.get("condition") or {}).get("reference_protocol") or {}
                reasons = list(point.get("outcome_limitations") or [])
                if not point["comparison_eligible"] and not reasons:
                    reasons.append("review_original_group_not_unique")
                if not matching:
                    reasons.append("review_physical_condition_incompatible")
                if not complete_protocol or recorded_protocol != protocol:
                    reasons.append("review_training_protocol_incompatible")
                if (point.get("pain_flag") or point.get("quality_status") in {"restricted", "technique_limited", "invalid"}
                        or point.get("stop_reason") in {"pain", "technical_limit", "technique_limited"}):
                    reasons.append("outcome_series_observation_restricted")
                if point.get("value") is None:
                    reasons.append("outcome_series_measurement_missing")
                raw = records[point["record_refs"][0]]
                points.append({**point, "comparison_eligible": not reasons,
                    "session_exercise_id": raw.get("session_exercise_id"), "available_at": raw.get("available_at"),
                    "set_number": raw.get("set_number"),
                    "rest_recorded_s": raw.get("rest_recorded_s"),
                    "rest_protocol": recorded_protocol.get("rest_protocol"),
                    "rest_actual_s": raw.get("rest_actual_s") if raw.get("rest_derivation") else None,
                    "rest_derivation": raw.get("rest_derivation"),
                    "rest_recorded_method": raw.get("rest_recorded_method"),
                    "set_started_at": raw.get("started_at"),
                    "source_event_id": raw.get("source_training_event_id"),
                    "local_time": instant(point["occurred_at"]).astimezone(ZoneInfo(timezone_name)).strftime("%H:%M"),
                    "comparison_limitations": list(dict.fromkeys(reasons)),
                    "exercise_position": observed_position(point),
                    "prior_completed_work_sets": point["prior_completed_work_sets"] if point.get("set_started_at") else None})
            if points:
                recorded_protocol = (points[0].get("condition") or {}).get("reference_protocol") or {}
                equipment = points[0]["physical_condition"].get("equipment_instance_id")
                scope = (series["exercise_id"], series["condition_key"], canonical_hash(recorded_protocol))
                selected[instance["id"]].append({**series, "equipment_instance_id": equipment,
                                                 "planned_scope": scope if scope in planned_scopes else None,
                                                 "training_protocol": recorded_protocol, "points": points})
    return selected


def _original_revision(point):
    return (point["session_id"], tuple(point.get("record_refs") or ()),
            point.get("source_record_id"), point.get("revision"))


def _merge_review_series(series):
    """Combine projections of the same historical series across plan instances."""
    merged = {}
    for item in series:
        original, observations = merged.setdefault(item["series_id"], (item, {}))
        for point in item["points"]:
            identity = _original_revision(point)
            prior = observations.get(identity)
            if prior is None or (point["comparison_eligible"] and not prior["comparison_eligible"]):
                observations[identity] = point
            elif not point["comparison_eligible"] and not prior["comparison_eligible"]:
                reasons = set(prior["comparison_limitations"]) | set(point["comparison_limitations"])
                observations[identity] = {**prior, "comparison_limitations": sorted(reasons)}
    return [{**item, "points": list(points.values())} for item, points in merged.values()]


def _trajectory_tracks(series):
    """Original work positions, qualified runs and descriptive records stay distinct."""
    from healthzip.analytics.report_observations import segment
    from healthzip.analytics.weekly_observations import bind_neighbors

    point_fields = (
        "date", "occurred_at", "value", "reps", "duration_s", "distance_m", "recorded_load", "recorded_unit",
        "rir", "rir_interval", "rir_qualifier", "rpe", "rpe_scale", "exercise_position", "prior_completed_work_sets", "record_refs", "session_id",
        "session_exercise_id", "set_number", "source_record_id", "source_event_id", "available_at", "revision",
        "rest_recorded_s", "rest_recorded_method", "set_started_at",
        "rest_protocol", "rest_actual_s", "rest_derivation",
        "quality_status", "pain_flag", "comparison_eligible", "comparison_limitations", "local_time", "target_change",
    )
    # Bind actual neighbors across conditions before projecting each series.
    # Distinguish left and right work when the same movement has two sides.
    # Explicitly separate planned equipment or tempo instances have their
    # own timelines. An unassigned variant still interrupts the sequence.
    separate = all(item.get("planned_scope") for item in series)
    originals = {}
    for item in series:
        task = item["planned_scope"] if separate else item["exercise_id"]
        for point in item["points"]:
            identity = point["record_refs"][0]
            side = (point.get("physical_condition") or {}).get("side")
            originals[identity] = {**{key: point.get(key) for key in point_fields}, "id": identity,
                "position": item["position"], "unit": item["unit"], "side": side,
                "exercise_id": (task, side), "set_position": item["position"],
                "limitations": point["comparison_limitations"]}
    bind_neighbors(originals, ())
    for point in originals.values():
        point.pop("exercise_id")
        point["comparison_limitations"] = point.pop("limitations")
        if {"ambiguous_time", "repeated_session_instance"}.intersection(point["comparison_limitations"]):
            point["ambiguous"] = True
    tracks = []
    for item in series:
        points = [originals[p["record_refs"][0]] for p in sorted(item["points"], key=lambda p: instant(p["occurred_at"]))]
        eligible = [p for p in points if p["comparison_eligible"] and p["value"] is not None]
        dates = {p["date"] for p in eligible}
        reasons = list(dict.fromkeys(reason for point in points for reason in point["comparison_limitations"]))
        # Never bridge an invalid intermediate observation. Keep even rejected
        # points on the signed track for inspection and later corrections.
        start = max((i + 1 for i, p in enumerate(points) if not p["comparison_eligible"] or p["value"] is None), default=0)
        gaps = {p["to_ref"] for p in segment(points)["excluded_transitions"]}
        if gaps:
            reasons.append("review_interrupted_sequence")
            start = max(start, max(i for i, p in enumerate(points) if p["id"] in gaps))
        current = points[start:]
        description = segment(current)
        direction = "insufficient"
        if len(description["dates"]) > 1:
            direction = {"rising": "higher", "falling": "lower", "recorded_equal": "stable",
                         "fluctuating": "mixed"}.get(description["pattern"], "insufficient")
        else:
            reasons.append("distinct_training_days_insufficient")
        tracks.append({key: item[key] for key in ("series_id", "title", "position", "equipment_instance_id",
                                                 "training_protocol", "load_basis")}
                      | {"direction": direction, "comparable_session_count": len(eligible),
                         "comparable_day_count": len(dates), "observed_session_count": len({p["session_id"] for p in points}),
                         "measurement_mode": item.get("measurement_mode", "repetitions"), "unit": item["unit"],
                         "points": points, "comparison_limitations": reasons, "limitations": item["limitations"],
                         "qualified_segment": description, "qualified_start": start})
    return tracks


def _action_direction(tracks):
    directions = {track["direction"] for track in tracks} - {"insufficient"}
    if not directions:
        return "insufficient"
    return next(iter(directions)) if len(directions) == 1 else "mixed"


def _has_performance_history(action):
    if any(point.get("value") is not None for track in action["comparison_trajectories"] for point in track["points"]):
        return True
    return any(_completed(flatten_record(row)) for row in action["history"]["records"])


def _target_performance(actions, session_goals, series_by_instance, corrections):
    assigned = {target: {} for target in session_goals["muscle_target_ids"]}
    unassigned = []
    for action in actions:
        goals = action["goals"]
        attribution = goals["muscle_scope"]
        if not goals["muscle_target_ids"]:
            unassigned.append({"instance_id": action["instance_id"], "exercise_name": action["exercise_name"],
                               "status": "ambiguous" if goals["possible_muscle_target_ids"] else "unassigned",
                               "possible_target_ids": goals["possible_muscle_target_ids"]})
        for target in goals["muscle_target_ids"]:
            row = assigned.setdefault(target, {}).setdefault(action["exercise_id"], {
                "exercise_id": action["exercise_id"], "exercise_name": action["exercise_name"],
                "instance_ids": [], "declared_scopes": [], "planned_sides": [], "has_history": False,
            })
            row["instance_ids"].append(action["instance_id"])
            side = action["condition"].get("side")
            if side and side not in row["planned_sides"]:
                row["planned_sides"].append(side)
            if attribution not in row["declared_scopes"]:
                row["declared_scopes"].append(attribution)
            row["has_history"] = row["has_history"] or _has_performance_history(action)
    targets = []
    for target_id, exercises in assigned.items():
        for row in exercises.values():
            series = _merge_review_series(item for identity in row["instance_ids"] for item in series_by_instance[identity])
            # A corrected set remains an exercise record. Its withdrawn
            # target assignment can no longer support this target or join a
            # sequence across the corrected position.
            for item in series:
                for i, point in enumerate(item["points"]):
                    change = corrections.get(point["record_refs"][0], {}).get("changes", {}).get(target_id)
                    if change and change["change_kind"] == "moved_out":
                        item["points"][i] = {**point, "comparison_eligible": False, "target_change": change,
                            "comparison_limitations": [*point["comparison_limitations"], "target_assignment_changed"]}
            row["tracks"] = _trajectory_tracks(series)
            row["direction"] = _action_direction(row["tracks"])
        comparable = [row for row in exercises.values() if row["direction"] != "insufficient"]
        directed = {row["direction"] for row in comparable}
        if len(comparable) == 1:
            status = "single_exercise_only"
        elif len(directed - {"mixed"}) > 1:
            status = "mixed"
        elif "mixed" in directed:
            status = "within_exercise_mixed"
        elif not comparable:
            status = "insufficient"
        else:
            status = "concordant"
        targets.append({"target_id": target_id, "attribution_basis": "declared_training_target",
                        "status": status, "comparable_exercise_count": len(comparable),
                        "historical_exercise_count": sum(row["has_history"] for row in exercises.values()),
                        "declared_exercise_count": len(exercises), "exercises": list(exercises.values())})
    return {"targets": targets, "unassigned_actions": unassigned}


def _order_clues(series, sessions, timezone_name):
    eligible_series = [item for item in series if any(point.get("comparison_eligible") for point in item["points"])]
    context = common_context(eligible_series, (), (), timezone_name, sessions=sessions, include_order_counterexamples=True)
    grouped = defaultdict(list)
    for clue in context["grouped_clues"]:
        for pair in clue["contrasts"]:
            if pair["previous_session_id"] == pair["session_id"]:
                continue
            before, now = pair["prior_work_sets_before"], pair["prior_work_sets_now"]
            earlier, later = pair["exercise_order_before"], pair["exercise_order_now"]
            if not ((before is not None and now is not None and now > before) or
                    (earlier is not None and later is not None and later > earlier)):
                continue
            grouped[pair["session_id"]].append(pair)
    support, contrary, mixed = [], [], []
    for observations in grouped.values():
        differences = [pair["reps_change"] for pair in observations]
        summary = {"session_id": observations[0]["session_id"], "date": observations[0]["date"],
                   "previous_session_ids": list(dict.fromkeys(pair["previous_session_id"] for pair in observations)),
                   "observations": observations}
        if all(delta < 0 for delta in differences):
            support.append(summary)
        elif all(delta >= 0 for delta in differences):
            contrary.append(summary)
        else:
            mixed.append(summary)
    if not support and not contrary and not mixed:
        return None
    points = [point for item in series for point in item["points"]]
    missing = {field: len({point["session_id"] for point in points if point.get(field) is None})
               for field in ("exercise_position", "prior_completed_work_sets", "rir", "rest_seconds")}
    return {"kind": "prior_work_order", "support": support, "counterexamples": contrary,
            "mixed_observations": mixed, "distinct_comparison_sessions": len(grouped),
            "observed_session_count": context["observed_sessions"], "missing_condition_sessions": missing,
            "summary": f"同条件原组位对照中，{len(support)} 场动作位置靠后或前置工作组较多，且次数较少。"
                       f"{len(contrary)} 场有类似顺序变化而次数未减少。",
            "limitations": ["记录中的同向与反例用于回查。实际休息、努力和其他未记录条件可能不同。"]}


def _sleep_clues(result, series):
    if result is None or not series:
        return None
    scopes = {item["series_id"]: item for item in series}
    eligible = {identity: {_original_revision(point) for point in item["points"]
                           if point["comparison_eligible"] and point.get("record_refs")}
                for identity, item in scopes.items()}
    receipts = defaultdict(dict)
    for group in (result.get("value") or {}).get("groups", []):
        series_id = group["series_id"]
        originals = eligible.get(series_id)
        if not originals:
            continue
        identity = canonical_hash([series_id, group["sleep_source_identity"]])
        for row in group["rows"]:
            if _original_revision(row) not in originals:
                continue
            if not (row["known_before_training"] is True and row["sleep_episode_complete"] is True
                    and row["sleep_classification"] == "main"
                    and row.get("sleep_confirmation_known_before_training") is not False):
                continue
            # One row per historical training and source/position/load series.
            receipts[(series_id, identity)][row["session_id"]] = {key: row.get(key) for key in (
                "session_id", "date", "training_started_at", "record_refs", "reps", "rir", "sleep_episode_id",
                "sleep_start", "sleep_end", "sleep_minutes", "sleep_available_at", "sleep_source_record_ids",
                "sleep_source_revisions", "sleep_protocol", "rest_seconds", "exercise_position",
                "prior_completed_work_sets", "source_record_id", "revision", "recorded_load", "recorded_unit")}
    streams = [{"series_id": key, "training_protocol": scopes[series_id]["training_protocol"],
                "equipment_instance_id": scopes[series_id].get("equipment_instance_id"),
                "position": scopes[series_id]["position"],
                "observations": list(rows.values())} for (series_id, key), rows in receipts.items()]
    if not streams:
        return None
    distinct = len({sid for rows in receipts.values() for sid in rows})
    return {"kind": "prior_sleep_pairs", "fact_id": result["fact_id"], "series": streams,
            "distinct_sessions": distinct, "summary": f"可回查 {distinct} 场训练的前置主睡眠和实际完成记录。",
            "limitations": ["按单次观测呈现，保留设备和训练条件。样本覆盖不足时不推断个人规律。"]}


def _approved_inventory(service, cutoff_time):
    latest = {}
    cutoff = instant(cutoff_time)
    visible, args = training_visibility(service.conn, cutoff_time)
    for row in service.conn.execute(
        "SELECT entity_id, recorded_at, after_json FROM training_event "
        f"WHERE user_id=? AND entity_type='anatomy_mapping' AND status='applied' AND {visible} ORDER BY rowid DESC",
        (service.user_id, *args),
    ):
        if row["entity_id"] not in latest and instant(row["recorded_at"]) <= cutoff:
            latest[row["entity_id"]] = (json.loads(row["after_json"] or "{}").get("mapping") or {}).get("review_status")
    return sum(value == "approved" for value in latest.values())


def _muscle_coverage(service, evidence, goals, cutoff_time):
    allowed = set(goals["muscle_target_ids"])
    profiles = [row for row in evidence["profiles"] if row["target_scope"] == "exact"
                and (row["target_id"] in allowed or row["status"] != "unavailable"
                     or row.get("target_reviewed_parent_sets") or row.get("condition_pending_parent_set_ids"))]
    statuses = Counter(row["status"] for row in profiles)
    available = statuses["available"] + statuses["partial"]
    approvals = _approved_inventory(service, cutoff_time)
    message = "近期已完成工作组的肌群计数按可核验映射范围展示。"
    if not available:
        message = ("肌群映射尚未审核，暂不能计算直接组和间接组" if not approvals else
                   "近期记录的审核、许可或动作条件覆盖不足，暂不能计算直接组和间接组")
    return {"status": "partial" if available and (statuses["partial"] or statuses["unavailable"]) else
            "available" if available else "unavailable", "approved_mapping_count": approvals,
            "message": message, "fact_id": evidence["fact_id"], "coverage": evidence["coverage"],
            "reason_codes": evidence["reason_codes"], "mapping_versions": evidence["mapping_version_bindings"],
            "targets": [{key: row[key] for key in ("target_id", "status", "direct_count", "indirect_count",
                        "unknown_parent_set_ids", "context_only_parent_set_ids", "target_unresolved_parent_set_ids",
                        "direct_parent_set_ids", "indirect_parent_set_ids", "reason_codes", "fact_id",
                        "last_direct_exposure_at", "distinct_direct_sessions", "distinct_indirect_sessions",
                        "inter_direct_exposure_intervals", "target_reviewed_parent_sets", "target_role_counts",
                        "source_record_ids", "exercise_breakdown", "attribution_basis", "limitations") if key in row}
                        for row in profiles],
            "direct_count": None, "indirect_count": None,
            "count_scope": "per_target_only_recent_completed_work_parent_sets"}


def build_session_review(repo, session, *, cutoff_time, dependencies, knowledge_root,
                         timezone_name="Asia/Shanghai", window_days=30, context_id=None, with_judgment=False):
    """Reuse read-only action rules and Phase 2 observation contracts once per session."""
    from .current import evaluate_action_review, prepare_action_review
    from .target_attribution import target_attribution_corrections

    cutoff = instant(cutoff_time)
    start = cutoff - timedelta(days=window_days)
    judgment_start = min(start, cutoff - timedelta(days=42)) if with_judgment else start
    service = TrainingService(repo, initialize=False)
    knowledge = (dependencies.get("authority") or {}).get("knowledge_signature")
    prepared = prepare_action_review(repo, cutoff_time=cutoff_time, knowledge_root=knowledge_root,
                                     timezone_name=timezone_name, knowledge_signature_override=knowledge,
                                     review_baselines=True)
    personal = prepared["profile"]
    history = with_work_positions(prepared["history"])
    events = prepared["training_events"]
    historical_sessions = [item for item in service.sessions_as_of(cutoff_time=cutoff_time, _events=events)
                           if item["id"] != session["id"] and item["session_status"] == "completed"]
    session_ids = {item["id"] for item in historical_sessions}
    observed = [row for row in history if row.get("session_id") in session_ids and _valid_work(row, cutoff)]
    instances = sorted((row for row in session["exercises"] if not row.get("deleted_at")
                        and not row.get("replaced_by_instance_id")), key=lambda row: (row["position"], row["id"]))
    goals = resolve_review_goals(session, None, personal, cutoff_time=cutoff_time)
    scope = {"window_start": start.isoformat(), "window_end": cutoff_time, "cutoff_time": cutoff_time}
    exposure = build_muscle_exposure(repo, **scope, knowledge_root=knowledge_root, history=observed)
    all_series = _phase2_series(service, observed, events, instances, judgment_start, cutoff, timezone_name)
    series = all_series
    if judgment_start < start:
        series = defaultdict(list, {identity: [{**item, "points": points} for item in items
            if (points := [point for point in item["points"] if instant(point["occurred_at"]) >= start])]
            for identity, items in all_series.items()})
    unique_series = _merge_review_series(item for items in all_series.values() for item in items
                                         if any(point["comparison_eligible"] for point in item["points"]))
    sleep = build_sleep_strength(repo, unique_series, sessions=historical_sessions,
        timezone_name=timezone_name, **{**scope, "window_start": judgment_start.isoformat()}) if unique_series else None
    actions = []
    for instance in instances:
        action_goals = resolve_review_goals(session, instance, personal, cutoff_time=cutoff_time)
        result = evaluate_action_review(repo, session, instance, prepared=prepared, goals=action_goals)
        positions = {row["set_uuid"]: row.get("set_number") for row in instance["sets"]}
        work_targets = [row for row in instance["sets"] if row.get("set_type") == "work"
                        and not row.get("deleted_at")]
        plan = [{**row, "set_number": positions.get(row["set_uuid"])} for row in result["effective_targets"]["sets"]]
        comparable = series[instance["id"]]
        clues = [clue for clue in (_order_clues(comparable, historical_sessions, timezone_name),
                                    _sleep_clues(sleep, comparable)) if clue]
        actions.append({**result, "instance_id": instance["id"], "exercise_id": instance["catalog_id"],
                        "definition_version": instance["definition_version"], "position": instance["position"],
                        "exercise_name": instance["exercise"]["name"], "condition": instance["condition"],
                        "plan_recorded_at": instance.get("available_at") or instance.get("recorded_at"),
                        "original_plan": plan, "goals": action_goals, "clues": clues,
                        "plan_work_set_ids": [row["set_uuid"] for row in work_targets],
                        "template_id": session.get("template_id"), "template_version": session.get("template_version"),
                        "session_revision": session.get("revision"),
                        "comparison_trajectories": _trajectory_tracks(comparable),
                        "recorded_plan_definition": instance.get("planned") or {}})
    body = prepared["body"]
    corrections = target_attribution_corrections(service, cutoff_time=cutoff_time,
        set_ids={row["set_uuid"] for row in observed})
    target_performance = _target_performance(actions, goals, series, corrections)
    attach_local_readings(actions, target_performance)
    exposure_goals = {"muscle_target_ids": [row["target_id"] for row in target_performance["targets"]]}
    muscle_coverage = _muscle_coverage(service, exposure, exposure_goals, cutoff_time)
    # Existing coverage includes a compatible original observation. Direction
    # requires comparable observations across distinct training dates.
    compatible, directional = {}, {}
    for action in actions:
        tracks = action["comparison_trajectories"]
        identity = action["exercise_id"]
        record = {"exercise_id": identity, "exercise_name": action["exercise_name"]}
        if any(track["comparable_session_count"] for track in tracks):
            compatible[identity] = record
        if _action_direction(tracks) != "insufficient":
            directional[identity] = record
    muscle_coverage.update(comparable_exercises=list(compatible.values()), directional_exercises=list(directional.values()))
    judgment_facts = {}
    if with_judgment:
        from healthzip.ai.muscle_judgment import existing_candidates
        from healthzip.analytics.muscle_judgment import prepare_session_judgments

        revisions = {row["set_uuid"]: row["revision"] for instance in instances for row in instance["sets"]}
        candidates = [{**row, "revision": revisions[row["target_set_uuid"]]} for row in existing_candidates(actions)]
        cases = prepare_session_judgments(cutoff_time=cutoff_time, timezone_name=timezone_name, actions=actions,
            series_by_instance=all_series, exposure=exposure, sleep=sleep, body=body, session_goals=goals, history=observed,
            corrections=corrections)
        starts = {item["id"]: item.get("started_at") for item in historical_sessions}
        for case in cases:
            case["_session_uuid"] = session.get("session_uuid") or str(session["id"])
            # A signed question can guide only a later workout. These local
            # clocks never enter an explanation prompt or grant authority.
            case["_session_started_at"] = session.get("started_at")
            case["_training_starts"] = {str(point["session_id"]): starts.get(point["session_id"])
                                        for fact in case.get("descriptive_facts", ()) for point in fact["points"]}
            plan_ids = {str(row.get("instance_id")) for row in case.get("plan", [])}
            case["candidates"] = [row for row in candidates if str(row["instance_id"]) in plan_ids]
            observations = case.get("observation_actions") or []
            planned = case.get("plan") or []
            blocked = any(check.get("status") in {"restricted", "fatigue"} or check.get("candidate_permitted") is False
                          for p in planned if (check := p.get("local_applicability")))
            if blocked or (observations and not any(
                a.get("plan_status") == "selected" or (a.get("plan_condition_changes") == ["exercise_position"])
                for a in observations
            )):
                case["local_action_restriction"] = "pretraining_action_not_applicable"
        judgment_facts["_muscle_judgment_cases"] = cases
    return {"actions": actions, "goals": goals, "cutoff_time": cutoff_time, "timezone": timezone_name,
            "session_plan_snapshot": session.get("plan_snapshot"), "session_notes": session.get("notes"),
            "session_name": session.get("name"), "plan_recorded_at": session.get("available_at") or session.get("recorded_at"),
            "profile_provenance": personal.get("provenance") or {}, "context_id": context_id,
            "body": body, "muscle_coverage": muscle_coverage, "target_performance": target_performance,
            "recent_training": _prior_training(observed, session["id"], cutoff, start),
            "target_registry_version": muscle_target_registry()["registry_version"],
            "outcome_domain_registry_version": outcome_domain_registry()["registry_version"],
            "source_bindings": {"body_fact_id": canonical_hash(body),
                "history_set_ids": list(dict.fromkeys(row["set_uuid"] for action in actions
                    for row in action["history"].get("records", []) if row.get("set_uuid"))),
                "exposure_fact_id": exposure["fact_id"], "knowledge_signature": prepared.get("knowledge_signature")},
            "input_dependencies": dependencies, **judgment_facts}
