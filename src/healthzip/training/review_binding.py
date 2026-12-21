"""Replay historical review eligibility independently of the current workbench."""

import json
import sqlite3
from contextlib import closing
from datetime import timedelta

from healthzip.db.publication import (
    context_publication_time,
    retirement_publication_time,
    sleep_publication_time,
    source_publication_time,
    training_publication_time,
    training_visibility,
)
from healthzip.science.contracts import canonical_hash, instant

from .history import visible_at
from .schema import EVENT_SESSION_SQL
from .semantics import TrainingError

BINDING_VERSION = "pretraining-review-binding-1.0.0"


_EVENT_ID_VERSION = "session-pretraining-review-1.0.0"
ACTIVE = {"draft", "in_progress", "paused"}
_KIND = "session_pretraining_review"
_ISSUE = "issue_session_pretraining_review"
_BOUNDARY = "close_session_pretraining_review"


def _active_actions(session):
    return [action for action in session["exercises"]
            if not action.get("deleted_at") and not action.get("replaced_by_instance_id")]


def plan_revision(session):
    """Effective plan identity, independent of actual group saves and timers."""
    actions = [{"id": action["id"], "position": action["position"],
                "catalog_id": action["catalog_id"], "definition_version": action["definition_version"],
                "revision": action["revision"], "condition": action["condition"], "planned": action["planned"],
                "targets": [{"set_uuid": row["set_uuid"], "set_number": row["set_number"], "set_type": row.get("set_type"),
                             "planned": row["planned"]}
                            for row in action["sets"] if not row.get("deleted_at") and row.get("planned")]}
               for action in _active_actions(session)]
    return canonical_hash({"session": {key: session.get(key) for key in (
        "id", "session_uuid", "name", "notes", "template_id", "template_version", "plan_snapshot")},
        "actions": actions})


def _identity(session):
    return session.get("session_uuid") or str(session["id"])


def _event_id(svc, action, identity):
    # A request, issue, or first-work boundary remains idempotent across schema upgrades.
    return canonical_hash([_EVENT_ID_VERSION, svc.user_id, action, identity])


def _saved(svc, event_id, *, action):
    row = svc.conn.execute(
        "SELECT result_json FROM training_event WHERE user_id=? AND event_id=? AND action=? "
        "AND entity_type=? AND status='applied'", (svc.user_id, event_id, action, _KIND),
    ).fetchone()
    return json.loads(row[0]) if row else None


def _actual_boundary(row):
    if row.get("deleted_at") or row.get("set_type") != "work":
        return None
    if row.get("started_at") and row.get("completion_state") in {"in_progress", "aborted"}:
        return "recorded_work_set_start"
    if row.get("completion_state") == "completed":
        return "first_recorded_completed_work_set"
    return None


def _legacy_event_boundary(svc, session, at):
    # Reverted or removed observations still close an older session. There is
    # no authority receipt for these events, so no old review can be attached.
    for event in svc.events_as_of(cutoff_time=at, _session_ids=[session["id"]], _replay_only=True):
        if event["status"] != "applied" or not event["after"]:
            continue
        after = event["after"]
        rows = [after] if event["entity_type"] == "set" else after.get("sets", [])
        work = next((row for row in rows if _actual_boundary(row)), None)
        if work is not None or after.get("session_status") in {"completed", "aborted"}:
            boundary = _boundary_source(svc, session, event, work=work)
            if boundary:
                return boundary
    return None


def _legacy_boundary(svc, session, at):
    event = _legacy_event_boundary(svc, session, at)
    if event:
        return event
    if (session.get("session_status") not in ACTIVE or session.get("deleted_at")
            or not session.get("session_uuid") or any(_actual_boundary(row) for row in session["sets"])):
        return {"kind": "legacy_start_visibility_unknown", "recorded_at": None, "review_id": None}
    return None


def _boundary_source(svc, session, event, *, work=None):
    """The closure event, rather than today's mutable session, proves its time."""
    raw = event["after"]
    if event["entity_type"] == "set":
        work = raw if _actual_boundary(raw) else None
        if not work or work.get("session_id") != session["id"]:
            return None
    elif raw.get("id") != session["id"]:
        return None
    if work:
        actual = work
        reason = _actual_boundary(actual)
    elif (event["entity_type"] == "session" and event["action"] == "update_session"
          and raw.get("session_status") in {"completed", "aborted"}):
        actual = raw
        reason = "session_ended_without_work_boundary"
    else:
        return None
    return {"kind": reason, "recorded_at": event["recorded_at"], "event_id": event["event_id"],
            "session_id": session["id"], "session_uuid": _identity(session), "user_id": svc.user_id,
            "set_uuid": work.get("set_uuid") if work else None,
            "started_at": actual.get("started_at") if work else None,
            "ended_at": actual.get("ended_at"), "session_status": raw.get("session_status") if not work else None,
            "source_action": event["action"]}


def _issued_at(svc, session, at):
    visible, args = training_visibility(svc.conn, at.isoformat())
    published = training_publication_time(svc.conn)
    rows = svc.conn.execute(
        f"SELECT rowid AS event_order,event_id,recorded_at,{published} AS published_at,result_json FROM training_event WHERE user_id=? "
        "AND entity_type=? AND entity_id=? AND action=? AND status='applied' "
        "AND json_type(result_json,'$.review')='object' "
        f"AND julianday(recorded_at)<=julianday(?)+0.001/86400 AND {visible}",
        (svc.user_id, _KIND, _identity(session), _ISSUE, at.isoformat(), *args),
    )
    return sorted((row for row in rows if instant(row["recorded_at"]) <= at),
                  key=lambda row: (instant(row["recorded_at"]), row["event_order"]), reverse=True)


def _binding(svc, session, at):
    cutoff = instant(at)
    event_id = _event_id(svc, _BOUNDARY, _identity(session))
    visible, args = training_visibility(svc.conn, at)
    saved_row = svc.conn.execute(
        f"SELECT recorded_at,result_json,{visible} AS visible FROM training_event WHERE user_id=? AND event_id=? AND action=? "
        "AND entity_type=? AND status='applied'", (*args, svc.user_id, event_id, _BOUNDARY, _KIND),
    ).fetchone()
    if saved_row and saved_row["visible"] and instant(saved_row["recorded_at"]) <= cutoff:
        saved = json.loads(saved_row["result_json"])
        interpretation = saved.get("binding") or {}
        if interpretation.get("schema_version") == BINDING_VERSION:
            return interpretation
        raw = saved.get("boundary") or {}
        source_receipt = {"event_id": event_id, "review_id": raw.get("review_id")}
        source = svc.conn.execute(
            "SELECT rowid AS event_order,event_id,action,entity_type,recorded_at,after_json FROM training_event "
            f"WHERE user_id=? AND event_id=? AND status='applied' AND {visible}",
            (svc.user_id, raw.get("event_id"), *args),
        ).fetchone()
        boundary = (_boundary_source(svc, session, {**dict(source), "after": json.loads(source["after_json"])})
                    if source and source["after_json"] and instant(source["recorded_at"]) <= cutoff else None)
        if not boundary:
            return receipt("unverified", boundary={"kind": "legacy_start_visibility_unknown", **raw}, source_receipt=source_receipt,
                           reasons=["closing_source_event_unverified"])
        if boundary["kind"] == "session_ended_without_work_boundary":
            existing = _legacy_event_boundary(svc, session, boundary["recorded_at"])
            if existing and existing.get("set_uuid"):
                boundary = existing
                source = svc.conn.execute("SELECT rowid AS event_order FROM training_event WHERE user_id=? AND event_id=?",
                                          (svc.user_id, existing["event_id"])).fetchone()
        return evaluate(svc, session, boundary, _issued_at(svc, session, instant(boundary["recorded_at"])),
                        source_receipt=source_receipt, source_order=source["event_order"])
    if saved_row:
        # The report cutoff does not yet see the closing receipt.
        return receipt("open")
    old = _legacy_boundary(svc, session, at)
    if old:
        return receipt("locked_without_review" if old.get("event_id") else "unverified", boundary=old,
                       reasons=["closed_before_review_tracking" if old.get("event_id") else "closing_source_event_unverified"])
    return receipt("open")


def _history_revision(svc, session_id):
    # Other sessions have their own invalidations. This session's execution
    # feeds the narrower candidate applicability dependency below.
    row = svc.conn.execute(
        "SELECT i.id FROM training_invalidation i WHERE i.user_id=? AND EXISTS(SELECT 1 FROM training_event "
        "WHERE training_event.event_id=i.event_id AND entity_type IN ('set','session','session_exercise') "
        f"AND ({EVENT_SESSION_SQL}) IS NOT ?) ORDER BY i.id DESC LIMIT 1", (svc.user_id, session_id),
    ).fetchone()
    return row[0] if row else 0


def _plan_source(events):
    # A plan can be revised without touching the parent session's available_at.
    # Group execution fields are excluded even when the row also has a plan.
    for event in reversed(events):
        if event["status"] != "applied":
            continue
        after = event.get("after") or {}
        before = event.get("before") or {}
        if (event["entity_type"] in {"session", "session_exercise"}
                or event["entity_type"] == "set" and (
                    event["action"] == "update_set_target"
                    or event["action"] in {"add_set", "delete_set", "undo_event"}
                    and after.get("planned")
                    or event["action"] == "edit_set" and after.get("planned")
                    and before.get("set_type") != after.get("set_type"))):
            return {key: event[key] for key in ("event_id", "recorded_at")}
    return None


def _current_candidate_restrictions(svc, session_id, events, at, catalog_ids, *, legacy=False, include_skip_limits=True):
    from healthzip.science.applicability import candidate_applicability

    from .daily_decisions import session_review_conflicted_targets, session_review_observations

    rows = svc.history_as_of(cutoff_time=at, include_incomplete=True, include_deleted=True, _events=events)
    relevant = [row for row in rows if (row.get("catalog_id") or row.get("exercise_id")) in catalog_ids]
    observations = {row["set_uuid"]: row for row in session_review_observations(
        relevant, session_id, include_skip_limits=include_skip_limits)}
    if legacy:
        observations = {k: v for k, v in observations.items() if v.get("started_at") or v.get("ended_at")}
    checks = candidate_applicability(None, list(observations.values()))["checks"]
    # An explicitly benign observation leaves the same eligibility. Keep only
    # restrictions and unknowns that can prevent numerical writeback.
    restrictions = []
    for check in checks:
        identity = check["record_id"]
        row = observations[identity]
        conflict = bool(row.get("conflicted"))
        # A stop remains a stop even when an earlier "target reached" is
        # still on the row. Include its revision to invalidate stale advice.
        stopped = not legacy and row.get("completion_state") in {"aborted", "failed"}
        if check["applicable"] is not True or conflict or stopped:
            restrictions.append([row.get("catalog_id") or row.get("exercise_id"), identity,
                                 sorted(check["reason_codes"]), conflict])
            if not legacy:
                restrictions[-1].append(row.get("revision"))
    return {"observations": sorted(restrictions),
            "conflicted_targets": sorted(session_review_conflicted_targets(relevant, session_id))}


def _attribution_fact(svc, actions, goals, at, window_days):
    from .target_attribution import target_attribution_dependency

    scopes = {}
    plan = dict(goals)
    for action in actions:
        catalog_id = action["catalog_id"]
        targets = set((plan.get(action["id"]) or {}).get("muscle_target_ids", ()))
        if catalog_id not in scopes:
            scopes[catalog_id] = targets
        else:
            original = scopes[catalog_id]
            scopes[catalog_id] = original | targets if original and targets else set()
    return target_attribution_dependency(svc, at, scopes, window_days=max(window_days, 42))


def record_work_boundary(svc, *, kind, action, result, source_event_id, recorded_at):
    """Close issue eligibility in the actual mutation's existing transaction."""
    if kind == "set":
        reason, session_id = _actual_boundary(result), result.get("session_id")
    elif kind == "session" and action == "update_session" and result.get("session_status") in {"completed", "aborted"}:
        reason, session_id = "session_ended_without_work_boundary", result.get("id")
    else:
        return
    if not reason or not session_id:
        return
    session = svc._session(session_id)
    identity = _identity(session)
    event_id = _event_id(svc, _BOUNDARY, identity)
    if _saved(svc, event_id, action=_BOUNDARY):
        return
    previous = _legacy_event_boundary(svc, session, recorded_at)
    boundary = previous or _boundary_source(svc, session, {"after": result, "entity_type": kind, "action": action,
                                                          "recorded_at": recorded_at, "event_id": source_event_id})
    source_order = None
    if previous:
        row = svc.conn.execute("SELECT rowid FROM training_event WHERE user_id=? AND event_id=?",
                               (svc.user_id, previous["event_id"])).fetchone()
        source_order = row[0] if row else None
    binding = evaluate(svc, session, boundary, _issued_at(svc, session, instant(boundary["recorded_at"])),
                       source_receipt={"event_id": event_id}, source_order=source_order)

    def apply(_, __, ___):
        binding["original_review_id"] = binding["review_id"]
        return {"boundary": binding["boundary"], "binding": binding}

    svc._mutate(_BOUNDARY, _KIND, identity, {"event_id": source_event_id}, apply,
                event_id=event_id, occurred_at=recorded_at, invalidates=False)


def actual_boundary(boundary):
    """Choose the earliest trusted bound and retain the source-time precision."""
    try:
        recorded = instant(boundary["recorded_at"])
        started = instant(boundary["started_at"]) if boundary.get("started_at") else None
        ended = instant(boundary["ended_at"]) if boundary.get("ended_at") else None
    except (KeyError, TypeError, ValueError):
        return None, "boundary_time_unknown"
    if (started and started > recorded or ended and ended > recorded
            or started and ended and ended < started):
        return None, "boundary_time_conflict"
    if started:
        return started, "recorded_work_start"
    if ended:
        return ended, "work_end_known_upper_bound" if boundary.get("set_uuid") else "recorded_session_end"
    return None, "actual_boundary_time_unknown"


def receipt(status, *, boundary=None, candidates=(), reasons=(), source_receipt=None, review_id=None):
    return {"schema_version": BINDING_VERSION, "status": status, "review_id": review_id,
            "boundary": {**boundary, "review_id": review_id} if boundary else None,
            "candidates": list(candidates), "reason_codes": list(reasons),
            "receipt_event_id": source_receipt["event_id"] if source_receipt else None,
            "original_review_id": source_receipt.get("review_id") if source_receipt else None}


def _context_rows(svc, context_id, at):
    if not context_id:
        return ()
    confirmed = context_publication_time(svc.conn)
    retired = retirement_publication_time(svc.conn)
    owner = svc.conn.execute(f"SELECT {confirmed} FROM workflow_context_revision WHERE context_id=? AND user_id=?",
                             (context_id, svc.user_id)).fetchone()
    if not owner or owner[0] is None or instant(owner[0]) > at:
        return None
    return tuple(row["event_id"] for row in svc.conn.execute(
        f"SELECT event_id,{retired} AS available FROM workflow_context_event WHERE context_id=? ORDER BY recorded_at,event_id",
        (context_id,)) if row["available"] and instant(row["available"]) <= at)


def _mapping_change(svc, first, last, catalog_ids, completed_from):
    # Historical exposures use all completed work in the selected window;
    # reviews of planned exercises also affect the prospective facts.
    published = training_publication_time(svc.conn)
    events = svc.conn.execute(
        f"SELECT {published} AS available,after_json FROM training_event WHERE user_id=? AND entity_type='anatomy_mapping' "
        "AND status='applied' AND action IN ('review_anatomy_mapping','revoke_anatomy_mapping') "
        "AND julianday(available)>=julianday(?)-0.001/86400 AND julianday(available)<=julianday(?)+0.001/86400",
        (svc.user_id, first.isoformat(), last.isoformat()),
    )
    changed = {item.get("exercise_id") for row in events if first < instant(row["available"]) <= last
               if (item := json.loads(row["after_json"]).get("mapping"))}
    return bool(changed & (catalog_ids | completed_from))


def _has_source_changes(svc, first, last, window_days, timezone_name, *, include_rmssd=False):
    from zoneinfo import ZoneInfo

    from healthzip.db.temporal_schema import EVENT_END_SQL

    # Sleep pairing also uses an earlier personal reference window. Date and
    # availability predicates keep future and late-imported events out.
    floor = first - timedelta(days=max(28, window_days + 30))
    published = source_publication_time(svc.conn)
    elapsed = svc.conn.execute(
        f"SELECT table_name,{published} AS available,json_extract(payload_json,'$.observed_at') AS observation_at, "
        "json_extract(payload_json,'$.canonical_type') AS canonical_type, "
        "COALESCE(json_extract(payload_json,'$.start_utc'),json_extract(payload_json,'$.end_utc'),"
        "json_extract(payload_json,'$.measured_at')) AS began FROM source_revision "
        "WHERE julianday(available)>=julianday(?)-0.001/86400 AND julianday(available)<=julianday(?)+0.001/86400 "
        "AND (table_name='subjective_log' OR (table_name IN ('health_sample','body_measurement') "
        "AND json_extract(payload_json,'$.canonical_type') IN ('sleep_stage','resting_heart_rate_bpm',"
        f"'hrv_sdnn_ms','body_mass_kg',?) AND {EVENT_END_SQL}>=julianday(?)-0.001/86400))",
        (first.isoformat(), last.isoformat(), "hrv_rmssd_ms" if include_rmssd else None, floor.isoformat()),
    )
    for row in elapsed:
        began = row["observation_at"] if row["table_name"] == "subjective_log" else row["began"]
        needed_since = floor if row["canonical_type"] == "sleep_stage" else first - timedelta(days=28)
        if (began and instant(began) <= last and (row["table_name"] == "subjective_log" or instant(began) >= needed_since)
                and first < instant(row["available"]) <= last):
            return True
    zone = ZoneInfo(timezone_name)
    sleep_time = sleep_publication_time(svc.conn)
    return any(first < instant(row["available"]) <= last
               and floor.astimezone(zone).date().isoformat() <= row["attribution_date"] <= last.astimezone(zone).date().isoformat()
               for row in svc.conn.execute(f"SELECT {sleep_time} AS available,attribution_date FROM sleep_main_selection WHERE timezone=? "
                                           "AND julianday(available)>=julianday(?)-0.001/86400 "
                                           "AND julianday(available)<=julianday(?)+0.001/86400",
                                           (timezone_name, first.isoformat(), last.isoformat())))


def _training_changes(svc, session_id, first, last, window_days, catalog_ids, *, include_skip_limits=False):
    from .daily_decisions import limited_skip
    published = training_publication_time(svc.conn)
    resolved = training_publication_time(svc.conn, "resolution")
    activity = (
        f"SELECT entity_type,{published} AS available,before_json,after_json,status FROM training_event "
        "WHERE user_id=? AND entity_type IN ('set','session','session_exercise') AND (" + EVENT_SESSION_SQL + ") IS NOT ? "
        "AND julianday(available)>=julianday(?)-0.001/86400 AND julianday(available)<=julianday(?)+0.001/86400"
    )
    conflict_resolutions = (
        f"SELECT original.entity_type,{resolved} AS available,original.before_json,original.after_json,resolution.status "
        "FROM training_conflict AS conflict JOIN training_event AS resolution ON resolution.event_id=conflict.resolved_by_event_id "
        "JOIN (SELECT *, (" + EVENT_SESSION_SQL + ") AS original_session_id FROM training_event) AS original "
        "ON original.event_id=conflict.event_id WHERE conflict.user_id=? AND original.original_session_id IS NOT ? "
        "AND resolution.entity_type='conflict' AND julianday(available)>=julianday(?)-0.001/86400 "
        "AND julianday(available)<=julianday(?)+0.001/86400"
    )
    window = svc.user_id, session_id, first.isoformat(), last.isoformat()
    rows = svc.conn.execute(activity + " UNION ALL " + conflict_resolutions, (*window, *window))
    earliest = first - timedelta(days=window_days)
    for event in rows:
        if not first < instant(event["available"]) <= last or event["status"] not in {"applied", "conflicted"}:
            continue
        for key in ("before_json", "after_json"):
            snapshot = json.loads(event[key] or "{}")
            records = [snapshot] if event["entity_type"] == "set" else snapshot.get("sets", ())
            for row in records:
                when = row.get("ended_at") or row.get("started_at")
                catalog = row.get("catalog_id") or row.get("exercise_id")
                if include_skip_limits and catalog in catalog_ids and limited_skip(row):
                    return True
                if when and instant(when) <= last and (catalog in catalog_ids or earliest <= instant(when)):
                    return True
    return False


def _body_identity(body, *, legacy_sleep=False):
    if legacy_sleep and (sleep := body.get("review_baselines", {}).get("main_sleep")):
        # Older issues kept the eligibility status but not the tri-state
        # source declaration. Compare exactly their frozen field set.
        body = {**body, "review_baselines": {**body["review_baselines"],
                "main_sleep": {key: value for key, value in sleep.items() if key != "episode_complete"}}}
    return canonical_hash({**body, "metrics": {
        name: {key: value for key, value in metric.items() if key != "computed_at"}
        for name, metric in body.get("metrics", {}).items()
    }})


def dependency_reasons(svc, session, events, review, at):
    """Compare replayable, relevant inputs at the review cutoff and actual boundary."""
    from healthzip.advice import profile

    from .current import _equipment_as_of
    from .ontology import resolve_review_goals

    first = instant(review["cutoff_time"])
    sid = session["id"]
    try:
        starting = svc.session_as_of(sid, cutoff_time=first.isoformat(), _events=events)
        ending = svc.session_as_of(sid, cutoff_time=at.isoformat(), _events=events)
    except TrainingError:
        return ["plan_at_actual_boundary_unverified"]
    before_events = [event for event in events if visible_at(event, first)]
    after_events = [event for event in events if visible_at(event, at)]
    original_plan, actual_plan = _plan_source(before_events), _plan_source(after_events)
    authority = (review.get("dependencies") or {}).get("authority") or {}
    reasons = []
    if "questionnaire_versions" in authority:
        from .state_scope import visible_answer_versions

        if visible_answer_versions(svc.repo, at.isoformat()) != authority["questionnaire_versions"]:
            reasons.append("questionnaire_changed_before_boundary")
    if (plan_revision(starting) != review["plan_revision"] or plan_revision(ending) != review["plan_revision"]
            or original_plan != actual_plan or authority.get("plan_source") != original_plan):
        reasons.append("plan_revision_changed_before_boundary")
    actions = _active_actions(starting)
    catalog_ids = {action["catalog_id"] for action in actions}
    original_profile = profile(svc.repo, user_id=svc.user_id, cutoff_time=first.isoformat())
    boundary_profile = profile(svc.repo, user_id=svc.user_id, cutoff_time=at.isoformat())
    goals = [[action["id"], resolve_review_goals(ending, action, boundary_profile, cutoff_time=at.isoformat())]
             for action in _active_actions(ending)]
    if boundary_profile != original_profile or goals != authority.get("outcome_eligibility"):
        reasons.append("explicit_goals_or_profile_changed_before_boundary")
    original_context = _context_rows(svc, review.get("context_id"), first)
    if original_context is None or _context_rows(svc, review.get("context_id"), at) != original_context:
        reasons.append("applicable_context_changed_or_unverified")
    # Replay a locked review with its signed policy. Only new issues can
    # authorize a plan change, and always include explicit skipped limits.
    restrictions = _current_candidate_restrictions(
        svc, sid, after_events, at.isoformat(), catalog_ids, legacy="action_version" not in authority,
        include_skip_limits=authority.get("include_skip_limits", False))
    if restrictions != authority.get("current_candidate_restrictions"):
        reasons.append("applicability_or_conflict_changed_before_boundary")
    issued_settings = {action["instance_id"]: action["settings"] for action in review.get("actions", ())
                       if "instance_id" in action and "settings" in action}
    for action in actions:
        original_setting = issued_settings.get(action["id"])
        if original_setting is None:
            original_setting = _equipment_as_of(svc.repo, action, first, svc.user_id)
        if original_setting != _equipment_as_of(svc.repo, action, at, svc.user_id):
            reasons.append("equipment_settings_changed_before_boundary")
            break

    days, tz = review.get("window_days", 30), review.get("timezone_name", "Asia/Shanghai")
    saved = (review.get("dependencies") or {}).get("facts") or {}
    if _attribution_fact(svc, actions, goals, at.isoformat(), days) != saved.get("target_attribution", []):
        reasons.append("target_attribution_changed_before_boundary")
    # Cheap clocks establish that no work changed in ordinary live recording.
    # Changed clocks request dated replay rather than rejecting an old review.
    created = training_publication_time(svc.conn, "original")
    resolved = training_publication_time(svc.conn, "resolution")
    conflict = svc.conn.execute("SELECT 1 FROM training_conflict c JOIN training_event original "
                                "ON original.event_id=c.event_id LEFT JOIN training_event resolution "
                                "ON resolution.event_id=c.resolved_by_event_id WHERE c.user_id=? AND "
                                f"(julianday({created})>=julianday(?)-0.001/86400 "
                                f"OR julianday({resolved})>=julianday(?)-0.001/86400) LIMIT 1",
                                (svc.user_id, first.isoformat(), first.isoformat())).fetchone()
    if (_history_revision(svc, sid) != saved.get("other_training_revision") or conflict) and _training_changes(
            svc, sid, first, at, days, catalog_ids, include_skip_limits=authority.get("include_skip_limits", False)):
        reasons.append("training_input_changed_before_boundary")
    clocks = dict(svc.conn.execute("SELECT key,value FROM schema_meta WHERE key IN ('source_data_version','sleep_selection_version')"))
    if any(clocks.get(key, "0") != saved.get(key) for key in ("source_data_version", "sleep_selection_version")):
        saved_body = review.get("body") or {}
        has_review_baselines = "review_baselines" in saved_body
        if _has_source_changes(svc, first, at, days, tz, include_rmssd=has_review_baselines):
            reasons.append("body_input_changed_before_boundary")
        elif saved_body:
            from healthzip.workflows.longitudinal import body_context

            replay = body_context(svc.repo, first.isoformat(), {"mode": "prospective", "timezone": tz,
                "baseline_days": saved_body.get("baseline_days", 28), "review_baselines": has_review_baselines})
            saved_sleep = saved_body.get("review_baselines", {}).get("main_sleep", {})
            legacy_sleep = "at" in saved_sleep and "episode_complete" not in saved_sleep
            if _body_identity(replay, legacy_sleep=legacy_sleep) != _body_identity(saved_body):
                reasons.append("body_source_revision_history_unverified")
    mapped = {item["exercise_id"] for item in (review.get("muscle_coverage") or {}).get("mapping_versions", ())}
    if _mapping_change(svc, first, at, catalog_ids, mapped):
        reasons.append("mapping_authority_changed_before_boundary")
    permissions = knowledge_permissions(review, at)
    if permissions != "permitted":
        reasons.append(permissions)
    return reasons


def evaluate(svc, session, boundary, issue_rows, *, source_receipt=None, source_order=None):
    when, basis = actual_boundary(boundary)
    boundary = {**boundary, "actual_boundary_at": when.isoformat() if when else None, "time_basis": basis}
    if when is None:
        return receipt("unverified", boundary=boundary, reasons=[basis], source_receipt=source_receipt)
    events = svc.events_as_of(cutoff_time=when.isoformat(), _session_ids=[session["id"]], _share_report_readonly=True)
    # Same-time ordering is resolved by the saved ledger order. The source
    # mutation itself does not constitute a plan or new pre-start evidence.
    if source_order is not None:
        events = [event for event in events if event["event_order"] < source_order]
    rows, selected = [], None
    eligible_contexts = []
    for item in issue_rows:
        issue = json.loads(item["result_json"])
        review = issue["review"]
        decision = {"review_id": review.get("review_id"), "cutoff_time": review.get("cutoff_time"),
                    "generated_at": review.get("generated_at"), "issued_at": item["recorded_at"]}
        try:
            visible = max(instant(decision[key]) for key in ("cutoff_time", "generated_at", "issued_at"))
        except (TypeError, ValueError):
            visible = None
        if issue.get("status") != "ready":
            reasons = ["review_was_not_current_when_issued"]
        elif visible is None:
            reasons = ["review_issue_times_unverified"]
        elif visible > when or instant(item["published_at"]) > when:
            reasons = ["issued_after_actual_boundary"]
        elif source_order is not None and item["event_order"] >= source_order:
            reasons = ["issue_not_visible_to_close_event"]
        elif review.get("review_id") != item["event_id"] or review.get("session_uuid") != session.get("session_uuid") or (
                review.get("session_id") != session["id"] or review.get("user_id", svc.user_id) != svc.user_id):
            reasons = ["review_session_identity_mismatch"]
        elif eligible_contexts and review.get("context_id") != eligible_contexts[0]:
            reasons = ["different_review_context"]
        elif selected:
            reasons = ["older_than_selected_issue"]
        else:
            if not eligible_contexts:
                eligible_contexts.append(review.get("context_id"))
            try:
                reasons = dependency_reasons(svc, session, events, review, when)
            except (TrainingError, ValueError, TypeError, KeyError, sqlite3.Error):
                # An unavailable history can close the session but cannot
                # prove which review was valid before the work took place.
                reasons = ["historical_dependencies_unverified"]
        rows.append({**decision, "reason_codes": reasons})
        if not selected and not reasons:
            selected = review
    reasons = [] if selected else (["no_eligible_review_at_actual_boundary"] if rows else ["no_review_visible_at_close"])
    unverified = any("unverified" in reason for item in rows for reason in item["reason_codes"])
    status = "locked" if selected else "unverified" if unverified else "locked_without_review"
    return receipt(status, boundary=boundary, candidates=rows, reasons=reasons,
                   source_receipt=source_receipt, review_id=selected["review_id"] if selected else None)


def _review_rules(review):
    rules = {}
    for action in review.get("actions", ()):
        for group in action.get("groups", ()):
            for option in group.get("options", ()):
                if option.get("load") is None or option.get("reps") is None:
                    continue
                for rule in (option.get("basis") or {}).get("rules", ()):
                    rules[(rule["theory_id"], rule["version"])] = rule
    return rules.values()


def _check_rule(lib, rule, after, at, current_use):
    receipts = rule.get("authority_receipts") or ()
    if not receipts:
        return "rule_authority_unverified_at_boundary"
    for proof in receipts:
        kind = proof["kind"]
        identity = proof["identity"], proof["version"]
        if instant(proof["available_at"]) > after:
            return "rule_authority_unverified_at_boundary"
        if kind == "theory":
            approved = lib.theories.execute(
                "SELECT created_at FROM theory_review WHERE id=? AND theory_id=? AND version=? AND decision='approved'",
                (proof["receipt_id"], *identity)).fetchone()
            if not approved or instant(approved["created_at"]) != instant(proof["available_at"]):
                return "rule_authority_unverified_at_boundary"
            current = lib.theories.execute("SELECT status FROM theory WHERE theory_id=? AND version=?", identity).fetchone()
            events = list(lib.theories.execute("SELECT status,created_at FROM theory_lifecycle WHERE theory_id=? "
                                               "AND version=? ORDER BY id", identity))
            expected = "approved"
        else:
            table, key, expected, approval = (("application_rule", "rule_id", "active", "activated")
                if kind == "rule" else ("source_claim", "claim_id", "verified", "verified"))
            current = lib.theories.execute(f"SELECT status FROM {table} WHERE {key}=? AND version=?", identity).fetchone()
            events = list(lib.theories.execute("SELECT id,action,created_at FROM core_lifecycle WHERE "
                                               "object_type=? AND object_id=? AND version=? ORDER BY id", (kind, *identity)))
            if proof["availability"] == "dated_review_event":
                if not any(event["id"] == proof["receipt_id"] and event["action"] == approval
                           and instant(event["created_at"]) == instant(proof["available_at"]) for event in events):
                    return "rule_authority_unverified_at_boundary"
            else:
                release = lib.theories.execute("SELECT sha256,created_at FROM core_release WHERE release_id=?",
                                               (proof["release_id"],)).fetchone()
                if not release or release["sha256"] != proof["release_sha256"] or instant(release["created_at"]) > after:
                    return "rule_authority_unverified_at_boundary"
            events = [{"status": expected if event["action"] == approval else event["action"],
                       "created_at": event["created_at"]} for event in events]
        if not current or events and current["status"] != events[-1]["status"]:
            return "rule_authority_unverified_at_boundary"
        visible = [event for event in events if instant(event["created_at"]) <= at]
        if (current_use and current["status"] != expected or visible and visible[-1]["status"] != expected
                or any(after < instant(event["created_at"]) <= at for event in visible) and not current_use):
            return "rule_authority_changed_before_boundary"
        if current["status"] != expected and not events:
            return "rule_authority_unverified_at_boundary"
    return "permitted"


def _check_span(lib, reference, after, at, current_use):
    span = lib.span(reference["span_id"], include_metadata=False)
    version = reference.get("source_version_id") or reference.get("version_id")
    if not span or span["source_id"] != reference["source_id"] or span["version_id"] != version:
        return "source_rights_unverified_at_boundary"
    if current_use:
        return "permitted" if lib.eligible(span)[0] else "source_rights_changed_before_boundary"
    acquired = lib.sources.execute("SELECT created_at FROM version WHERE version_id=?", (version,)).fetchone()
    if not acquired or instant(acquired["created_at"]) > after:
        return "source_rights_unverified_at_boundary"
    allowed, reason = lib.eligible(span)
    notice = lib.sources.execute("SELECT first_seen_at FROM scientific_notice WHERE source_id=?", (span["source_id"],))
    times = [instant(row["first_seen_at"]) for row in notice]
    supersession = lib.sources.execute("SELECT created_at FROM parse_supersession WHERE old_version_id=?",
                                       (version,)).fetchone()
    superseded = instant(supersession["created_at"]) if supersession else None
    if any(after < stamp <= at for stamp in times) or superseded and superseded <= at:
        return "source_rights_changed_before_boundary"
    if allowed or (reason in {"withdrawn", "corrected_pending_review"} and any(stamp > at for stamp in times)
                   or reason == "parser_superseded_requires_explicit_claim_review" and superseded and superseded > at):
        return "permitted"
    return "source_rights_unverified_at_boundary"


def knowledge_permissions(review, at, *, current_use=False):
    """Recheck the exact recorded candidate rules and their original evidence."""
    from healthzip.knowledge.store import Libraries

    rules = list(_review_rules(review))
    mapped = (review.get("muscle_coverage") or {}).get("mapping_versions", ())
    references = {(ref["source_id"], ref["span_id"]): ref for item in [*rules, *mapped]
                  for ref in item.get("evidence_spans", item.get("evidence_refs", ()))}
    if not rules and not references:
        return "permitted"
    after = instant(review["cutoff_time"])
    try:
        with closing(Libraries(review["knowledge_root"], readonly=True)) as lib:
            for rule in rules:
                result = _check_rule(lib, rule, after, at, current_use)
                if result != "permitted":
                    return result
            for ref in references.values():
                result = _check_span(lib, ref, after, at, current_use)
                if result != "permitted":
                    return result
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError):
        return "rule_or_source_rights_unverified_at_boundary"
    return "permitted"
