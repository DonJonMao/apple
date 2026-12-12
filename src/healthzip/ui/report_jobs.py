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


def _owner(database, authority):
    """Bind a receipt to this local user, file instance, workspace and grant."""
    path = Path(database).resolve()
    stat = path.stat()
    return _digest(("local", str(path), stat.st_dev, stat.st_ino, str(Path.cwd().resolve()), authority))


def request_scope(timezone_name, period, context_id, display_count=None, report_date=None,
                  report_month=None, plan_session_id=None, week_start=None):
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
                    plan_session_id, week_start))


def report_slot(database, authority, scope):
    return "period_report_job:" + _digest((_owner(database, authority), scope))


def recent_report_job(database, *, timezone_name, period, context_id, display_count=None, report_date=None,
                      judgment_authority=None, report_month=None, plan_session_id=None, week_start=None):
    """Recover the latest report task in this local workspace after a page reload."""
    if not Path(database).is_file():
        return None
    scope = request_scope(timezone_name, period, context_id, display_count, report_date, report_month, plan_session_id, week_start)
    with _LOCK:
        job = _RECENT.get((_owner(database, judgment_authority), scope))
        return dict(job) if job else None


def submit_report(database, *, cutoff_time, timezone_name, period, context_id, revision, attempt=0,
                  display_count=None, report_date=None, judgment_request=None, report_month=None, plan_session_id=None, week_start=None):
    if period == "day":
        judgment_request = None
    authority = judgment_request.identity() if judgment_request else None
    if not Path(database).is_file():
        Repository(database).close()
    owner = _owner(database, authority)
    if period == "week":
        from healthzip.workflows.multi_period import selected_monday

        week_start = selected_monday(cutoff_time, timezone_name, week_start).isoformat()
    scope = request_scope(timezone_name, period, context_id, display_count, report_date, report_month, plan_session_id, week_start)
    ownership = {"request_owner": owner, "request_scope": scope}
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
        from healthzip.workflows.period_report import create_report
        started = perf_counter()
        repo = Repository(database)
        try:
            if _owner(database, authority) != owner:
                raise ValueError("report_workspace_changed")
            progress("读取本期事实")
            context = {"workflow_context_id": context_id} if context_id else {}
            if plan_session_id is not None:
                context["report_plan_session_id"] = plan_session_id
            analysis = {"cutoff_time": cutoff_time, "timezone": timezone_name, "selection_context": context or {}}
            options = {"judgment_request": judgment_request} if judgment_request else {}
            fact_preview = None
            if judgment_request is not None and judgment_request.allowed():
                fact_preview = create_report(repo, analysis, period=period, progress=progress,
                    display_count=display_count, report_date=report_date, report_month=report_month, week_start=week_start,
                    request_id=key + ":facts", **ownership)
                fact_preview["job_fact_elapsed_seconds"] = perf_counter() - started
                with _LOCK:
                    _FACT_PREVIEWS[key] = fact_preview
                    _FACT_PREVIEWS.move_to_end(key)
                    while len(_FACT_PREVIEWS) > 64:
                        _FACT_PREVIEWS.popitem(last=False)
                progress("事实版已保存，正在生成综合解释")
            result = create_report(repo, analysis, period=period, progress=progress, display_count=display_count,
                                   report_date=report_date, report_month=report_month, week_start=week_start, request_id=key,
                                   preceding_fact_report_id=fact_preview["report_id"] if fact_preview else None, **ownership, **options)
            if fact_preview is not None:
                result["fact_preview_report_id"] = fact_preview["report_id"]
                result["fact_available_seconds"] = fact_preview.get("job_fact_elapsed_seconds")
            result["job_elapsed_seconds"] = perf_counter()-started
            progress("已保存，可以查看和下载")
            return result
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
    if status["status"] in {"pending", "failed"} and preview is not None:
        return {**status, "fact_preview": preview}
    if status["status"] in {"pending", "ready"}:
        return status

    # Both phases use durable, independently signed request IDs. Verify the
    # receipt before decoding its content, including after process restart.
    with closing(Repository(database)) as repo:
        for request in (key, key + ":facts"):
            identity = report_identity_for_request(request)
            row = repo.one("""SELECT json_extract(payload_json,'$.request_owner'),
                         json_extract(payload_json,'$.request_scope'), json_extract(payload_json,'$.freeze_request_id')
                         FROM joint_period_report WHERE user_id='local' AND report_id=?""", (identity,))
            if row is None:
                continue
            if row[0] != owner or (request_scope and row[1] != request_scope) or row[2] != request:
                return expired
            report = load_report(repo, identity)
            if request == key:
                return {"status": "ready", "result": report}
            return {**status, "fact_preview": report}
    return status
