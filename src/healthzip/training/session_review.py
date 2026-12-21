"""Whole-session, cutoff-visible pretraining reviews on the training ledger."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

from healthzip.db.publication import (
    check_training_receipt,
    training_publication_time,
    training_visibility,
)
from healthzip.science.contracts import canonical_hash, instant

from .review_binding import _BOUNDARY as _BOUNDARY
from .review_binding import (
    _ISSUE,
    _KIND,
    _active_actions,
    _attribution_fact,
    _binding,
    _current_candidate_restrictions,
    _event_id,
    _history_revision,
    _identity,
    _plan_source,
    _saved,
    plan_revision,
)
from .semantics import TrainingError, json_text, timestamp
from .service import TrainingService

VERSION = "session-pretraining-review-1.14.0"
_REQUEST = "request_session_pretraining_review"


def _latest_review(svc, session):
    row = svc.conn.execute(
        "SELECT result_json FROM training_event WHERE user_id=? AND entity_type=? AND entity_id=? "
        "AND action=? AND status='applied' AND json_type(result_json,'$.review')='object' "
        "ORDER BY rowid DESC LIMIT 1", (svc.user_id, _KIND, _identity(session), _ISSUE),
    ).fetchone()
    return json.loads(row[0])["review"] if row else None


def load_review(repo, session_id, review_id, *, user_id="local"):
    """Read an immutable issued object by its session and review identities."""
    svc = TrainingService(repo, user_id=user_id, initialize=False)
    session = svc._session(session_id)
    result = _saved(svc, review_id, action=_ISSUE)
    review = (result or {}).get("review")
    if not review or review["session_uuid"] != _identity(session):
        raise TrainingError("找不到此整场训练前版本")
    return review


def judgment_previews_as_of(repo, cutoff_time, *, targets, user_id="local"):
    """Stream target headers; the shared selector checks exact signature visibility."""
    from healthzip.workflows.muscle_judgment import judgment_prior_projection

    visible, args = training_visibility(repo.conn, cutoff_time, "e")
    published = training_publication_time(repo.conn, "e")
    return repo.conn.execute(
        f"""SELECT e.event_id AS identity,e.entity_id AS session_uuid,{published} AS recorded_at,'pretraining' AS kind,
                   {judgment_prior_projection('j.value')} AS entry
            FROM training_event e CROSS JOIN json_each(e.result_json,'$.review.muscle_judgments') j
            WHERE e.user_id=? AND e.entity_type=? AND e.action=? AND e.status='applied'
                AND json_extract(e.result_json,'$.status')='ready'
                AND julianday(json_extract(e.result_json,'$.review.cutoff_time'))<=julianday(?)
                AND json_extract(j.value,'$.status')='completed'
                AND json_extract(j.value,'$.target_id') IN (SELECT value FROM json_each(?)) AND {visible}""",
        (user_id, _KIND, _ISSUE, cutoff_time, json.dumps(targets), *args),
    )


def read_judgment_member(repo, review_id, target_id, *, user_id="local"):
    row = repo.conn.execute(
        "SELECT j.value FROM training_event e CROSS JOIN json_each(e.result_json,'$.review.muscle_judgments') j "
        "WHERE e.user_id=? AND e.event_id=? AND e.entity_type=? AND e.action=? AND e.status='applied' "
        "AND json_extract(e.result_json,'$.status')='ready' AND json_extract(j.value,'$.target_id')=?",
        (user_id, review_id, _KIND, _ISSUE, target_id),
    ).fetchone()
    return json.loads(row[0]) if row else None


def review_reading_status(review):
    """Current permission for rule/evidence content of a historical review."""
    from .review_binding import knowledge_permissions

    return knowledge_permissions(review, instant(timestamp()), current_use=True)


def binding_as_of(repo, session_id, *, cutoff_time, user_id="local", _events=None):
    """The historical binding visible at a report's cutoff, without issuing work."""
    from .review_binding import receipt

    svc = TrainingService(repo, user_id=user_id, initialize=False)
    try:
        owned = svc._session(session_id)
        session = svc.session_as_of(owned["id"], cutoff_time=cutoff_time, _events=_events)
    except TrainingError:
        return receipt("unverified", reasons=["session_not_visible_at_report_cutoff"])
    return _binding(svc, session, cutoff_time)


def _boundary(svc, session, at):
    return _binding(svc, session, at)["boundary"]


def require_review_open(svc, session_id):
    """Guard old browser commands using the same boundary as whole-session issuance."""
    if _boundary(svc, svc.get_session(session_id), timestamp()):
        raise TrainingError("本场已开始训练，请查看开练时的整场回顾")


def _dependency_state(svc, session, at, *, knowledge_root, context_id, window_days=30):
    from healthzip.advice import profile
    from healthzip.knowledge.revisions import knowledge_authority_clock
    from healthzip.workflows.dependencies import input_version

    from .anatomy import AnatomyReview
    from .current import SESSION_ACTION_VERSION, equipment_settings_signature, knowledge_signature
    from .ontology import resolve_review_goals
    from .session_review_reading import VERSION as reading_version
    from .state_scope import visible_answer_versions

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
    authority = {"plan_source": _plan_source(events), "pretraining_reading_version": reading_version,
                 "action_version": SESSION_ACTION_VERSION, "include_skip_limits": True,
                 "questionnaire_versions": visible_answer_versions(svc.repo, at),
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
    attribution = _attribution_fact(svc, actions, goals, at, window_days)
    return {"input_versions": versions, "authority": authority,
            "facts": _fact_revisions(svc, session["id"], versions, attribution=attribution)}


def _fact_revisions(svc, session_id, versions, *, attribution=()):
    # Preserve the signed dependency shape. Conflict events invalidate live
    # projections without changing the original strength_set revision.
    conflicts = svc.conn.execute(
        "SELECT COUNT(*), COUNT(resolved_by_event_id) FROM training_conflict "
        "WHERE user_id=? AND entity_type='set' AND json_extract(current_json,'$.session_id') IS NOT ?",
        (svc.user_id, session_id),
    ).fetchone()
    return {"other_training_revision": _history_revision(svc, session_id),
            "historical_set_conflicts": list(conflicts),
            "source_data_version": versions.get("source_data_version"),
            "sleep_selection_version": versions.get("sleep_selection_version"),
            **({"target_attribution": attribution} if attribution else {})}


def _usable(review, revision, dependencies, context_id, knowledge_root, at):
    if review.get("schema_version") != VERSION:
        # An older signature is still readable and remains bound at first
        # work, but it cannot authorize a current candidate after an upgrade.
        return False
    # Same-day self-reports cannot be carried as an active state into the
    # next local day. Locked reviews remain readable at their signed time.
    if ((review.get("today_reading") or {}).get("body_summary")
            or any((a.get("local_applicability") or {}).get("observations") for a in review.get("actions", ()))):
        zone = ZoneInfo(review["timezone_name"])
        if instant(review["cutoff_time"]).astimezone(zone).date() != instant(at).astimezone(zone).date():
            return False
    return (review["plan_revision"] == revision and review.get("context_id") == context_id
            and review["knowledge_root"] == knowledge_root
            and review["dependencies"]["authority"] == dependencies["authority"]
            and review["dependencies"]["facts"] == dependencies["facts"])


def _state(status, revision, *, review=None, boundary=None, previous_review_id=None):
    return {"status": status, "plan_revision": revision, "review": review,
            "boundary": boundary, "previous_review_id": previous_review_id}


def review_state(repo, session_id, *, knowledge_root=".local/knowledge", context_id=None, user_id="local"):
    """Read the pretraining version or closed state without issuing advice."""
    at = timestamp()
    svc = TrainingService(repo, user_id=user_id, initialize=False)
    session = svc.get_session(session_id)
    revision = plan_revision(session)
    binding = _binding(svc, session, at)
    boundary = binding["boundary"]
    latest = _latest_review(svc, session)
    prior = latest["review_id"] if latest else None
    if boundary:
        review = load_review(repo, session_id, boundary["review_id"], user_id=user_id) if boundary.get("review_id") else None
        return {**_state("locked" if review else "locked_without_review", revision, review=review,
                         boundary=boundary, previous_review_id=prior), "binding": binding}
    if not latest:
        return _state("not_generated", revision)
    # The persisted workspace chooses its evidence root. An omitted context
    # follows the latest version, so reloading a browser can read it as before.
    context_id = latest.get("context_id") if context_id is None else context_id
    root = str(Path(knowledge_root).resolve())
    dependencies = _dependency_state(svc, session, at, knowledge_root=root, context_id=context_id,
                                     window_days=latest.get("window_days", 30))
    if _usable(latest, revision, dependencies, context_id, root, at):
        return _state("ready", revision, review=latest)
    stale = _state("stale", revision, previous_review_id=prior)
    # Describe only observed changes. A stale review can have other causes
    # (such as its age), so never infer a symptom from a failed eligibility check.
    prior_authority = (latest.get("dependencies") or {}).get("authority") or {}
    if latest.get("plan_revision") != revision:
        stale["change"] = "plan"
    elif ("questionnaire_versions" in prior_authority and
          prior_authority["questionnaire_versions"] != dependencies["authority"]["questionnaire_versions"]):
        stale["change"] = "state"
    elif prior_authority.get("equipment_settings") != dependencies["authority"]["equipment_settings"]:
        stale["change"] = "equipment"
    return stale


def capture_request(repo, session_id, *, expected_plan_revision=None, request_id, refresh=False,
                    knowledge_root=".local/knowledge", timezone_name="Asia/Shanghai", context_id=None,
                    window_days=30, focus_preferences=None, judgment_request=None):
    """Record one cutoff at the entry point before a worker consumes any facts."""
    cutoff = timestamp()
    ZoneInfo(timezone_name)
    if not isinstance(request_id, str) or not request_id.strip():
        raise TrainingError("整场回顾需要稳定的请求身份")
    if expected_plan_revision is not None and not isinstance(expected_plan_revision, str):
        raise TrainingError("整场回顾计划修订无效")
    if type(refresh) is not bool or type(window_days) is not int or window_days < 1:
        raise TrainingError("回顾参数无效")
    if focus_preferences is not None and not isinstance(focus_preferences, dict):
        raise TrainingError("回顾关注偏好须为空或 JSON 对象")
    try:
        preferences = json.loads(json_text(focus_preferences))
    except (TypeError, ValueError):
        raise TrainingError("回顾关注偏好须为空或 JSON 对象") from None
    svc = TrainingService(repo)
    session = svc._session(session_id)
    identity = _identity(session)
    root = str(Path(knowledge_root).resolve())
    event_id = _event_id(svc, _REQUEST, request_id)
    payload = {"request_id": request_id, "expected_plan_revision": expected_plan_revision,
               "refresh": refresh, "knowledge_root": root, "timezone_name": timezone_name,
               "context_id": context_id, "window_days": window_days}
    if preferences is not None:
        payload["focus_preferences"] = preferences
    if judgment_request and judgment_request.identity():
        payload["judgment_request"] = judgment_request.identity()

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
                svc, current, cutoff, knowledge_root=root, context_id=context_id, window_days=window_days)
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


def _reuse_explanation(svc, latest, request):
    """A new refresh ID is not a new reason for a network call.

    The caller already matched the session, plan, consent grant, source
    revisions, knowledge authority and preferences. Also guard the clock
    against a different day or revisions that only just became visible.
    """
    from .review_binding import _has_source_changes

    if not latest.get("judgment_request"):
        return False
    first, current = instant(latest["cutoff_time"]), instant(request["cutoff_time"])
    tz = ZoneInfo(latest["timezone_name"])
    return (instant(latest["generated_at"]) <= current
            and first.astimezone(tz).date() == current.astimezone(tz).date()
            and not _has_source_changes(svc, first, current, latest["window_days"], latest["timezone_name"],
                                        include_rmssd=True))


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
    dependencies = _dependency_state(svc, session, at, knowledge_root=root, context_id=context_id,
                                     window_days=request["window_days"])
    if dependencies["authority"] != request["dependencies"]["authority"]:
        return _state("dependencies_changed", revision)
    latest = _latest_review(svc, session)
    if (latest and latest.get("schema_version") == VERSION
            and _usable(latest, revision, dependencies, context_id, root, at)
            and latest.get("judgment_request") == request.get("judgment_request")
            and latest["timezone_name"] == request["timezone_name"]
            and latest["window_days"] == request["window_days"]
            and latest.get("focus_preferences") == request.get("focus_preferences")) and (
            not request["refresh"] or latest["review_id"] != request["previous_review_id"]
            or _reuse_explanation(svc, latest, request)):
        return {**_state("ready", revision), "review_id": latest["review_id"]}
    return None


def issue_review(repo, request, *, build=None, judgment_request=None):
    """Evaluate one trusted request and publish all actions in one event."""
    from healthzip.workflows.muscle_judgment import issuance_guard

    with issuance_guard(repo, request["request_event_id"]):
        return _issue_review(repo, request, build, judgment_request)


@dataclass(frozen=True)
class _PendingExplanation:
    """Process-local handoff only. The revocable grant never enters the ledger."""
    session_id: int
    request_event_id: str
    review_id: str
    snapshot: str
    cases: str = field(repr=False)
    runtime: object = field(repr=False)
    knowledge_root: str
    context_id: str | None


@dataclass(frozen=True)
class _Explanation:
    review_id: str
    snapshot: str
    entries: str = field(repr=False)
    grant: object = field(repr=False)


def issue_live_review(repo, request, *, judgment_request=None):
    """Commit one local review before any optional transport is scheduled.

    The synchronous issue_review API remains available to batch callers.
    The live workbench may add a read-only explanation to its own browser
    session. No new request, candidate or review event is issued for it.
    """
    from healthzip.workflows.muscle_judgment import issuance_guard

    deferred = []
    with issuance_guard(repo, request["request_event_id"]):
        result = _issue_review(repo, request, None, judgment_request, deferred=deferred)
    signed = result.get("review")
    if not deferred or result["status"] != "ready" or result.get("replayed") or not signed:
        return result, None
    cases, = deferred
    if (not judgment_request.allowed() or judgment_request.identity() != signed.get("judgment_request")
            or signed.get("explanation_input") != canonical_hash(cases)):
        return result, None
    pending = _PendingExplanation(signed["session_id"], request["request_event_id"], signed["review_id"], canonical_hash(signed),
                                  json_text(cases), judgment_request, signed["knowledge_root"], signed.get("context_id"))
    return result, pending


def explain_live_review(repo, pending):
    """Run on a separate connection. An expired grant or changed snapshot discards the result."""
    from healthzip.workflows.muscle_judgment import run_muscle_judgments

    runtime = pending.runtime
    cases = json.loads(pending.cases)
    fingerprints = {c["target_id"]: canonical_hash(c) for c in cases}

    def current():
        if not runtime.allowed():
            return False
        state = review_state(repo, pending.session_id, knowledge_root=pending.knowledge_root,
                             context_id=pending.context_id)
        signed = state.get("review")
        if (state["status"] != "ready" or not signed or signed["review_id"] != pending.review_id
                or runtime.identity() != signed.get("judgment_request")
                or canonical_hash(signed) != pending.snapshot or review_reading_status(signed) != "permitted"):
            return False
        # A refresh may already be queued while the previous local facts are
        # still readable. Its pending explanation no longer belongs to this request.
        latest = repo.one(
            "SELECT event_id FROM training_event WHERE user_id=? AND entity_type=? AND entity_id=? AND action=? "
            "AND status='applied' AND json_extract(result_json,'$.request.status')='queued' ORDER BY rowid DESC LIMIT 1",
            (signed["user_id"], _KIND, signed["session_uuid"], _REQUEST),
        )
        return latest is not None and latest[0] == pending.request_event_id

    if not current():
        return None
    signed = load_review(repo, pending.session_id, pending.review_id)
    if canonical_hash(cases) != signed.get("explanation_input"):
        return None
    entries = run_muscle_judgments(repo, cases, request=runtime, knowledge_root=pending.knowledge_root,
        context_id=pending.context_id, still_current=current,
        case_is_current=lambda case: fingerprints[case["target_id"]] == canonical_hash(case))
    if not current() or any(fingerprints[case["target_id"]] != canonical_hash(case) for case in cases):
        return None
    # Even a successful explanation can only annotate the signed observations.
    # Never return a model-selected numeric candidate to the live workbench.
    original = {entry["target_id"]: entry for entry in signed["muscle_judgments"]}
    if len(entries) != len(original):
        return None
    for entry in entries:
        local = original.get(entry["target_id"])
        if (not local or (entry.get("next_step") or {}).get("candidate")
                or any(local.get(key) != entry.get(key) for key in (
                    "evidence_digest", "scope", "observation_actions", "descriptive_facts"))):
            return None
    return _Explanation(pending.review_id, pending.snapshot, json_text(entries), runtime.grant)


def live_explanation(signed, attachment):
    """Only called for the live, readable review after review_state validation."""
    if (isinstance(attachment, _Explanation) and signed["review_id"] == attachment.review_id
            and canonical_hash(signed) == attachment.snapshot and attachment.grant()):
        return json.loads(attachment.entries)
    return None


def _issue_review(repo, request, build, judgment_request, *, deferred=None):
    from healthzip.workflows.muscle_judgment import run_muscle_judgments, withhold_judgments

    svc = TrainingService(repo)
    stored = _saved(svc, request["request_event_id"], action=_REQUEST)
    if not stored:
        raise TrainingError("未登记整场回顾请求")
    request = stored["request"]
    session_id = request["session_id"]
    issue_id = _event_id(svc, _ISSUE, request["request_id"])
    existing = _saved(svc, issue_id, action=_ISSUE)
    if existing:
        check_training_receipt(svc.conn, issue_id)
        return _receipt(svc, existing, replayed=True)
    if judgment_request and judgment_request.identity() != request.get("judgment_request"):
        judgment_request = None
    current = svc.get_session(session_id)
    first = _decision(svc, current, request, timestamp())
    facts = None
    visible = None
    if first is None:
        extra = {}
        if build is None:
            from .session_review_facts import build_session_review

            build = build_session_review
            extra["with_judgment"] = True
        cutoff_time = request["cutoff_time"]
        visible = svc.session_as_of(session_id, cutoff_time=cutoff_time)
        facts = build(repo, visible, cutoff_time=cutoff_time, dependencies=request["dependencies"],
                      knowledge_root=request["knowledge_root"], timezone_name=request["timezone_name"],
                      context_id=request["context_id"], window_days=request["window_days"], **extra)
        cases = facts.pop("_muscle_judgment_cases", [])
        if cases:
            def still_current():
                now = timestamp()
                active = svc.get_session(session_id)
                if _boundary(svc, active, now) or plan_revision(active) != request["plan_revision"]:
                    return False
                current = _dependency_state(svc, active, now, knowledge_root=request["knowledge_root"],
                                            context_id=request["context_id"], window_days=request["window_days"])
                return all(current[k] == request["dependencies"][k] for k in ("authority", "facts"))

            postpone = deferred is not None and judgment_request is not None and judgment_request.allowed()
            facts["muscle_judgments"] = run_muscle_judgments(repo, cases, request=None if postpone else judgment_request,
                knowledge_root=request["knowledge_root"], still_current=still_current, context_id=request["context_id"],
                user_id=svc.user_id)
            if postpone:
                # Preserve the exact locally bound task and observation
                # references. This extra channel cannot select an option.
                readonly = [{**case, "candidates": []} for case in cases]
                facts["explanation_input"] = canonical_hash(readonly)
                deferred.append(readonly)
        if facts.get("target_performance"):
            from .session_review_reading import today_reading

            facts["today_reading"] = today_reading(facts, request["window_days"])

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
        attribution = _attribution_fact(svc, _active_actions(session), dependencies["authority"]["outcome_eligibility"],
                                        generated_at, request["window_days"])
        stale = _fact_revisions(svc, session_id, versions, attribution=attribution) != dependencies["facts"]
        final_facts = facts
        if (judgments := facts.get("muscle_judgments")) and (stale or not judgment_request or not judgment_request.allowed()):
            reason = "inputs_changed" if stale else "network_consent_unavailable"
            final_facts = {**facts, "muscle_judgments": withhold_judgments(judgments, reason)}
        envelope = {**final_facts, "schema_version": VERSION, "review_id": issue_id,
                    "session_id": session_id, "session_uuid": request["session_uuid"], "user_id": svc.user_id,
                    "plan_revision": request["plan_revision"],
                    "plan_at": (dependencies["authority"]["plan_source"] or {}).get("recorded_at"),
                    "cutoff_time": request["cutoff_time"], "generated_at": generated_at,
                    "knowledge_root": request["knowledge_root"], "context_id": request["context_id"],
                    "timezone_name": request["timezone_name"], "window_days": request["window_days"],
                    "focus_preferences": request.get("focus_preferences"),
                    "dependencies": dependencies,
                    **({"judgment_request": request["judgment_request"]} if request.get("judgment_request") else {})}
        return {**_state("stale" if stale else "ready", request["plan_revision"], review=envelope,
                         previous_review_id=issue_id if stale else None), "review_id": issue_id}

    result = svc._mutate(_ISSUE, _KIND, request["session_uuid"], {"request_event_id": request["request_event_id"]},
                         apply, event_id=issue_id, invalidates=False)
    return _receipt(svc, result)
