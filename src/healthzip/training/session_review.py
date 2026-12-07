"""Whole-session, cutoff-visible pretraining reviews on the training ledger."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from zoneinfo import ZoneInfo

from healthzip.science.contracts import canonical_hash, instant

from .schema import EVENT_SESSION_SQL
from .semantics import TrainingError, timestamp
from .service import TrainingService

VERSION = "session-pretraining-review-1.0.0"
ACTIVE = {"draft", "in_progress", "paused"}
_KIND = "session_pretraining_review"
_ISSUE = "issue_session_pretraining_review"
_REQUEST = "request_session_pretraining_review"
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
    return canonical_hash([VERSION, svc.user_id, action, identity])


def _saved(svc, event_id, *, action):
    row = svc.conn.execute(
        "SELECT result_json FROM training_event WHERE user_id=? AND event_id=? AND action=? "
        "AND entity_type=? AND status='applied'", (svc.user_id, event_id, action, _KIND),
    ).fetchone()
    return json.loads(row[0]) if row else None


def _latest_review(svc, session):
    row = svc.conn.execute(
        "SELECT result_json FROM training_event WHERE user_id=? AND entity_type=? AND entity_id=? "
        "AND action=? AND status='applied' AND json_type(result_json,'$.review')='object' "
        "ORDER BY rowid DESC LIMIT 1", (svc.user_id, _KIND, _identity(session), _ISSUE),
    ).fetchone()
    return json.loads(row[0])["review"] if row else None


def load_review(repo, session_id, review_id):
    """Read an immutable issued object by its session and review identities."""
    svc = TrainingService(repo, initialize=False)
    session = svc._session(session_id)
    result = _saved(svc, review_id, action=_ISSUE)
    review = (result or {}).get("review")
    if not review or review["session_uuid"] != _identity(session):
        raise TrainingError("找不到此整场训练前版本")
    return review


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
            return {"kind": "legacy_before_review_tracking", "recorded_at": event["recorded_at"],
                    "event_id": event["event_id"], "set_uuid": (work or {}).get("set_uuid"),
                    "review_id": None}
    return None


def _legacy_boundary(svc, session, at):
    event = _legacy_event_boundary(svc, session, at)
    if event:
        return event
    if (session.get("session_status") not in ACTIVE or session.get("deleted_at")
            or not session.get("session_uuid") or any(_actual_boundary(row) for row in session["sets"])):
        return {"kind": "legacy_start_visibility_unknown", "recorded_at": None, "review_id": None}
    return None


def _review_available_at_boundary(cutoff_time, generated_at, boundary):
    actual_times = [boundary[key] for key in ("started_at", "ended_at") if boundary.get(key)]
    if boundary.get("set_uuid") and not actual_times:
        return False
    # Both what the review used and when it became available precede the
    # earliest known bound. The ledger time cannot stand in for backdated work.
    try:
        limit = min(instant(value) for value in [boundary["recorded_at"], *actual_times])
        return max(instant(cutoff_time), instant(generated_at)) <= limit
    except ValueError:
        return False


def _boundary(svc, session, at):
    identity = _identity(session)
    saved = _saved(svc, _event_id(svc, _BOUNDARY, identity), action=_BOUNDARY)
    if not saved:
        return _legacy_boundary(svc, session, at)
    boundary = saved["boundary"]
    if not boundary.get("review_id"):
        return boundary
    # Older receipts could attach a review using only its ledger write time.
    # Project the valid link from immutable timestamps and retain the raw receipt.
    review_times = svc.conn.execute(
        "SELECT json_extract(result_json,'$.review.cutoff_time') AS cutoff_time, "
        "json_extract(result_json,'$.review.generated_at') AS generated_at "
        "FROM training_event WHERE user_id=? AND event_id=? AND entity_type=? AND entity_id=? "
        "AND action=? AND status='applied'",
        (svc.user_id, boundary["review_id"], _KIND, identity, _ISSUE),
    ).fetchone()
    if review_times and _review_available_at_boundary(review_times["cutoff_time"], review_times["generated_at"], boundary):
        return boundary
    return {**boundary, "review_id": None}


def require_review_open(svc, session_id):
    """Guard old browser commands using the same boundary as whole-session issuance."""
    if _boundary(svc, svc.get_session(session_id), timestamp()):
        raise TrainingError("本场已开始训练，请查看开练时的整场回顾")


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


def _current_candidate_restrictions(svc, session_id, events, at, catalog_ids):
    from healthzip.science.applicability import candidate_applicability

    from .daily_decisions import session_review_conflicted_targets, session_review_observations

    rows = svc.history_as_of(cutoff_time=at, include_incomplete=True, include_deleted=True, _events=events)
    relevant = [row for row in rows if (row.get("catalog_id") or row.get("exercise_id")) in catalog_ids]
    observations = {row["set_uuid"]: row for row in session_review_observations(relevant, session_id)}
    checks = candidate_applicability(None, list(observations.values()))["checks"]
    # An explicitly benign observation leaves the same eligibility. Keep only
    # restrictions and unknowns that can prevent numerical writeback.
    restrictions = []
    for check in checks:
        identity = check["record_id"]
        row = observations[identity]
        conflict = bool(row.get("conflicted"))
        if check["applicable"] is not True or conflict:
            restrictions.append([row.get("catalog_id") or row.get("exercise_id"), identity,
                                 sorted(check["reason_codes"]), conflict])
    return {"observations": sorted(restrictions),
            "conflicted_targets": sorted(session_review_conflicted_targets(relevant, session_id))}


def _dependency_state(svc, session, at, *, knowledge_root, context_id):
    from healthzip.advice import profile
    from healthzip.knowledge.revisions import knowledge_authority_clock
    from healthzip.workflows.dependencies import input_version

    from .anatomy import AnatomyReview
    from .current import equipment_settings_signature, knowledge_signature
    from .ontology import resolve_review_goals

    versions = input_version(svc.repo, context_id, include_sleep_selection=True)
    try:
        clock = knowledge_authority_clock(knowledge_root)
        knowledge = knowledge_signature(knowledge_root)
    except (OSError, RuntimeError, sqlite3.Error):
        clock, knowledge = ["knowledge_authority_unavailable"], None
    personal = profile(svc.repo, user_id=svc.user_id, cutoff_time=at)
    actions = _active_actions(session)
    goals = [[action["id"], resolve_review_goals(session, action, personal, cutoff_time=at)] for action in actions]
    # Replay this session's applied ledger entries. During the first work save,
    # the new actual row already exists but its event is not yet visible here.
    events = svc.events_as_of(cutoff_time=at, _session_ids=[session["id"]], _share_report_readonly=True)
    authority = {"plan_source": _plan_source(events),
                 "profile": versions.get("advice_profile_version"),
                 "catalog": versions.get("catalog_data_version"),
                 "review_actions": versions.get("review_action_version"),
                 "context": versions.get("context"), "context_events": versions.get("context_events"),
                 "mapping_revision": AnatomyReview(svc).revision(),
                 "equipment_settings": equipment_settings_signature(svc.repo, user_id=svc.user_id),
                 "outcome_eligibility": goals,
                 "current_candidate_restrictions": _current_candidate_restrictions(
                     svc, session["id"], events, at, {action["catalog_id"] for action in actions}),
                 "knowledge_authority_clock": json.loads(json.dumps(clock)),
                 "knowledge_signature": knowledge}
    return {"input_versions": versions, "authority": authority,
            "facts": _fact_revisions(svc, session["id"], versions)}


def _fact_revisions(svc, session_id, versions):
    return {"other_training_revision": _history_revision(svc, session_id),
            "source_data_version": versions.get("source_data_version"),
            "sleep_selection_version": versions.get("sleep_selection_version")}


def _usable(review, revision, dependencies, context_id, knowledge_root):
    return (review["plan_revision"] == revision and review.get("context_id") == context_id
            and review["knowledge_root"] == knowledge_root
            and review["dependencies"]["authority"] == dependencies["authority"]
            and review["dependencies"]["facts"] == dependencies["facts"])


def _state(status, revision, *, review=None, boundary=None, previous_review_id=None):
    return {"status": status, "plan_revision": revision, "review": review,
            "boundary": boundary, "previous_review_id": previous_review_id}


def review_state(repo, session_id, *, knowledge_root=".local/knowledge", context_id=None):
    """Read the pretraining version or closed state without issuing advice."""
    at = timestamp()
    svc = TrainingService(repo, initialize=False)
    session = svc.get_session(session_id)
    revision = plan_revision(session)
    boundary = _boundary(svc, session, at)
    latest = _latest_review(svc, session)
    prior = latest["review_id"] if latest else None
    if boundary:
        review = load_review(repo, session_id, boundary["review_id"]) if boundary.get("review_id") else None
        return _state("locked" if review else "locked_without_review", revision, review=review,
                      boundary=boundary, previous_review_id=prior)
    if not latest:
        return _state("not_generated", revision)
    # The persisted workspace chooses its evidence root. An omitted context
    # follows the latest version, so reloading a browser can read it as before.
    context_id = latest.get("context_id") if context_id is None else context_id
    root = str(Path(knowledge_root).resolve())
    dependencies = _dependency_state(svc, session, at, knowledge_root=root, context_id=context_id)
    if _usable(latest, revision, dependencies, context_id, root):
        return _state("ready", revision, review=latest)
    return _state("stale", revision, previous_review_id=prior)


def capture_request(repo, session_id, *, expected_plan_revision=None, request_id, refresh=False,
                    knowledge_root=".local/knowledge", timezone_name="Asia/Shanghai", context_id=None,
                    window_days=30):
    """Record one cutoff at the entry point before a worker consumes any facts."""
    cutoff = timestamp()
    ZoneInfo(timezone_name)
    if not isinstance(request_id, str) or not request_id.strip():
        raise TrainingError("整场回顾需要稳定的请求身份")
    if expected_plan_revision is not None and not isinstance(expected_plan_revision, str):
        raise TrainingError("整场回顾计划修订无效")
    if type(refresh) is not bool or type(window_days) is not int or window_days < 1:
        raise TrainingError("回顾参数无效")
    svc = TrainingService(repo)
    session = svc._session(session_id)
    identity = _identity(session)
    root = str(Path(knowledge_root).resolve())
    event_id = _event_id(svc, _REQUEST, request_id)
    payload = {"request_id": request_id, "expected_plan_revision": expected_plan_revision,
               "refresh": refresh, "knowledge_root": root, "timezone_name": timezone_name,
               "context_id": context_id, "window_days": window_days}

    def apply(_, __, ___):
        current = svc.get_session(session["id"])
        revision = plan_revision(current)
        closed = _boundary(svc, current, timestamp())
        prior = _latest_review(svc, current)
        status = "started" if closed else (
            "plan_changed" if expected_plan_revision not in {None, revision} else "queued")
        if status == "queued":
            try:
                visible = svc.session_as_of(session["id"], cutoff_time=cutoff)
            except TrainingError:
                status = "plan_changed"
            else:
                if plan_revision(visible) != revision:
                    status = "plan_changed"
        request = {**payload, "session_id": session["id"], "session_uuid": identity,
                   "request_event_id": event_id, "cutoff_time": cutoff, "plan_revision": revision,
                   "previous_review_id": prior["review_id"] if prior else None, "status": status}
        if status == "queued":
            request["dependencies"] = _dependency_state(
                svc, current, cutoff, knowledge_root=root, context_id=context_id)
        return {"request": request}

    result = svc._mutate(_REQUEST, _KIND, identity, payload, apply, event_id=event_id,
                         occurred_at=cutoff, invalidates=False)
    return result["request"]


def _receipt(svc, result, *, replayed=False):
    if result.get("review_id") and not result.get("review"):
        issued = _saved(svc, result["review_id"], action=_ISSUE)
        if not issued or not issued.get("review"):
            raise TrainingError("整场回顾回执所指版本不存在")
        result = {**result, "review": issued["review"]}
    return {**result, **({"replayed": True} if replayed else {})}


def _decision(svc, session, request, at):
    revision = plan_revision(session)
    boundary = _boundary(svc, session, at)
    if boundary:
        return {**_state("started", revision, boundary=boundary), "review_id": boundary.get("review_id")}
    if request["status"] == "plan_changed" or revision != request["plan_revision"]:
        return _state("plan_changed", revision)
    if request["status"] != "queued":
        return _state(request["status"], revision)
    root, context_id = request["knowledge_root"], request["context_id"]
    dependencies = _dependency_state(svc, session, at, knowledge_root=root, context_id=context_id)
    if dependencies["authority"] != request["dependencies"]["authority"]:
        return _state("dependencies_changed", revision)
    latest = _latest_review(svc, session)
    if (latest and _usable(latest, revision, dependencies, context_id, root)
            and latest["timezone_name"] == request["timezone_name"]
            and latest["window_days"] == request["window_days"]) and (
            not request["refresh"] or latest["review_id"] != request["previous_review_id"]):
        return {**_state("ready", revision), "review_id": latest["review_id"]}
    return None


def issue_review(repo, request, *, build=None):
    """Evaluate one trusted request and publish all actions in one event."""
    svc = TrainingService(repo)
    stored = _saved(svc, request["request_event_id"], action=_REQUEST)
    if not stored:
        raise TrainingError("未登记整场回顾请求")
    request = stored["request"]
    session_id = request["session_id"]
    issue_id = _event_id(svc, _ISSUE, request["request_id"])
    existing = _saved(svc, issue_id, action=_ISSUE)
    if existing:
        return _receipt(svc, existing, replayed=True)
    current = svc.get_session(session_id)
    first = _decision(svc, current, request, timestamp())
    facts = None
    visible = None
    if first is None:
        if build is None:
            from .session_review_facts import build_session_review

            build = build_session_review
        cutoff_time = request["cutoff_time"]
        visible = svc.session_as_of(session_id, cutoff_time=cutoff_time)
        facts = build(repo, visible, cutoff_time=cutoff_time, dependencies=request["dependencies"],
                      knowledge_root=request["knowledge_root"], timezone_name=request["timezone_name"],
                      context_id=request["context_id"], window_days=request["window_days"])

    def apply(_, __, generated_at):
        session = svc.get_session(session_id)
        decision = _decision(svc, session, request, generated_at)
        if decision is not None:
            return decision
        if facts is None:
            previous = _latest_review(svc, session)
            return _state("stale", plan_revision(session),
                          previous_review_id=previous["review_id"] if previous else None)
        if plan_revision(visible) != request["plan_revision"]:
            return _state("plan_changed", plan_revision(session))
        from healthzip.workflows.dependencies import input_version

        dependencies = request["dependencies"]
        versions = input_version(repo, request["context_id"], include_sleep_selection=True)
        stale = _fact_revisions(svc, session_id, versions) != dependencies["facts"]
        envelope = {**facts, "schema_version": VERSION, "review_id": issue_id,
                    "session_id": session_id, "session_uuid": request["session_uuid"],
                    "plan_revision": request["plan_revision"],
                    "plan_at": (dependencies["authority"]["plan_source"] or {}).get("recorded_at"),
                    "cutoff_time": request["cutoff_time"], "generated_at": generated_at,
                    "knowledge_root": request["knowledge_root"], "context_id": request["context_id"],
                    "timezone_name": request["timezone_name"], "window_days": request["window_days"],
                    "dependencies": dependencies}
        return {**_state("stale" if stale else "ready", request["plan_revision"], review=envelope,
                         previous_review_id=issue_id if stale else None), "review_id": issue_id}

    result = svc._mutate(_ISSUE, _KIND, request["session_uuid"], {"request_event_id": request["request_event_id"]},
                         apply, event_id=issue_id, invalidates=False)
    return _receipt(svc, result)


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
    # Any already-observed work in a pre-Phase-3 session precludes attaching
    # a version to today's correction of that old work.
    latest = _latest_review(svc, session)
    previous = None if latest else _legacy_event_boundary(svc, session, recorded_at)
    boundary = previous or {"kind": reason, "recorded_at": recorded_at, "event_id": source_event_id,
                            "set_uuid": result.get("set_uuid") if kind == "set" else None,
                            "started_at": result.get("started_at") if kind == "set" else None,
                            "ended_at": result.get("ended_at") if kind == "set" else None, "review_id": None}
    if latest and _review_available_at_boundary(latest["cutoff_time"], latest["generated_at"], boundary):
        current = svc.get_session(session_id)
        opts = {"knowledge_root": latest["knowledge_root"], "context_id": latest.get("context_id")}
        dependencies = _dependency_state(svc, current, recorded_at, **opts)
        if _usable(latest, plan_revision(current), dependencies, **opts):
            boundary["review_id"] = latest["review_id"]

    def apply(_, __, ___):
        return {"boundary": boundary}

    svc._mutate(_BOUNDARY, _KIND, identity, {"event_id": source_event_id}, apply,
                event_id=event_id, occurred_at=recorded_at, invalidates=False)
