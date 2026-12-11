"""Independent report tasks reuse the bounded job queue and frozen report store."""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
from threading import RLock
from time import perf_counter

from healthzip.db.repository import Repository
from healthzip.ui.health_explanation import _digest, job_result, knowledge_clock, submit_job

_PROGRESS = OrderedDict()
_RECENT = OrderedDict()
_OWNERS = OrderedDict()
_FACT_PREVIEWS = OrderedDict()
_LOCK = RLock()


def report_progress(key):
    with _LOCK:
        return _PROGRESS.get(key, "任务正在排队")


def _scope(database, timezone_name, period, context_id, display_count, report_date, authority,
           report_month=None, plan_session_id=None):
    return (str(Path(database).resolve()), timezone_name, period, context_id, display_count, report_date, authority,
            report_month, plan_session_id)


def recent_report_job(database, *, timezone_name, period, context_id, display_count=None, report_date=None,
                      judgment_authority=None, report_month=None, plan_session_id=None):
    """Recover the latest report task in this local workspace after a page reload."""
    with _LOCK:
        job = _RECENT.get(_scope(database, timezone_name, period, context_id, display_count, report_date, judgment_authority,
                                report_month, plan_session_id))
        return dict(job) if job else None


def submit_report(database, *, cutoff_time, timezone_name, period, context_id, revision, attempt=0,
                  display_count=None, report_date=None, judgment_request=None, report_month=None, plan_session_id=None):
    if period == "day":
        judgment_request = None
    authority = judgment_request.identity() if judgment_request else None
    scope = _scope(database, timezone_name, period, context_id, display_count, report_date, authority,
                   report_month, plan_session_id)
    knowledge = knowledge_clock(".local/knowledge")
    key = "period-report:" + _digest({"database": str(database), "cutoff": cutoff_time, "zone": timezone_name,
        "period": period, "display_count": display_count, "report_date": report_date,
        "report_month": report_month, "plan_session_id": plan_session_id,
        "context_id": context_id, "revision": revision, "attempt": attempt, "knowledge": knowledge,
        **({"judgment_authority": authority} if authority else {})})

    def progress(stage):
        with _LOCK:
            _PROGRESS[key] = stage
            _PROGRESS.move_to_end(key)
            while len(_PROGRESS) > 64:
                _PROGRESS.popitem(last=False)

    def compute():
        from healthzip.workflows.period_report import create_report
        started = perf_counter()
        repo = Repository(database)
        try:
            progress("读取本期事实")
            context = {"workflow_context_id": context_id} if context_id else {}
            if plan_session_id is not None:
                context["report_plan_session_id"] = plan_session_id
            analysis = {"cutoff_time": cutoff_time, "timezone": timezone_name, "selection_context": context or {}}
            options = {"judgment_request": judgment_request} if judgment_request else {}
            fact_preview = None
            if judgment_request is not None and judgment_request.allowed():
                fact_preview = create_report(repo, analysis, period=period, progress=progress,
                    display_count=display_count, report_date=report_date, report_month=report_month,
                    request_id=key + ":facts")
                fact_preview["job_fact_elapsed_seconds"] = perf_counter() - started
                with _LOCK:
                    _FACT_PREVIEWS[key] = fact_preview
                    _FACT_PREVIEWS.move_to_end(key)
                    while len(_FACT_PREVIEWS) > 64:
                        _FACT_PREVIEWS.popitem(last=False)
                progress("事实版已保存，正在生成综合解释")
            result = create_report(repo, analysis, period=period, progress=progress, display_count=display_count,
                                   report_date=report_date, report_month=report_month, request_id=key,
                                   preceding_fact_report_id=fact_preview["report_id"] if fact_preview else None, **options)
            if fact_preview is not None:
                result["fact_preview_report_id"] = fact_preview["report_id"]
                result["fact_available_seconds"] = fact_preview.get("job_fact_elapsed_seconds")
            result["job_elapsed_seconds"] = perf_counter()-started
            progress("已保存，可以查看和下载")
            return result
        finally:
            repo.close()
    with _LOCK:
        existing = _RECENT.get(scope)
        if existing and job_result(existing["key"])["status"] == "pending":
            return existing["key"]
        submit_job(key, compute)
        _RECENT[scope] = {"key": key, "revision": revision, "attempt": attempt, "knowledge": knowledge}
        _OWNERS[key] = (scope[0], authority)
        _RECENT.move_to_end(scope)
        _OWNERS.move_to_end(key)
        while len(_RECENT) > 64:
            _RECENT.popitem(last=False)
        while len(_OWNERS) > 128:
            _OWNERS.popitem(last=False)
        return key


def poll_report(key, *, database=None, judgment_authority=None):
    with _LOCK:
        owner = _OWNERS.get(key)
    status = (job_result(key) if database is None or owner == (str(Path(database).resolve()), judgment_authority)
              else {"status": "expired"})
    if status["status"] in {"pending", "failed"}:
        with _LOCK:
            preview = _FACT_PREVIEWS.get(key)
        if preview is not None:
            return {**status, "fact_preview": preview}
    if status["status"] != "expired" or database is None:
        return status
    from contextlib import closing

    from healthzip.workflows.period_report import load_report, report_identity_for_request

    with closing(Repository(database)) as repo:
        try:
            result = load_report(repo, report_identity_for_request(key))
        except ValueError as exc:
            if str(exc) != "joint_report_not_found":
                raise
            return status
    return {"status": "ready", "result": result}
