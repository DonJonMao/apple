"""Frozen calendar reports composed from the existing metric/workflow services."""
import json
import sqlite3
from contextlib import closing, nullcontext
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

try:
    import orjson
except ImportError:  # The command-line core still works without UI extras.
    orjson = None

from healthzip.analytics.cache import cached
from healthzip.analytics.v13 import persist
from healthzip.db.publication import (
    PublicationPending,
    ensure_publications_ready,
    only_training_kind_since,
    publication_snapshot,
)
from healthzip.db.transactions import connection_transaction
from healthzip.knowledge.revisions import knowledge_authority_clock
from healthzip.science.contracts import canonical_hash, instant
from healthzip.training.anatomy import AnatomyReview
from healthzip.training.current import knowledge_signature
from healthzip.training.service import TrainingService
from healthzip.training.target_attribution import EVENT_KIND as ATTRIBUTION_EVENT_KIND
from healthzip.training.target_attribution import VERSION_KEY as ATTRIBUTION_VERSION_KEY
from healthzip.training.target_attribution import target_attribution_corrections

from .dependencies import input_version
from .evidence import report_evidence
from .presentation import display, metric_lines
from .report_catalog import (
    archived_month_id,
    frozen_month_kind,
    month_kind,
    month_parameters,
    month_request,
)
from .report_inputs import period_facts, shared_report_inputs
from .report_integrity import (
    PreparedContent,
    check_cache,
    check_frozen_publication,
    content_digest,
    explanation_attempt,
    read_manifest,
    validation_receipt,
    verification_token,
    verified_history,
    verify_objects,
    verify_staged_report,
)
from .report_versions import (
    DAY_REPORT_VERSION,
    GRAPH_VERSION,
    OBSERVATION_VERSION,
    PUBLICATION_VERSION,
    REPORT_VERSION,
)
from .reports import markdown, period_questions
from .storage import load_run, report_context

TRAINING = tuple(f"STR-{i:02}" for i in range(1, 16)) + ("STR-23", "STR-29")
BODY = ("STATE-SLEEP-MAIN", "STATE-SLEEP-24H", "STATE-SLEEP-COVERAGE", "STATE-SLEEP-STAGE", "STATE-SLEEP-TIMING",
        "STATE-RHR", "STATE-SDNN", "STATE-REFERENCE-MEDIAN", "STATE-REFERENCE-MAD", "STATE-DEVIATION",
        "STATE-FATIGUE", "STATE-SORENESS", "STATE-PAIN", "BODY-MASS-DAILY", "BODY-MASS-TREND",
        "LOAD-SRPE", "LOAD-DURATION", "LOAD-SRPE-AU", "ENERGY-BASAL", "ENERGY-ACTIVE", "ENERGY-DEVICE-TOTAL",
        "ENERGY-RECORD-COVERAGE", "ENERGY-IDENTIFIABILITY")


def _fast_json_compatible(value):
    """Reject parser edge cases once per content build, preserving stdlib types."""
    from .report_multi_storage import fast_json_compatible

    return fast_json_compatible(value)


def _decode_content(payload_json, fast_compatible):
    if fast_compatible and orjson is not None:
        try:
            return orjson.loads(payload_json)
        except orjson.JSONDecodeError:
            pass
    return json.loads(payload_json)


def _knowledge_identity(root):
    clock = knowledge_authority_clock(root)
    # The repository's trigger-backed revision covers source bytes, rules,
    # reviews, scope, notices and index releases. Historical payloads keep
    # their old content digests. Unmigrated stores still receive the full scan.
    if all((len(item) == 2 and item[1] == "missing") or
           (len(item) >= 3 and isinstance(item[2], tuple)) for item in clock[2:]):
        return canonical_hash([clock[0], clock[2:]]), "knowledge-authority-revision-1"
    return knowledge_signature(root), "legacy-content-digest"


class _UncachedReport(Exception):
    """A temporarily unavailable evidence stage cannot populate a hot cache."""

    def __init__(self, content):
        self.content = content


class _ReportAlreadyPublished(Exception):
    def __init__(self, report):
        self.report = report


class _JudgmentConsentChanged(Exception):
    pass


def report_identity_for_request(request_id, user_id="local"):
    """A durable result identity within the report user's existing SQLite store."""
    if not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 256:
        raise ValueError("invalid_report_request_id")
    return canonical_hash(["calendar-report-request-1", user_id, request_id])


def _workspace(repo):
    return dict(repo.conn.execute("SELECT key,value FROM schema_meta WHERE key IN "
                                  "('workspace_uuid','activation_id')"))


def _report_for_request(repo, identity, signature, *, include_details, claimed=False, original_signature=None):
    alias = month_request(repo, identity)
    if alias:
        if alias["signature"] != signature and (not original_signature or alias["signature"] != original_signature):
            raise ValueError("report_request_identity_reused_with_different_inputs")
        report = load_report(repo, alias["report_id"], include_details=include_details)
        if report.get("receipt_digest") != alias["receipt_digest"]:
            raise ValueError("frozen_report_month_receipt_mismatch")
        return report
    row = repo.one("SELECT json_extract(payload_json,'$.freeze_request_signature') FROM joint_period_report "
                   "WHERE report_id=? AND user_id='local'", (identity,))
    if row is None:
        if not claimed and repo.one("SELECT 1 FROM report_content_object WHERE object_id=?",
                                    (explanation_attempt(identity)["$frozen_object"],)):
            raise ValueError("explanation_delivery_uncertain 请先核对解释，确认后再发起新请求")
        return None
    if row[0] != signature and (not original_signature or row[0] != original_signature):
        raise ValueError("report_request_identity_reused_with_different_inputs")
    return load_report(repo, identity, include_details=include_details)


def open_month(repo, month, *, include_details=False):
    """A read by calendar address always reopens the original by its exact ID."""
    identity = archived_month_id(repo, month)
    if not identity:
        return None
    report = load_report(repo, identity, include_details=include_details)
    if not report.get("receipt_digest") or frozen_month_kind(repo, report, month) != "official":
        raise ValueError("frozen_report_archive_mismatch")
    return report


def month_explanation_limit(repo, report, request, knowledge_root=".local/knowledge"):
    """Explain a denied request using the very same authority checked at delivery."""
    return _explanation_authority(repo, report, request, knowledge_root)[0]


def _explanation_authority(repo, report, request, knowledge_root):
    from .report_objects import read_object

    if not request or not request.allowed():
        return "network_consent_unavailable", None
    with repo.transaction():
        if report.get("workspace") != _workspace(repo):
            return "frozen_explanation_authority_changed", None
        knowledge = _knowledge_identity(knowledge_root)
        if (knowledge != (report.get("knowledge_signature"), report.get("knowledge_signature_algorithm"))
                or publication_snapshot(repo, report["cutoff_time"]) != report["publication_snapshot"]):
            return "frozen_explanation_dependencies_changed", None
        try:
            rid, month = report["report_id"], report["report_month"]
            header = verified_history(repo, rid)
            reference = header.get("explanation_inputs")
            if (archived_month_id(repo, month) == rid and frozen_month_kind(repo, header, month) == "official"
                    and reference and reference == report.get("explanation_inputs")):
                inputs = read_object(repo, reference)
                if inputs.get("cases") and "selection" in inputs:
                    return None, inputs
        except (KeyError, ValueError, TypeError):
            pass
        return "frozen_explanation_inputs_unavailable", None


def _month_receipt(repo, report, identity, signature, ownership, *, include_details,
                   judgment_request=None, knowledge_root=None):
    """Bind another request to the original, optionally saving a separate explanation."""
    from .muscle_judgment import completed_judgments, run_muscle_judgments
    from .report_objects import read_object, save_object

    if identity is None and judgment_request is None:
        return report
    identity = identity or uuid4().hex
    rid = report["report_id"]
    receipt = {"user_id": "local", "request_key": identity, "signature": signature,
               "report_id": rid, "receipt_digest": report["receipt_digest"], **ownership}

    def validate_original():
        saved, _ = read_manifest(repo, rid)
        if (archived_month_id(repo, report["report_month"]) != rid
                or saved.get("receipt_digest") != receipt["receipt_digest"]):
            raise ValueError("frozen_report_archive_mismatch")

    def current():
        limit, observed = _explanation_authority(repo, report, judgment_request, knowledge_root)
        if limit:
            return False
        validate_original()
        return observed == inputs

    judgments = []
    if judgment_request:
        receipt.update(explanation_status="not_run", reason_code=judgment_request.unavailable_reason())
        if judgment_request.allowed():
            limit, inputs = _explanation_authority(repo, report, judgment_request, knowledge_root)
            if limit:
                receipt["reason_code"] = limit
            elif not current():
                receipt["reason_code"] = "frozen_explanation_authority_changed"
            else:
                # A transport can outlive this process. Claim the original key
                # before sending, without holding the writer over a network call.
                attempt = PreparedContent(repo)
                receipt["attempt"] = explanation_attempt(identity, attempt)
                with connection_transaction(repo.conn, immediate=True, recover=False):
                    existing = _report_for_request(repo, identity, signature, include_details=include_details)
                    if existing is not None:
                        return existing
                    previous = repo.conn.total_changes
                    attempt.write()
                    if (repo.conn.total_changes != previous + 1 or
                            read_object(repo, receipt["attempt"]) != {"request_key": identity}):
                        raise ValueError("explanation_delivery_uncertain 请先核对解释，确认后再发起新请求")
                judgments = run_muscle_judgments(repo, inputs["cases"], request=judgment_request,
                    knowledge_root=knowledge_root, still_current=current, frozen=inputs.get("comparisons", {}))
                receipt.update(explanation_status="failed", reason_code=next((
                    entry["reason_code"] for entry in judgments if entry.get("reason_code")),
                    "frozen_explanation_authority_changed"))
    batch = None
    if completed_judgments(judgments) and current():
        batch = PreparedContent(repo)
        attachment = {"report_id": rid, "request_key": identity,
                      "created_at": datetime.now(timezone.utc).isoformat(),
                      "receipt_digest": receipt["receipt_digest"], "muscle_judgments": judgments}
        reference_out = save_object(batch, "month-explanation", attachment)
    with connection_transaction(repo.conn, immediate=True, recover=False):
        existing = _report_for_request(repo, identity, signature, include_details=include_details,
                                       claimed="attempt" in receipt)
        if existing is not None:
            return existing
        validate_original()
        if batch and current():
            before = repo.conn.total_changes
            batch.write()
            if repo.conn.total_changes != before + 1 or read_object(repo, reference_out) != attachment:
                raise ValueError("frozen_report_explanation_mismatch")
            receipt.update(explanation=reference_out, explanation_status="completed")
            receipt.pop("reason_code")
        previous = repo.conn.total_changes
        encoded = json.dumps({**receipt, "digest": canonical_hash(receipt)}, ensure_ascii=False)
        repo.conn.execute("INSERT INTO month_request VALUES(?,?,?,?)", ("local", identity, rid, encoded))
        if repo.conn.total_changes != previous + 1 or month_request(repo, identity) != receipt:
            raise ValueError("frozen_report_month_receipt_mismatch")
        if "explanation" in receipt and not current():
            raise ValueError("frozen_report_explanation_authority_changed")
    return report


def explain_month(repo, report_id, *, judgment_request, request_id, request_owner, request_scope,
                  knowledge_root=".local/knowledge"):
    """An explicit explanation uses only the already issued month's bound facts."""
    from .muscle_judgment import issuance_guard

    if repo.conn.in_transaction:
        raise ValueError("save_pending_edits_before_report")

    identity = report_identity_for_request(request_id)
    ownership = {"request_owner": request_owner, "request_scope": request_scope}
    signature = canonical_hash(["month-explanation", report_id, ownership, judgment_request.identity(),
                                str(Path(knowledge_root).resolve())])
    with issuance_guard(repo, ("period-report", identity)):
        existing = _report_for_request(repo, identity, signature, include_details=False)
        if existing is not None:
            return existing
        report = load_report(repo, report_id)
        if (report.get("period") != "month" or archived_month_id(repo, report["report_month"]) != report_id
                or frozen_month_kind(repo, report, report["report_month"]) != "official"):
            raise ValueError("frozen_report_archive_mismatch")
        return _month_receipt(repo, report, identity, signature, ownership, include_details=False,
                              judgment_request=judgment_request, knowledge_root=knowledge_root)


def create_report(repo, analysis, *, period, knowledge_root=".local/knowledge", progress=None, include_details=False,
                  display_count=None, report_date=None, report_month=None, week_start=None, request_id=None, judgment_request=None,
                  preceding_fact_report_id=None, request_owner=None, request_scope=None, mode="strict", cycle_enabled=None):
    """One original per complete month. Other analyses keep their precise request identity."""
    from .muscle_judgment import issuance_guard

    if repo.conn.in_transaction:
        raise ValueError("save_pending_edits_before_report")

    # A duplicate must not read between the first caller's commit and its
    # acknowledgement. Unrelated requests continue to run independently.
    identity = report_identity_for_request(request_id) if request_id is not None else None
    guard = issuance_guard(repo, ("period-report", identity)) if identity else nullcontext()
    with guard:
        return _issue_report(repo, analysis, identity, period, knowledge_root, progress, include_details,
                             display_count, report_date, report_month, week_start, request_id, judgment_request,
                             preceding_fact_report_id, request_owner, request_scope, mode, cycle_enabled)


def _issue_report(repo, analysis, identity, period, knowledge_root, progress, include_details,
                  display_count, report_date, report_month, week_start, request_id, judgment_request,
                  preceding_fact_report_id, request_owner, request_scope, mode, cycle_enabled):
    from .observation_followup import prior_issues

    if analysis.get("user_id", "local") != "local":
        raise ValueError("unsupported_report_user")
    archive_kind = None
    if mode not in {"strict", "retrospective"}:
        raise ValueError("unknown_report_mode")
    if period not in {"day", "week", "month"}:
        raise ValueError("calendar_day_week_or_month_required")
    if period == "week":
        from .multi_period import selected_monday

        week_start = selected_monday(analysis["cutoff_time"], analysis["timezone"], week_start).isoformat()
    elif week_start is not None:
        raise ValueError("week_start_only_for_week")
    if preceding_fact_report_id is not None:
        previous_fact = load_report(repo, preceding_fact_report_id)
        if previous_fact["period"] != period or instant(previous_fact["cutoff_time"]) != instant(analysis["cutoff_time"]):
            raise ValueError("preceding_fact_report_scope_mismatch")
        if report_month is not None and previous_fact.get("report_month") != report_month:
            raise ValueError("preceding_fact_report_month_mismatch")
    raw_context = analysis.get("selection_context")
    if period == "month":
        parameters = month_parameters(analysis)
        analysis = {**analysis, "selection_context": parameters or None}
    if report_month is not None:
        if period != "month":
            raise ValueError("report_month_only_for_month")
        from .calendar_facts import month_window

        selected = month_window(report_month, analysis["cutoff_time"], analysis["timezone"])
        archive_kind = month_kind(analysis, display_count, mode)
        if not selected["complete"] and archive_kind == "official":
            archive_kind = "partial"
    elif period == "month":
        # Omitting the month means the local month containing the cutoff.
        # It cannot be complete, including at midnight on the first day.
        archive_kind = "custom" if month_kind(analysis, display_count, mode) == "custom" else "partial"
    if period == "day":
        from .calendar_facts import day_window

        if not isinstance(report_date, str) or not report_date:
            raise ValueError("calendar_report_date_required")
        window = day_window(report_date, analysis["cutoff_time"], analysis["timezone"])
        report_date = window["start"][:10]
        if display_count not in (None, 1):
            raise ValueError("calendar_day_uses_one_window")
        display_count = 1
    else:
        if report_date is not None:
            raise ValueError("report_date_only_for_day")
        display_count = display_count if display_count is not None else (8 if period == "week" else 6)
        if isinstance(display_count, bool) or not isinstance(display_count, int) or not 2 <= display_count <= (52 if period == "week" else 24):
            raise ValueError("report_display_count_out_of_range")
    fields = {field: analysis.get(field) for field in ("cutoff_time", "timezone", "selection_context", "source_filter",
              "retrospective", "algorithm_version")}
    if period == "day":
        judgment_request = None
    request_authority = judgment_request.identity() if judgment_request else None
    inputs = [period, report_date, display_count, fields, str(Path(knowledge_root).resolve())]
    if week_start:
        inputs.append({"week_start": week_start})
    if report_month is not None:
        inputs.append({"report_month": report_month})
    if preceding_fact_report_id is not None:
        inputs.append({"preceding_fact_report_id": preceding_fact_report_id})
    if request_authority:
        inputs.append(request_authority)
    ownership = {k: v for k, v in (("request_owner", request_owner), ("request_scope", request_scope)) if v is not None}
    if ownership:
        inputs.append(ownership)
    # Keep the original request digest for strict retries of pre-upgrade issues.
    if mode != "strict":
        inputs.append({"mode": mode})
    request_signature = canonical_hash(inputs)
    if identity:
        # Preserve the exact retry signature used by pre-normalization clients.
        legacy = inputs.copy()
        legacy[3] = {**fields, "selection_context": raw_context}
        original_signature = canonical_hash(legacy)

        def existing_request():
            return _report_for_request(repo, identity, request_signature, include_details=include_details,
                                       original_signature=original_signature)

        existing = existing_request()
        if existing is not None:
            return existing
    if archive_kind == "official":
        original = open_month(repo, report_month, include_details=include_details)
        if preceding_fact_report_id is not None and (
                not original or original["report_id"] != preceding_fact_report_id
                or previous_fact.get("request_scope") != request_scope
                or previous_fact.get("request_owner") != request_owner
                or previous_fact["report_window"]["timezone"] != analysis["timezone"]):
            raise ValueError("preceding_fact_report_snapshot_mismatch")
        if not original and judgment_request and judgment_request.allowed():
            # A direct authorized API request commits facts before any model call.
            original = create_report(repo, analysis, period=period, report_month=report_month,
                display_count=display_count, knowledge_root=knowledge_root, progress=progress,
                include_details=include_details, cycle_enabled=cycle_enabled, **ownership)
        elif original and preceding_fact_report_id is None:
            # A normal reopen, even with a configured model, never makes a network call.
            judgment_request = None
        if original:
            return _month_receipt(repo, original, identity, request_signature, ownership,
                include_details=include_details, judgment_request=judgment_request, knowledge_root=knowledge_root)
    anatomy_review = AnatomyReview(TrainingService(repo))
    mapping_revision = anatomy_review.revision()
    # Finish lazy schemas before taking the authority token. Missing stores
    # remain missing; an unavailable store is handled locally by retrieval.
    if all((Path(knowledge_root) / name).is_file() for name in ("sources.sqlite3", "theories.sqlite3")):
        from healthzip.knowledge import KnowledgeWorkbench
        from healthzip.knowledge.revisions import prepare_retrieval_revisions
        try:
            with closing(KnowledgeWorkbench(knowledge_root)) as workbench:
                prepare_retrieval_revisions(workbench)
        except (OSError, sqlite3.Error):
            pass
    context_id = (analysis.get("selection_context") or {}).get("workflow_context_id")
    input_options = {"include_sleep_selection": True, "include_target_attribution": period != "day"}
    # Capture only after looking up an existing request. A retry reopens the
    # exact signed issue even when new data has since been published.
    def history_basis():
        return prior_issues(repo, fields["cutoff_time"], mode) if period != "day" else {"mode": mode}

    def reopen_winner(*, pending=None, check=None):
        # Never retry issuing or recover an unrelated pending publication. A
        # published directory owner is also proof after a lost acknowledgement.
        if pending:
            if (archive_kind != "official" or repo.conn.in_transaction or not repo.one("""
                    SELECT 1 FROM month_archive a JOIN report_publication m USING(report_id)
                    JOIN fact_publication p USING(sequence) WHERE a.user_id='local' AND a.report_month=?
                    AND p.sealed=1 AND p.input_change=0 AND NOT EXISTS(
                        SELECT 1 FROM fact_publication WHERE published_us IS NULL AND sequence<>p.sequence)
                    """, (report_month,))):
                raise pending
            ensure_publications_ready(repo.conn)
        if generation != _workspace(repo):
            raise ValueError("concurrent_joint_report_inputs_changed_retry_required")
        if identity:
            existing = existing_request()
            if existing is not None:
                return existing
        winner = open_month(repo, report_month, include_details=include_details)
        if not winner:
            raise ValueError("frozen_report_archive_write_conflict")
        if check and not check(winner=winner["report_id"]):
            raise ValueError("concurrent_joint_report_inputs_changed_retry_required")
        return _month_receipt(repo, winner, identity, request_signature, ownership, include_details=include_details)

    try:
        with repo.transaction():
            generation = _workspace(repo)
            publication = publication_snapshot(repo, fields["cutoff_time"])
            before = input_version(repo, context_id, **input_options)
            basis = history_basis()
    except PublicationPending as pending:
        return reopen_winner(pending=pending)
    common_before = {key: value for key, value in before.items() if key != ATTRIBUTION_VERSION_KEY}
    knowledge_before = _knowledge_identity(knowledge_root)
    from healthzip.preferences import cycle_enabled as current_cycle

    if cycle_enabled is None:
        cycle_enabled = current_cycle(repo.path)
    notify = progress or (lambda stage: None)
    from healthzip.analytics.body_questions import GUIDANCE_VERSION
    from healthzip.analytics.body_questions import VERSION as QUESTION_VERSION
    from healthzip.knowledge.metric_retrieval import RETRIEVAL_VERSION
    from healthzip.knowledge.topics import ANSWER_NEEDS_VERSION

    from .multi_period import VERSION as MULTI_PERIOD_VERSION
    version = DAY_REPORT_VERSION if period == "day" else REPORT_VERSION
    key = {"version": version, "period": period, "display_count": display_count, "report_date": report_date,
           "report_month": report_month, "week_start": week_start, "preceding_fact_report_id": preceding_fact_report_id,
           "selection": fields, "inputs": before, "publication_snapshot": publication,
           "mapping_review_revision": mapping_revision,
           "knowledge": knowledge_before, "cycle_enabled": cycle_enabled,
           "question_algorithm": QUESTION_VERSION, "question_guidance": GUIDANCE_VERSION,
           "evidence_retrieval": RETRIEVAL_VERSION, "question_answer_needs": ANSWER_NEEDS_VERSION, "multi_period_algorithm": MULTI_PERIOD_VERSION}
    key.update(publication=PUBLICATION_VERSION, prior_issues=basis, workspace=generation)
    if archive_kind:
        key["archive_kind"] = archive_kind
    # Compare the complete input authority before any optional transport.
    # Per-request identity and the explanation itself do not alter the facts.
    snapshot = canonical_hash({k: v for k, v in key.items() if k != "preceding_fact_report_id"})
    if preceding_fact_report_id is not None and (
            previous_fact.get("input_snapshot") != snapshot or previous_fact.get("preceding_fact_report_id")
            or previous_fact.get("request_owner") != request_owner or previous_fact.get("request_scope") != request_scope
            or any(entry.get("status") == "completed" for entry in previous_fact.get("muscle_judgments", ()))):
        raise ValueError("preceding_fact_report_snapshot_mismatch")
    published_id = None
    cache_binding = canonical_hash([key, request_authority])

    def inputs_current(*, for_judgment=False, winner=None):
        options = {**input_options, "include_target_attribution": period != "day" and not for_judgment}
        latest = publication_snapshot(repo, fields["cutoff_time"])
        if latest != publication and not (for_judgment and only_training_kind_since(
                repo.conn, publication, latest, ATTRIBUTION_EVENT_KIND)):
            return False
        history = history_basis()
        if winner and winner not in basis["issues"]:
            history["issues"].pop(winner, None)
        return (_workspace(repo) == generation and history == basis
                and input_version(repo, context_id, **options) == (common_before if for_judgment else before)
                and _knowledge_identity(knowledge_root) == knowledge_before and anatomy_review.revision() == mapping_revision
                and current_cycle(repo.path) == cycle_enabled)

    def publish(*, text=None, payload=None, verified=None):
        from .muscle_judgment import completed_judgments

        if payload is not None:
            from .report_objects import save_content

            if payload.get("version") != version or payload.get("period") != period:
                raise ValueError("frozen_report_version_mismatch")
            if (payload.get("publication_snapshot") != publication
                    or instant(payload["cutoff_time"]) != instant(fields["cutoff_time"])):
                raise ValueError("concurrent_joint_report_inputs_changed_retry_required")
            if period == "week":
                from .monthly_actions import _points, validate_checks

                summary = payload["multi_period"]["observation_summary"]
                validate_checks(summary, _points(summary))
                if render_report(repo, payload) != text:
                    raise ValueError("frozen_report_text_mismatch")
            if period == "month":
                from .monthly_facts import validate_document

                multi = payload["multi_period"]
                summary = multi["observation_summary"]
                if (multi["version"] != MULTI_PERIOD_VERSION or summary["version"] != OBSERVATION_VERSION
                        or (summary.get("graph") and summary["graph"]["version"] != GRAPH_VERSION)):
                    raise ValueError("frozen_report_document_version_mismatch")
                validate_document(summary)
                if render_report(repo, payload) != text:
                    raise ValueError("frozen_report_text_mismatch")
            # Prepare encodings and their addresses before taking the write
            # lock. The analysis writer must produce exactly this immutable ID.
            run_id = canonical_hash(payload["current"])
            payload.update(analysis_run_id=run_id, source_run_id=run_id)
            batch = PreparedContent(repo)
            manifest = save_content(batch, payload, commit=False)
            ids = tuple(batch.objects)
            with_judgment = completed_judgments(payload.get("muscle_judgments"))
            manifest["validation"] = validation_receipt(snapshot, cache_binding, run_id, ids, with_judgment, publication)
            # Check both serialized projections before writing. Detecting a
            # mixed snapshot for the first time on load would leave a durable,
            # unreplayable request. The cache receipt binds these exact bytes.
            for field in ("content_ref", "reading_ref"):
                _, encoded = batch.objects[manifest[field]]
                header = _decode_content(encoded, manifest.get("content_decoder") == "orjson-compatible-1")
                check_frozen_publication(manifest, header)
                del header
            raw = json.dumps(manifest, ensure_ascii=False)
            verified = raw, text, content_digest(raw, text), with_judgment, ids
        else:
            # The original validation authenticated this exact immutable set.
            # Any intervening database write invalidates this read check.
            check_token = (repo.one("PRAGMA data_version")[0], repo.conn.total_changes)
            check_cache(repo, verified, snapshot, cache_binding, version, publication)
        payload_json, text, signature, with_judgment, ids = verified
        notify("保存冻结版本")
        if repo.conn.in_transaction:
            raise ValueError("save_pending_edits_before_report")
        with connection_transaction(repo.conn, immediate=True, recover=False):
            if archive_kind == "official" and archived_month_id(repo, report_month):
                raise _ReportAlreadyPublished(None)
            if identity:
                existing = existing_request()
                if existing is not None:
                    raise _ReportAlreadyPublished(existing)
            if payload is None and check_token != (repo.one("PRAGMA data_version")[0], repo.conn.total_changes):
                check_cache(repo, verified, snapshot, cache_binding, version, publication)
            if not inputs_current():
                raise ValueError("concurrent_joint_report_inputs_changed_retry_required")
            if with_judgment and not judgment_request.allowed():
                raise _JudgmentConsentChanged
            if payload is not None:
                if persist(repo, payload["current"], commit=False) != run_id:
                    raise ValueError("frozen_report_analysis_digest_mismatch")
                batch.write()
                verify_objects(repo, ids, run_id)
            metadata = {"created_at": datetime.now(timezone.utc).isoformat(), "content_signature": signature,
                        "freeze_request_id": request_id if identity else uuid4().hex,
                        "report_id_signature_algorithm": "json-markdown-sha256-plus-freeze-request-2"}
            if identity:
                metadata.update(freeze_request_signature=request_signature,
                                report_id_signature_algorithm="calendar-report-request-1")
            report_id = identity or canonical_hash({"version": version, **metadata})
            metadata.update(ownership)
            metadata["input_snapshot"] = snapshot
            metadata["report_id"] = report_id
            saved = {**json.loads(payload_json), **metadata}
            saved["receipt_digest"] = canonical_hash(saved)
            saved_json = json.dumps(saved, ensure_ascii=False)
            previous_changes = repo.conn.total_changes
            repo.conn.execute("INSERT INTO joint_period_report VALUES(?,?,?,?,?)", (report_id, "local",
                metadata["created_at"], saved_json, text))
            if with_judgment:
                if not judgment_request.allowed():
                    raise _JudgmentConsentChanged
                if _knowledge_identity(knowledge_root) != knowledge_before:
                    raise ValueError("concurrent_joint_report_inputs_changed_retry_required")
            verify_staged_report(repo, saved, saved_json, text, previous_changes)
            if archive_kind == "official":
                if saved.get("archive_kind") != "official" or saved.get("report_month") != report_month:
                    raise ValueError("frozen_report_archive_mismatch")
                previous = repo.conn.total_changes
                inserted = repo.conn.execute("""INSERT INTO month_archive VALUES('local',?,?)
                    ON CONFLICT(user_id,report_month) DO NOTHING""", (report_month, report_id))
                row = repo.one("SELECT report_id FROM month_archive WHERE user_id='local' AND report_month=?",
                               (report_month,))
                if not inserted.rowcount and row and row[0] != report_id:
                    raise _ReportAlreadyPublished(None)
                if not row or row[0] != report_id or repo.conn.total_changes != previous + 1:
                    raise ValueError("frozen_report_archive_write_conflict")
            # Capture this inside the transaction so a concurrent write just
            # after COMMIT can never be mistaken for a previously verified one.
            token = verification_token(repo, ids, saved["validation"]["analysis_id"], committing=True)
        # Extra writes after staging invalidate only the verification cache.
        # A durable issue cannot be rolled back after SQLite has committed.
        if token == verification_token(repo, ids, saved["validation"]["analysis_id"]):
            repo._verified_calendar_content = token
        return report_id, verified

    def assemble():
        nonlocal published_id
        if identity:
            existing = existing_request()
            if existing is not None:
                raise _ReportAlreadyPublished(existing)
        from healthzip.analytics.sleep_strength import _SleepReferenceFreeze

        with _SleepReferenceFreeze() as freeze_owner:
            with shared_report_inputs(repo), report_evidence(knowledge_root):
                payload, text, temporarily_unavailable = _assemble_for_freeze(
                    repo, analysis, period, knowledge_root, before, knowledge_before, notify, cycle_enabled, display_count,
                    report_date=report_date, report_month=report_month, week_start=week_start, preceding_fact_report_id=preceding_fact_report_id,
                    judgment_request=judgment_request, basis=basis, generation=generation, archive_kind=archive_kind,
                    preceding_evidence=previous_fact.get("fact_evidence") if preceding_fact_report_id else None,
                    judgment_inputs_current=lambda: inputs_current(for_judgment=True), _freeze_owner=freeze_owner)
            published_id, result = publish(text=text, payload=payload)
        if temporarily_unavailable:
            raise _UncachedReport(result)
        return result

    def publish_cached():
        nonlocal published_id
        try:
            if request_authority and judgment_request.allowed():
                # A newly visible comparison can change a single target's verdict
                # even when every raw report input is identical. Only the per-target
                # cache can validate that dependency; reopening by ID still replays.
                verified = assemble()
            else:
                cache_key = {**key, "judgment_request": request_authority} if request_authority else key
                verified = cached(repo, "full-calendar-report", cache_key, assemble, knowledge_root=knowledge_root)
        except _UncachedReport as unavailable:
            verified = unavailable.content
        if published_id is None:
            notify("复用已核对的报告内容")
            published_id, _ = publish(verified=verified)

    try:
        try:
            publish_cached()
        except _JudgmentConsentChanged:
            # The captured grant remains revoked even if the session consents again.
            publish_cached()
    except _ReportAlreadyPublished as existing:
        if existing.report is not None:
            return existing.report
        return reopen_winner(check=inputs_current)
    except PublicationPending as pending:
        return reopen_winner(pending=pending, check=inputs_current)
    return load_report(repo, published_id, include_details=include_details)


def _report_attribution_guard(repo, cutoff, observed_ids, captured, revision):
    """Recheck affected targets without dropping completed work for other targets."""
    changed_targets = set()

    def case_is_current(case):
        nonlocal revision, changed_targets
        row = repo.one("SELECT value FROM schema_meta WHERE key=?", (ATTRIBUTION_VERSION_KEY,))
        latest = row[0] if row is not None else "0"
        if latest != revision:
            visible = target_attribution_corrections(TrainingService(repo), cutoff_time=cutoff, set_ids=observed_ids)
            changed_targets = set()
            for identity in captured.keys() | visible.keys():
                before = captured.get(identity, {}).get("changes", {})
                after = visible.get(identity, {}).get("changes", {})
                changed_targets.update(target for target in before.keys() | after.keys()
                                       if before.get(target) != after.get(target))
            revision = latest
        return case["target_id"] not in changed_targets

    return case_is_current


def _assemble_for_freeze(*args, _freeze_owner, **kwargs):
    _freeze_owner.require_active()
    return _assemble(*args, _freeze_owner=_freeze_owner, **kwargs)


def _assemble(repo, analysis, period, knowledge_root, before, knowledge_before, notify, cycle_enabled, display_count,
              *, report_date=None, report_month=None, week_start=None, preceding_fact_report_id=None,
              judgment_request=None, judgment_inputs_current=lambda: True, _freeze_owner=None, preceding_evidence=None, basis=None, generation=None, archive_kind=None):
    # Independent of the cache key. Never stamp an already assembled payload
    # with a newer sequence at the time it happens to be saved.
    publication = publication_snapshot(repo, analysis["cutoff_time"])
    context_id = (analysis.get("selection_context") or {}).get("workflow_context_id")
    notify("读取本期事实")
    selected_context = dict(analysis.get("selection_context") or {})
    if "source_filter" in analysis:
        selected_context["source_filter"] = list(analysis["source_filter"] or ())
    if period == "day":
        from .calendar_facts import day_window

        window = day_window(report_date, analysis["cutoff_time"], analysis["timezone"])
        scope = {"window_start": window["start"], "window_end": window["end"]}
    elif period == "week":
        from .multi_period import calendar_windows

        prior, window = calendar_windows(analysis["cutoff_time"], analysis["timezone"], period, 2, week_start=week_start)
        scope = ({"window_start": window["start"], "window_end": window["end"]}
                 if window["complete"] else {"period": period})
        if instant(prior["fair_end"]) > instant(prior["start"]):
            selected_context.setdefault("comparison_window", {"start": prior["start"], "end": prior["fair_end"]})
    elif period == "month" and report_month is not None:
        from .calendar_facts import month_window
        from .multi_period import calendar_windows

        window = month_window(report_month, analysis["cutoff_time"], analysis["timezone"])
        scope = {"window_start": window["start"], "window_end": window["end"]}
        if not selected_context.get("comparison_window"):
            prior = calendar_windows(analysis["cutoff_time"], analysis["timezone"], "month", 2,
                                     report_month=report_month)[0]
            selected_context["comparison_window"] = {"start": prior["start"], "end": prior["fair_end"]}
    else:
        scope = {"period": period}
    current = period_facts(repo, cutoff_time=analysis["cutoff_time"], timezone_name=analysis["timezone"],
        context=selected_context, retrospective=False, **scope)
    declaration = report_context(repo, context_id, current["cutoff_time"], "retrospective" if current["retrospective"] else "prospective")
    notify("比较多期实际记录")
    if period == "day":
        calendar_facts = _day_facts(repo, current, window, selected_context, knowledge_root)
        multi_period = None
    else:
        from .multi_period import _build_multi_period_for_freeze, build_multi_period

        multi_builder = _build_multi_period_for_freeze if _freeze_owner is not None else build_multi_period
        freeze_args = {"_freeze_owner": _freeze_owner} if _freeze_owner is not None else {}
        multi_period = multi_builder(repo, current, period=period, display_count=display_count,
                                          knowledge_root=knowledge_root, with_calendar_facts=True, with_judgment_history=True,
                                          report_month=report_month, week_start=week_start, **freeze_args)
        calendar_facts = multi_period.pop("calendar_facts")
    notify("分析本期实际问题与适用说明")
    from .reports import report_question_sources

    with report_question_sources(knowledge_root):
        questions = period_questions(repo, current, period=period if period != "day" else None, knowledge_root=knowledge_root,
            source_filter=selected_context.get("source_filter") or (), cycle_enabled=cycle_enabled)
        sleep_evidence = {}
        if multi_period:
            from healthzip.knowledge.sleep_strength import sleep_strength_receipt

            from .reports import append_sleep_strength_question

            append_sleep_strength_question(questions, multi_period["sleep_strength"], knowledge_root)
            sleep_evidence = {key: sleep_strength_receipt(multi_period[key], questions)
                              for key in ("sleep_strength", "sleep_strength_current")}
    notify("整理可追溯报告")
    payload = {"version": DAY_REPORT_VERSION if period == "day" else REPORT_VERSION,
        "publication_snapshot": publication,
        "preceding_fact_report_id": preceding_fact_report_id,
        "period": period, "cutoff_time": current["cutoff_time"], "report_date": report_date,
        "current": current, "questions": questions, "calendar_facts": calendar_facts,
        "sleep_strength_evidence": sleep_evidence,
        "declaration": declaration,
        "workflow_run_ids": [], "historical_run_ids": [], "objective_comparisons": [],
        "period_identity": "local_calendar_multi_period_as_of", "input_revision": before,
        "knowledge_signature": knowledge_before[0], "knowledge_signature_algorithm": knowledge_before[1]}
    if basis is not None:
        payload.update(history_basis=basis, workspace=generation)
    if archive_kind:
        payload["archive_kind"] = archive_kind
        payload["month_selection"] = month_parameters(analysis)
    if period != "day":
        period_window = multi_period["periods"][-1]
        coverage = period_window["training"]["actual_training_dates"]
        if period == "week":
            payload["week_start"] = week_start
        else:
            payload["report_month"] = period_window["start"][:7]
        payload["report_window"] = {"start": period_window["start"], "end": period_window["end"],
            "observed_end": period_window["observed_end"], "timezone": current["timezone"],
            "closure": "[start,end)", "complete": period_window["complete"]}
        payload["record_coverage"] = {"training_dates": coverage,
            "first_training_date": coverage[0] if coverage else None,
            "last_training_date": coverage[-1] if coverage else None}
        payload["period_identity"] = f"selected_local_calendar_{period}_as_of"
    if multi_period:
        from healthzip.analytics.muscle_judgment import prepare_report_inputs
        from healthzip.analytics.report_observations import attach_report_plan

        from .muscle_judgment import judgment_comparisons, run_muscle_judgments

        attach_report_plan(multi_period, repo, selected_context)
        cases, observed_ids, ordinary = prepare_report_inputs(
            {**multi_period, "calendar_facts": calendar_facts})
        multi_period.pop("judgment_history", None)
        captured = multi_period.pop("target_attribution_corrections", {})
        # Include plan instances and every original (also those outside the
        # model projection). Check actual evidence as well as revision clocks.
        from healthzip.training.service import TrainingService

        from .report_attempts import annotate_stopped_sets, stopped_sets
        from .report_graph import _mark

        attempts = list(stopped_sets(multi_period.get("raw_training_records", ()), payload["report_window"],
                                     service=TrainingService(repo)))
        payload["fact_evidence"] = canonical_hash([attempts,
            payload.get("report_window"), multi_period.get("report_plan"),
            [(case["target_id"], case["evidence_digest"]) for case in cases], ordinary])
        if preceding_fact_report_id and preceding_evidence != payload["fact_evidence"]:
            raise ValueError("preceding_fact_report_evidence_mismatch")
        if cases:
            if judgment_request and judgment_request.allowed():
                notify("研判有记录的部位表现")
            attribution_current = _report_attribution_guard(repo, current["cutoff_time"], observed_ids,
                                                             {key: captured[key] for key in captured.keys() & observed_ids},
                                                             before.get(ATTRIBUTION_VERSION_KEY, "0"))
            payload["muscle_judgments"] = run_muscle_judgments(repo, cases, request=judgment_request,
                knowledge_root=knowledge_root, still_current=judgment_inputs_current, context_id=context_id,
                selection=selected_context, case_is_current=attribution_current, basis=basis)
        if archive_kind == "official" and cases:
            # Preserve the actual selected endpoints, including observations
            # made at signing, instead of re-running the report after a delay.
            payload["explanation_inputs"] = {
                "cases": cases, "selection": selected_context,
                "comparisons": judgment_comparisons(repo, cases, context_id, selected_context, knowledge_root),
            }
        # The action-only projection is local. Never send it as a muscle case.
        from .report_reading import build_observation_summary

        multi_period["observation_summary"] = build_observation_summary(
            cases, {**period_window, "cutoff_time": current["cutoff_time"]}, body_series=multi_period.get("body", ()), period=period,
            ordinary=ordinary, attempts=attempts, defer_checks=True, plan_date=(multi_period.get("report_plan") or {}).get("local_date"))
        summary = multi_period["observation_summary"]
        from .work_inventory import bind_inventory

        if any(case.get("unverified_history") for case in cases):
            summary["history_notice"] = "前序报告或依据未通过核验，相关历史判断未接续。本期实绩仍可查。"
            summary["brief"]["safety"] += summary["history_notice"]
        annotate_stopped_sets(summary, attempts, _mark)
        if not attempts and period == "week" and not summary["coverage"]["recorded_work_sets"] and (multi_period.get("focus_fact") or {}).get("kind") == "body_record":
            summary["brief"]["action"] = multi_period["focus"]
            summary.pop("next_checks", None)
        bind_inventory(summary, multi_period, calendar_facts)
        if summary["targets"]:
            multi_period["findings"] = [t["conclusion"] for t in summary["targets"]]
        if (summary["actions"] and summary["targets"]) or not summary["coverage"]["recorded_work_sets"]:
            multi_period["focus"] = summary["brief"]["action"]
        payload["multi_period"] = multi_period
    from healthzip.knowledge.claim_status import frozen_claim_references
    payload["current_claim_refs"] = frozen_claim_references(questions=questions, runs=())
    attached, help_items = _report_source_bindings(payload)
    payload["reading_evidence_bindings"] = [{"fact_id": fact_id, "claim_id": item["claim_id"], "version": item["version"]}
        for fact_id, items in attached.items() for item in items]
    payload["reading_evidence_help"] = [{key: item[key] for key in ("question_id", "claim_id", "version")} for item in help_items]
    temporary_failures = (any(q.get("evidence", {}).get("status") == "service_failure" for q in questions)
        or (judgment_request is not None and judgment_request.allowed() and
            any(entry["status"] != "completed" for entry in payload.get("muscle_judgments", []))))
    return payload, render_report(repo, payload), temporary_failures


def _day_facts(repo, current, window, selection, knowledge_root):
    from datetime import timedelta

    from healthzip.analytics.body_metrics import _rows
    from healthzip.analytics.muscle_exposure import build_muscle_exposure
    from healthzip.analytics.workouts import calendar_workouts
    from healthzip.science.body_catalog import METRIC_CATALOG

    from .calendar_facts import build_calendar_facts

    start, end = instant(window["start"]), instant(window["observed_end"])
    cutoff = current["cutoff_time"]
    sources = selection.get("source_filter") or ()
    service = TrainingService(repo, initialize=False)
    recent_start = (datetime.fromisoformat(window["start"]) - timedelta(days=28)).isoformat()
    events = service.events_as_of(cutoff_time=cutoff, window_start=recent_start, window_end=end.isoformat(),
                                  _replay_only=True, _share_report_readonly=True)
    history = service.history_as_of(cutoff_time=cutoff, include_incomplete=True, include_source_events=True, _events=events)
    exposure = build_muscle_exposure(repo, cutoff_time=cutoff, window_start=recent_start, window_end=end.isoformat(),
                                     history=history, knowledge_root=knowledge_root)
    body, workouts, subjective = [], [], []
    if end > start:
        for table in ("health_sample", "body_measurement"):
            body.extend(_rows(repo, table, tuple(METRIC_CATALOG), start, end, cutoff, sources,
                              include_revision_ids=True))
        workouts = calendar_workouts(repo, cutoff_time=cutoff, window_start=window["start"],
                                     window_end=window["end"], source_filter=sources)
        subjective = _rows(repo, "subjective_log", None, start, end, cutoff, (), include_revision_ids=True)
    return build_calendar_facts(repo, service, windows=[window], cutoff_time=cutoff, timezone_name=window["timezone"],
        period="day", history=history, events=events, sessions=service.sessions_as_of(cutoff_time=cutoff, _events=events),
        body=body, workouts=workouts, subjective=subjective, exposure_rows=exposure["parent_set_observations"],
        exposure_versions={key: exposure[key] for key in ("algorithm_version", "target_registry_version", "mapping_schema_version")})


def load_report(repo, report_id, *, include_details=False, reading_cache=None):
    saved, markdown_text = read_manifest(repo, report_id)
    if saved.get("storage_format") in {"frozen-report-references-1", "frozen-report-references-2"}:
        from .report_objects import read_content, read_reading, report_metadata
        content = read_content(repo, saved) if include_details else read_reading(repo, saved, reading_cache=reading_cache)
        check_frozen_publication(saved, content)
        return {**content, **report_metadata(saved), "markdown": markdown_text}
    return {**saved, "markdown": markdown_text}


def render_legacy_report(repo, report):
    current = report["current"]
    lines = ["# 身体与力量联合" + ("周报" if report["period"] == "week" else "月报"), "",
        f"本期：{current['window_start']} 至 {current['window_end']}；统一数据截止 {current['cutoff_time']}（{current['timezone']}）。",
        "当前周期尚未结束，这是截至所列时点的部分报告。前期比较和历史背景分别列示，不以部分总量直接判断完整周期变化。", ""]
    declaration = report["declaration"]
    if declaration.get("status"):
        lines += [declaration["limitation"], f"原声明 `{declaration['context_id']}`；受限原因 `{declaration['reason']}`。", ""]
    from healthzip.analytics.health_context import joint_observations, sleep_comparison_metric
    if current.get("joint_health_context"):
        joint = joint_observations(current)
        lines += ["## 同一时间窗的具体变化", "", *joint["statements"], "",
                  "睡眠按观测事件结束的本地日期与当日心率对齐；日值不能证明采样一定在醒来后。未记录不是没有发生。", ""]
        for mid in ("STATE-RHR", "STATE-SDNN", "REPORT-STATE-SUMMARY"):
            metric = current["metrics"].get(mid, {})
            if mid == "REPORT-STATE-SUMMARY":
                metric = sleep_comparison_metric(metric)
            for stream in metric.get("comparison", {}).get("streams", []):
                from healthzip.analytics.health_context import coverage_label, period_label
                lines += ["；".join(f"{label} {period_label(stream[period])}，{coverage_label(stream[period])}"
                    for period, label in (("current", "本期"), ("previous", "前期"), ("reference", "个人参考"))), ""]
        lines += ["下一步：", *["- " + text for text in joint["next_steps"]], ""]
    lines += ["## 本阶段训练发生了什么", ""]
    for mid in TRAINING:
        lines += metric_lines(current["metrics"][mid])
    lines += ["## 本阶段身体背景", "", "周期整体记录与下文每次训练开始前的背景分别计算；缺失不补零，未记录不表示正常。", ""]
    for mid in BODY:
        lines += metric_lines(current["metrics"][mid])
    vo2 = current.get("observations", {}).get("OBS-VO2-REPORTED")
    if vo2 and vo2["value"] is not None:
        lines += metric_lines(vo2)
    lines += ["## 身体与训练的时间对应", "", "以下只描述共现与可比记录，不确认原因。每次背景的事件截止为该次训练开始；可见性模式单列。", ""]
    runs = [load_run(repo, identity) for identity in report["workflow_run_ids"]]
    joined = 0
    for run in runs:
        task = run.get("task_selection")
        if not task:
            continue
        lines += [f"### {task.get('exercise_name') or '本次动作'}", ""]
        if task.get("inventory_tasks"):
            lines += [f"本期保留 {len(task['inventory_tasks'])} 个独立实际任务；缺少预指定参考的任务不作专项趋势或停滞判定。",
                "专项指标按需计算；此处完整保留实际组、各自条件及来源身份，未请求的专项预测不标为已完成。", "",
                "<details><summary>独立任务与原始记录对应</summary>", "", "```json",
                json.dumps(task["inventory_tasks"], ensure_ascii=False), "```", "", "</details>", ""]
        long_review = run["supplements"].get("long_term_review", {})
        for item in long_review.get("tasks", []):
            lines += [f"比较状态：{item['status']}；比较次数 {item['n']}；实际使用 RIR 差值 {item['rir_used_n']} 次。"]
            for comparison in item["comparisons"]:
                lines += [f"- {comparison['observed_at']}：负荷差 {display(comparison['load_change'])} {comparison['load_unit']}；"
                          f"次数差 {display(comparison['repetitions_change'])}；RIR 差 {display(comparison['rir_change'])}；{comparison['identity']}。"]
        if long_review.get("start_long_term_review"):
            lines += ["所选周期内记录性未改善已启动长期复核；这不是生理或严格统计停滞结论。", ""]
        for ctx in run["supplements"].get("training_session_contexts", []):
            joined += 1
            lines += [f"训练开始 {ctx['training_started_at']}；身体背景可见性 {ctx['visibility']}；背景回看 {ctx['baseline_days']} 日（产品查看范围）。", ""]
            for actual in ctx["actual_records"]:
                lines += [f"- {actual['ended_at']}：{display(actual['load_value'])} {display(actual['load_unit'])} × {display(actual['reps'])} 次，RIR {display(actual['rir'])}。"]
            for mid in ("STATE-SLEEP-24H", "STATE-RHR", "STATE-SDNN", "BODY-MASS-DAILY", "STATE-FATIGUE", "STATE-SORENESS", "STATE-PAIN"):
                lines += metric_lines(ctx["metrics"][mid])
        for factor in run["hypotheses"]:
            lines += [f"- {factor['title']}：支持该记录性线索的观察 {len(factor['support'])} 项，"
                      f"削弱该线索的观察 {len(factor['counterevidence'])} 项，待核对项 {len(factor.get('unknown', []))} 项。计数不是原因的概率或评分。"]
            for change in factor.get("comparisons", []):
                lines += [f"  {change['first_observed_at']} 至 {change['later_observed_at']}："
                          f"记录变化 {display(change['difference'])} {display(change['unit'])}；同来源与协议对照。"]
            for claim in factor.get("source_claim_refs", []):
                lines += [f"  解释依据：{'；'.join(claim['statements'])}；主张 `{claim['claim_id']}@{claim['version']}`。用途仅限其已核对范围。"]
            lines += ["<details><summary>支持、削弱与未知的具体记录</summary>", "", "```json",
                      json.dumps({k: factor.get(k) for k in ("support", "counterevidence", "unknown", "source_claim_refs")}, ensure_ascii=False, indent=2),
                      "```", "", "</details>"]
    if not joined:
        lines += ["本期尚无可建立时间对应的训练记录；上方身体事实仍保留，不推断未训练或拒绝建议。", ""]
    lines += ["## 下一阶段", "", "继续记录实际重量、次数与已有 RIR；不需要填写建议采纳反馈。以下观察与确认项来自本期实际缺项及适用来源，数值训练选项在本次训练入口按当前计划和行动规则核对。", ""]
    for run in runs:
        from healthzip.science import definitions
        names = definitions()
        for factor in run["hypotheses"]:
            lines += [f"- {factor['title']}：{factor['next_step']}（依据：本期 {', '.join(names[mid]['title'] for mid in factor['metric_refs'])} 的记录与缺项；不表示该因素已被确认为原因。）"]
        for step in run["next_steps"]:
            lines += [f"- {names.get(step['metric_id'], {}).get('title', '来源观测')}：{step['text']}（入口：{step['location']}）"]
    lines += ["", "<details><summary>本期客观对照、原建议与实际记录</summary>", "", "```json",
              json.dumps(report["objective_comparisons"], ensure_ascii=False, indent=2), "```", "", "</details>", "",
              "<details><summary>本期完整证据链与方法边界</summary>", "", *markdown(runs, repo=repo), "</details>", "",
              "## 前两个完整周期的历史比较", "", "以下范围属于前期比较，不是本期事实或本期分母。", "",
              "<details><summary>展开历史范围、数值与证据</summary>", "",
              *markdown([load_run(repo, identity) for identity in report["historical_run_ids"]], repo=repo), "</details>"]
    return "\n".join(lines)


def render_question_report(repo, report, *, runs=None):
    """Readable questions and actions; complete frozen details stay addressable."""
    if "questions" not in report:
        return render_legacy_report(repo, report)
    from collections import Counter

    from healthzip.analytics.display_format import format_measurement, local_timestamp
    from healthzip.analytics.health_context import coverage_label
    from healthzip.knowledge.topics import answer_evidence
    from healthzip.workflows.report_objects import report_findings

    current = report["current"]
    questions = [q for q in report["questions"] if q["report_status"] == "available"]
    lines = ["# 身体与力量联合" + ("周报" if report["period"] == "week" else "月报"), "",
             f"本期 {local_timestamp(current['window_start'], current['timezone'])} 至 {local_timestamp(current['cutoff_time'], current['timezone'])}（结束时刻不含，{current['timezone']}）。",
             "这是截至所列时点的周期观察；前后变化不自动归因于训练或行动。"]
    if current.get("retrospective"):
        lines += ["口径区别：本期专项快照采用当前修订回看历史，可能包含截止后才导入或更正的记录。下方实际问题与行动沿用问题页的截止时可见记录；晚到记录不计入该结果，两者不作为同一可见性口径比较。"]
    if (current.get("selection_context") or {}).get("sleep_selection"):
        lines += ["睡眠口径区别：人工声明的睡眠片段保留在专项冻结结果；下方实际问题按记录睡眠事件的结束日期归属，计算完整日代表值的期间中位数。片段时长与期间统计是不同观察，不能互相替换。"]
    lines += ["", "## 本期主要变化", ""]
    statements = report_findings(report)
    lines += ["- " + text for text in statements]
    if not statements:
        lines.append("本期尚无可对齐的完整日身体比较；以下保留已记录事实与局部结果。")
    background = [q for q in report["questions"] if q.get("report_status") == "background_only"]
    additional_background = [q for q in background if q["observation"] not in statements]
    if additional_background:
        lines += ["", "## 已填写的状态与备注", ""]
        for question in additional_background:
            lines.append(question["observation"])
            lines.extend("下一步：" + step for step in question["steps"])
    goal = next((q.get("goal_context") for q in questions if q.get("goal_context")), None)
    lines += ["", "## 目标与实际训练", ""]
    lines.append("当前目标：" + goal["title"] if goal else "尚未记录独立目标尺度；可查看同条件实际表现，不自动判定目标达成。")
    tasks = current.get("strength_tasks", [])
    source_ids = {source for task in tasks for source in task.get("source_record_ids", [])}
    unknown = Counter(reason for task in tasks for reason in task.get("reason_codes", []))
    lines.append(f"本期保留 {len(tasks)} 个独立训练任务、{len(source_ids)} 个原始组引用。未知条件逐条保留，未合并成可比组。")
    if unknown:
        lines.append(f"有 {sum(unknown.values())} 项条件缺口待核对；具体缺项与原记录身份在冻结明细中逐条保留。")
    if runs is None:
        runs = [load_run(repo, key) for key in report.get("workflow_run_ids", [])]
    sessions = {str(ctx["session_id"]): ctx for run in runs
                for ctx in run.get("supplements", {}).get("training_session_contexts", [])}
    if sessions:
        # A date-level reading summary, not a collapse of scientific identities.
        dates = Counter(local_timestamp(ctx["training_started_at"], current["timezone"], date_only=True) for ctx in sessions.values())
        lines.append("实际训练日期：" + "；".join(f"{day}（{n}场）" for day, n in sorted(dates.items())) + "。")
        if len(sessions) == 1:
            lines.append("训练开始：" + local_timestamp(next(iter(sessions.values()))["training_started_at"], current["timezone"]) + "。")
    else:
        lines.append("本期尚无可建立时间对应的训练记录；已有身体事实仍可查看。")
    declaration = report.get("declaration", {})
    if declaration.get("status"):
        lines.append(declaration["limitation"])
    rendered_claims, rendered_citations = {}, {}
    shown_training = set()
    for question in questions:
        lines += ["", "## " + question["title"], "", question["observation"]]
        comparison_context = question.get("report_comparison_context") or {}
        if comparison_context.get("difference_is_explicit"):
            lines.append("本题使用截止时已可见的记录；睡眠按记录事件结束日期归属，显示完整日的期间统计。与上列不同可见性或人工片段口径分别阅读。")
        for note in dict.fromkeys(question.get("limitations", [])):
            lines.append("- " + note)
        association = question.get("association") or {}
        for group in association.get("groups", []):
            identity = group.get("identity") or {}
            label = " / ".join(str(identity.get(k) or "未记录") for k in ("source", "device"))
            times = "–".join(identity.get("actual_local_time_range", []))
            dates = " 至 ".join(identity.get("date_range", []))
            lines.append(f"分组：{label}；实际采样 {times or '未记录'}；{dates}；配对 {identity.get('paired_dates', 0)} 天。")
            if group.get("status") == "estimated":
                interval = group.get("interval", [])
                estimate = f"观察性条件关联 {group['coefficient']:+.2f} ms/小时"
                if len(interval) == 2:
                    estimate += f"，区间 [{interval[0]:.2f}, {interval[1]:.2f}]"
                lines.append(estimate + "；不是因果效果，同批相邻变化不作为独立支持投票。")
            else:
                lines.append("本组不可估计：" + str(group.get("reason") or "现有记录尚不满足模型条件") + "。")
        ordinary = question.get("ordinary_training") or {}
        ordinary_groups = ordinary.get("series", [])
        unpaired = [group for group in ordinary_groups if not group.get("comparisons")]
        comparable = [group for group in ordinary_groups if group.get("comparisons")]
        for group in comparable:
            if group["series_id"] in shown_training:
                continue
            lines.append("- " + group["summary"])
            shown_training.add(group["series_id"])
        unseen = [group for group in unpaired if group["series_id"] not in shown_training]
        if unseen:
            unpaired = unseen
            shown_training.update(group["series_id"] for group in unpaired)
            missing_conditions = Counter(reason for group in unpaired for reason in group.get("limitations", []))
            lines.append(f"另有 {len(unpaired)} 条独立轨迹（{sum(g['record_count'] for g in unpaired)} 条实际记录）尚无可唯一配对的比较。完整轨迹按动作查看。")
            from healthzip.workflows.presentation import condition_label
            lines.append("；".join(f"{condition_label(reason)}：{count}条轨迹" for reason, count in sorted(missing_conditions.items())))
        evidence = question.get("evidence", {})
        for item in answer_evidence(question):
            identity = (item["claim_id"], item["version"])
            lines.append("")
            if identity in rendered_claims:
                lines.append(f"适用依据：见前文说明〔{rendered_claims[identity]}〕及其适用限制。")
                continue
            number = rendered_claims.setdefault(identity, len(rendered_claims) + 1)
            label = "行动依据" if "action_or_reassessment" in item.get("purposes", []) else "适用说明"
            lines.append(f"{label}〔{number}〕：" + item["statement"])
            lines.extend("- " + limit for limit in item.get("limitations", []))
            originals = {}
            for citation in item.get("citations", []):
                key = (citation.get("source_id"), citation.get("version"))
                original = originals.setdefault(key, {"citation": citation, "locations": []})
                locator = citation.get("locator") or {}
                location = citation.get("section") or "定位见冻结明细"
                if isinstance(locator, dict) and locator.get("page") is not None:
                    location += f" · 第{locator['page']}页"
                elif isinstance(locator, dict) and locator.get("paragraph_id") is not None:
                    location += f" · 段落{locator['paragraph_id']}"
                if location not in original["locations"]:
                    original["locations"].append(location)
            for key, original in originals.items():
                location = "；".join(original["locations"])
                if key in rendered_citations:
                    lines.append(f"- 原文：见来源〔{rendered_citations[key]}〕 · {location}")
                    continue
                reference = rendered_citations.setdefault(key, len(rendered_citations) + 1)
                citation = original["citation"]
                lines.append(f"- 来源〔{reference}〕：[{citation['title']}]({citation['url']}) · {location}")
        lines.append("")
        if evidence.get("restricted_items"):
            lines.append("部分主张或其必要前提存在分歧，仅限制相关解释和建议；独立资料仍保留。")
        if evidence.get("status") in {"not_configured", "service_failure", "no_applicable_sources"}:
            lines.append({"not_configured": "资料库尚未配置；以下为记录与测量核对入口。",
                          "service_failure": "本题资料服务未完成，事实与图表保留。",
                          "no_applicable_sources": "未取得本题适用的已审核说明；不据此补造原因或阈值。"}[evidence["status"]])
        # The selected numerical row retains its identity and standardized units.
        for row in question.get("rows", []):
            if row.get("type") == "metric" and row.get("value") is not None:
                value = format_measurement(row["value"], row.get("unit"), kind=row.get("metric"))
                delta = ("；较前期 " + format_measurement(row["difference"], row.get("unit"), kind=row.get("metric"), signed=True)
                         if row.get("difference") is not None else "；前期比较不足")
                summary = (row.get("comparison") or {}).get("current")
                if summary and summary.get("statistic_kind") == "source_estimate_points":
                    statistic = (f"；窗口内末次来源估计；{summary.get('record_count', 0)}条记录，"
                                 f"发布日期已知{summary.get('publication_count', 0)}条；独立测量次数未知")
                else:
                    statistic = (f"；期间日代表值中位数；{coverage_label(summary)}" if summary else "")
                identity = " / ".join(str(row.get(k) or "未记录") for k in ("source", "device"))
                lines.append(f"- {row.get('title', row.get('metric'))}：{value}{delta}{statistic}；来源/设备 {identity}。")
        if question["id"] == "W5":
            energy = [coverage for run in runs if run["workflow_id"] == "W5"
                      for coverage in run.get("supplements", {}).get("energy_coverage", [])]
            for coverage in energy:
                mean = format_measurement(coverage["mean_kcal_per_complete_day"], "kcal/日")
                source = " / ".join(str(value or "未注明") for value in coverage["stream"])
                lines.append(f"设备配对能量专项：完整能量日覆盖 {coverage['complete_days']}/{coverage['window_days']}；"
                             f"已记录完整日平均 {mean}；来源/设备/协议/版本 {source}。")
            if energy:
                lines.append("缺日不填零，不外推完整周期总量；设备能量为基础与活动分量的既有配对结果，不另加运动摘要或 TEF。")
        lines.extend("下一步：" + step for step in question.get("steps", []))
    lines += ["", "## 上次行动观察", ""]
    actions = [a for q in questions for a in q.get("action_reviews", [])]
    if not actions:
        lines.append("本期没有截止时点可见的已选行动；不把未反馈推断为已执行。")
    for action in actions:
        lines.append("- " + str(action.get("summary") or action.get("action_text", "已选行动")))
        lines.append("执行：" + str(action.get("execution_label") or action.get("status", "未知")) + "。")
        if action.get("review_due"):
            lines.append("计划复评：" + local_timestamp(action["review_due"], current["timezone"]) + "。")
    lines += ["", "## 下一步", ""]
    # Prioritize the selected goal/action, then real events and recent relevant
    # observations. Topic numbering is not a recommendation ranking.
    preferred = [q for q in questions if q.get("action_reviews") or (q.get("goal_context") or {}).get("goal")]
    if goal and goal.get("goal") in {"strength", "hypertrophy"}:
        preferred += [q for q in questions if q["id"] == "W1"]
    preferred += [q for q in questions if q["id"] == "E"]
    def latest(question):
        return max((r["date"] if len(r["date"]) == 10 else local_timestamp(r["date"], current["timezone"], date_only=True)
                    for r in question.get("rows", []) if r.get("date")),
                   default=local_timestamp(current["window_start"], current["timezone"], date_only=True))
    preferred += sorted(questions, key=latest, reverse=True)
    preferred += background
    steps = list(dict.fromkeys(step for q in preferred for step in q.get("steps", [])))
    lines += ["- " + step for step in steps[:3]] or ["继续记录实际值与测量条件，之后按相同口径复评。"]
    lines += ["", "## 冻结依据与明细", "",
              "每题的完整观测、来源记录、日期、分组、行动定义与已选资料保存在冻结结果，可按问题浏览或另行下载完整审计包。",
              "相同内容对象由报告引用复用；再次生成是新的报告版本。后续修订、删除或撤销不会改写此历史正文。",
              "历史说明不代表当前有效建议；当前建议需重新核对资料与适用条件。"]
    return "\n".join(lines)


REPORT_SECTIONS = ("本期主要发现", "力量训练怎样变化", "身体状态怎样变化", "共同观察与反例", "下期关注")


def _source_lines(questions):
    """Render reviewed uses and their exact versions without inventing advice."""
    from healthzip.knowledge.topics import answer_evidence
    lines, shown = [], set()
    for question in questions:
        for item in answer_evidence(question):
            identity = (item["claim_id"], item["version"])
            if identity in shown:
                continue
            shown.add(identity)
            lines += ["", "适用说明：" + item["statement"]]
            lines.extend("- " + limit for limit in item.get("limitations", []))
            citations = {}
            for citation in item.get("citations", []):
                key = (citation.get("source_id"), citation.get("version"))
                if key not in citations:
                    citations[key] = citation
            for citation in citations.values():
                location = citation.get("section") or "定位见冻结明细"
                locator = citation.get("locator") or {}
                if isinstance(locator, dict) and locator.get("page") is not None:
                    location += f" · 第{locator['page']}页"
                lines.append(f"- 来源：[{citation['title']}]({citation['url']}) · {location}")
        evidence = question.get("evidence") or {}
        if evidence.get("restricted_items"):
            lines.append("部分主张或必要前提存在分歧，仅限制相关解释和建议；独立说明仍保留。")
        status = evidence.get("status")
        if status in {"not_configured", "service_failure", "no_applicable_sources"}:
            lines.append({"not_configured": "本题资料库尚未配置；实际记录与比较保留。",
                "service_failure": "本题资料服务暂不可用；实际记录与比较保留。",
                "no_applicable_sources": "未取得本题适用的已审核说明；原因与个人阈值保持未知。"}[status])
    return lines


def _association_activity(association):
    nodes = [association]
    paired, estimated = False, False
    while nodes:
        item = nodes.pop()
        coverage = item.get("coverage") or {}
        groups = item.get("groups") or []
        paired = paired or bool(coverage.get("paired_dates") or coverage.get("paired_observations") or any(
            group.get("pairs") or (group.get("identity") or {}).get("paired_dates") for group in groups))
        estimated = estimated or any(group.get("status") == "estimated" for group in groups)
        if history := item.get("exploratory_history"):
            nodes.append(history)
    return paired, estimated


def _association_lines(association):
    lines = []
    for group in association.get("groups", []):
        identity = group.get("identity") or {}
        label = " / ".join(str(identity.get(k) or "未记录") for k in ("source", "device"))
        dates = " 至 ".join(identity.get("date_range", []))
        lines.append(f"{label}；{dates}；实际配对 {identity.get('paired_dates', len(group.get('pairs', [])))} 天。")
        if group.get("status") == "estimated":
            interval = group.get("interval", [])
            text = f"观察性条件关联 {group['coefficient']:+.2f} ms/小时"
            if len(interval) == 2:
                text += f"，区间 [{interval[0]:.2f}, {interval[1]:.2f}]"
            lines.append(text + "。只调整经过时间；训练、压力和感染等生活因素未全部控制，不能据此归因。")
        else:
            lines.append("本组目前不能估计关联：" + str(group.get("reason") or "现有记录不满足模型条件") + "。")
    history = association.get("exploratory_history")
    if history:
        lines += ["", str(history.get("label") or "同一截止前预设历史范围的探索性关联")]
        scope = history.get("scope") or {}
        lines.append(f"历史分析范围 {scope.get('start', '未提供')} 至 {scope.get('end', '未提供')}；本期覆盖单独保留。")
        lines += _association_lines({"groups": history.get("groups", [])})
    return lines


def _report_source_bindings(report):
    """Attach reviewed uses to actual facts; broad background stays in details.

    This is a display selection after retrieval's authority, population, protocol
    and usage checks. It cannot grant a new permission or drop frozen evidence.
    """
    from healthzip.knowledge.topics import answer_evidence
    multi = report.get("multi_period") or {}
    result, help_items, shown = {}, [], set()
    uses = {
        "direct_recorded_rir_definition": "strength", "direct_recorded_rir_prediction_limits": "strength",
        "population_repetition_load_model_limits": "strength", "record_actual_measurement_context": "resting_heart_rate_bpm",
        "training_response_interpretation_limits": "hrv_sdnn_ms", "within_window_missingness_not_absent_days": "hrv_sdnn_ms",
    }
    claims = {
        "FOLLOWUP-SETS-NOT-STIMULUS": "strength", "V15-CLAIM-LOAD-REPETITION-COMPARISON-IDENTITY": "strength",
        "MASTER-PROGRESSION-GOAL": "strength", "FOLLOWUP-RHR-WEAR-COMPARABILITY": "resting_heart_rate_bpm",
        "FOLLOWUP-SDNN-PERFORMANCE-CONTEXT": "hrv_sdnn_ms", "MASTER-SLEEP-DIARY-FOLLOWUP": "sleep_stage",
        "HC-CARTER-HRV-USE": "hrv_sdnn_ms",
    }
    for question in report.get("questions", []):
        for item in answer_evidence(question):
            identity = item["claim_id"], item["version"]
            if identity in shown:
                continue
            shown.add(identity)
            targets = {uses.get((binding.get("target_claim") or {}).get("scope", {}).get("use"))
                for binding in item.get("answer_bindings", []) if binding.get("answer_complete") is True
                and binding.get("target_coverage_complete") is True}
            targets.add(claims.get(item["claim_id"]))
            targets.discard(None)
            candidates = [series for kind in ("strength", "body") for series in multi.get(kind, [])
                if (kind == "strength" and "strength" in targets) or series.get("metric") in targets]
            if candidates:
                # One concrete fact anchors a method, while every original claim
                # and all independently relevant methods remain in frozen detail.
                target = candidates[0]
                result.setdefault(target["series_id"], []).append(item)
            else:
                help_items.append({"question_id": question["id"], **item})
    return result, help_items


def _strength_series_lines(series, source_bindings):
    """One action table, preserving every original position in shown sessions."""
    from healthzip.analytics.display_format import local_timestamp

    from .presentation import condition_label
    from .report_reading import (
        number,
        outcome_unit_label,
        rir_label,
        strength_findings,
        strength_groups,
    )

    groups = strength_groups(series)
    lines = []
    for group_number, items in enumerate(groups[:12], 1):
        first = items[0]
        outcome = {"s": "时长（秒）", "m": "距离（米）"}.get(first.get("unit"), "次数")
        outcome_unit = outcome_unit_label(first.get("unit")) if outcome != "次数" else ""
        basis = {"plates_per_side_kg": "单边片重", "external_total_kg": "合计外重",
            "per_dumbbell_kg": "每只哑铃", "per_hand_kg": "每只哑铃", "machine_setting": "器械刻度",
            "assistance_setting": "辅助负荷", "added_load_kg": "附重"}.get(first.get("load_basis"), "负荷口径未确认")
        rows = [(item, point) for item in items for point in item.get("points", [])]
        sample = rows[0][1] if rows else {}
        unit = sample.get("recorded_unit") or "单位未填"
        load = sample.get("recorded_load", first.get("load"))
        load_description = ("徒手／无外加负荷" if first.get("load_basis") == "bodyweight_no_external" else
            f"{basis} {number(load) if load is not None else '未填'} {unit}")
        if first.get("load_basis") == "machine_setting" and unit == "level" and load is not None:
            load_description = f"第 {number(load)} 档"
        title = str(first.get("exercise") or "实际动作") + f"（{load_description}）"
        # An ordinal distinguishes independently frozen conditions without
        # exposing an internal equipment/condition hash as ordinary prose.
        if sum(other[0].get("exercise_id") == first.get("exercise_id") for other in groups) > 1:
            title += f" · 独立条件 {group_number}"
        lines += ["", "### " + title, "", strength_findings(items)[0]]
        previous = (first.get("comparison") or {}).get("previous_period") or {}
        end = previous.get("fair_end") or previous.get("observed_end") or previous.get("end")
        if previous.get("start") and end:
            lines.append("上期可比范围（相同已过长度，结束不含）：" + previous["start"] + "—" + end + "。")
        def point_time(row):
            p = row[1]
            return instant(p.get("occurred_at") or p.get("training_started_at") or p["date"] + "T00:00:00Z")

        sessions = list(dict.fromkeys(point.get("session_id") for _, point in sorted(rows, key=point_time)))
        chosen = set(sessions[-8:])
        shown = [(item, point) for item, point in rows if point.get("session_id") in chosen]
        shown.sort(key=lambda row: (point_time(row), row[0].get("position") or 0))
        if shown:
            by_day = {}
            starts = {}
            instances = {}
            for _, point in shown:
                daily = by_day.setdefault(point["date"], [])
                if point.get("session_id") not in daily:
                    daily.append(point.get("session_id"))
                    start = point.get("training_started_at") or point.get("occurred_at")
                    starts[point.get("session_id")] = instant(start) if start else None
                instance_order = instances.setdefault(point.get("session_id"), [])
                if point.get("session_exercise_id") not in instance_order:
                    instance_order.append(point.get("session_exercise_id"))
            lines += [f"观察单位：同一动作各原组位的实际训练；共 {len(sessions)} 场、{len(rows)} 条原组记录。各组{outcome}与 RIR 分别保留。",
                "", f"| 原组位 | 日期与场次开始 | 实际负荷 | {outcome} | RIR |",
                "| --- | --- | --- | --- | --- |"]
            for item, point in shown:
                date = point["date"]
                if point.get("training_started_at"):
                    zone = (item.get("periods") or [{}])[0].get("timezone", "Asia/Shanghai")
                    date = local_timestamp(point["training_started_at"], zone)
                daily = by_day[point["date"]]
                if len(daily) > 1:
                    if None in {starts[s] for s in daily} or len({starts[s] for s in daily}) < len(daily):
                        date += "（当日多场，先后待核对）"
                    else:
                        rank = sorted(daily, key=starts.get).index(point.get("session_id")) + 1
                        date += f"（当日第 {rank} 场）"
                instance_order = instances[point.get("session_id")]
                if len(instance_order) > 1:
                    date += f" · 本动作第 {instance_order.index(point.get('session_exercise_id')) + 1} 次实例"
                load = point.get("recorded_load", point.get("load", item.get("load")))
                load_description = ("徒手／无外加负荷" if item.get("load_basis") == "bodyweight_no_external" else
                    f"{number(load) if load is not None else '未填'} {point.get('recorded_unit') or '单位未填'}")
                if item.get("load_basis") == "machine_setting" and point.get("recorded_unit") == "level" and load is not None:
                    load_description = f"第 {number(load)} 档"
                actual = number(point.get("value"))
                if outcome_unit and point.get("value") is not None:
                    actual += f" {outcome_unit}"
                lines.append(f"| 原第 {item['position']} 组 | {date} | {load_description} | {actual} | {rir_label(point)} |")
            lines.append("全部原组与各自条件保留于冻结明细；在全部轨迹选择该动作和原组位，点历史训练可核对原记录。")
        for limit in dict.fromkeys(text for item in items for text in item.get("limitations", [])):
            text = str(limit)
            lines.append("- " + (condition_label(text) if text.isascii() and "_" in text else text))
        evidence = [item for member in items for item in source_bindings.get(member.get("series_id"), [])]
        if evidence:
            lines.append("本项记录的适用方法说明（不据群体资料推断个人原因或精确误差）：")
            lines += _source_lines([{"evidence": {"items": evidence}}])
    if len(groups) > 12:
        lines.append(f"另有 {len(groups) - 12} 个独立动作条件，可在全部轨迹按动作查找并核对各原组位。")
    return lines


def _series_lines(series, empty, source_bindings=None):
    from healthzip.analytics.display_format import format_measurement
    from healthzip.workflows.presentation import condition_label

    from .report_reading import rir_label

    if not series:
        return [empty]
    if all(item.get("exercise") for item in series):
        return _strength_series_lines(series, source_bindings or {})
    lines = []
    for item in series[:12]:
        title = str(item.get("title") or item.get("exercise") or "实际记录")
        if (item.get("measurement_condition") or {}).get("label"):
            title += " · " + item["measurement_condition"]["label"]
        lines += ["", "### " + title, "",
                  str(item.get("summary") or "该组保留实际日期与原值；现有条件不足以描述多期方向。")]
        from healthzip.science.contracts import instant
        stages = (item.get("trajectory") or {}).get("stages") or []
        cutoff = max((period.get("observed_end") or period["end"] for period in item.get("periods", [])), key=instant, default=None)
        if stages:
            ranges = []
            for stage in stages:
                end = min((stage["end"], cutoff), key=instant) if cutoff else stage["end"]
                ranges.append(f"{stage['title']} {stage['start'][:10]}—{end[:10]}（{stage.get('effective_periods', 0)} 个有效周期）")
            lines.append("阶段按预设日历边界分段（结束不含）：" + "；".join(ranges) + "。")
        previous_period = (item.get("comparison") or {}).get("previous_period") or {}
        if previous_period:
            end = previous_period.get("fair_end") or previous_period.get("observed_end") or previous_period.get("end")
            if end:
                lines.append("上期可比范围（相同已过长度，结束不含）：" + previous_period["start"] + "—" + end + "。")
        if item.get("metric") and (item.get("comparison") or {}).get("current") is not None:
            value = format_measurement(item["comparison"]["current"], item.get("unit"), kind=item["metric"])
            lines.append("本期同来源有效日代表值：" + value + "。")
        if item.get("source"):
            identity = item.get("source_identity") or []
            lines.append("来源：" + " / ".join(str(value or "未记录") for value in identity) + "。")
        if (item.get("measurement_condition") or {}).get("label"):
            lines.append("测量条件：" + item["measurement_condition"]["label"] + "。")
        coverage = item.get("coverage") or (item.get("periods") or [{}])[-1].get("coverage") or {}
        if coverage:
            lines.append(f"本期 {coverage.get('complete_recorded_days', 0)} 个完整记录日用于比较，另有 {coverage.get('partial_recorded_days', 0)} 个部分日已有记录；部分日不计入完整日代表值。")
        points = item.get("points") or []
        if points:
            lines.append(f"观察单位：{'同一动作、原组位的实际训练场次' if item.get('exercise') else '同来源实际测量、事件或发布点；完整日等权统计另列'}；共 {len(points)} 个实际点。最近实际记录：")
            strength = bool(item.get("exercise"))
            if not strength:
                lines.append("页面曲线使用冻结日代表值，点选可看当日全部原测量或事件；完整日与部分日分开标记。"
                    if item.get("kind") != "estimate" else "页面曲线保留实际来源发布点及各自支持窗口，不按日合并为新增独立测量。")
            lines += ["", "| 日期 | 实际负荷 | 次数 | RIR |" if strength else "| 日期 | 记录值 | 日覆盖 |",
                "| --- | --- | --- | --- |" if strength else "| --- | --- | --- |"]
            for point in points[-8:]:
                if strength:
                    load = point.get("recorded_load", point.get("load", item.get("load")))
                    unit = point.get("recorded_unit", "kg")
                    lines.append(f"| {point['date']} | {load if load is not None else '未填'} {unit} | {point.get('value', '未填')} | {rir_label(point)} |")
                else:
                    value = format_measurement(point.get("value"), item.get("unit"), kind=item.get("metric"))
                    day = "完整日，用于比较" if point.get("complete_day") is True else "部分日，不计完整日比较" if point.get("complete_day") is False else "覆盖见冻结明细"
                    lines.append(f"| {point['date']} | {value} | {day} |")
            if len(points) > 8:
                lines.append("全部实际点保留于趋势图和按需读取的冻结明细。" if strength else
                    "全部原测量、事件或发布点保留于按需读取的冻结明细；日代表值不替代原样本。")
        lines.extend("- " + (condition_label(str(text)) if str(text).isascii() and "_" in str(text) else str(text)) for text in item.get("limitations", []))
        items = (source_bindings or {}).get(item.get("series_id"), [])
        if items:
            lines.append("本项记录的适用方法说明（不据群体资料推断个人原因或精确误差）：")
            lines += _source_lines([{"evidence": {"items": items}}])
    if len(series) > 12:
        lines.append(f"另有 {len(series) - 12} 条独立轨迹，可在多期比较明细按动作或来源查看；不将它们合成为全身分数。")
    return lines


def _calendar_coverage_lines(multi):
    lines = ["", "各期实际覆盖与训练机会：", "", "| 日历范围 | 可观察天数 | 完成场次 / 工作组 | 相同已过长度的场次 / 工作组 |", "| --- | --- | --- | --- |"]
    for period in multi.get("periods", []):
        training = period.get("training") or {}
        state = "完整" if period.get("complete") else "部分"
        span = f"{period['start']}—{period['observed_end']}（{state}，结束不含）"
        days = f"{period.get('observable_days', 0)} / 日历 {period.get('calendar_days', 0)} 天"
        completed = f"{training.get('completed_sessions', 0)} 场 / {training.get('completed_work_sets', 0)} 组"
        fair = f"{period.get('fair_observable_days', 0)} 天：{training.get('fair_completed_sessions', 0)} 场 / {training.get('fair_completed_work_sets', 0)} 组"
        if "work_sessions" in training and training["work_sessions"] != training.get("completed_sessions"):
            completed = (f"窗口内结束 {training['completed_sessions']} 场 / {training['completed_work_sets']} 组"
                         f"（按组结束时间，有完成工作组的训练 {training['work_sessions']} 场）")
        lines.append(f"| {span} | {days} | {completed} | {fair} |")
    dates = sorted({day for period in multi.get("periods", []) for day in period.get("training", {}).get("actual_training_dates", [])})
    lines += ["", "实际完成组的训练日期：" + ("、".join(dates) if dates else "当前范围未记录") + "。",
        "训练频率以完成场次 / 可观察日数保留于明细；已开始的场次另计。没有记录的日期不能推断为休息，也不能确定实际训练机会。"]
    return lines


def _sleep_strength_lines(multi, receipts):
    """Render the predeclared comparison, preserving period denominators."""
    from .report_reading import (
        rir_label,
        sleep_confirmation_label,
        sleep_declaration_label,
        sleep_window_label,
    )
    lines = []
    scoped_limits = {}
    declarations = {}
    for key, title in (("sleep_strength_current", "本期睡眠与同条件次数"),
                       ("sleep_strength", "显示范围内的睡眠与同条件次数")):
        metric = multi.get(key) or {}
        zone = (metric.get("window") or {}).get("timezone") or "Asia/Shanghai"
        for audit in (metric.get("value") or {}).get("sleep_declaration_audit", []):
            label = sleep_declaration_label(audit, zone)
            declarations.setdefault(label, None)
        groups = (metric.get("value") or {}).get("groups") or []
        if not groups:
            continue
        bounds = metric.get("window") or {}
        lines += ["", "### " + title, "",
            f"观察窗 {bounds.get('start', '')} 至 {bounds.get('end', '')}（结束不含）；本期和多期分母分别计算。"]
        for group in groups:
            lines += ["", group["summary"], ""]
            if group.get("rows"):
                lines += ["|训练日期|练前睡眠|个人前置参考中位数／差|实际次数／RIR|所选片段的可见性与用户确认|前24小时同来源睡眠总量|",
                    "|---|---|---|---|---|---|"]
                for row in group["rows"]:
                    reference = row.get("reference") or {}
                    baseline, delta = reference.get("value"), reference.get("difference_from_median_minutes")
                    baseline_text = f"{baseline:g} min" if baseline is not None else "参考缺测"
                    if delta is not None and reference.get("comparison_scope", "complete_main_sleep") == "complete_main_sleep" and row.get("sleep_episode_complete", True) is True:
                        baseline_text += f"／{delta:+g} min"
                    if reference.get("coverage_text"):
                        baseline_text += "；" + reference["coverage_text"]
                    visible = "练前已可见" if row.get("known_before_training") is True else "当时不可见；回顾补录" if row.get("known_before_training") is False else "可见时点未知"
                    if row.get("sleep_declaration"):
                        visible += "；" + sleep_confirmation_label(row, zone)
                    sleep = row.get("sleep_observation_text") or f"{row['sleep_minutes']:g} min（完整性见原记录）"
                    total_text = sleep_window_label(row)
                    lines.append(f"|{row['date']}|{sleep}|{baseline_text}|{row['reps']:g} 次／{rir_label(row)}|{visible}|{total_text}|")
            # Pool presentation only when the exact limitation and its method,
            # physical condition, source and sleep definition agree. Windows
            # and positions remain named; no session denominators are added.
            contract = (metric.get("value") or {}).get("contract") or {}
            scope = json.dumps({"contract": {name: contract.get(name) for name in (
                    "question_id", "exposure", "outcome", "direction", "lookback_elapsed_hours", "baseline_days",
                    "reference_cutoff", "comparison_unit", "hypothesis", "not_a_training_decision_rule")},
                "metric_id": metric.get("metric_id"), "algorithm_version": metric.get("algorithm_version"),
                "method_version": metric.get("method_version"),
                **{name: group.get(name) for name in ("relationship_id", "exercise", "condition_key",
                    "load", "load_basis", "load_unit", "sleep_source_identity", "sleep_definition", "sleep_episode_complete")}},
                ensure_ascii=False, sort_keys=True)
            position = f"原第 {group['position']} 组" if group.get("position") is not None else group.get("title", "此记录组")
            context = f"{title}：{position}"
            for limit in group.get("limitations", []):
                entry = scoped_limits.setdefault((str(limit), scope), [])
                if context not in entry:
                    entry.append(context)
    if declarations:
        lines += ["", "已保存的逐夜主睡眠选择："] + ["- " + label for label in declarations]
    if scoped_limits:
        lines += ["", "共同口径与适用限制（各窗口和原组分母仍分别保留）："]
        for (limit, _), contexts in scoped_limits.items():
            lines.append("- " + limit + " 适用：" + "；".join(contexts) + "。")
    receipt = receipts.get("sleep_strength") or {}
    statements = receipt.get("statements") or []
    lines.extend(receipt.get("direction_notes", []))
    if statements:
        lines += ["", "### 对应科学说明", ""]
        for statement in statements:
            lines.append("- " + (statement.get("statement", "") if isinstance(statement, dict) else str(statement)))
    for source in receipt.get("source_contexts", []):
        if source.get("statement"):
            lines.append("来源说明：" + source["statement"])
    seen = set()
    for ref in receipt.get("source_claim_refs", []):
        for citation in ref.get("citations", []):
            url = citation.get("url")
            locator = citation.get("locator") or {}
            section = citation.get("section") or citation.get("section_path") or "原文定位见依据"
            native = locator.get("native_id") if isinstance(locator, dict) else None
            location = section + (f"（{native}）" if native else "")
            identity = (citation.get("source_id"), url, location)
            if identity not in seen:
                seen.add(identity)
                title = citation.get("title") or citation.get("source_id") or "来源说明"
                lines.append(f"- 来源：{title}，{location}，{url or ''}。用途与限制见对应依据。")
    if any((metric.get("value") or {}).get("groups") for metric in
           (multi.get("sleep_strength") or {}, multi.get("sleep_strength_current") or {})):
        lines += ["个人相对较短的睡眠与研究中的急性睡眠干预分别核对；以上次数差不证明个人因果，也不改变现有训练选项。"]
    return lines


def _render_calendar_day(report):
    from healthzip.analytics.display_format import local_timestamp
    from healthzip.science.body_catalog import METRIC_CATALOG
    from healthzip.training.ontology import outcome_domain

    from .report_reading import (
        day_activity_label,
        number,
        pending_workout_label,
        session_timing_lines,
    )

    day = report["calendar_facts"]["days"][report["report_date"]]
    zone = day["window"]["timezone"]
    counts = day["training"]
    lines = [f"# {day['date']} 训练日", "",
             f"记录截止 {local_timestamp(report['cutoff_time'], zone)}（{zone}）。", "",
             f"完成工作组 {counts['work_set_count']} 组，来自 {counts['actual_session_count']} 场力量训练。"
             f"共记录完成热身组 {counts['warmup_set_count']} 组。"]
    activities = day.get("activities", [])
    confirmed = [row for row in activities if not row.get("count_exclusion_reason")]
    pending = [row for row in activities if row.get("count_exclusion_reason")]
    if confirmed:
        lines += ["", f"运动记录 {len(confirmed)} 次。", *[f"- {day_activity_label(row)}" for row in confirmed]]
    if pending:
        lines += ["", pending_workout_label(pending) + "。"]
    if not day["sessions"] and not activities:
        lines += ["", "当天没有可见训练记录。"]
    for index, session in enumerate(day["sessions"], 1):
        lines += ["", f"## 第 {index} 场 · {session['name'] or '训练'}"]
        prefix = {"locked": "当时已有训练前回顾。", "locked_without_review": "当时没有有效训练前回顾。",
                  "open": "报告截止时尚未记录训练前回顾的关闭边界。", "unverified": "当时的训练前回顾无法核实。"}
        lines.append(prefix.get(session["binding"].get("status"), "该版的训练前回顾状态未保存。"))
        if review := session.get("review"):
            lines.append(f"回顾于 {local_timestamp(review['generated_at'], zone)} 签发。")
        lines.extend(timing + "。" for timing in session_timing_lines(session, zone))
        for action in session["actions"]:
            goal = (action.get("goals") or {}).get("outcome_selection") or {}
            goal_label = outcome_domain(goal["domain_id"])["label_zh"] if goal.get("domain_id") else "目标未指定"
            lines.append(f"- {action['name']} · {goal_label}")
            for row in action["groups"]:
                values = []
                for key, unit in (("reps", "次"), ("duration_s", "秒"), ("distance_m", "米"), ("rir", "RIR")):
                    if row.get(key) is not None:
                        values.append(f"{number(row[key])} {unit}")
                if row.get("load_value") is not None:
                    values.insert(0, f"{row['load_value']} {row.get('load_unit') or '单位未知'}")
                role = "热身" if row.get("set_type") == "warmup" else "工作组" if row.get("set_type") == "work" else "实际记录"
                prefix = "有冲突，暂不计入完成组" if row.get("conflicted") else role
                lines.append(f"  - 第 {row.get('set_number') or '未记录'} 组 · {prefix} · {' / '.join(values) or '数值未知'}")
    lines += ["", "## 身体记录", ""]
    if day["body"]["record_count"]:
        observed = {METRIC_CATALOG.get(row.get("canonical_type"), {}).get("title") or "身体测量"
                    for row in day["body"]["records"]}
        if day["body"]["subjective_records"]:
            observed.add("主观记录")
        lines.append(f"共有 {day['body']['record_count']} 条日期内已知记录，涉及{'、'.join(sorted(observed))}。")
    else:
        lines.append("当天无可见身体测量。")
    lines += ["", "## 肌群暴露", ""]
    mapped = [value for value in day["exposure"]["profiles"] if value["status"] != "unavailable"]
    for item in mapped:
        lines.append(f"- {item['label']} · {item['direct_count']} 直接组 / {item['indirect_count']} 间接组。"
                     f"覆盖 {item['covered_parent_sets']} / {item['eligible_parent_sets']} 个工作父组。")
    if not mapped:
        lines.append("当天缺少可归属的正式映射或可计工作父组。")
    lines += ["", "## 后续关注", "", *day["attention"]]
    return "\n".join(lines) + "\n"


def render_report(repo, report, *, runs=None):
    """Fixed five-section reading from the same frozen facts as the frontend."""
    if report["period"] == "day" and report.get("calendar_facts"):
        return _render_calendar_day(report)
    if "multi_period" not in report:
        return render_question_report(repo, report, runs=runs)
    from healthzip.analytics.display_format import local_timestamp

    from .muscle_judgment_reading import export_lines

    current, multi = report["current"], report["multi_period"]
    zone = current["timezone"]
    window = multi.get("window") or {}
    questions = report.get("questions", [])
    source_bindings, help_items = _report_source_bindings(report)
    period_window = report.get("report_window") or {}
    period_end = period_window.get("observed_end", current["cutoff_time"])

    def observed_time(value):
        at = instant(value)
        label = local_timestamp(value, zone)
        return label + (f":{at.second:02d}" if at.second or at.microsecond else "")

    lines = ["# 身体与力量联合" + ("周报" if report["period"] == "week" else "月报"), "",
        f"本期 {local_timestamp(current['window_start'], zone)} 至 {observed_time(period_end)}（结束时刻不含，{zone}）。",
        f"显示近 {window.get('display_count', 8 if report['period'] == 'week' else 6)} 个日历{'周' if report['period'] == 'week' else '月'}，含本期；"
        f"实际范围 {local_timestamp(window.get('start', current['window_start']), zone)} 至 {observed_time(window.get('end', current['window_end']))}。",
        "本期是否完整及各期可观察天数按所列日期判断；缺记录不填零，变化不自动归因于训练。"]
    if report.get("report_month"):
        coverage = report.get("record_coverage") or {}
        lines[2:2] = [f"报告月份 {report['report_month']}；统计窗口 "
            f"[{local_timestamp(period_window['start'], zone)}, {local_timestamp(period_window['end'], zone)})；"
            f"{'已覆盖完整自然月时间范围' if period_window['complete'] else '本月观察尚未结束，以下仅统计截止前已发生且可见的实绩'}。",
            f"资料可见截止 {observed_time(report['cutoff_time'])}；"
            + (f"本月实际训练记录覆盖 {coverage['first_training_date']} 至 {coverage['last_training_date']}。"
               if coverage.get("last_training_date") else "本月尚无已完成工作组记录。")
            + "时间范围完整不表示每天都有记录。"]
    if report.get("week_start"):
        lines[2:2] = [f"所选自然周 [{period_window['start']}, {period_window['end']}) · 资料可见截止 {report['cutoff_time']}"]
    basis = report.get("history_basis") or {}
    if basis.get("mode") == "retrospective":
        lines.append(f"回顾模式。资料截止 {report['cutoff_time']}，补签前的实绩不算建议后的复测。")
        for rid, item in basis.get("issues", {}).items():
            if item["eligibility"] != "unverified":
                lines.append(f"追溯资料 {rid}，原截止 {item['cutoff_time']}，签发于 {item['created_at']}，发布于 {item['published_at']}。")
    observation_summary = multi.get("observation_summary")
    if observation_summary:
        from .report_reading import observation_reference_lines, observation_summary_lines

        scope_details = []
        if report.get("report_month"):
            bounds = "完整自然月" if period_window["complete"] else "本月观察尚未结束"
            coverage = report.get("record_coverage") or {}
            span = (f"有训练记录 {coverage['first_training_date']} 至 {coverage['last_training_date']}"
                    if coverage.get("last_training_date") else "本月尚无已完成工作组记录")
            scope_details = [*lines[2:], ""]
            lines = [*lines[:2], f"报告月份 {report['report_month']} · {bounds} · {span}。"]
        lines += ["", *observation_summary_lines(observation_summary), "",
                  "<details>", "<summary>完整证据、逐组记录与计算口径</summary>", "",
                  *scope_details, *observation_reference_lines(observation_summary)]
    lines.extend(export_lines(report.get("muscle_judgments", ())))
    lines += ["", "## " + REPORT_SECTIONS[0], ""]
    findings = multi.get("findings") or ["本期可比记录不足；以下保留已有的实际日期、数值与覆盖。"]
    if not observation_summary or not observation_summary.get("targets"):
        lines.extend("- " + str(text) for text in findings)
    training_summary = multi.get("training_report_summary") or {}
    if training_summary.get("training"):
        lines += ["", "### 本期肌群与动作覆盖", "", *("- " + line for line in training_summary["training"])]
    if training_summary.get("monthly"):
        lines += ["", "### 各月训练量与频率", "", *("- " + line for line in training_summary["monthly"])]
    declaration = report.get("declaration") or {}
    if declaration.get("status"):
        lines.append(declaration["limitation"])
    lines += _calendar_coverage_lines(multi)
    lines += ["", "## " + REPORT_SECTIONS[1], ""]
    if observation_summary and observation_summary.get("targets"):
        lines.append("下表比较期间代表值。跨期原组有订正或换条件时，请以上方逐组复核为准。")
    lines += _series_lines(multi.get("strength") or [], "当前范围内没有可唯一配对的完成训练；已开始的场次和草稿不计实际完成量。", source_bindings)
    lines.extend("- " + str(item.get("summary") or item) for item in multi.get("load_transitions", []))
    lines += ["", "## " + REPORT_SECTIONS[2], ""]
    lines += _series_lines(multi.get("body") or [], "当前范围内没有同来源、同指标的有效身体记录；缺测不推断身体状态。", source_bindings)
    present_metrics = {item.get("metric") for item in multi.get("body", [])}
    missing = [title for metric, title in (("sleep_stage", "可配对的睡眠事件"), ("hrv_sdnn_ms", "同条件 SDNN")) if metric not in present_metrics]
    if missing:
        lines.append("尚缺" + "、".join(missing) + "；已测身体日值和力量轨迹仍可分别阅读，无法由缺项解释表现变化。")
    if (current.get("selection_context") or {}).get("sleep_selection"):
        lines += ["睡眠口径区别：已明确保存且仍有效的逐夜主睡眠选择用于训练配对；身体多期比较按同来源记录事件结束日期，使用底层有效日值。所选片段、前24小时总量与当地日总量分别冻结和阅读，不把午睡并作前一整晚。"]
    lines += ["", "## " + REPORT_SECTIONS[3], ""]
    if training_summary.get("explanations"):
        lines += ["### 本期训练背景与反例", "", *("- " + line for line in training_summary["explanations"]), ""]
    lines += _sleep_strength_lines(multi, report.get("sleep_strength_evidence") or {})
    context = multi.get("context") or {}
    observations = context.get("summary") or context.get("statements") or context.get("observations") or []
    if isinstance(observations, str):
        observations = [observations]
    lines += ["- " + str(text) for text in observations]
    if not observations:
        lines.append("现有共同记录不足以区分动作、顺序和同期状态的反复线索；可先核对实际场次和记录时间。")
    lines.append(f"共保留 {context.get('observed_sessions', 0)} 场训练的实际背景，其中 {context.get('paired_sessions_with_sleep', 0)} 场匹配同日且练前已结束的记录睡眠事件。")
    lines.append(f"睡眠未匹配 {context.get('observed_sessions', 0) - context.get('paired_sessions_with_sleep', 0)} 场；未匹配不表示没有睡眠。")
    for clue in context.get("grouped_clues", context.get("clues", [])):
        support = "、".join(clue.get("support_dates", [])) or "无"
        counter = "、".join(clue.get("counterexample_dates", [])) or "无"
        pairs = clue.get("contrasts", [])
        effort = "；".join(f"{pair['previous_date']}→{pair['date']}：RIR {pair.get('rir_before_label', pair.get('rir_before'))}→{pair.get('rir_now_label', pair.get('rir_now'))}"
            + ("（仅有边界，无法精确比较）" if pair.get("rir_comparison") == "bounded_cannot_compare_exactly" else "") for pair in pairs)
        lines.append(f"- {clue['exercise']}支持日期：{support}；反例日期：{counter}；{clue.get('missing_rir_contrasts', 0)} 对缺 RIR。{effort}。")
    lines.append("同日共同出现、实际发生在训练前和训练前已经可见分别核对；记录睡眠事件可能是午睡，不自动称为前一整晚。")
    for coverage in context.get("source_coverage", []):
        source = " / ".join(str(value or "未记录") for value in coverage.get("source_identity", []))
        lines.append(f"- {source}：同日记录覆盖 {coverage.get('matched_sessions', 0)} / {coverage.get('session_denominator', 0)} 场；未匹配 {coverage.get('unmatched_sessions', 0)} 场；其中 {coverage.get('known_before_training_samples', 0)} 条样本在练前已知。")
    for question in questions:
        if question["id"] not in {"W2", "W3", "W6", "W8", "E"} or question.get("report_status") not in {"available", "background_only"}:
            continue
        association = question.get("association") or {}
        has_pairs, estimated = _association_activity(association)
        if association and not has_pairs:
            # The related missing metric is already stated above. Keep the
            # exact empty analysis object in frozen details, not as fake prose.
            continue
        lines += ["", "### " + question["title"], "", question["observation"]]
        lines += _association_lines(association)
        for text in question.get("limitations", []):
            if association and not estimated:
                if "模型只调整经过时间" in text:
                    continue
                text = text.replace("这里估计条件关联", "当前尚未估计条件关联")
            lines.append("- " + str(text))
        # Each question keeps its own observation and applicability. Sources for
        # measured facts were attached above rather than copied by W number.
    if help_items:
        lines.append(f"另有 {len(help_items)} 项一般测量方法说明保留在按问题读取的冻结明细，未附到不适用的当前指标。")
    evidence_states = {q.get("evidence", {}).get("status") for q in questions}
    if evidence_states & {"not_configured", "service_failure", "no_applicable_sources", "conflicting", "partial_conflict"}:
        lines.append("部分问题未取得当前适用且可用的已审核资料；实际记录、比较及缺失配对仍保留。撤销、冲突与未命中原因见冻结依据，不能据此补推个人原因。")
    lines += ["", "## " + REPORT_SECTIONS[4], ""]
    if not observation_summary or not observation_summary.get("targets") or (multi.get("focus_fact") or {}).get("kind") == "body_record":
        lines.append(str(multi.get("focus") or "下次查看同条件记录的实际值与日期，确认目前观察是否再次出现。"))
    if training_summary.get("focus") and not observation_summary:
        lines.append(training_summary["focus"])
    focus_fact = multi.get("focus_fact") or {}
    if focus_fact.get("fact_id"):
        lines.append("本项对应上述实际记录；页面可直接打开这些冻结场次，原组引用保留于明细。")
    lines.extend("- " + str(text) for text in multi.get("limitations", []))
    lines += ["", "后续周报和月报直接使用新增实际数据；这条关注不创建任务，也不要求打卡。",
        "原始组、来源修订、完整问题与适用依据保存在冻结明细。后续更正不会改写此正文。"]
    if report.get("archive_kind") == "official":
        lines.append("该自然月的正式原件按编号重开。自定义分析和单独的解释均保留原件。")
    elif report.get("archive_kind") == "custom":
        lines.append("本次自定义复盘单独保存，不替代正式月报，也不作为后续自动观察的基准。")
    if observation_summary:
        lines += ["", "</details>"]
    return "\n".join(lines)
