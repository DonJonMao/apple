"""Run the optional model at issuance and keep its evidence local and auditable."""
from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock

from healthzip.ai.consent import ConsentGrant
from healthzip.analytics.cache import cached
from healthzip.science.contracts import canonical_hash, instant

VERSION = "muscle-judgment-issuance-3"
_ISSUANCE_LOCK = Lock()
_PENDING_ISSUANCE = {}


@contextmanager
def issuance_guard(repo, request_id):
    key = (repo.path.resolve(), request_id)
    with _ISSUANCE_LOCK:
        entry = _PENDING_ISSUANCE.setdefault(key, [Lock(), 0])
        entry[1] += 1
    try:
        with entry[0]:
            yield
    finally:
        with _ISSUANCE_LOCK:
            entry[1] -= 1
            if not entry[1]:
                del _PENDING_ISSUANCE[key]


@dataclass(frozen=True)
class JudgmentRequest:
    client: object = None
    grant: ConsentGrant | None = None
    _identity: str | None = field(init=False)

    def __post_init__(self):
        owner = self.grant.identity if isinstance(self.grant, ConsentGrant) else None
        identity = canonical_hash([VERSION, self.client.identity, owner, self.allowed()]) if self.client else None
        object.__setattr__(self, "_identity", identity)

    @classmethod
    def configured(cls, grant):
        from healthzip.ai.muscle_judgment import MuscleJudgmentClient

        return cls(MuscleJudgmentClient.from_env(), grant)

    def allowed(self):
        return self.client is not None and isinstance(self.grant, ConsentGrant) and self.grant()

    def identity(self):
        """Only the digest is put in a request or a cache key."""
        return self._identity

    def unavailable_reason(self):
        if self.client is None:
            return "model_unconfigured"
        if not self.allowed():
            return "network_consent_unavailable"
        return "judgment_not_completed"


class _DoNotCache(Exception):
    def __init__(self, result):
        self.result = result


def _goal_domains(attribution):
    return {tuple(item.get(field) for field in ("domain", "goal_revision"))
            for item in attribution.get("declarations", ())
            if item.get("basis") == "declared_training_target" and item.get("domain") not in (None, "unspecified")}


def _eligible_prior(previous, case, comparison_scope):
    if previous.get("status") != "completed" or previous["target_id"] != case["target_id"]:
        return False
    if previous.get("comparison_scope") != comparison_scope or previous.get("outcomes") != case.get("outcomes"):
        return False
    if _goal_domains(previous.get("attribution") or {}) != _goal_domains(case.get("attribution") or {}):
        return False
    prior_scope = previous.get("scope") or {}
    return bool(prior_scope.get("timezone") == case["scope"].get("timezone") and prior_scope.get("cutoff_time") and
                instant(prior_scope["cutoff_time"]) < instant(case["scope"]["cutoff_time"]))


def _prior_judgments(repo, cases, comparison_scope):
    """Inspect only recent small frozen reading objects, never reanalyse a report."""
    from .period_report import REPORT_VERSION, load_report
    from .report_objects import read_muscle_judgment

    by_target = {case["target_id"]: case for case in cases}
    previous = {}

    def newer(entry, kind, identity, load):
        target = entry["target_id"]
        case = by_target.get(target)
        if not case or not _eligible_prior(entry, case, comparison_scope):
            return
        saved = previous.get(target)
        if saved is None or instant(entry["scope"]["cutoff_time"]) > instant(saved[2]["scope"]["cutoff_time"]):
            previous[target] = (kind, identity, load())

    rows = repo.rows("SELECT report_id FROM joint_period_report WHERE user_id='local' "
                     "AND json_extract(payload_json, '$.version') IN (?, ?) ORDER BY rowid DESC LIMIT 12",
                     (REPORT_VERSION, "joint-period-report-4.13.0"))
    for row in rows:
        report = load_report(repo, row["report_id"])
        for entry in report.get("muscle_judgments", []):
            newer(entry, "report", report["report_id"],
                  lambda: read_muscle_judgment(repo, report, entry["target_id"]))
    if any(case["scope"]["kind"] == "pretraining" for case in cases):
        from healthzip.training.session_review import judgment_previews_as_of

        cutoff = max((case["scope"]["cutoff_time"] for case in cases), key=instant)
        for identity, entries in judgment_previews_as_of(repo, cutoff):
            for entry in entries:
                if by_target.get(entry["target_id"], {}).get("scope", {}).get("kind") == "pretraining":
                    newer(entry, "pretraining", identity, lambda: entry)
    return previous


def _scope_for_retrieval(case):
    outcomes = case.get("outcomes") or sorted({point["unit"] for point in case["points"] if point.get("unit")})
    context = {"direct_rir": any(point.get("rir") is not None for point in case["points"]),
               "paired_sleep": any(point.get("sleep") for point in case["points"])}
    return {"questions": case.get("questions", ()), "outcomes": outcomes, "cutoff_time": case["scope"]["cutoff_time"],
            "context": context}


def _withdrawn_originals(repo, missing, prior_cutoff, cutoff):
    if not missing:
        return []
    from json import dumps, loads

    rows = repo.rows(
        "SELECT entity_id,event_id,recorded_at,after_json FROM training_event WHERE user_id='local' "
        "AND entity_type='set' AND status='applied' AND entity_id IN (SELECT value FROM json_each(?)) "
        "AND julianday(recorded_at)>julianday(?) AND julianday(recorded_at)<=julianday(?) "
        "ORDER BY julianday(recorded_at) DESC,rowid DESC", (dumps(sorted(missing)), prior_cutoff, cutoff))
    checked, result = set(), []
    for row in rows:
        identity = row["entity_id"]
        if identity in checked:
            continue
        checked.add(identity)
        current = loads(row["after_json"] or "{}")
        if current and (current.get("deleted_at") or current.get("set_type") != "work"
                        or current.get("completion_state") != "completed"):
            result.append({"set_uuid": identity, "event_id": row["event_id"], "recorded_at": row["recorded_at"],
                           "set_revision": current.get("revision"), "change_kind": "withdrawn"})
    return result


def _changes_since(repo, case, prior):
    originals = prior.get("input_record_refs") or prior.get("personal_refs") or {}
    versions = {row.get("id"): row.get("revision") for row in originals.values() if row.get("id")}
    prior_cutoff = prior["scope"]["cutoff_time"]
    cutoff = instant(prior_cutoff)
    receipts = [row for row in case.get("target_attribution_changes", ()) if instant(row["recorded_at"]) > cutoff]
    incoming = {row["set_uuid"] for row in receipts if row["change_kind"] == "moved_in"}
    changed = []
    for point in case["points"]:
        identity = point["id"]
        if identity in incoming:
            changed.append(identity)
        elif identity in versions:
            if point.get("revision") != versions[identity]:
                changed.append(identity)
        else:
            arrived = point.get("available_at") or point.get("occurred_at")
            if arrived and instant(arrived) > cutoff:
                changed.append(identity)
    missing = set(versions) - {row["id"] for row in case["points"]}
    moved_out = [row for row in receipts if row["change_kind"] == "moved_out" and row["set_uuid"] in missing]
    withdrawn = _withdrawn_originals(repo, missing - {row["set_uuid"] for row in moved_out}, prior_cutoff,
                                     case["scope"]["cutoff_time"])
    return changed, [*moved_out, *withdrawn]


def _keep_local_attribution(entry, case):
    if changes := case.get("target_attribution_changes"):
        return {**entry, "target_attribution_changes": changes}
    return entry


def _unavailable(case, reason):
    from healthzip.ai.muscle_judgment import unavailable_judgment

    return _keep_local_attribution(unavailable_judgment(case, reason), case)


def run_muscle_judgments(repo, cases, *, request, knowledge_root, still_current, context_id=None, selection=None,
                         case_is_current=None):
    """External work stays outside write transactions and uses one browser grant."""
    if not cases:
        return []
    from .observation_followup import bind_observation_followups

    bind_observation_followups(repo, cases, selection=selection, context_id=context_id)
    if request is None or not request.allowed():
        reason = request.unavailable_reason() if request else "model_unconfigured"
        return [_unavailable(case, reason) for case in cases]
    if repo.conn.in_transaction:
        raise RuntimeError("muscle_judgment_requires_read_only_request")

    from healthzip.ai.muscle_judgment import JudgmentBudget

    budget = JudgmentBudget(request.client.timeout_seconds)

    from healthzip.knowledge import KnowledgeWorkbench
    from healthzip.knowledge.muscle_judgment import (
        muscle_judgment_evidence_current,
        retrieve_muscle_judgment,
    )

    if not all((Path(knowledge_root) / name).is_file() for name in ("sources.sqlite3", "theories.sqlite3")):
        return [_unavailable(case, "knowledge_unavailable") for case in cases]
    scope_selection = {key: selection[key] for key in ("sleep_selection", "reference_selection")
                       if selection and selection.get(key)}
    sources = sorted(set((selection or {}).get("source_filter") or ()))
    comparison_scope = canonical_hash([context_id, sources, scope_selection, str(Path(knowledge_root).resolve())])
    previous = _prior_judgments(repo, cases, comparison_scope)
    try:
        with closing(KnowledgeWorkbench(knowledge_root, readonly=True)) as library:
            result = []
            for case in cases:
                cutoff = case["scope"]["cutoff_time"]

                def current():
                    return still_current() and (case_is_current is None or case_is_current(case))

                if not request.allowed():
                    result.append(_unavailable(case, "network_consent_unavailable"))
                    continue
                if not current():
                    result.append(_unavailable(case, "inputs_changed"))
                    continue
                if not case["points"]:
                    result.append(_unavailable(case, "no_personal_observations"))
                    continue
                if budget.remaining() <= 0:
                    result.append(_unavailable(case, "time_budget_exhausted"))
                    continue
                retrieved = retrieve_muscle_judgment(library, **_scope_for_retrieval(case),
                                                     endpoint=request.client.endpoint, commercial=True)
                sources = retrieved.get("sources", [])
                if retrieved.get("status") != "ready" or not sources:
                    result.append(_unavailable(case, retrieved.get("reason") or "no_eligible_source_text"))
                    continue

                def verified():
                    return request.allowed() and current() and muscle_judgment_evidence_current(
                        library, sources, cutoff_time=cutoff, endpoint=request.client.endpoint, commercial=True)

                prior_kind, prior_id, prior = previous.get(case["target_id"], (None, None, {}))
                changed, removed = _changes_since(repo, case, prior) if prior else ([], [])
                comparison = ({"direction": prior["direction"], "confidence": prior.get("confidence"),
                    "kind": (prior.get("scope") or {}).get("kind"),
                    "new_record_ids": changed, "withdrawn_inputs": len(removed)}
                    if prior else None)
                enriched = {**case, "prior": comparison}
                receipts = [{key: value for key, value in entry.items() if key != "text"} for entry in sources]
                scope = [VERSION, request.identity(), comparison_scope, case["target_id"], cutoff,
                         case.get("evidence_digest") or canonical_hash(case), case["scope"], case.get("attribution"),
                         case.get("plan"), case.get("body"), case.get("candidates"), receipts, comparison, removed]
                computed = False

                def adjudicate():
                    nonlocal computed
                    computed = True
                    remaining = budget.remaining()
                    if remaining <= 0:
                        raise _DoNotCache(_unavailable(case, "time_budget_exhausted"))
                    entry = request.client.judge(enriched, sources, allow_network=request.grant,
                                                 still_current=verified, timeout_seconds=remaining, budget=budget)
                    if entry["status"] != "completed":
                        raise _DoNotCache(entry)
                    return entry

                try:
                    entry = cached(repo, "muscle-judgment", scope, adjudicate, dependencies=(),
                                   max_age_seconds=3600, knowledge_root=knowledge_root)
                except _DoNotCache as unavailable:
                    entry = unavailable.result
                if entry["status"] == "completed" and not verified():
                    entry = _unavailable(case, request.unavailable_reason() if not request.allowed() else "inputs_changed")
                entry["audit"] = {**entry.get("audit", {}), "cache_hit": not computed,
                    **({"model_calls": 0} if not computed else {})}
                entry["prior_report_id"] = prior_id if prior_kind == "report" else None
                if prior_kind == "pretraining":
                    entry["prior_review_id"] = prior_id
                if removed:
                    entry["prior_record_withdrawals"] = removed
                entry["comparison_scope"] = comparison_scope
                entry["source_selection"] = {key: retrieved[key] for key in ("requested_topics", "excluded") if key in retrieved}
                result.append(_keep_local_attribution(entry, case))
            return result
    except (OSError, sqlite3.Error):
        return [_unavailable(case, "knowledge_unavailable") for case in cases]


def completed_judgments(value):
    return any(entry.get("status") == "completed" for entry in value or ())


def withhold_judgments(entries, reason):
    """Discard an unpublished model answer if its release authority changed."""
    return [_unavailable(entry, reason) if entry.get("status") == "completed" else entry for entry in entries]
