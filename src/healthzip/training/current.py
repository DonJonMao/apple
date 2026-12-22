"""Current-session business versions over the existing advice/workflow core.

Automatic association is objective identity/time linkage, never a user feedback
event. Immutable suggestions, plans and actual revisions remain separate.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import RLock
from zoneinfo import ZoneInfo

from healthzip.advice import build_advice_context, profile
from healthzip.analytics.v13 import snapshot
from healthzip.db.publication import (
    current_advice_publication_time,
    ensure_publications_ready,
    equipment_publication_time,
    equipment_setting_publication_time,
)
from healthzip.db.transactions import atomic_write
from healthzip.science.contracts import canonical_hash, instant
from healthzip.science.engine import evaluate_subset
from healthzip.state_log import action_binding
from healthzip.training.ontology import OUTCOME_PLAN_FIELDS, progression_domain_refusal
from healthzip.training.semantics import numeric
from healthzip.training.service import TrainingError, TrainingService
from healthzip.workflows import WorkflowRequest, run_workflow
from healthzip.workflows.dependencies import input_version

VERSION = "current-training-2.8.1"
SESSION_ACTION_VERSION = "session-review-action-1.9.0"
STRATEGIES = ("double_progression", "heavier_lower_reps", "repetition_progression")
_KNOWLEDGE_SIGNATURES = OrderedDict()
_KNOWLEDGE_SIGNATURE_LOCK = RLock()
_READ_KNOWLEDGE_SIGNATURE = object()


def _link_report(repo, advice_id, source_report_id):
    if source_report_id:
        repo.conn.execute("INSERT OR IGNORE INTO current_advice_report_link VALUES(?,?,?)",
            (advice_id, source_report_id, datetime.now(timezone.utc).isoformat()))


def knowledge_signature(root):
    """Reuse the exact legacy content digest while tracked inputs are unchanged.

    Reports/candidates retain the same signature bytes as before. Audit writes
    cannot expire this cache; review/revocation changes do. Untracked legacy or
    incomplete trigger installations always use the full read-only calculation.
    """
    from healthzip.knowledge.revisions import knowledge_authority_clock

    before = knowledge_authority_clock(root)
    tracked = all(len(entry) >= 3 and isinstance(entry[2], tuple) for entry in before[2:])
    if not tracked:
        return _knowledge_signature_uncached(root)
    key = json.dumps(before, sort_keys=True)
    with _KNOWLEDGE_SIGNATURE_LOCK:
        if key in _KNOWLEDGE_SIGNATURES:
            value = _KNOWLEDGE_SIGNATURES[key]
            _KNOWLEDGE_SIGNATURES.move_to_end(key)
            if knowledge_authority_clock(root) == before:
                return value
        value = _knowledge_signature_uncached(root)
        if knowledge_authority_clock(root) == before:
            _KNOWLEDGE_SIGNATURES[key] = value
            while len(_KNOWLEDGE_SIGNATURES) > 8:
                _KNOWLEDGE_SIGNATURES.popitem(last=False)
            return value
        raise RuntimeError("knowledge_inputs_changed_retry_required")


def _knowledge_signature_uncached(root):
    """Fingerprint authority inputs, excluding retrieval/audit output writes.

    No corpus expansion, retrieval or review is performed. Only digests leave
    the public stores; full source text is never saved in private advice.
    """
    tables = {
        "sources.sqlite3": ("source", "version", "span", "source_review", "source_version_clearance",
                            "scientific_notice", "parse_supersession", "index_release", "retrieval_unit_domain_review"),
        "theories.sqlite3": ("theory", "theory_lifecycle", "theory_release", "source_claim",
                             "application_rule", "core_lifecycle", "core_release",
                             "knowledge_domain_assignment", "knowledge_evidence_edge"),
    }
    digest = hashlib.sha256()
    for filename, names in tables.items():
        path = Path(root) / filename
        digest.update(filename.encode())
        if not path.is_file():
            digest.update(b"missing")
            continue
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            present = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for name in names:
                if name in present:
                    digest.update(name.encode())
                    for row in conn.execute(f'SELECT * FROM "{name}" ORDER BY rowid'):
                        digest.update(json.dumps(row, ensure_ascii=False, default=str).encode())
        finally:
            conn.close()
    return digest.hexdigest()


@atomic_write
def save_equipment_loads(repo, instance_id, loads, *, load_unit=None):
    """Persist a user's actual settings for this physical condition, not a rule."""
    svc = TrainingService(repo)
    instance = svc.get_session_exercise(instance_id)
    if not isinstance(loads, list) or any(isinstance(v, bool) for v in loads):
        raise ValueError("器械档位须为非负有限数字列表")
    values = [numeric(v, "器械档位") for v in loads]
    if any(v is None or v < 0 for v in values):
        raise ValueError("器械档位须为非负有限数字列表")
    if load_unit not in {None, "kg", "lb", "level", "stack_level"}:
        raise ValueError("器械档位单位须为 kg/lb/level/stack_level 或未知")
    condition = canonical_hash(instance["condition"])
    payload = {"available_loads": sorted(set(values)), "load_unit": load_unit,
               "load_basis": instance["condition"].get("load_basis"),
               "condition": instance["condition"], "provenance": "user_confirmed_equipment_settings"}
    previous = _latest_setting(repo, instance, svc.user_id, datetime.now(timezone.utc), for_write=True)
    if previous and json.loads(previous["payload_json"]) == payload:
        return payload
    created = datetime.now(timezone.utc).isoformat()
    identity = canonical_hash([condition, payload, created])
    repo.conn.execute("INSERT INTO training_advice_equipment VALUES(?,?,?,?,?)",
        (identity, svc.user_id, condition, json.dumps(payload, ensure_ascii=False), created))
    return payload


def _latest_setting(repo, instance, user_id, cutoff, *, for_write=False):
    """Use publication order, retaining declaration time for a shared commit.

    Migrated settings have no commit clock. Their declaration instant and
    stable identity preserve the prior as-of ordering, even after an import
    with inverted physical row order. A writer alone can see its own edits.
    """
    arrival = equipment_setting_publication_time(repo.conn)
    rows = repo.conn.execute(
        f"SELECT setting_id,payload_json,created_at,{arrival} AS available_at FROM training_advice_equipment "
        "WHERE user_id=? AND condition_hash=?", (user_id, canonical_hash(instance["condition"])))
    latest = rank = None
    for row in rows:
        pending = row["available_at"] is None
        if pending and not for_write:
            continue
        if pending and not repo.conn.execute(
            "SELECT 1 FROM equipment_setting_publication JOIN fact_publication USING(sequence) "
            "WHERE setting_id=? AND sealed=0", (row["setting_id"],)).fetchone():
            raise ValueError("equipment_setting_publication_missing")
        declared = instant(row["created_at"])
        visible = declared if pending else instant(row["available_at"])
        if not pending and visible > cutoff:
            continue
        key = (pending, visible, declared, row["setting_id"])
        if rank is None or key > rank:
            rank, latest = key, row
    return latest


def equipment_loads(repo, instance, *, cutoff_time=None):
    cutoff = instant(cutoff_time) if cutoff_time else datetime.now(timezone.utc)
    row = _latest_setting(repo, instance, "local", cutoff)
    if row:
        return json.loads(row["payload_json"])
    identity = instance["condition"].get("equipment_instance_id")
    if cutoff_time:
        equipment, _ = _equipment_record(repo, identity, "local", instant(cutoff_time))
    else:
        equipment = TrainingService(repo).get_equipment(identity) if identity else {}
    config = equipment.get("configuration", {})
    known = config.get("step_basis") == instance["condition"].get("load_basis") and bool(config.get("step_source"))
    return {"available_loads": config.get("available_loads", []) if known else [],
            "load_unit": config.get("step_unit") if known else None,
            "provenance": config.get("step_source") if known else None, "equipment_id": identity,
            "load_basis": instance["condition"].get("load_basis")}


def equipment_settings_signature(repo, user_id="local"):
    """The confirmed step inventory has its own receipts, outside data_version."""
    ensure_publications_ready(repo.conn)
    return canonical_hash([tuple(row) for row in repo.conn.execute(
        "SELECT setting_id,condition_hash,payload_json,created_at FROM training_advice_equipment "
        "WHERE user_id=? ORDER BY rowid", (user_id,))])


def _equipment_record(repo, identity, user_id, cutoff):
    arrival = equipment_publication_time(repo.conn)
    row = repo.conn.execute(
        f"SELECT *,{arrival} AS available_at FROM equipment_instance WHERE user_id=? AND id=?",
        (user_id, identity)).fetchone()
    if not row or not row["available_at"] or instant(row["available_at"]) > cutoff:
        return {}, None
    equipment = dict(row)
    equipment["configuration"] = json.loads(equipment.pop("configuration_json"))
    available_at = equipment.pop("available_at")
    return equipment, available_at


def _equipment_as_of(repo, instance, cutoff, user_id):
    condition = instance["condition"]
    identity = condition.get("equipment_instance_id")
    equipment, available_at = _equipment_record(repo, identity, user_id, cutoff)
    settings = {"available_loads": [], "load_unit": None, "provenance": None, "equipment_id": identity,
                "load_basis": condition.get("load_basis"), "equipment": equipment or None, "availability_receipt": None}
    if not equipment:
        return settings
    config = equipment["configuration"]
    latest = _latest_setting(repo, instance, user_id, cutoff)
    if latest:
        return {**settings, **json.loads(latest["payload_json"]),
                "availability_receipt": {"setting_id": latest["setting_id"], "available_at": latest["available_at"]}}
    if config.get("step_basis") == condition.get("load_basis") and config.get("step_source"):
        settings.update(available_loads=config.get("available_loads", []), load_unit=config.get("step_unit"),
                        provenance=config["step_source"],
                        availability_receipt={"equipment_id": identity, "available_at": available_at})
    return settings


def prepare_action_review(repo, *, cutoff_time, knowledge_root=".local/knowledge", timezone_name="Asia/Shanghai",
                          baseline_days=28, user_id="local", knowledge_signature_override=_READ_KNOWLEDGE_SIGNATURE,
                          review_baselines=False):
    """Read one cutoff-visible body, profile and training fact set per request."""
    from healthzip.training.daily_decisions import (
        latest_symptom_reports,
        session_state_observations,
    )
    from healthzip.training.daily_history import session_review_history_facts
    from healthzip.training.state_scope import visible_answers
    from healthzip.workflows.longitudinal import body_context

    cutoff_time = instant(cutoff_time).isoformat()
    svc = TrainingService(repo, user_id=user_id, initialize=False)
    knowledge = None if knowledge_signature_override is _READ_KNOWLEDGE_SIGNATURE else knowledge_signature_override
    knowledge_reason = None
    paths = [Path(knowledge_root) / name for name in ("sources.sqlite3", "theories.sqlite3")]
    if not all(path.is_file() for path in paths):
        knowledge_reason = "local_knowledge_store_missing"
    elif knowledge_signature_override is _READ_KNOWLEDGE_SIGNATURE:
        try:
            knowledge = knowledge_signature(knowledge_root)
        except (OSError, sqlite3.Error, RuntimeError):
            knowledge_reason = "knowledge_authority_unavailable"
    elif knowledge is None:
        knowledge_reason = "knowledge_authority_unavailable"
    answers = visible_answers(repo, cutoff_time)
    symptom_reports = latest_symptom_reports(answers)
    body = body_context(repo, cutoff_time, {"mode": "prospective", "timezone": timezone_name,
                                           "baseline_days": baseline_days, "review_baselines": review_baselines})
    return {**session_review_history_facts(svc, cutoff_time=cutoff_time),
            "cutoff_time": cutoff_time, "timezone": timezone_name, "user_id": user_id,
            "body": body, "symptom_reports": symptom_reports, "knowledge_root": knowledge_root,
            "state_observations": session_state_observations(body, cutoff_time, timezone_name, sources=answers),
            "knowledge_reason": knowledge_reason, "knowledge_signature": knowledge,
            "profile": profile(repo, user_id, cutoff_time=cutoff_time)}


def _action_review_authorities(prepared, context, settings, refusals):
    reason = prepared["knowledge_reason"] or next(iter(refusals), None)
    if not reason:
        from healthzip.knowledge import KnowledgeWorkbench

        try:
            workbench = KnowledgeWorkbench(prepared["knowledge_root"], readonly=True)
            try:
                return {strategy: workbench.reviewed_principles(
                    "progression", {**context, "strategy": strategy, "available_loads": settings["available_loads"]},
                    cutoff_time=prepared["cutoff_time"],
                ) for strategy in STRATEGIES}
            finally:
                workbench.close()
        except (OSError, sqlite3.Error, ValueError, KeyError):
            reason = "knowledge_authority_unavailable"
    return {strategy: {"principles": [], "excluded": [{"reason": reason}],
                       "source_release": None, "review_snapshot_sha256": None}
            for strategy in STRATEGIES}


def _daily_groups(advice, history, settings, authorities, *, work_only=False, conflicted_targets=()):
    from healthzip.training.daily_decisions import account_for_attempts, option
    from healthzip.training.option_scope import bind_confirmations

    instance = advice["instance"]
    current = [row for row in advice["context"]["current_session_observations"]
               if row.get("session_id") == instance["session_id"]]
    account_for_attempts(advice["context"]["local_applicability"], history, advice["context"]["timezone"], current,
                         instances=advice["session"]["exercises"])
    remaining = {s["set_uuid"] for s in instance["sets"] if s.get("completion_state") == "draft"
                 and not s.get("deleted_at") and not s.get("started_at") and not s.get("ended_at")
                 and (not work_only or s.get("set_type") == "work")
                 and s["set_uuid"] not in conflicted_targets
                 and advice["session"].get("session_status") in {"draft", "in_progress", "paused"}}
    groups = [{"set_uuid": selected["set_uuid"], "original_target": selected,
             "options": [option(record, history, selected["target"], settings["available_loads"], strategy,
                          authorities.get(strategy, {"principles": [], "excluded": [{"reason": "local_knowledge_store_missing"}]}),
                          advice["context"], target_set_uuid=selected["set_uuid"])
                         for record in history["records"] or [None] for strategy in STRATEGIES]}
            for selected in advice["effective_targets"]["sets"] if selected["set_uuid"] in remaining]
    bind_confirmations(groups, instance, advice["session"], history, advice["context"]["local_applicability"], settings)
    return groups


def evaluate_action_review(repo, session, instance, *, prepared, goals=None):
    """Evaluate daily options without consulting or creating single-action issuance."""
    from healthzip.science.semantics import analysis_task
    from healthzip.training.daily_decisions import (
        decisions,
        session_applicability,
        session_review_conflicted_targets,
        session_review_observations,
    )
    from healthzip.training.daily_history import select_session_review_history
    from healthzip.training.state_scope import action_scopes

    cutoff_time = prepared["cutoff_time"]
    effective = TrainingService.targets_from_instance(instance, session=session)
    history = select_session_review_history(instance, prepared, peers=session["exercises"])
    settings = _equipment_as_of(repo, instance, instant(cutoff_time), prepared["user_id"])
    task = analysis_task({**instance["condition"], "set_number": None})
    domain = (goals or {}).get("outcome_selection") if goals is not None else effective["targets"].get("outcome_selection")
    goal_status = (goals or {}).get("outcome_status", "selected" if domain else "unspecified")
    personal = prepared["profile"]
    local_rows = prepared["history_by_exercise"].get(instance["catalog_id"], [])
    observed = session_review_observations(local_rows, session["id"])
    conflicted_targets = session_review_conflicted_targets(local_rows, session["id"])
    historical_ids = {row["set_uuid"] for row in history["records"]}
    observed.extend(row for row in history["restriction_records"] if row["set_uuid"] not in historical_ids)
    context = {**personal["fields"], **instance["condition"], "as_of": cutoff_time,
               "timezone": prepared["timezone"], "task_id": task["task_id"], "protocol": task["protocol"],
               "outcome_selection": domain, "training_goal": "strength" if (domain or {}).get("domain_id") == "maximal_strength" else None,
               "profile_revision": personal["revision"], "profile_provenance": personal["provenance"],
               "generation_origin": "automatic_training", "user_choice": None,
               "body_context": prepared["body"], "body_observations": prepared["symptom_reports"],
               "body_action_scopes": action_scopes(repo, instance, goals, cutoff_time, prepared["knowledge_root"],
                                                   user_id=prepared["user_id"]),
               "equipment_load_unit": settings["load_unit"], "current_session_observations": observed}
    context["local_applicability"] = session_applicability(
        prepared["state_observations"], prepared["symptom_reports"], context["body_action_scopes"],
        binding=action_binding(repo, instance, cutoff_time=cutoff_time),
        action_side=instance["condition"].get("side"), instance_id=instance["id"], session_id=instance["session_id"])
    refusals = []
    if goal_status != "selected":
        refusals.append("session_outcome_" + goal_status)
    elif refusal := progression_domain_refusal(context, as_of=cutoff_time):
        refusals.append(refusal)
    if history["status"] != "history_available":
        refusals.append("no_comparable_completed_work_history")
    if not settings["available_loads"] or not settings["load_unit"]:
        refusals.append("confirmed_equipment_steps_required")
    if prepared["knowledge_reason"]:
        refusals.append(prepared["knowledge_reason"])
    context["session_review_refusals"] = refusals
    authority = _action_review_authorities(prepared, context, settings, refusals)
    groups = _daily_groups({"session": session, "instance": instance, "context": context,
                            "effective_targets": effective}, history, settings, authority, work_only=True,
                           conflicted_targets=conflicted_targets)
    # Rule evidence is attached to each applicable option. The strategy
    # receipt also retains the current authority version and refusal reasons.
    authority_receipts = {strategy: {k: result.get(k) for k in (
        "source_release", "review_snapshot_sha256", "excluded",
    )} for strategy, result in authority.items()}
    result = {"version": SESSION_ACTION_VERSION, "cutoff_time": cutoff_time, "session_id": session["id"],
              "session_exercise_id": instance["id"], "catalog_id": instance["catalog_id"],
              "definition_version": instance["definition_version"], "condition": instance["condition"],
              "task_id": task["task_id"], "protocol": task["protocol"], "target_version": effective["revision"],
              "history": history, "daily_history": history, "effective_targets": effective, "groups": groups,
              "daily_decisions": decisions(history, groups), "settings": settings, "rule_authority": authority_receipts,
              "reason_codes": refusals, "knowledge_signature": prepared["knowledge_signature"],
              "local_applicability": context["local_applicability"],
              "scope": "single_optional_draft_target_set_user_confirmation_required"}
    return {**result, "action_signature": canonical_hash(result)}


def _session_state(session, *, persisted=False):
    state = {k: session.get(k) for k in ("id", "session_uuid", "revision", "session_status",
        "deleted_at", "started_at", "ended_at", "available_at")}
    if persisted and "recorded_available_at" in session:
        state["available_at"] = session["recorded_available_at"]
    return state


def _instance_state(instance):
    # Only authoritative training fields, shared by live and event-replayed rows.
    return {**{k: instance.get(k) for k in ("id", "session_id", "revision", "condition", "planned",
        "catalog_id", "definition_version", "deleted_at", "replaced_by_instance_id")},
        "sets": [{k: s.get(k) for k in ("set_uuid", "revision", "completion_state", "deleted_at",
            "started_at", "ended_at", "planned", "reference_set", "reference_declared_at",
            "reference_selection")} for s in instance["sets"]]}


def _recent_related_training(svc, instance, cutoff, window_days):
    """Recent region facts are background, never a cross-exercise load basis."""
    regions = set(instance["exercise"].get("display_regions") or [])
    catalog = {r["exercise_id"]: r for r in svc.search_exercises()}
    start = (instant(cutoff) - timedelta(days=window_days)).isoformat()
    rows = svc.history_as_of(cutoff_time=cutoff, window_start=start, window_end=cutoff,
                            include_incomplete=True)
    result = []
    for row in rows:
        exercise = catalog.get(row.get("catalog_id", row.get("exercise_id")), {})
        if row.get("session_id") == instance["session_id"]:
            continue
        if not regions.intersection(exercise.get("display_regions") or []):
            continue
        if row.get("completion_state") not in {"completed", "aborted", "failed", "in_progress"}:
            continue
        result.append({"session_id": row["session_id"], "occurred_at": row.get("ended_at") or row.get("started_at"),
            "exercise_name": exercise.get("name") or row.get("exercise_name"), "record": row,
            "purpose": "recent_same_region_context_no_load_conversion"})
    return result


def _validate_freeze(repo, svc, advice, revision, context_id, settings, knowledge_root, knowledge):
    instance = svc.get_session_exercise(advice["instance"]["id"])
    session = svc.get_session(instance["session_id"])
    context = advice["context"]
    if (input_version(repo, context_id) != revision
            or _instance_state(instance) != _instance_state(advice["instance"])
            or _session_state(session) != _session_state(advice["session"], persisted=True)
            or session.get("session_status") not in {"draft", "in_progress", "paused"}
            or session.get("deleted_at") or instance.get("deleted_at") or instance.get("replaced_by_instance_id")
            or equipment_loads(repo, instance) != settings
            or progression_domain_refusal(context, as_of=context["as_of"])
            != progression_domain_refusal(context, as_of=datetime.now(timezone.utc).isoformat())
            or knowledge_signature(knowledge_root) != knowledge):
        raise ValueError("concurrent_current_advice_inputs_changed_retry_required")


def _saved_advice(repo, instance_id, signature):
    arrival = current_advice_publication_time(repo.conn)
    row = repo.conn.execute(
        f"SELECT payload_json,{arrival} AS available_at FROM current_training_advice WHERE user_id='local' "
        "AND session_exercise_id=? AND input_hash=?", (instance_id, signature)).fetchone()
    if row and row["available_at"] is None:
        raise ValueError("current_advice_publication_missing")
    return json.loads(row["payload_json"]) if row else None


def current_advice(repo, instance_id, *, context_id=None, window_days=30, baseline_days=28,
                   timezone_name="Asia/Shanghai", knowledge_root=".local/knowledge", source_report_id=None,
                   workbench_before_start=False):
    """Generate once per relevant input version; cached rerenders do no retrieval."""
    if repo.conn.in_transaction:
        raise ValueError("save_pending_edits_before_current_advice")
    svc = TrainingService(repo)
    revision = input_version(repo, context_id)
    cutoff = datetime.now(timezone.utc).isoformat()
    # This lookup supplies only the immutable parent identity. All business
    # fields below come from the single cutoff-visible AdviceContext instance.
    identity = svc.get_session_exercise(instance_id)
    if workbench_before_start:
        from .session_review import require_review_open

        require_review_open(svc, identity["session_id"])
    visible_session = svc.session_as_of(identity["session_id"], cutoff_time=cutoff, include_deleted=True)
    if visible_session.get("deleted_at") or visible_session.get("session_status") not in {"draft", "in_progress", "paused"}:
        raise ValueError("current_training_session_ended:" + str(visible_session.get("session_status")))
    advice = build_advice_context(repo, identity["session_id"], instance_id, None, [], None,
        cutoff_time=cutoff, timezone_name=timezone_name, generation_origin="automatic_training")
    instance = advice["instance"]
    if instance.get("deleted_at") or instance.get("replaced_by_instance_id"):
        raise ValueError("selected_training_instance_unavailable")
    source_report_mapping = None
    if source_report_id:
        from healthzip.workflows import load_run
        source = load_run(repo, source_report_id)
        selected_task = source.get("task_selection") or {}
        # A report is navigation, not a research input or an action authority.
        # Preserve its strict task ID while checking the actual condition; set
        # position cannot create a reference prerequisite for ordinary records.
        if (selected_task.get("exercise_id") != instance["catalog_id"]
                or not selected_task.get("condition_key")
                or selected_task["condition_key"] != instance["condition"].get("condition_key")):
            raise ValueError("source_report_task_mismatch")
        source_report_mapping = {"version": "daily-report-navigation-1.0.0",
            "purpose": "same_condition_navigation_only_no_research_or_numeric_permission_transfer",
            "source_task_id": selected_task.get("task_id"), "source_condition_key": selected_task["condition_key"],
            "current_condition_key": instance["condition"]["condition_key"]}
    from healthzip.science.semantics import analysis_task
    from healthzip.training.daily_history import select_daily_history
    history = select_daily_history(svc, instance, cutoff_time=cutoff)
    # Daily matching never borrows a historical reference's strict task identity.
    task = analysis_task({**instance["condition"], "set_number": None})
    advice["records"] = history["records"]
    advice["context"].update(task_id=task["task_id"], protocol=task["protocol"],
        outcome_series_id=None, baseline_record_ids=[r["set_uuid"] for r in history["records"]],
        history_purpose="daily_latest_session", history_match_version=history["match_version"])
    current_observations = {r["set_uuid"]: r for r in advice["context"]["current_session_observations"]}
    from healthzip.training.daily_decisions import session_review_observations

    session_started_records = []
    visible = svc.history_as_of(cutoff_time=cutoff, include_incomplete=True)
    for observed in session_review_observations(visible, instance["session_id"]):
        if (observed.get("session_id") == instance["session_id"]
                and (observed.get("completion_state") in {"completed", "aborted", "failed", "in_progress"}
                     or observed.get("started_at") or observed.get("ended_at"))):
            session_started_records.append({k: observed.get(k) for k in (
                "set_uuid", "session_exercise_id", "started_at", "ended_at", "completion_state")})
        if (observed.get("catalog_id") or observed.get("exercise_id")) == instance["catalog_id"]:
            current_observations[observed["set_uuid"]] = observed
    advice["context"]["current_session_observations"] = list(current_observations.values())
    advice["context"]["current_session_record_ids"] = list(current_observations)
    settings = equipment_loads(repo, instance, cutoff_time=cutoff)
    records, _ = snapshot(repo, cutoff, window_start=(instant(cutoff)-timedelta(days=baseline_days)).isoformat(),
        window_end=cutoff, canonical_types=["sleep_stage", "resting_heart_rate_bpm", "hrv_sdnn_ms", "body_mass_kg"])
    background = [r for r in records if r.get("record_kind") != "strength_set"]
    from healthzip.training.daily_decisions import latest_symptom_reports
    from healthzip.training.state_scope import visible_answers
    # Categorical symptom state has no product-defined expiry. Its latest
    # dated reports are independent of metric/display lookback windows.
    answers = visible_answers(repo, cutoff)
    symptom_reports = latest_symptom_reports(answers)
    from healthzip.training.ontology import resolve_review_goals
    from healthzip.training.state_scope import action_scopes

    selected = resolve_review_goals(advice["session"], instance, {}, cutoff_time=cutoff)
    scopes = action_scopes(repo, instance, selected, cutoff, knowledge_root)
    recent_training = _recent_related_training(svc, instance, cutoff, window_days)
    knowledge = knowledge_signature(knowledge_root)
    # Relative age and cutoff are presentation facts, not a new observation.
    history_dependency = {**history, "latest_session": {k: v for k, v in (history.get("latest_session") or {}).items()
        if k != "days_since"}, "selection": {k: v for k, v in history.get("selection", {}).items() if k != "cutoff_time"}}
    history_dependency.pop("selection_hash", None)
    current_context = {k: v for k, v in advice["context"].items()
                       if k in {"profile_revision", "profile_provenance", "task_id", "protocol", "current_session_observations"}}
    goals = {field: advice["context"][field] for field in OUTCOME_PLAN_FIELDS if field in advice["context"]}
    if "outcome_selection" in goals:
        goals["outcome_progression_refusal"] = progression_domain_refusal(goals, as_of=cutoff)
    current_context.update(goals)
    signature = canonical_hash({"version": VERSION, "instance": instance, "session": _session_state(advice["session"]), "history": history_dependency,
        "body": background, "symptom_reports": symptom_reports, "action_scopes": scopes,
        "recent_training": recent_training, "context": current_context,
        "session_started_records": session_started_records, "settings": settings, "context_id": context_id,
        "context_revision": {k: v for k, v in revision.items() if k.startswith("context")},
        "window_days": window_days, "baseline_days": baseline_days, "timezone": timezone_name,
        # Rolling body windows are recomputed at their actual cutoff whenever
        # observations exist; record IDs alone cannot validate moving windows.
        "body_window_cutoff": cutoff if background else None,
        "date": instant(cutoff).astimezone(ZoneInfo(timezone_name)).date().isoformat(), "knowledge": knowledge})
    saved = _saved_advice(repo, instance_id, signature)
    if saved:
        with repo.transaction(immediate=True):
            if workbench_before_start:
                require_review_open(svc, identity["session_id"])
            _validate_freeze(repo, svc, advice, revision, context_id, settings, knowledge_root, knowledge)
            _link_report(repo, saved["advice_id"], source_report_id)
        return saved
    review = run_workflow(repo, WorkflowRequest("W1", cutoff_time=cutoff, timezone=timezone_name,
        window_days=window_days, baseline_days=baseline_days, session_id=instance["session_id"],
        session_exercise_id=instance_id, context_id=context_id, context_policy="preserve_facts"), knowledge_root=knowledge_root)
    if review["knowledge"]["status"] == "service_failure":
        raise RuntimeError("资料服务暂未完成，建议等待重新计算")
    advice["context"].update(body_context=review["supplements"].get("current_body_context"),
                             recent_related_training=recent_training,
                             body_observations=symptom_reports, equipment_load_unit=settings.get("load_unit"),
                             body_action_scopes=scopes)
    from healthzip.training.daily_decisions import session_applicability, session_state_observations

    advice["context"]["local_applicability"] = session_applicability(
        session_state_observations(advice["context"]["body_context"], cutoff, timezone_name, sources=answers),
        binding=action_binding(repo, instance, cutoff_time=cutoff),
        symptoms=symptom_reports, action_scopes=scopes, action_side=instance["condition"].get("side"),
        instance_id=instance["id"], session_id=instance["session_id"])
    # A historical report is a navigation reference only. Its cutoff, selected
    # declaration and comparison windows never replace this current request.
    from healthzip.knowledge import KnowledgeWorkbench
    authorities = {}
    if all((Path(knowledge_root)/n).is_file() for n in ("sources.sqlite3", "theories.sqlite3")):
        workbench = KnowledgeWorkbench(knowledge_root)
        try:
            for strategy in STRATEGIES:
                authorities[strategy] = workbench.reviewed_principles("progression", {**advice["context"],
                    "strategy": strategy, "available_loads": settings["available_loads"]})
        finally:
            workbench.close()
    from healthzip.training.daily_decisions import decisions
    groups = _daily_groups(advice, history, settings, authorities)
    # Same-catalog observations above intentionally retain symptom and conflict
    # restrictions. They are not the selected instance's completed performance.
    started_records = [row for row in advice["context"]["current_session_observations"]
        if row.get("session_id") == instance["session_id"]
        and row.get("session_exercise_id") == instance_id and not row.get("deleted_at")
        and (row.get("started_at") or row.get("ended_at")
             or row.get("completion_state") in {"in_progress", "completed", "aborted", "failed"})]
    from healthzip.training.daily_decisions import observation
    observation_scope = {"selected_instance_id": instance_id,
        "selected_instance_record_ids": [row["set_uuid"] for row in started_records],
        "session_started_record_ids": [row["set_uuid"] for row in session_started_records],
        "same_action_restriction_record_ids": list(current_observations),
        "unassigned_same_action_record_ids": [row["set_uuid"] for row in current_observations.values()
            if not row.get("session_exercise_id")],
        "same_action_use": "symptom_quality_conflict_checks_only_not_selected_instance_performance",
        "selection_basis": "stable_session_instance_and_group_identity_as_of_issue"}
    unknown_instance = bool(observation_scope["unassigned_same_action_record_ids"])
    payload = {"advice_id": canonical_hash([instance_id, signature]), "version": VERSION, "created_at": cutoff,
        "issued_at": cutoff,
        "issuance_phase": "in_training_update" if session_started_records else "before_first_recorded_set",
        "selected_exercise_phase": ("in_training_update" if started_records else
            "unknown_instance_assignment" if unknown_instance else "before_first_recorded_set"),
        "issuance_started_record_ids": [row["set_uuid"] for row in started_records],
        "issuance_session_started_record_ids": [row["set_uuid"] for row in session_started_records],
        "selected_instance_observations": [observation(row) for row in started_records],
        "observation_scope": observation_scope,
        "issuance_context_text": (
            f"本场训练已开始；当前这次{instance['exercise']['name']}尚无可确认的已开始组，部分同动作记录的实例归属未知。"
            if unknown_instance and not started_records else
            f"本场训练已开始，当前这次{instance['exercise']['name']}的首组尚未开始。"
            if session_started_records and not started_records else
            "本场训练和所选动作均已有开始记录。" if started_records else "本场尚无已开始的组记录。"),
        "generation_origin": "automatic_training", "user_choice": None, "input_hash": signature,
        "session_id": instance["session_id"], "session_uuid": advice["session"]["session_uuid"],
        "session_exercise_id": instance_id, "task_id": advice["context"]["task_id"], "condition": instance["condition"],
        "exercise_name": instance["exercise"]["name"], "target_version": advice["effective_targets"]["revision"],
        "original_plan": instance.get("planned"), "effective_targets": advice["effective_targets"],
        "groups": groups, "scope": "listed_draft_set_uuids_only_until_next_version_before_set_start",
        "reference_record": None, "reference_exclusions": [],
        "daily_history": history, "daily_decisions": decisions(history, groups),
        "recent_training": recent_training,
        "review_run_id": review["run_id"], "body": review["supplements"].get("current_body_context"),
        "dated_symptom_observations": symptom_reports, "local_applicability": advice["context"]["local_applicability"],
        "source_report_id": source_report_id, "source_report_mapping": source_report_mapping,
        "settings": settings, "knowledge_signature": knowledge,
        **goals,
        "unknown": [] if groups else ["尚无未开始的目标组；仍可自由记录，事实展示不要求模板或计划。"]}
    payload["daily_decisions"].update(body_context=payload["body"], recent_related_training=recent_training,
        current_targets=advice["effective_targets"], body_action_policy="facts_and_rule_applicability_only_no_state_to_load_mapping")
    with repo.transaction(immediate=True):
        if workbench_before_start:
            require_review_open(svc, identity["session_id"])
        _validate_freeze(repo, svc, advice, revision, context_id, settings, knowledge_root, knowledge)
        repo.conn.execute("INSERT OR IGNORE INTO current_training_advice VALUES(?,?,?,?,?,?)",
            (payload["advice_id"], "local", instance_id, signature, cutoff, json.dumps(payload, ensure_ascii=False)))
        # Link the actual winning row in this same commit.
        winner = repo.one("SELECT advice_id FROM current_training_advice WHERE user_id='local' "
                          "AND session_exercise_id=? AND input_hash=?", (instance_id, signature))
        if winner is None:
            raise ValueError("current_advice_receipt_missing")
        _link_report(repo, winner["advice_id"], source_report_id)
    saved = _saved_advice(repo, instance_id, signature)
    if saved is None:
        raise ValueError("current_advice_receipt_missing")
    return saved


def _advice_versions(repo, instance_id, cutoff_time, *, include_payload=False):
    """Immutable advice and its actual publication are distinct clocks.

    Cached and fresh comparisons both recheck the same visibility predicate.
    The original issue timestamp still determines ties among eligible versions.
    """
    arrival = current_advice_publication_time(repo.conn)
    cutoff = instant(cutoff_time) if cutoff_time else datetime.now(timezone.utc)
    payload = ",payload_json" if include_payload else ""
    rows = repo.conn.execute(
        f"SELECT advice_id,created_at,{arrival} AS available_at{payload} FROM current_training_advice "
        "WHERE user_id='local' AND session_exercise_id=? ORDER BY created_at,advice_id", (instance_id,))
    stamps, versions = [], []
    for row in rows:
        if not row["available_at"] or instant(row["available_at"]) > cutoff:
            continue
        stamps.append((row["advice_id"], row["available_at"]))
        if include_payload:
            item = json.loads(row["payload_json"])
            if (item["advice_id"], item["created_at"]) != (row["advice_id"], row["created_at"]):
                raise ValueError("current_advice_receipt_mismatch")
            versions.append({**item, "available_at": row["available_at"]})
    return stamps, versions


def objective_comparison(repo, instance_id, *, cutoff_time=None):
    """Read current actual revisions and freeze a deterministic objective view.

    Explicit scope + the latest pre-start version establish temporal linkage.
    Missing timestamps or tied versions retain ambiguity. No matching by load,
    repetitions, exercise name or success, and no feedback writes.
    """
    svc = TrainingService(repo)
    revision = input_version(repo, None)
    if cutoff_time:
        # Only use today's scoped parent key to locate the immutable replay.
        # Current sets/catalog/conditions are not inputs to a historical view.
        parent = repo.conn.execute(
            "SELECT session_id FROM training_session_exercise WHERE id=? AND user_id=?",
            (instance_id, svc.user_id)).fetchone()
        if parent is None:
            raise TrainingError("找不到此训练动作")
        session = svc.session_as_of(parent[0], cutoff_time=cutoff_time, include_deleted=True)
        instance = next((i for i in session["exercises"] if i["id"] == instance_id), None)
        if instance is None:
            raise ValueError("training_instance_not_visible_at_report_cutoff")
    else:
        instance = svc.get_session_exercise(instance_id)
        session = svc.get_session(instance["session_id"])
    stamps, versions = _advice_versions(repo, instance_id, cutoff_time, include_payload=True)
    session_state = _session_state(session)
    signature = canonical_hash([VERSION, cutoff_time, instance, session_state, stamps])

    def verify_inputs():
        if revision != input_version(repo, None) or _advice_versions(repo, instance_id, cutoff_time)[0] != stamps:
            raise ValueError("concurrent_objective_comparison_retry_required")

    previous = repo.conn.execute("SELECT payload_json FROM training_objective_comparison WHERE user_id='local' "
        "AND session_exercise_id=? AND input_hash=?", (instance_id, signature)).fetchone()
    if previous:
        verify_inputs()
        return json.loads(previous[0])
    rows = []
    for actual in instance["sets"]:
        matches = [v for v in versions if any(g["set_uuid"] == actual["set_uuid"] for g in v["groups"])
                   and v["condition"] == instance["condition"] and v["session_id"] == instance["session_id"]]
        begun = actual.get("started_at")
        visible = [v for v in matches if begun and instant(v["available_at"]) <= instant(begun)]
        if visible:
            last = max(instant(v["created_at"]) for v in visible)
            visible = [v for v in visible if instant(v["created_at"]) == last]
        valid = not actual.get("deleted_at") and not instance.get("deleted_at") and not session.get("deleted_at")
        observed = valid and actual.get("completion_state") in {"completed", "aborted", "in_progress"}
        status = "record_removed" if not valid else "no_actual_record" if not observed else (
            "linked_objectively" if len(visible) == 1 else "ambiguous" if visible or (matches and not begun) else "no_prior_applicable_advice")
        selected = visible[0] if status == "linked_objectively" else None
        group = next(g for g in selected["groups"] if g["set_uuid"] == actual["set_uuid"]) if selected else None
        rows.append({"set_uuid": actual["set_uuid"], "actual_revision": actual["revision"], "status": status,
            "exclusion_reason": "parent_session_deleted" if session.get("deleted_at") else "record_deleted" if not valid else None,
            "actual": {k: actual.get(k) for k in ("started_at", "ended_at", "completion_state", "load_value", "load_unit",
                        "reps", "rir", "quality_status", "stop_reason", "deleted_at")},
            "advice_id": selected["advice_id"] if selected else None,
            "possible_advice_ids": [v["advice_id"] for v in visible or matches] if status == "ambiguous" else [],
            "frozen_group": group, "intent": "unknown_not_inferred"})
    result = {"comparison_id": canonical_hash([instance_id, signature]), "version": VERSION,
        "session_exercise_id": instance_id, "session_id": instance["session_id"],
        "session_state": session_state,
        "created_at": datetime.now(timezone.utc).isoformat(), "rows": rows,
        "cutoff_time": cutoff_time,
        "identity": "objective_records_not_adoption_execution_failure_or_causal_effect"}
    cut = cutoff_time or result["created_at"]
    start = session["started_at"]
    source, inherited = snapshot(repo, cut, window_start=start, window_end=cut, include_sources=False,
                                 training_session_ids=(instance["session_id"],))
    actuals = [r for r in source if r.get("session_exercise_id") == instance_id]
    actual_by_uuid = {r["set_uuid"]: r for r in reversed(actuals)}
    version_by_id = {v["advice_id"]: v for v in reversed(versions)}
    for row in result["rows"]:
        chosen = version_by_id.get(row["advice_id"], {})
        reference = chosen.get("reference_record")
        actual = actual_by_uuid.get(row["set_uuid"])
        row["reference_comparison"] = {}
        row["daily_comparisons"] = []
        if chosen.get("daily_history") and actual and row["status"] == "linked_objectively":
            from healthzip.training.daily_decisions import observation
            from healthzip.training.daily_history import daily_comparability
            previous = chosen["daily_history"]["records"]
            for recorded in previous:
                comparison = daily_comparability(recorded, actual)
                limits = list(comparison["reason_codes"])
                metrics = {}
                if len(previous) != 1:
                    limits.append("multiple_historical_sets_no_unique_pairing_all_shown_without_best_match")
                elif comparison["comparable"] and recorded.get("ended_at"):
                    historical = {**recorded, "record_kind": "strength_set",
                        "id": "strength_set:" + recorded["set_uuid"],
                        "event_end": recorded.get("ended_at"), "event_start": recorded.get("started_at")}
                    pair = [historical, actual]
                    metrics = evaluate_subset(("STR-12", "STR-13", "STR-14"), pair, cutoff_time=cut,
                        window_start=min(start, recorded["ended_at"], key=instant), window_end=cut,
                        context={"comparison_pair": pair})
                row["daily_comparisons"].append({"source_set_id": recorded["set_uuid"],
                    "observation": observation(recorded), "actual_set_uuid": row["set_uuid"],
                    "comparability": comparison, "metrics": metrics, "limitations": limits})
        if reference and actual and row["status"] == "linked_objectively":
            pair_start = min(start, reference["ended_at"], key=instant)
            pair = [reference, actual]
            row["reference_comparison"] = evaluate_subset(("STR-12", "STR-13", "STR-14"), pair,
                cutoff_time=cut, window_start=pair_start, window_end=cut, context={"comparison_pair": pair})
    ids = {r.get("set_uuid") for r in actuals}
    context = {**inherited, "plan_snapshot": {"sets": [s for p in inherited.get("session_plans", [])
                for s in p["sets"] if s["id"] in ids]}}
    result["metrics"] = evaluate_subset(("STR-01", "STR-02", "STR-03", "STR-09", "STR-10"), actuals,
        cutoff_time=cut, window_start=start, window_end=cut, context=context)
    with repo.transaction(immediate=True):
        verify_inputs()
        repo.conn.execute("INSERT OR IGNORE INTO training_objective_comparison VALUES(?,?,?,?,?,?)",
            (result["comparison_id"], "local", instance_id, signature, result["created_at"], json.dumps(result, ensure_ascii=False)))
    return result
