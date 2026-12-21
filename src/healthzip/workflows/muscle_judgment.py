"""Run the optional model at issuance and keep its evidence local and auditable."""
from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from itertools import chain
from json import dumps, loads
from pathlib import Path
from threading import Lock

from healthzip.ai.consent import ConsentGrant
from healthzip.analytics.cache import cached
from healthzip.db.publication import report_publication_time, training_publication_time
from healthzip.science.contracts import canonical_hash, instant

VERSION = "muscle-judgment-issuance-10"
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
            if item.get("basis") == "declared_training_target"}


def _prior_incompatibility(previous, case, comparison_scopes):
    if previous.get("comparison_scope") not in comparison_scopes:
        return "comparison_context_changed"
    if set(previous.get("outcomes") or ()) != set(case.get("outcomes") or ()):
        return "comparison_outcome_changed"
    if _goal_domains(previous.get("attribution") or {}) != _goal_domains(case.get("attribution") or {}):
        return "comparison_goal_changed"
    if previous["scope"].get("timezone") != case["scope"].get("timezone"):
        return "comparison_timezone_changed"
    return None


def judgment_prior_projection(expression):
    """Read just the comparability fields of a member of a frozen judgment array."""
    fields = ("target_id", "attribution", "outcomes", "comparison_scope", "scope", "details_ref")
    members = (f"'{field}',json_extract({expression},'$.{field}')" for field in fields)
    return "json_object(" + ",".join(members) + ")"


def _report_judgment_previews(repo, cutoff, targets, user_id):
    # New and pre-upgrade manifests point to a reading header. A legacy
    # content-only manifest can point directly to its target details instead.
    member = "COALESCE(legacy.payload_json,j.value)"
    projection = judgment_prior_projection(member)
    published = report_publication_time(repo.conn, "r")
    from .report_catalog import month_membership

    months = month_membership(repo, user_id)
    rows = repo.conn.execute(
        f"""SELECT r.report_id AS identity,{published} AS recorded_at,'report' AS kind,
                   {projection} AS entry,json_extract(j.value,'$.$frozen_object') AS legacy_ref
            FROM joint_period_report r
            LEFT JOIN report_content_object h ON h.user_id=r.user_id AND
                h.object_id=COALESCE(json_extract(r.payload_json,'$.reading_ref'),
                                    json_extract(r.payload_json,'$.content_ref'))
            CROSS JOIN json_each(COALESCE(h.payload_json,r.payload_json),'$.muscle_judgments') j
            LEFT JOIN report_content_object legacy ON legacy.user_id=r.user_id AND legacy.kind='muscle-judgment'
                AND legacy.object_id=json_extract(j.value,'$.$frozen_object')
            WHERE r.user_id=? AND json_extract(r.payload_json,'$.period') IN ('week','month')
                AND json_extract({member},'$.status')='completed'
                AND json_extract({member},'$.target_id') IN (SELECT value FROM json_each(?))
                AND julianday(json_extract({member},'$.scope.cutoff_time'))<=julianday(?)""",
        (user_id, dumps(sorted(targets)), cutoff),
    )
    for row in rows:
        kind = months.get(row["identity"])
        if kind == "custom":
            continue
        # A gap only displaces an older verdict for the same eligible
        # target. Apply the normal publication, scope and horizon checks.
        yield dict(row, unverified=kind not in (None, "official", "partial"))


def _prior_detail(repo, row, entry, user_id):
    if row["kind"] == "pretraining":
        from healthzip.training.session_review import read_judgment_member

        return read_judgment_member(repo, row["identity"], entry["target_id"], user_id=user_id)
    if row["unverified"]:
        return None
    from .report_integrity import verified_history

    header = verified_history(repo, row["identity"], user_id)
    if reference := entry.get("details_ref") or (row["legacy_ref"] and {"$frozen_object": row["legacy_ref"]}):
        from .report_objects import read_object

        return read_object(repo, reference, user_id=user_id)
    return next((item for item in header.get("muscle_judgments", ())
                 if item.get("target_id") == entry["target_id"]), None)


def _prior_judgments(repo, cases, comparison_scope, *, legacy_scope=None, user_id="local"):
    """Find the nearest eligible verdict per target across all formal entry points."""
    from healthzip.training.session_review import judgment_previews_as_of

    from .observation_followup import _observed_end, visible_before_session

    scopes = {scope for scope in (comparison_scope, legacy_scope) if scope is not None}
    by_target = {case["target_id"]: case for case in cases}
    if not by_target:
        return {}, {}
    cutoff = max((case["scope"]["cutoff_time"] for case in cases), key=instant)
    candidates, incompatible, invisible, failures = {}, {}, set(), set()
    targets = sorted(by_target)
    rows = chain(_report_judgment_previews(repo, cutoff, targets, user_id),
                 judgment_previews_as_of(repo, cutoff, targets=targets, user_id=user_id))
    for row in rows:
        entry = loads(row["entry"])
        target = entry["target_id"]
        case = by_target[target]
        if row["kind"] == "pretraining" and row["session_uuid"] == case.get("_session_uuid"):
            continue
        try:
            as_of = instant(case["scope"]["cutoff_time"])
            evidence_at = instant(entry["scope"]["cutoff_time"])
            recorded = instant(row["recorded_at"])
            horizon = instant(_observed_end(entry["scope"]))
            if horizon > instant(_observed_end(case["scope"])):
                continue
        except (TypeError, ValueError, KeyError):
            failures.add(target)
            continue
        if evidence_at >= as_of:
            continue
        if recorded > as_of or (row["kind"] == "report" and not visible_before_session(case, row["recorded_at"])):
            invisible.add(target)
            continue
        # Issuance time orders versions of the same evidence cutoff. The
        # frozen kind and identity break exact timestamp ties across stores.
        rank = (horizon, evidence_at, recorded, row["kind"], row["identity"])
        reason = _prior_incompatibility(entry, case, scopes)
        if reason is None:
            if target not in candidates or rank > candidates[target][0]:
                candidates[target] = (rank, row, entry)
        elif target not in incompatible or rank > incompatible[target][0]:
            incompatible[target] = (rank, reason)

    previous, boundaries = {}, {}
    for target in by_target:
        if target in candidates:
            _, row, preview = candidates[target]
            try:
                detail = _prior_detail(repo, row, preview, user_id)
            except ValueError:
                detail = None
            if detail and detail.get("status") == "completed" and all(
                    detail.get(field) == preview.get(field) for field in ("target_id", "scope", "comparison_scope")):
                previous[target] = (row["kind"], row["identity"], detail, row["recorded_at"])
                continue
            failures.add(target)
        if target in failures:
            boundaries[target] = {"status": "lookup_failed"}
        elif target in incompatible:
            boundaries[target] = {"status": "incompatible", "reason_code": incompatible[target][1]}
        elif target in invisible:
            boundaries[target] = {"status": "not_visible"}
        else:
            boundaries[target] = {"status": "first"}
    return previous, boundaries


def _scope_for_retrieval(case):
    outcomes = case.get("outcomes") or sorted({point["unit"] for point in case["points"] if point.get("unit")})
    context = {"direct_rir": any(point.get("rir") is not None for point in case["points"]),
               "paired_sleep": any(point.get("sleep") for point in case["points"])}
    return {"questions": case.get("questions", ()), "outcomes": outcomes, "cutoff_time": case["scope"]["cutoff_time"],
            "context": context}


def _withdrawn_originals(repo, missing, prior_cutoff, cutoff, user_id):
    if not missing:
        return []

    published = training_publication_time(repo.conn)
    rows = repo.rows(
        f"SELECT rowid,entity_id,event_id,recorded_at,{published} AS published_at,after_json FROM training_event WHERE user_id=? "
        "AND entity_type='set' AND status='applied' AND entity_id IN (SELECT value FROM json_each(?)) "
        "AND julianday(published_at)>=julianday(?) AND julianday(published_at)<=julianday(?)",
        (user_id, dumps(sorted(missing)), prior_cutoff, cutoff))
    start, end = instant(prior_cutoff), instant(cutoff)
    checked, result = set(), []
    for row in sorted(rows, key=lambda item: (instant(item["published_at"]), item["rowid"]), reverse=True):
        identity = row["entity_id"]
        if identity in checked or not start < instant(row["published_at"]) <= end:
            continue
        checked.add(identity)
        current = loads(row["after_json"] or "{}")
        if current and (current.get("deleted_at") or current.get("set_type") != "work"
                        or current.get("completion_state") != "completed"):
            result.append({"set_uuid": identity, "event_id": row["event_id"], "recorded_at": row["recorded_at"],
                           "published_at": row["published_at"], "set_revision": current.get("revision"), "change_kind": "withdrawn"})
    return result


def _changes_since(repo, case, prior, user_id):
    originals = prior.get("input_record_refs") or prior.get("personal_refs") or {}
    versions = {row.get("id"): row.get("revision") for row in originals.values() if row.get("id")}
    prior_cutoff = prior["scope"]["cutoff_time"]
    cutoff = instant(prior_cutoff)
    receipts = [row for row in case.get("target_attribution_changes", ())
                if instant(row.get("published_at") or row["recorded_at"]) > cutoff]
    incoming = {row["set_uuid"]: row for row in receipts if row["change_kind"] == "moved_in"}
    changed = []
    for point in case["points"]:
        identity = point["id"]
        available = point.get("available_at")
        if move := incoming.get(identity):
            changed.append(move)
            continue
        previous_revision = versions.get(identity)
        if identity in versions:
            if point.get("revision") == previous_revision:
                continue
            kind = "corrected"
        elif available and instant(available) > cutoff:
            kind = "new"
        else:
            continue
        changed.append({"set_uuid": identity, "set_revision": point.get("revision"),
                        "previous_revision": previous_revision, "event_id": point.get("source_event_id"),
                        "recorded_at": available, "occurred_at": point.get("occurred_at"), "change_kind": kind})
    missing = set(versions) - {row["id"] for row in case["points"]}
    moved_out = [row for row in receipts if row["change_kind"] == "moved_out" and row["set_uuid"] in missing]
    withdrawn = _withdrawn_originals(repo, missing - {row["set_uuid"] for row in moved_out}, prior_cutoff,
                                     case["scope"]["cutoff_time"], user_id)
    return changed, [*moved_out, *withdrawn]


def _comparison_receipt(kind, identity, prior, recorded_at):
    originals = prior.get("personal_refs") or {}
    exercises = {originals.get(ref, {}).get("exercise_id") for item in prior.get("support") or ()
                 for ref in item["records"]}
    scope = prior["scope"]
    return {"status": "comparable", "kind": kind, "id": identity, "period": scope["kind"],
            "period_start": scope.get("period_start"), "period_end": scope.get("period_end"),
            "observed_end": scope.get("observed_end"),
            "cutoff_time": scope["cutoff_time"], "recorded_at": recorded_at,
            "direction": prior["direction"], "confidence": prior.get("confidence"),
            "judgment_scope": prior.get("judgment_scope"), "exercise_ids": sorted(exercises - {None})}


def _keep_local_attribution(entry, case):
    if changes := case.get("target_attribution_changes"):
        return {**entry, "target_attribution_changes": changes}
    return entry


def _unavailable(case, reason):
    from healthzip.ai.muscle_judgment import unavailable_judgment

    return _keep_local_attribution(unavailable_judgment(case, reason), case)


def judgment_comparisons(repo, cases, context_id, selection, knowledge_root, user_id="local"):
    """Freeze only the selected prior and the observed changes, never the live ledger."""
    scope_selection = {key: selection[key] for key in ("sleep_selection", "reference_selection")
                       if selection and selection.get(key)}
    sources = sorted(set((selection or {}).get("source_filter") or ()))
    # Personal judgments are scoped to the target, context and data selection.
    # The current knowledge authority is separately checked for each model call.
    scope_inputs = [context_id, sources, scope_selection]
    comparison_scope = canonical_hash(["personal-comparison-2", *scope_inputs])
    legacy_scope = canonical_hash([*scope_inputs, str(Path(knowledge_root).resolve())])
    from .report_catalog import independent_explanations

    attachments = set()
    try:
        with repo.transaction():
            previous, boundaries = _prior_judgments(repo, cases, comparison_scope, legacy_scope=legacy_scope, user_id=user_id)
            try:
                attachments = independent_explanations(repo, cases, user_id)
            except (sqlite3.Error, ValueError, KeyError, TypeError):
                # Attachment integrity is independent of signed history.
                attachments = None
    except (sqlite3.Error, ValueError):
        previous, boundaries = {}, {case["target_id"]: {"status": "lookup_failed"} for case in cases}
    targets = {}
    for case in cases:
        target = case["target_id"]
        if target in previous:
            kind, identity, prior, recorded_at = previous[target]
            receipt = _comparison_receipt(kind, identity, prior, recorded_at)
            changed, removed = _changes_since(repo, case, prior, user_id)
            targets[target] = [receipt, changed, removed]
        else:
            targets[target] = [boundaries[target], [], []]
        if attachments is None:
            targets[target][0]["attachment_unverified"] = True
        elif target in attachments:
            receipt = targets[target][0]
            if receipt.get("status") == "first":
                receipt["status"] = "attachment_only"
            receipt["independent_explanation"] = True
    return {"scope": comparison_scope, "targets": targets}


def run_muscle_judgments(repo, cases, *, request, knowledge_root, still_current, context_id=None, selection=None,
                         case_is_current=None, user_id="local", basis=None, frozen=None):
    """External work stays outside write transactions and uses one browser grant."""
    if not cases:
        return []
    from .observation_followup import bind_observation_followups

    if frozen is None:
        bind_observation_followups(repo, cases, selection=selection, context_id=context_id, user_id=user_id, basis=basis)
    if request is None or not request.allowed():
        reason = request.unavailable_reason() if request else "model_not_requested"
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
    comparisons = (judgment_comparisons(repo, cases, context_id, selection, knowledge_root, user_id)
                   if frozen is None else frozen)
    comparison_scope = comparisons.get("scope")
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
                if case.get("local_action_restriction"):
                    result.append(_unavailable(case, case["local_action_restriction"]))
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

                target = case["target_id"]
                # Older signed cases may lack the optional prior-model comparison.
                # Mark that comparison unavailable instead of querying today's advice.
                comparison_receipt, changed, removed = comparisons.get("targets", {}).get(
                    target, ({"status": "lookup_failed"}, [], []))
                prior_kind, prior_id = comparison_receipt.get("kind"), comparison_receipt.get("id")
                if prior_kind:
                    comparison = {key: comparison_receipt[key] for key in (
                        "direction", "confidence", "judgment_scope", "exercise_ids")}
                    comparison.update(kind=comparison_receipt["period"],
                                      new_record_ids=[row["set_uuid"] for row in changed], withdrawn_inputs=len(removed))
                else:
                    comparison = None
                enriched = {**case, "prior": comparison, "prior_comparison": comparison_receipt}
                receipts = [{key: value for key, value in entry.items() if key != "text"} for entry in sources]
                scope = [VERSION, case.get("version"), user_id, request.identity(), comparison_scope, case["target_id"], cutoff,
                         case.get("evidence_digest") or canonical_hash(case), case["scope"], case.get("attribution"),
                         case.get("plan"), case.get("body"), case.get("candidates"), receipts,
                         comparison_receipt, comparison, changed, removed]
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
                entry["prior_comparison"] = comparison_receipt
                if changed:
                    entry["prior_original_changes"] = changed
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
