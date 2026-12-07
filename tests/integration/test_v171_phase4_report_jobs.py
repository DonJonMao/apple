"""Exercise report request recovery without sharing a connection with the worker."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event
from time import monotonic, sleep

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.ui import health_explanation, report_jobs
from healthzip.workflows import period_report
from healthzip.workflows.dependencies import input_version


def _options(repo, cutoff):
    return {"cutoff_time": cutoff.isoformat(), "timezone_name": "UTC", "period": "day",
            "context_id": None, "report_date": cutoff.date().isoformat(),
            "revision": input_version(repo, None, include_sleep_selection=True)}


def _settled(key, database):
    limit = monotonic() + 35
    while monotonic() < limit:
        result = report_jobs.poll_report(key, database=database)
        if result["status"] != "pending":
            return result
        sleep(0.02)
    raise AssertionError("The test report job did not settle")


def test_p4_report_job_reopens_coalesces_and_receipt_survives_queue_eviction(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    database = tmp_path / "synthetic.sqlite3"
    isolated = tmp_path / "different-workspace.sqlite3"
    entered, release = Event(), Event()
    real = period_report.create_report

    def blocked(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return real(*args, **kwargs)

    monkeypatch.setattr(period_report, "create_report", blocked)
    cutoff = datetime.now(timezone.utc)
    with closing(Repository(database)) as repo, closing(Repository(isolated)) as other:
        options = _options(repo, cutoff)
        first = report_jobs.submit_report(database, **options)
        try:
            assert entered.wait(5)
            assert report_jobs.poll_report(first, database=database)["status"] == "pending"
            reopened = report_jobs.recent_report_job(database, timezone_name="UTC", period="day",
                                                      context_id=None, report_date=options["report_date"])
            assert reopened["key"] == first
            assert report_jobs.poll_report(first, database=isolated)["status"] == "expired"
            repeat = report_jobs.submit_report(database, **{**options,
                "cutoff_time": (cutoff + timedelta(seconds=1)).isoformat(), "attempt": 1})
            assert repeat == first
        finally:
            release.set()
        result = _settled(first, database)
        assert result["status"] == "ready"
        report_id = result["result"]["report_id"]
        assert repo.one("SELECT COUNT(*) FROM joint_period_report")[0] == 1
        assert other.one("SELECT COUNT(*) FROM joint_period_report")[0] == 0
        with health_explanation._LOCK:
            health_explanation._JOBS.pop(first)
        with report_jobs._LOCK:
            report_jobs._OWNERS.pop(first)
        after_eviction = report_jobs.poll_report(first, database=database)
        assert after_eviction["result"]["report_id"] == report_id
        assert report_jobs.poll_report(first, database=isolated)["status"] == "expired"
        new_options = _options(repo, datetime.now(timezone.utc))
        second = report_jobs.submit_report(database, **new_options, attempt=2)
        assert _settled(second, database)["result"]["report_id"] != report_id
        assert repo.one("SELECT COUNT(*) FROM joint_period_report")[0] == 2


def test_p4_failed_worker_can_retry_and_does_not_hold_training_write_lock(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    database = tmp_path / "synthetic-failure.sqlite3"
    entered, release = Event(), Event()
    real = period_report.create_report

    def failing(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        raise RuntimeError("synthetic worker failure")

    monkeypatch.setattr(period_report, "create_report", failing)
    with closing(Repository(database)) as repo:
        service = TrainingService(repo)
        session = service.start_session("合成训练")
        action = service.add_exercise(session["id"], "psa.ex.barbell_bench_press", {})
        job = report_jobs.submit_report(database, **_options(repo, datetime.now(timezone.utc)))
        try:
            assert entered.wait(5)
            saved = service.add_set(action["id"], {"completion_state": "completed", "reps": 8})
            assert saved["status"] == "saved"
        finally:
            release.set()
        assert _settled(job, database)["status"] == "failed"
        assert repo.one("SELECT COUNT(*) FROM joint_period_report")[0] == 0
        monkeypatch.setattr(period_report, "create_report", real)
        retry = report_jobs.submit_report(database, **_options(repo, datetime.now(timezone.utc)), attempt=1)
        result = _settled(retry, database)
        assert result["status"] == "ready"
        assert repo.one("SELECT COUNT(*) FROM joint_period_report")[0] == 1
        assert service.get_set(saved["set_uuid"])["reps"] == 8


def test_p4_pending_report_survives_application_navigation(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    root = Path(__file__).resolve().parents[2]
    monkeypatch.chdir(tmp_path)
    database = tmp_path / "navigation-check.sqlite3"
    Repository(database).close()
    entered, release = Event(), Event()
    create = period_report.create_report

    def pause(*args, **kwargs):
        entered.set()
        assert release.wait(25)
        return create(*args, **kwargs)

    monkeypatch.setattr(period_report, "create_report", pause)
    app = AppTest.from_string("import runpy\nimport streamlit as st\n"
        f"st.session_state.setdefault('database_path', {str(database)!r})\n"
        "st.session_state.setdefault('main_workspace', '复盘')\n"
        f"runpy.run_path({str(root / 'app.py')!r}, run_name='__main__')").run(timeout=30)
    try:
        app.button(key="generate_period_report").click().run(timeout=30)
        assert entered.wait(5)
        assert not app.exception and app.button(key="generate_period_report").disabled
        app.radio(key="main_workspace").set_value("总览").run(timeout=30)
        app.radio(key="main_workspace").set_value("复盘").run(timeout=30)
        assert not app.exception and app.button(key="generate_period_report").disabled
        assert any("可以切页" in item.value for item in app.info)
    finally:
        release.set()
    job = report_jobs.recent_report_job(database, timezone_name="Asia/Shanghai", period="week",
                                        context_id=None, display_count=8)
    assert _settled(job["key"], database)["status"] == "ready"
    app.run(timeout=30)
    assert not app.exception and any("完整本地复盘已保存" in item.value for item in app.caption)
    with closing(Repository(database)) as reopened:
        assert reopened.one("SELECT COUNT(*) FROM joint_period_report")[0] == 1
