"""Runtime observation only for a separate synthetic reproduction; not product code."""
from pathlib import Path
import json
import sqlite3
import threading
import time
import traceback


def install():
    import healthzip.ui.health_explanation as queue
    import healthzip.ui.report_jobs as reports
    if getattr(queue, '_diagnostic_future_trace_installed', False):
        return
    queue._diagnostic_future_trace_installed = True
    path = Path('.local/future-trace.jsonl')
    lock = threading.Lock()
    previous = {}

    def record(event, **fields):
        with lock:
            with path.open('a') as output:
                output.write(json.dumps({'event': event, 'unix': time.time(), 'monotonic': time.monotonic(), **fields}, ensure_ascii=False) + '\n')

    def error_fields(error):
        text = str(error).lower()
        known = next((label for token, label in (
            ('database is locked', 'sqlite_database_locked'),
            ('database table is locked', 'sqlite_table_locked'),
            ('concurrent_joint_report_inputs_changed_retry_required', 'joint_report_inputs_changed'),
            ('readonly database', 'sqlite_readonly'),
        ) if token in text), 'unclassified_exception_text_omitted')
        return {'exception_type': type(error).__module__ + '.' + type(error).__name__,
            'message_code': known, 'sqlite_errorcode': getattr(error, 'sqlite_errorcode', None),
            'sqlite_errorname': getattr(error, 'sqlite_errorname', None),
            'frames': [{'file': frame.filename.split('/healthzip/')[-1] if '/healthzip/' in frame.filename else Path(frame.filename).name,
                        'function': frame.name, 'lineno': frame.lineno} for frame in traceback.extract_tb(error.__traceback__)]}

    original_submit = reports.submit_job
    def submit(key, compute):
        def traced_compute():
            record('compute_started', key=key)
            try:
                result = compute()
            except BaseException as error:
                record('compute_failed', key=key, progress=reports.report_progress(key), **error_fields(error))
                raise
            record('compute_completed', key=key, report_id=result.get('report_id'), progress=reports.report_progress(key))
            return result
        future = original_submit(key, traced_compute)
        record('future_returned', key=key, future_id=id(future), done=future.done(), jobs=len(queue._JOBS))
        return future
    reports.submit_job = submit
    original_request = reports.submit_report
    def request(*args, **kwargs):
        record('submit_requested', period=kwargs.get('period'), attempt=kwargs.get('attempt'), display_count=kwargs.get('display_count'))
        key = original_request(*args, **kwargs)
        record('submit_returned', key=key)
        return key
    reports.submit_report = request
    original_poll = reports.poll_report
    def poll(key):
        result = original_poll(key)
        state = result.get('status')
        if previous.get(key) != state:
            previous[key] = state
            record('poll_transition', key=key, status=state, reason_code=result.get('reason_code'), progress=reports.report_progress(key))
        return result
    reports.poll_report = poll
    record('installed', report_jobs_source=reports.__file__, queue_source=queue.__file__,
           max_jobs=queue._MAX_JOBS, max_pending=queue._MAX_PENDING, ttl=queue._TTL)


install()
