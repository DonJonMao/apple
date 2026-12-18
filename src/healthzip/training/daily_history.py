"""Availability-safe daily facts, distinct from research reference sampling.

The latest actual session is selected before checking numerical eligibility.
Every recorded set in that session is retained, including incompatible, failed,
unfinished and deleted observations. No representative performance is invented.
"""
from __future__ import annotations

from copy import deepcopy

from healthzip.science.contracts import canonical_hash, finite, instant
from healthzip.science.semantics import analysis_task, comparable, flatten_record
from healthzip.science.strength import _completed

from .semantics import condition_snapshot, timestamp

MATCH_VERSION = "daily-exercise-history-1.1.0"
SESSION_REVIEW_MATCH_VERSION = "session-review-exercise-history-1.7.0"


def daily_identity(record):
    """Physical daily identity; research protocol/order keeps its own task ID.

    Reuse the canonical condition vocabulary and its missing-data requirements.
    Only reference sampling protocol is outside this daily factual purpose.
    Equipment, definition, side, ROM, settings and load conventions are retained.
    """
    row = flatten_record(record)
    physical = {**row, "reference_protocol": None}
    if not all(physical.get(k) for k in ("user_id", "exercise_id", "definition_version")):
        return {"version": MATCH_VERSION, "condition_key": None,
                "reason_codes": ["daily_physical_identity_unknown"]}
    try:
        normalized = condition_snapshot({"exercise_id": physical["exercise_id"],
            "definition_version": physical["definition_version"],
            "recording_mode": physical.get("measurement_mode")}, physical, physical["user_id"])
    except ValueError:
        return {"version": MATCH_VERSION, "condition_key": None,
                "reason_codes": ["daily_physical_identity_unknown"]}
    return {"version": MATCH_VERSION, "condition_key": normalized["condition_key"],
            "reason_codes": ["daily_missing_" + k for k in normalized["missing_comparability_fields"]]}


def daily_comparability(first, second):
    """No name matching, task-ID clearing or unknown-condition equivalence."""
    left, right = daily_identity(first), daily_identity(second)
    reasons = list(dict.fromkeys(left["reason_codes"] + right["reason_codes"]))
    if not reasons and left["condition_key"] != right["condition_key"]:
        reasons.append("daily_physical_condition_changed")
    return {"comparable": not reasons, "reason_codes": reasons,
            "daily_identity": left, "current_daily_identity": right,
            "strict_task_id": analysis_task(first)["task_id"],
            "current_strict_task_id": analysis_task(second)["task_id"]}


def _time(value):
    if not value:
        return None
    try:
        return instant(value)
    except (TypeError, ValueError):
        return None


def _observed(row):
    return (row.get("completion_state") in {"completed", "aborted", "in_progress"}
            or bool(row.get("started_at") or row.get("ended_at")))


def _work_attempts(rows, current, cutoff, planned):
    """Keep the latest usable work and unresolved restrictions independently.

    Work limitations need the same work position and load. Non-work attempts
    have no work position. Only a later session with explicit, eligible work
    in the same physical conditions can supersede those observations.
    """
    from healthzip.science.applicability import candidate_applicability

    from .daily_decisions import attempt_limits, limited_skip
    from .option_scope import work_positions

    positions = work_positions(rows)
    # Keep completion evidence separate by physical conditions and protocol.
    # An older restriction can have been reassessed in its own conditions
    # before today's change of settings or range of motion.
    current_scope = "current"
    evidence_by_scope, barriers = {}, []
    # Each possible target needs its own later evidence. A warm-up does not
    # have a work position or the load of the work it precedes.
    target_slots = work_positions(planned)
    targets = {target_slots[r["set_uuid"]]: r.get("planned") or {} for r in planned
               if r.get("set_uuid") in target_slots and r.get("completion_state") == "draft"}
    for row in rows:
        if not (_observed(row) or limited_skip(row)):
            continue
        when = _time(row.get("ended_at"))
        available = _time(row.get("available_at"))
        if (when and when > cutoff) or (available and available > cutoff):
            continue
        actual = flatten_record(row)
        position = positions.get(row["set_uuid"])
        limits = attempt_limits(actual)
        # An explicitly different unilateral task is outside this scope. A
        # missing side is not evidence that symptoms do not apply.
        if (current.get("side") in ("left", "right") and actual.get("side") in ("left", "right")
                and actual["side"] != current["side"]):
            continue
        if (current.get("equipment_instance_id") and actual.get("equipment_instance_id")
                and actual["equipment_instance_id"] != current["equipment_instance_id"]):
            continue
        if not limits and not (position and when and available and _completed(actual) and not row.get("conflicted")):
            continue
        comparison = _review_comparability(row, current)
        scope = current_scope
        if not comparison["comparable"]:
            if not _review_comparability(row, row)["comparable"]:
                if limits:
                    barriers.append((when, None, None, {**row, "work_position": position}))
                continue
            scope = (comparison["daily_identity"]["condition_key"],
                     canonical_hash(actual.get("reference_protocol") or {}))
        task = (position, finite(actual.get("load_value")), actual.get("load_unit"))
        detail = {**row, "work_position": position}
        if limits:
            # No occurrence time is invented for a skip. Only work in
            # another session after its disclosure can reassess it.
            boundary = when or (available if limited_skip(row) else None)
            if position and limited_skip(row) and task[1] is None:
                # The original plan can identify the task to be rechecked.
                # It supplies no actual load, time or completed performance.
                plan = row.get("planned") or {}
                if (plan.get("load_basis") == actual.get("load_basis")
                        and plan.get("load_unit") and (not task[2] or task[2] == plan["load_unit"])):
                    task = (position, finite(plan.get("load_value")), plan["load_unit"])
            barriers.append((boundary, scope, task if not row.get("conflicted") else None, detail))
        else:
            completed, cleared_by = evidence_by_scope.setdefault(scope, ({}, {}))
            latest = completed.setdefault(position, [])
            if latest and when > _time(latest[0]["ended_at"]):
                latest.clear()
            if not latest or when == _time(latest[0]["ended_at"]):
                latest.append(detail)
            if task[1] is not None and task[2] and candidate_applicability(actual)["applicable"] is True:
                previous = cleared_by.get(task)
                if not previous or when > previous[0]:
                    cleared_by[task] = (when, row)
                elif previous[0] == when:
                    cleared_by[task] = (when, None)  # No unique later source.

    def reassessment(completed, cleared_by):
        evidence = []
        # A different load cannot clear a restriction on a planned task,
        # or reverse an earlier valid reassessment of that same task.
        for slot, plan in (targets or dict.fromkeys(completed, {})).items():
            load, unit = finite(plan.get("load_value")), plan.get("load_unit")
            if load is None or not unit:
                # No explicit planned load. Require one unambiguous, eligible
                # completion at this position, respecting any specified unit.
                latest = completed.get(slot, [])
                if len(latest) != 1:
                    return []
                done = latest[0]
                if load is None:
                    load = finite(done.get("load_value"))
                unit = unit or done.get("load_unit")
                match = cleared_by.get((slot, load, unit))
                if not match or not match[1] or match[1]["set_uuid"] != done["set_uuid"]:
                    return []
            check = cleared_by.get((slot, load, unit))
            if not check or not check[1]:
                return []
            evidence.append(check)
        return evidence

    pending, resolved = [], []
    later_work = {}
    for when, scope, task, row in barriers:
        work = row.get("set_type") == "work"
        completed, cleared_by = evidence_by_scope.get(scope, ({}, {}))
        if work:
            checks = [cleared_by[task]] if task in cleared_by else []
        else:
            if scope not in later_work:
                later_work[scope] = reassessment(completed, cleared_by)
            checks = later_work[scope]
        if (when and task and checks and all(t > when and r and r["session_id"] != row["session_id"]
                                             for t, r in checks)):
            for _, later in checks:
                resolved.append({"set_uuid": row["set_uuid"], "revision": row["revision"],
                                 "reason": "later_qualified_same_work_set" if work else "later_session_qualified_work",
                                 "later_set_uuid": later["set_uuid"], "later_revision": later["revision"]})
        else:
            pending.append(row)
    # Preserve the same physical identity receipt in the signed session
    # check and the live single-exercise check, even for a blocked attempt.
    for row in pending:
        if "daily_comparability" not in row:
            row["daily_comparability"] = daily_comparability(row, current)
    pending.sort(key=lambda row: _time(row.get("ended_at")) or cutoff, reverse=True)
    # Previous performance must still come exclusively from today's conditions.
    completed, _ = evidence_by_scope.get(current_scope, ({}, {}))
    return {"restriction_records": pending, "resolved_restrictions": resolved,
            "latest_work_completions": [r for key in sorted(completed) for r in completed[key]]}


def _replay(events):
    """Keep raw states omitted by scientific timestamp eligibility filters."""
    sessions, instances, rows = {}, {}, {}
    for event in events:
        value = event.get("after")
        if event.get("status") != "applied" or not isinstance(value, dict):
            continue
        kind = event.get("entity_type")
        if kind == "session":
            sessions[value["id"]] = value
            for item in value.get("exercises", []):
                instances[item["id"]] = item
            for child in value.get("sets", []):
                rows.setdefault(child["set_uuid"], child)
        elif kind == "session_exercise":
            instances[value["id"]] = value
            for child in value.get("sets", []):
                rows[child["set_uuid"]] = child
        elif kind == "set" and value.get("set_uuid"):
            rows[value["set_uuid"]] = value
    return sessions, instances, rows


def select_daily_history(service, instance, *, cutoff_time, history=None):
    """Find lifetime latest same-exercise facts, then expose each set's limits.

    ``history`` may supply the caller's already-replayed rows for the same cutoff;
    it never replaces lifetime event discovery with a bounded display window.
    The caller owns before/after dependency validation. This read holds no write
    lock, uses one cutoff, and never changes reference identities or feedback.
    """
    cutoff_time = timestamp(cutoff_time)
    cutoff = instant(cutoff_time)
    events = service.events_as_of(cutoff_time=cutoff_time)
    sessions, instances, raw = _replay(events)
    # Canonical replay supplies conflict state and session tombstones. Raw replay
    # additionally retains missing-time observations as facts with an explicit limit.
    replayed = service.history_as_of(cutoff_time=cutoff_time, include_incomplete=True,
                                    include_deleted=True, _events=events)
    for row in replayed:
        raw[row["set_uuid"]] = row
    for row in history or []:
        identity = row.get("set_uuid")
        if identity in raw:
            # Only enrich provenance; caller windows cannot change authoritative state.
            raw[identity] = {**row, **raw[identity]}
    exercise_id = instance.get("catalog_id") or instance.get("exercise_id")
    current = {**instance.get("condition", {}),
               "exercise_id": exercise_id,
               "definition_version": instance.get("definition_version"),
               "user_id": service.user_id}
    grouped, unranked, deleted = {}, [], []
    unresolved = []
    for legacy in service.legacy_records():
        if (legacy.get("catalog_id") or legacy.get("exercise_id")) != exercise_id:
            continue
        available = _time(legacy.get("available_at"))
        if available and available > cutoff:
            continue
        unresolved.append({**legacy, "temporal_provenance": "legacy_current_inventory_not_asof",
                           "daily_fact_limitations": ["legacy_visibility_or_condition_unknown"],
                           "daily_comparability": daily_comparability(legacy, current)})
    for original in raw.values():
        row = deepcopy(original)
        row_exercise = row.get("catalog_id") or row.get("exercise_id") or (row.get("condition") or {}).get("exercise_id")
        if row_exercise != exercise_id or row.get("session_id") == instance["session_id"]:
            continue
        session = sessions.get(row.get("session_id"), {})
        when = _time(row.get("ended_at") or row.get("started_at"))
        if when and when > cutoff:
            continue
        session_when = _time(session.get("started_at"))
        if session_when and session_when > cutoff:
            continue
        row.update(session_status=session.get("session_status"),
                   session_started_at=session.get("started_at"),
                   session_deleted_at=session.get("deleted_at"),
                   session_uuid=session.get("session_uuid"),
                   daily_comparability=daily_comparability(row, current),
                   instance_position=instances.get(row.get("session_exercise_id"), {}).get("position"))
        row["daily_fact_limitations"] = []
        if not when:
            row["daily_fact_limitations"].append("set_occurrence_time_unknown")
        # A real parent's actual start is a known session date, not import time.
        rank_time = when or session_when
        row["daily_occurrence_time"] = rank_time.isoformat() if rank_time else None
        row["daily_occurrence_time_source"] = ("set_actual_time" if when else "session_started_at" if session_when else None)
        grouped.setdefault(row.get("session_id"), []).append(row)
        if (_observed(row) and not rank_time and not row.get("deleted_at")
                and not row.get("session_deleted_at")):
            unranked.append(row)
    candidates = []
    for identity, rows in grouped.items():
        observed = [r for r in rows if _observed(r) and not r.get("deleted_at") and not r.get("session_deleted_at")]
        removed = [r for r in rows if _observed(r) and (r.get("deleted_at") or r.get("session_deleted_at"))]
        if removed:
            times = [_time(r["daily_occurrence_time"]) for r in removed if r["daily_occurrence_time"]]
            deleted.append({"session_id": identity, "session_deleted_at": sessions.get(identity, {}).get("deleted_at"),
                            "occurred_at": max(times).isoformat() if times else None,
                            "set_uuids": [r.get("set_uuid") for r in removed],
                            "reason": "deleted_actuals_excluded_from_latest_selection"})
        times = [_time(r["daily_occurrence_time"]) for r in observed if r["daily_occurrence_time"]]
        if times:
            candidates.append((max(times), identity))
    candidates.sort(key=lambda pair: (pair[0], str(pair[1])))
    tied = []
    if candidates:
        latest_time = candidates[-1][0]
        tied = [identity for when, identity in candidates if when == latest_time]
    identity = tied[0] if len(tied) == 1 else None
    rows = grouped.get(identity, [])
    rows.sort(key=lambda r: (r.get("instance_position") if r.get("instance_position") is not None else float("inf"),
                              r.get("set_number") if r.get("set_number") is not None else float("inf"),
                              str(r.get("id")), str(r.get("set_uuid"))))
    limitations = ["recorded_sets_do_not_establish_complete_session_coverage",
                   "historical_performance_is_observation_not_current_capacity"]
    if unranked:
        limitations.append("unknown_occurrence_time_cannot_order_all_history")
    if unresolved:
        limitations.append("legacy_inventory_does_not_establish_asof_history")
    if len(tied) > 1:
        limitations.append("latest_session_time_tied_no_unique_latest")
    if deleted:
        limitations.append("deleted_actuals_excluded_history_retained")
    session = sessions.get(identity, {})
    active = [r for r in rows if _observed(r) and not r.get("deleted_at")]
    comparable = [r for r in active if r["daily_comparability"]["comparable"]]
    if unranked:
        status = "history_time_ambiguous"
    elif identity is None:
        status = ("history_time_ambiguous" if tied or unranked else
                  "history_visibility_unknown" if unresolved else "no_history")
    else:
        status = "history_available" if comparable else "history_not_comparable"
        if session.get("session_status") != "completed":
            limitations.append("latest_session_not_completed")
        if any(r.get("completion_state") in {"draft", "in_progress"} for r in rows):
            limitations.append("latest_session_contains_unfinished_records")
        if len(comparable) != len(active):
            limitations.append("some_latest_records_not_physically_comparable")
    latest = ({**{key: session.get(key) for key in ("id", "session_uuid", "session_status", "revision", "started_at", "ended_at", "available_at", "deleted_at")},
               "status": session.get("session_status"),
               "latest_known_time_only": bool(unranked),
               "occurred_at": candidates[-1][0].isoformat(),
               "days_since": (cutoff - candidates[-1][0]).total_seconds() / 86400,
               "recorded_set_uuids": [r["set_uuid"] for r in rows]} if identity is not None else None)
    selection = {"match_version": MATCH_VERSION, "cutoff_time": cutoff_time,
                 "search_scope": "all_visible_training_events_no_history_horizon",
                 "current_session_excluded": instance["session_id"],
                 "candidate_sessions": [identity for _, identity in candidates],
                 "tied_latest_session_ids": tied if len(tied) > 1 else [],
                 "deleted_history": deleted,
                 "task_mapping": [{"set_uuid": r["set_uuid"], "session_exercise_id": r.get("session_exercise_id"),
                    "strict_task_id": r["daily_comparability"]["strict_task_id"],
                    "daily_identity": r["daily_comparability"]["daily_identity"]} for r in rows]}
    older = [{"session_id": previous_id, "occurred_at": when.isoformat(),
              "status": sessions.get(previous_id, {}).get("session_status"),
              "records": grouped[previous_id]} for when, previous_id in candidates
             if previous_id != identity]
    stable_selection = {key: value for key, value in selection.items() if key != "cutoff_time"}
    attempts = _work_attempts([r for group in grouped.values() for r in group
                               if not r.get("deleted_at") and not r.get("session_deleted_at")], current, cutoff, instance.get("sets", []))
    return {**attempts, "status": status, "match_version": MATCH_VERSION, "latest_session": latest,
            "latest_known_time_only": bool(unranked and latest),
            "records": rows, "unranked_records": unranked, "limitations": limitations,
            "unresolved_inventory": unresolved,
            "older_sessions": older,
            "selection": selection, "selection_hash": canonical_hash([stable_selection, rows, unranked, unresolved, older]),
            "comparable_set_uuids": [r["set_uuid"] for r in comparable]}


def session_review_history_facts(service, *, cutoff_time):
    """Read the lifetime history once for every action in a session review."""
    events = service.events_as_of(cutoff_time=cutoff_time, _replay_only=True)
    sessions, instances, raw = _replay(events)
    history = service.history_as_of(cutoff_time=cutoff_time, include_incomplete=True,
                                    include_deleted=True, include_source_events=True, _events=events)
    # Canonical replay cannot place observations with no actual or parent time.
    # Their presence rules out a first-record label and a unique latest basis.
    from .daily_decisions import limited_skip

    replayed_ids = {row["set_uuid"] for row in history}
    untimed = [row for identity, row in raw.items() if identity not in replayed_ids and (_observed(row) or limited_skip(row))
               and not (row.get("started_at") or row.get("ended_at"))
               and not sessions.get(row["session_id"], {}).get("started_at")]
    by_exercise = {}
    for row in history + untimed:
        exercise_id = row.get("catalog_id") or row.get("exercise_id")
        by_exercise.setdefault(exercise_id, []).append(row)
    cutoff = instant(cutoff_time)
    legacy = {row.get("catalog_id") or row.get("exercise_id") for row in service.legacy_records(include_deleted=True)
              if (available := _time(row.get("available_at"))) is None or available <= cutoff}
    equipment = {e["id"]: e["label"] for e in service.list_equipment()
                 if e.get("created_at") and instant(e["created_at"]) <= cutoff}
    return {"training_events": events, "history": history, "history_by_exercise": by_exercise,
            "equipment_names": equipment,
            "history_sessions": sessions, "historical_instances": instances, "legacy_exercise_ids": legacy}


def _review_comparability(historical, planned):
    physical = daily_comparability(historical, planned)
    old, new = flatten_record(historical), flatten_record(planned)
    fields = ("definition_version", "equipment_instance_id", "load_basis", "side", "rom_protocol",
              "repetition_semantics", "settings", "measurement_mode", "reference_protocol")
    physical["differences"] = [{"field": key, "historical": old.get(key), "planned": new.get(key)}
                               for key in fields if old.get(key) != new.get(key)]
    if not physical["comparable"]:
        return physical
    # Ordinary records need no research protocol. If either side actually
    # declares one, its completeness and identity must be checked.
    if not (old.get("reference_protocol") or new.get("reference_protocol")):
        return physical
    ok, reasons = comparable(old, {**new, "set_position": old.get("set_position")}, protocol=True)
    return {**physical, "comparable": ok, "reason_codes": reasons}


def _last_actuals(rows, current, cutoff, peers):
    """Descriptive work only. Never feed a mismatched attempt to a numerical rule."""
    from .option_scope import work_positions

    slots = work_positions(rows)
    latest, unknown = {}, set()
    for row in rows:
        pos = slots.get(row["set_uuid"])
        if not pos or not _observed(row) or row.get("completion_state") == "skipped":
            continue
        observed = flatten_record(row)
        if (current.get("side") in ("left", "right") and observed.get("side") in ("left", "right")
                and current["side"] != observed["side"]):
            continue
        # With several instances of the same exercise a change of equipment
        # can identify another item entirely. Do not borrow its last value.
        if peers and row.get("condition_key") != current.get("condition_key"):
            continue
        when = _time(row.get("ended_at") or row.get("started_at"))
        available = _time(row.get("available_at"))
        if not when or not available:
            unknown.add(pos)
            continue
        if when > cutoff or available > cutoff:
            continue
        if pos not in latest or when > latest[pos][0]:
            latest[pos] = (when, [row])
        elif when == latest[pos][0]:
            latest[pos][1].append(row)
    result = []
    for pos, (_, candidates) in sorted(latest.items()):
        if len(candidates) != 1 or candidates[0].get("conflicted"):
            unknown.add(pos)
        if pos in unknown:
            continue
        row = candidates[0]
        check = _review_comparability(row, current)
        result.append({**row, "work_position": pos, "condition_changes": [
            item["field"] for item in check["differences"]]})
    return {"last_work_actuals": result, "uncertain_work_positions": sorted(unknown)}


def select_session_review_history(instance, prepared, *, peers=()):
    """Prefer the latest comparable completed instance, then descriptive history."""
    from .daily_decisions import attempt_limits

    cutoff_time = prepared["cutoff_time"]
    cutoff = instant(cutoff_time)
    exercise_id = instance.get("catalog_id") or instance.get("exercise_id")
    current = {**instance["condition"], "exercise_id": exercise_id,
               "definition_version": instance["definition_version"]}
    sessions = prepared["history_sessions"]
    instances = prepared["historical_instances"]
    groups, exclusions, unranked = {}, [], []
    restrictions = []
    for row in prepared["history_by_exercise"].get(exercise_id, []):
        if row["session_id"] == instance["session_id"]:
            continue
        historical = sessions.get(row["session_id"], {})
        historical_instance = instances.get(row.get("session_exercise_id"), {})
        ended, available = _time(row.get("ended_at")), _time(row.get("available_at"))
        reason = (
            "history_record_deleted" if row.get("deleted_at") or historical.get("deleted_at") or historical_instance.get("deleted_at")
            else "history_record_conflicted" if row.get("conflicted")
            else "history_record_incomplete" if row.get("completion_state") != "completed"
            else "history_record_time_or_visibility_unknown" if not ended or not available or ended > cutoff or available > cutoff
            else None
        )
        if reason != "history_record_deleted":
            restrictions.append(row)
        if not _observed(row):
            continue
        if reason == "history_record_time_or_visibility_unknown":
            unranked.append(row)
        if reason:
            exclusions.append({"set_uuid": row["set_uuid"], "reason": reason})
            continue
        comparison = _review_comparability(row, current)
        if not _completed(flatten_record(row)):
            comparison = {**comparison, "comparable": False,
                          "reason_codes": [*comparison["reason_codes"], "completed_measurable_work_set_required"]}
        groups.setdefault((row["session_id"], row.get("session_exercise_id")), []).append({
            **row, "daily_comparability": comparison,
        })
    candidates = []
    for (session_id, instance_id), records in groups.items():
        records.sort(key=lambda row: (row.get("set_number") or 0, instant(row["ended_at"]), str(row["set_uuid"])))
        occurred = max(instant(row["ended_at"]) for row in records)
        matched = [row for row in records if row["daily_comparability"]["comparable"]
                   and not attempt_limits(flatten_record(row))]
        if matched:
            occurred = max(instant(row["ended_at"]) for row in matched)
        candidates.append((bool(matched), occurred, str(session_id), str(instance_id), records, matched))
    from .option_scope import work_positions

    selected = max(candidates, key=lambda item: item[:4], default=None)
    source_info = {}
    if selected:
        matches, when, _, _, records, matched = selected
        # Keep evaluation over the chosen history, but a tie must never be
        # resolved by an arbitrary ID for adoption. Include incomplete slots
        # when assigning work positions, e.g. an unrecorded warm-up.
        source = records[0].get("session_exercise_id")
        source_info = {
            "work_positions": work_positions([
                row for row in prepared["history_by_exercise"].get(exercise_id, [])
                if row.get("session_exercise_id") == source
            ]),
            "instance_position": instances.get(source, {}).get("position"),
            "ambiguous_source": any(
                other is not selected and other[0] and (other[1] == when or other[2] == selected[2])
                for other in candidates
            ),
        }
        historical = sessions.get(records[0]["session_id"], {})
        latest = {**{key: historical.get(key) for key in (
            "id", "session_uuid", "session_status", "revision", "started_at", "ended_at", "available_at",
        )}, "occurred_at": when.isoformat(), "days_since": (cutoff - when).total_seconds() / 86400,
            "session_exercise_id": records[0].get("session_exercise_id"),
            "recorded_set_uuids": [row["set_uuid"] for row in records]}
        status = "history_available" if matches else "history_not_comparable"
    else:
        records, matched, latest = [], [], None
        status = ("history_visibility_unknown" if exclusions or exercise_id in prepared["legacy_exercise_ids"]
                  else "no_history")
    attempts = _work_attempts(restrictions, current, cutoff, instance.get("sets", []))
    peers = [p for p in peers if p["id"] != instance["id"] and p.get("catalog_id") == exercise_id
             and not p.get("deleted_at") and not p.get("replaced_by_instance_id")]
    actuals = _last_actuals(restrictions, current, cutoff, peers)
    referenced = [*actuals["last_work_actuals"], *attempts["latest_work_completions"]]
    names = prepared.get("equipment_names", {})
    actuals["equipment_names"] = {key: names[key] for r in referenced
        if (key := (r.get("condition") or {}).get("equipment_instance_id")) in names}
    actuals["ambiguous_instance"] = any(
        p["condition"].get("condition_key") == current.get("condition_key") for p in peers)
    return {**source_info, **actuals, "match_version": SESSION_REVIEW_MATCH_VERSION, "status": status, "latest_session": latest,
            "records": records, "comparable_set_uuids": [row["set_uuid"] for row in matched],
            "reason_codes": sorted({r for row in records for r in row["daily_comparability"]["reason_codes"]}),
            "unranked_records": unranked, **attempts,
            "exclusions": exclusions, "cutoff_time": cutoff_time}
