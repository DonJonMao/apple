"""Independent report tasks reuse the bounded job queue and frozen report store."""
from __future__ import annotations

import json
from collections import OrderedDict
from pathlib import Path
from threading import RLock
from time import perf_counter

from healthzip.db.repository import Repository
from healthzip.preferences import cycle_enabled
from healthzip.ui.health_explanation import _digest, job_result, knowledge_clock, submit_job

_PROGRESS = OrderedDict()
_RECENT = OrderedDict()
_OWNERS = OrderedDict()
_FACT_PREVIEWS = OrderedDict()
_LOCK = RLock()


def report_progress(key):
    with _LOCK:
        return _PROGRESS.get(key, "任务正在排队")


def _owner(database, authority):
    """Bind a receipt to this local user, file instance, workspace and grant."""
    from healthzip.db.workspace import active

    generation = (active() or {}).get("activation_id")
    path = Path(database).resolve()
    stat = path.stat()
    return _digest(("local", str(path), stat.st_dev, stat.st_ino, generation, str(Path.cwd().resolve()), authority))


def report_selection(context_id, plan_session_id):
    """Use the same effective selection in the archive preview and the signed request."""
    context = {"workflow_context_id": context_id} if context_id else {}
    if plan_session_id is not None:
        context["report_plan_session_id"] = plan_session_id
    return context


def request_scope(timezone_name, period, context_id, display_count=None, report_date=None,
                  report_month=None, plan_session_id=None, week_start=None, mode="strict"):
    from healthzip.workflows.period_report import DAY_REPORT_VERSION, REPORT_VERSION

    if period == "week":
        if week_start is None:
            from healthzip.analytics import workspaces
            from healthzip.workflows.multi_period import selected_monday

            week_start = selected_monday(workspaces.datetime.now(workspaces.timezone.utc).isoformat(),
                                         timezone_name).isoformat()
        if display_count is None:
            display_count = 8
    version = DAY_REPORT_VERSION if period == "day" else REPORT_VERSION
    return _digest((version, timezone_name, period, context_id, display_count, report_date, report_month,
                    plan_session_id, week_start, mode))


def report_slot(database, authority, scope):
    return "period_report_job:" + _digest((_owner(database, authority), scope))


def recent_report_job(database, *, timezone_name, period, context_id, display_count=None, report_date=None,
                      judgment_authority=None, report_month=None, plan_session_id=None, week_start=None, mode="strict"):
    """Recover the latest report task in this local workspace after a page reload."""
    if not Path(database).is_file():
        return None
    scope = request_scope(timezone_name, period, context_id, display_count, report_date, report_month, plan_session_id, week_start, mode)
    with _LOCK:
        job = _RECENT.get((_owner(database, judgment_authority), scope))
        return dict(job) if job else None


def submit_report(database, *, cutoff_time, timezone_name, period, context_id, revision, attempt=0,
                  display_count=None, report_date=None, judgment_request=None, report_month=None, plan_session_id=None, week_start=None, mode="strict"):
    if period == "day":
        judgment_request = None
    authority = judgment_request.identity() if judgment_request else None
    if not Path(database).is_file():
        Repository(database).close()
    owner = _owner(database, authority)
    if period == "week":
        from healthzip.workflows.multi_period import selected_monday

        week_start = selected_monday(cutoff_time, timezone_name, week_start).isoformat()
    scope = request_scope(timezone_name, period, context_id, display_count, report_date, report_month, plan_session_id, week_start, mode)
    ownership = {"request_owner": owner, "request_scope": scope, "mode": mode,
                 "cycle_enabled": cycle_enabled(database)}
    knowledge = knowledge_clock(".local/knowledge")
    key = "period-report:" + _digest({**ownership, "cutoff": cutoff_time,
        "revision": revision, "attempt": attempt, "knowledge": knowledge})

    def progress(stage):
        with _LOCK:
            _PROGRESS[key] = stage
            _PROGRESS.move_to_end(key)
            while len(_PROGRESS) > 64:
                _PROGRESS.popitem(last=False)

    def compute():
        from healthzip.workflows.period_report import create_report, explain_month
        started = perf_counter()
        repo = Repository(database)
        try:
            if _owner(database, authority) != owner:
                raise ValueError("report_workspace_changed")
            progress("读取本期事实")
            analysis = {"cutoff_time": cutoff_time, "timezone": timezone_name,
                        "selection_context": report_selection(context_id, plan_session_id)}
            options = {"judgment_request": judgment_request} if judgment_request else {}
            fact_preview = None
            if judgment_request is not None and judgment_request.allowed():
                fact_preview = create_report(repo, analysis, period=period, progress=progress,
                    display_count=display_count, report_date=report_date, report_month=report_month, week_start=week_start,
                    request_id=key + ":facts", **ownership)
                fact_preview["job_fact_elapsed_seconds"] = perf_counter() - started
                with _LOCK:
                    _FACT_PREVIEWS[key] = json.dumps(fact_preview, ensure_ascii=False).encode()
                    _FACT_PREVIEWS.move_to_end(key)
                    while len(_FACT_PREVIEWS) > 64:
                        _FACT_PREVIEWS.popitem(last=False)
                progress("事实版已保存，正在生成综合解释")
            if fact_preview and fact_preview.get("archive_kind") == "official":
                if fact_preview["freeze_request_id"] == key + ":facts":
                    result = explain_month(repo, fact_preview["report_id"], judgment_request=judgment_request,
                                           request_id=key, request_owner=owner, request_scope=scope)
                else:
                    # A different job already issued this month. Reopening the
                    # archive never authorizes an additional model call.
                    result = create_report(repo, analysis, period=period, display_count=display_count,
                                           report_month=report_month, request_id=key, **ownership)
            else:
                result = create_report(repo, analysis, period=period, progress=progress, display_count=display_count,
                    report_date=report_date, report_month=report_month, week_start=week_start, request_id=key,
                    preceding_fact_report_id=fact_preview["report_id"] if fact_preview else None, **ownership, **options)
            if fact_preview is not None:
                result["fact_preview_report_id"] = fact_preview["report_id"]
                result["fact_available_seconds"] = fact_preview.get("job_fact_elapsed_seconds")
            result["job_elapsed_seconds"] = perf_counter()-started
            progress("已保存，可以查看和下载")
            # The queue is shared. Hand every viewer a fresh copy of the same
            # result and never expose a mutable dict stored in a Future.
            return json.dumps(result, ensure_ascii=False).encode()
        finally:
            repo.close()
    with _LOCK:
        existing = _RECENT.get((owner, scope))
        if existing and job_result(existing["key"])["status"] == "pending":
            return existing["key"]
        submit_job(key, compute)
        _RECENT[owner, scope] = {"key": key, "revision": revision, "attempt": attempt, "knowledge": knowledge}
        _OWNERS[key] = (owner, scope)
        _RECENT.move_to_end((owner, scope))
        _OWNERS.move_to_end(key)
        while len(_RECENT) > 64:
            _RECENT.popitem(last=False)
        while len(_OWNERS) > 128:
            _OWNERS.popitem(last=False)
        return key


def poll_report(key, *, database=None, judgment_authority=None, request_scope=None):
    """A job URL alone never authorizes access to a report or its fact preview."""
    from contextlib import closing

    from healthzip.workflows.period_report import load_report, report_identity_for_request
    from healthzip.workflows.report_catalog import month_request
    from healthzip.workflows.report_integrity import read_manifest
    from healthzip.workflows.report_objects import _read_object_json

    expired = {"status": "expired"}
    if not database or not Path(database).is_file():
        return expired
    owner = _owner(database, judgment_authority)
    with _LOCK:
        registered = _OWNERS.get(key)
        if registered and (registered[0] != owner or (request_scope and registered[1] != request_scope)):
            return expired
        preview = _FACT_PREVIEWS.get(key) if registered else None
    status = job_result(key) if registered else expired
    pending_preview = status["status"] in {"pending", "failed"} and preview is not None
    encoded = preview if pending_preview else status.get("result")
    generated = json.loads(encoded) if encoded is not None else None
    if generated is not None and not generated.get("content_signature"):
        # Unsigned ephemeral previews have no persisted identity.
        return {**status, ("fact_preview" if pending_preview else "result"): generated}
    if status["status"] == "pending" and not pending_preview:
        return status

    # A request may be an alias of an already archived month. Verify the
    # request owner separately from the immutable original's content digest.
    damaged = {"status": "failed", "reason_code": "invalid_receipt"}
    with closing(Repository(database)) as repo:
        requests = (key + ":facts",) if pending_preview else (key, key + ":facts")
        for request in requests:
            identity = report_identity_for_request(request)
            try:
                alias = month_request(repo, identity)
                if alias:
                    identity = alias["report_id"]
                if generated is None:
                    report = load_report(repo, identity)
                else:
                    # Recheck only the signed receipt and raw projection
                    # address. No reconstruction of an unchanged report.
                    header, text = read_manifest(repo, identity)
                    if (generated.get("report_id") != identity or generated.get("markdown") != text
                            or generated.get("receipt_digest") != header.get("receipt_digest")
                            or generated["content_signature"] != header.get("content_signature")):
                        return damaged
                    _read_object_json(repo, {"$frozen_object": header["reading_ref"]}, "local")
                    report = generated
            except ValueError as exc:
                if str(exc) == "joint_report_not_found":
                    continue
                return damaged
            if alias and alias.get("receipt_digest") != report.get("receipt_digest"):
                return damaged
            receipt = alias or report
            if (receipt.get("request_owner") != owner or not alias and report.get("freeze_request_id") != request
                    or request_scope and receipt.get("request_scope") != request_scope):
                return expired
            if request == key:
                return {"status": "ready", "result": report}
            return {**status, "fact_preview": report}
    return damaged if generated is not None else status
