"""Real report jobs keep a compact reader and respect edited request scopes."""
import re
import time
from contextlib import closing
from datetime import date, datetime
from threading import Event

import pytest
from streamlit.testing.v1 import AppTest

from healthzip.db.repository import Repository
from tests.monthly_report_v3_fixture import CUTOFF, seed_monthly_v3


def _settings(app):
    return next(item for item in app.expander if item.label == "报告设置")


def _report_id(app):
    # The interactive signed reader uses st.html. Previews carry a separate
    # marker and cannot satisfy this check for a completed report.
    for item in app.get("html"):
        if match := re.search(r'data-hz-report-id="([^"]+)"', item.proto.body):
            assert "data-hz-view=" in item.proto.body
            return match[1]
    return next((match[1] for item in app.markdown
                 if (match := re.search(r'data-hz-report-id="([^\"]+)"', item.value))), None)


def _ready(app):
    for _ in range(100):
        app.run()
        assert not app.exception, [item.message for item in app.exception]
        if identity := _report_id(app):
            return identity
        time.sleep(.02)
    raise AssertionError("The isolated actual report job did not finish")


@pytest.fixture
def report_app(tmp_path, monkeypatch):
    from healthzip.ai import muscle_judgment
    from healthzip.analytics import workspaces
    from healthzip.ui import report_jobs
    from healthzip.workflows import period_report

    monkeypatch.chdir(tmp_path)
    for key in tuple(__import__("os").environ):
        if key.startswith("HEALTHZIP_AI_"):
            monkeypatch.delenv(key)

    def forbidden(*args, **kwargs):
        raise AssertionError("The report UI test must not call a real model")

    monkeypatch.setattr(muscle_judgment, "_send", forbidden)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            value = datetime.fromisoformat(CUTOFF)
            return value.astimezone(tz) if tz else value.replace(tzinfo=None)

    monkeypatch.setattr(workspaces, "datetime", Clock)
    database = tmp_path / "synthetic.sqlite3"
    with closing(Repository(database)) as repo:
        fixture = seed_monthly_v3(repo, "M01")
    calls, polls = [], []
    original = period_report.create_report
    original_poll = report_jobs.poll_report
    hold, release, entered = Event(), Event(), Event()

    def create(repo, analysis, **kwargs):
        calls.append({"month": kwargs.get("report_month"), "period": kwargs["period"],
                      "display_count": kwargs.get("display_count"), "request_id": kwargs["request_id"],
                      "selection_context": dict(analysis.get("selection_context") or {})})
        entered.set()
        if hold.is_set():
            assert release.wait(10), "Controlled worker release was not signalled"
        return original(repo, analysis, **kwargs)

    def poll(*args, **kwargs):
        polls.append(args[0])
        return original_poll(*args, **kwargs)

    monkeypatch.setattr(period_report, "create_report", create)
    monkeypatch.setattr(report_jobs, "poll_report", poll)
    script = f'''from healthzip.db.repository import Repository
from healthzip.ui.review_page import render_review
from contextlib import closing
with closing(Repository({str(database)!r})) as repo:
    render_review(repo, timezone_name="Asia/Shanghai")
'''
    app = AppTest.from_string(script, default_timeout=30)
    app.query_params["report_mode"] = "month"
    app.query_params["report_month"] = "2026-11"
    app.run()
    assert not app.exception
    try:
        yield app, database, fixture, calls, polls, hold, release, entered
    finally:
        release.set()


def test_initial_pending_ready_and_reopen_use_one_existing_job_result(report_app, monkeypatch):
    from healthzip.workflows import period_report

    app, database, _, calls, polls, hold, release, entered = report_app
    assert _settings(app).proto.expanded and not calls
    assert app.date_input(key="review_report_month").value == date(2026, 11, 1)
    hold.set()
    app.button(key="generate_period_report").click().run()
    assert not app.exception and not _settings(app).proto.expanded
    assert app.button(key="generate_period_report").disabled
    # A disabled button confirms submission. The worker may still be opening
    # its independent connection. Synchronize before counting its invocations.
    assert entered.wait(10), "Submitted report never entered the worker"
    assert len(calls) == 1
    release.set()
    first = _ready(app)
    assert not _settings(app).proto.expanded
    assert not app.button(key="generate_period_report").disabled
    assert app.button(key="generate_period_report").label == "打开 2026-11 原件"
    polls.clear()

    def no_reload(*args, **kwargs):
        raise AssertionError("An unchanged ready job must reuse its existing result")

    with monkeypatch.context() as local:
        local.setattr(period_report, "load_report", no_reload)
        app.run()
        assert not app.exception
    assert _report_id(app) == first and len(calls) == 1 and len(polls) == 1
    app.button(key="generate_period_report").click().run()
    second = _ready(app)
    assert second == first and len(calls) == 1
    assert calls[0]["month"] == "2026-11"
    assert app.query_params["report"] == first
    with closing(Repository(database)) as repo:
        assert repo.one("SELECT count(*) FROM joint_period_report")[0] == 1
        assert repo.one("SELECT report_id FROM month_archive")[0] == first


@pytest.mark.parametrize("changed", ["month", "plan", "comparison", "period"])
def test_settings_changes_do_not_reconnect_the_previous_job_url(report_app, changed):
    app, _, fixture, calls, _, _, _, _ = report_app
    app.button(key="generate_period_report").click().run()
    first = _ready(app)
    original_request = app.query_params["report_job"]
    assert first and original_request
    if changed == "month":
        app.date_input(key="review_report_month").set_value(date(2026, 10, 1)).run()
    elif changed == "plan":
        app.selectbox(key="review_report_plan").set_value(fixture["plan_session_id"]).run()
    elif changed == "comparison":
        app.number_input(key="report_display_count:month").set_value(8).run()
    else:
        app.radio(key="review_period").set_value("本周").run()
    assert not app.exception
    assert "report_job" not in app.query_params
    assert _report_id(app) is None and _settings(app).proto.expanded
    assert len(calls) == 1  # Editing settings alone does not submit work.
    app.button(key="generate_period_report").click().run()
    second = _ready(app)
    assert second != first and len(calls) == 2
    assert app.query_params["report_job"] != original_request
    request = calls[-1]
    assert request["month"] == ("2026-10" if changed == "month" else None if changed == "period" else "2026-11")
    assert request["display_count"] == (8 if changed in {"comparison", "period"} else 6)
    assert request["selection_context"].get("report_plan_session_id") == (
        fixture["plan_session_id"] if changed == "plan" else None)


@pytest.mark.parametrize("first_custom", [True, False])
def test_declaration_requires_explicit_month_selection_even_when_an_original_exists(report_app, first_custom):
    from healthzip.workflows.report_catalog import month_membership
    from healthzip.workflows.storage import save_context

    app, database, _, calls, *_ = report_app
    with closing(Repository(database)) as repo:
        cid = save_context(repo, {"population": "trained_adults"})
    app.session_state["analysis_contexts"] = {str(database.resolve()): cid}
    app.run()
    toggle = f"month_declaration:{database.resolve()}:{cid}"
    assert not app.checkbox(key=toggle).value
    issued = {}
    for custom in (first_custom, not first_custom):
        app.checkbox(key=toggle).set_value(custom).run()
        assert not app.exception
        assert any("自定义复盘" in line.value for line in app.caption) is custom
        assert app.button(key="generate_period_report").label == "生成 2026-11 月报"
        app.button(key="generate_period_report").click().run()
        rid = _ready(app)
        issued[rid] = "custom" if custom else "official"
        assert calls[-1]["selection_context"] == ({"workflow_context_id": cid} if custom else {})
        with closing(Repository(database)) as repo:
            assert month_membership(repo, "local") == issued
    assert len(calls) == len(issued) == 2
    app.checkbox(key=toggle).uncheck().run()
    assert app.button(key="generate_period_report").label == "打开 2026-11 原件"
    assert issued[_report_id(app)] == "official"
