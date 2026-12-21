"""The published result, hot reuse and reopened views bind to one validated issue."""

import json
import sqlite3
from contextlib import closing

import pytest

from healthzip.analytics.cache import clear
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows import period_report, report_objects
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_catalog import trajectory_page
from tests.integration.test_report_month_identity import END, ZONE, _training
from tests.muscle_judgment_fixture import training_clock


@pytest.fixture
def workspace(tmp_path):
    clear()
    with closing(Repository(tmp_path / "synthetic.db")) as repo:
        TrainingService(repo).create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        _training(repo, "2026-11-03T18:00:00+08:00")
        _training(repo, "2026-11-10T18:00:00+08:00", reps=9)
        yield repo
    clear()


def issue(repo, token="original", **opts):
    return create_report(
        repo, {"cutoff_time": END, "timezone": ZONE}, period="month", report_month="2026-11",
        knowledge_root=repo.path.parent / "empty", request_id=token, **opts,
    )


def custom_issue(repo, token="original", **opts):
    # Repeated publications with new inputs are still supported for custom
    # analyses. Reopening an archived original intentionally bypasses assembly.
    return issue(repo, token, display_count=5, **opts)


def published(repo):
    return tuple(repo.one(f"SELECT count(*) FROM {name}")[0] for name in (
        "joint_period_report", "report_content_object", "analysis_run",
    ))


def test_projection_contract_and_unlocked_validation(workspace, monkeypatch):
    repo = workspace
    original = report_objects.save_content
    observed = []

    def check(*args, **kwargs):
        observed.append(repo.conn.in_transaction)
        return original(*args, **kwargs)

    monkeypatch.setattr(report_objects, "save_content", check)
    doc = issue(repo)
    assert observed == [False]
    assert doc["version"] == "joint-period-report-4.32.0"
    assert doc["reading_view"]["version"] == "report-reading-view-19"
    assert doc["multi_period"]["version"] == "calendar-multi-period-1.15"
    summary = doc["multi_period"]["observation_summary"]
    assert summary["version"] == "observation-reading-17"
    assert summary["graph"]["version"] == "working-set-graph-10"
    assert summary["window"]["cutoff_time"] == END
    text = doc["markdown"]
    assert text.index("报告月份 2026-11") < text.index(summary["brief"]["finding"])
    assert text.index(summary["brief"]["action"]) < text.index("统计窗口")
    assert load_report(repo, doc["report_id"]) == issue(repo) == doc
    assert published(repo)[0] == 1


@pytest.mark.parametrize("fault", ["markdown", "manifest", "analysis", "reading", "directory", "details"])
def test_bytes_or_report_identity_changed_is_never_consumed(workspace, fault):
    repo = workspace
    first = issue(repo)
    rid = first["report_id"]
    assert load_report(repo, rid)["markdown"] == first["markdown"]
    if fault == "markdown":
        repo.conn.execute("UPDATE joint_period_report SET markdown='corrupted'")
    elif fault == "manifest":
        repo.conn.execute("""UPDATE joint_period_report SET payload_json=
            json_set(payload_json,'$.report_id','foreign-report')""")
    elif fault == "analysis":
        repo.conn.execute("UPDATE analysis_run SET result_json='{}'")
    else:
        kind = {"directory": "report-series-directory", "details": "report-multi-period",
                "reading": "report-reading-view"}[fault]
        changed = repo.conn.execute("UPDATE report_content_object SET payload_json='{}' WHERE kind=?", (kind,))
        assert changed.rowcount == 1
    repo.conn.commit()
    with pytest.raises(ValueError, match="frozen_report_"):
        if fault == "directory":
            trajectory_page(repo, rid)
        else:
            load_report(repo, rid, include_details=fault in {"analysis", "details"})
    if fault in {"manifest", "markdown"}:
        with pytest.raises(ValueError, match="frozen_report_"):
            trajectory_page(repo, rid)


@pytest.mark.parametrize("fault", ["cached_text", "another_snapshot", "reading", "details", "analysis"])
def test_hot_publish_rechecks_expected_input_and_object_bytes(workspace, monkeypatch, fault):
    repo = workspace
    captured = []
    original = period_report.cached

    def observe(*args, **kwargs):
        result = original(*args, **kwargs)
        captured.append(result)
        return result

    monkeypatch.setattr(period_report, "cached", observe)
    valid = custom_issue(repo)
    steps = []
    hot = custom_issue(repo, "hot", progress=steps.append)
    assert "复用已核对的报告内容" in steps and valid["content_signature"] == hot["content_signature"]
    assert valid["report_id"] != hot["report_id"]
    cached = captured[-1]
    if fault == "cached_text":
        cached = (cached[0], cached[1] + " altered", *cached[2:])
    elif fault == "another_snapshot":
        _training(repo, "2026-11-24T18:00:00+08:00", reps=11)
    elif fault == "analysis":
        repo.conn.execute("UPDATE analysis_run SET result_json='{}'")
    else:
        kind = "report-reading-view" if fault == "reading" else "report-multi-period"
        repo.conn.execute("UPDATE report_content_object SET payload_json='{}' WHERE kind=?", (kind,))
    repo.conn.commit()
    before = published(repo)
    monkeypatch.setattr(period_report, "cached", lambda *a, **k: cached)
    with pytest.raises(ValueError, match="frozen_report_"):
        custom_issue(repo, "wrong")
    assert published(repo) == before
    assert not repo.conn.in_transaction


@pytest.mark.parametrize("hot", [False, True])
@pytest.mark.parametrize("mutation", ["edit", "cancel", "source"])
def test_racing_source_or_training_change_rejects_then_retries_once(workspace, hot, mutation):
    repo = workspace
    previous = custom_issue(repo)
    if not hot:
        clear()
    before = published(repo)
    steps = []

    def change(stage):
        steps.append(stage)
        if stage != "保存冻结版本":
            return
        with closing(Repository(repo.path)) as second, training_clock("2026-11-25T19:00:00+08:00"):
            service = TrainingService(second)
            ref, revision = second.one("SELECT set_uuid,revision FROM strength_set ORDER BY id DESC LIMIT 1")
            if mutation == "cancel":
                service.delete_set(ref, base_revision=revision)
            elif mutation == "edit":
                service.edit_set(ref, {"reps": 12}, base_revision=revision)
            else:
                from datetime import datetime

                from tests.sleep_strength_fixture import import_sleep

                import_sleep(second, datetime.fromisoformat("2026-11-03T18:00:00+08:00"), 420)

    with pytest.raises(ValueError, match="concurrent_joint_report_inputs_changed_retry_required"):
        custom_issue(repo, "race", progress=change)
    assert ("复用已核对的报告内容" in steps) == hot
    assert published(repo) == before and not repo.conn.in_transaction
    assert load_report(repo, previous["report_id"]) == previous
    next_doc = custom_issue(repo, "race")
    assert next_doc["content_signature"] != previous["content_signature"]
    assert custom_issue(repo, "race") == next_doc and published(repo)[0] == before[0] + 1


def test_interrupted_publication_cannot_overwrite_prior_custom_issue(workspace):
    repo = workspace
    first = custom_issue(repo)
    before = published(repo)
    clear()
    repo.conn.execute("""CREATE TEMP TRIGGER stop BEFORE INSERT ON joint_period_report
        BEGIN SELECT RAISE(ABORT,'synthetic publication failure'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="synthetic publication failure"):
        custom_issue(repo, "interrupted")
    assert published(repo) == before and not repo.conn.in_transaction
    assert load_report(repo, first["report_id"]) == first
    repo.conn.execute("DROP TRIGGER stop")
    assert custom_issue(repo, "interrupted") == custom_issue(repo, "interrupted")
    assert published(repo)[0] == 2


def test_corrupt_content_never_reused_by_insert_or_ignore(workspace):
    repo = workspace
    first = custom_issue(repo)
    ref = first["multi_period_details_ref"]["$frozen_object"]
    original = repo.one("SELECT payload_json FROM report_content_object WHERE object_id=?", (ref,))[0]
    repo.conn.execute("UPDATE report_content_object SET payload_json='{}' WHERE object_id=?", (ref,))
    repo.conn.commit()
    clear()
    before = published(repo)
    with pytest.raises(ValueError, match="frozen_report_"):
        custom_issue(repo, "second")
    assert published(repo) == before and not repo.conn.in_transaction
    assert json.loads(original)["observation_summary"]["coverage"]["recorded_work_sets"] == 2


def test_job_receipt_does_not_reuse_a_damaged_success(workspace, monkeypatch):
    from healthzip.ui import report_jobs
    from tests.integration.test_v171_phase4_report_jobs import _settled

    repo = workspace
    monkeypatch.chdir(repo.path.parent)
    key = report_jobs.submit_report(repo.path, cutoff_time=END, timezone_name=ZONE,
                                    period="month", context_id=None, revision={}, report_month="2026-11")
    result = _settled(key, repo.path)
    assert result["status"] == "ready"
    result["result"]["markdown"] = "mutated"
    again = _settled(key, repo.path)
    assert again["result"]["markdown"] != "mutated"
    repo.conn.execute("UPDATE joint_period_report SET markdown='bad bytes'")
    repo.conn.commit()
    assert _settled(key, repo.path)["status"] == "failed"


@pytest.mark.parametrize("saved", [True, False])
def test_failed_month_points_to_the_last_verified_issue_only(workspace, monkeypatch, saved):
    from streamlit.testing.v1 import AppTest

    from healthzip.ui import report_jobs

    repo = workspace
    monkeypatch.chdir(repo.path.parent)
    if saved:
        good = issue(repo)
        bad = custom_issue(repo, "damaged")
        repo.conn.execute("UPDATE joint_period_report SET markdown='bad bytes' WHERE report_id=?", (bad["report_id"],))
        repo.conn.commit()
    month = "2026-11" if saved else "2026-10"
    monkeypatch.setattr(report_jobs, "poll_report", lambda *a, **k: {
        "status": "failed", "reason_code": "private synthetic exception"
    })
    script = f"""
import streamlit as st
from healthzip.ui.review_page import _render_calendar_job
from healthzip.db.repository import Repository
from contextlib import closing
st.session_state["synthetic"] = {{"key":"job"}}
with closing(Repository({str(repo.path)!r})) as repo:
    _render_calendar_job(repo, "Asia/Shanghai", "month", report_month={month!r},
        current=("synthetic", st.session_state["synthetic"], {{"status":"failed", "reason_code":"private synthetic exception"}}))
"""
    app = AppTest.from_string(script).run(timeout=20)
    assert not app.exception
    warnings = " ".join(item.value for item in app.warning)
    assert "本次月报未生成" in warnings and "private synthetic" not in warnings
    assert ("训练记录已保留" in warnings) == saved
    assert "重试" in app.button(key="generate_period_report").label
    links = app.get("link_button")
    assert len(links) == int(saved)
    if saved:
        assert good["report_id"] in links[0].proto.url and "2026-11" in links[0].proto.label


def test_hot_result_rechecks_other_writers_between_validation_and_commit(workspace):
    repo = workspace
    custom_issue(repo)
    before = published(repo)
    steps = []

    def corrupt(stage):
        steps.append(stage)
        if stage == "保存冻结版本":
            with closing(Repository(repo.path)) as other:
                other.conn.execute("UPDATE report_content_object SET payload_json='{}' WHERE kind='report-series-directory'")
                other.conn.commit()

    with pytest.raises(ValueError, match="frozen_report_object_digest_mismatch"):
        custom_issue(repo, "unexpected-change", progress=corrupt)
    assert "复用已核对的报告内容" in steps
    assert published(repo) == before and not repo.conn.in_transaction


def test_last_valid_issue_skips_a_corrupt_child_with_an_intact_summary(workspace, monkeypatch):
    from streamlit.testing.v1 import AppTest

    repo = workspace
    monkeypatch.chdir(repo.path.parent)
    original = issue(repo)
    _training(repo, "2026-11-17T18:00:00+08:00", reps=10)
    broken = custom_issue(repo, "missing-child")
    child = broken["multi_period_details_ref"]["$frozen_object"]
    repo.conn.execute("DELETE FROM report_content_object WHERE object_id=?", (child,))
    repo.conn.commit()
    # Lightweight preview still works. It cannot certify the entire issue.
    assert load_report(repo, broken["report_id"])["markdown"] == broken["markdown"]
    app = AppTest.from_string(f"""
from healthzip.ui.review_page import _month_failure
from healthzip.db.repository import Repository
from contextlib import closing
with closing(Repository({str(repo.path)!r})) as repo:
    _month_failure(repo, '2026-11')
""").run(timeout=20)
    assert not app.exception
    links = app.get("link_button")
    assert len(links) == 1 and original["report_id"] in links[0].proto.url


def test_newer_document_cannot_be_opened_as_old_or_current(workspace):
    repo = workspace
    repo.conn.execute("INSERT INTO joint_period_report VALUES(?,?,?,?,?)",
                      ("newer", "local", END, json.dumps({"version": "joint-period-report-99.0.0"}), "newer"))
    repo.conn.commit()
    with pytest.raises(ValueError, match="unsupported_report_version"):
        load_report(repo, "newer")


def test_month_graph_is_frozen_once_per_preview_and_linked_without_requery(workspace):
    repo = workspace
    report = issue(repo)
    summary = report["multi_period"]["observation_summary"]
    preview = report["reading_view"]["multi_period"]
    assert preview["observation_summary_ref"] == "/multi_period/observation_summary"
    assert "observation_summary" not in preview
    assert preview["findings"] == report["multi_period"]["findings"]
    assert preview["strength"] == report["multi_period"]["strength"]
    manifest = json.loads(repo.one("SELECT payload_json FROM joint_period_report")[0])
    raw = repo.one("SELECT payload_json FROM report_content_object WHERE object_id=?", (manifest["reading_ref"],))[0]
    assert raw.count('"month_document"') == 1
    assert summary["month_document"] and summary["graph"]["marks"]
    assert json.loads(raw)["multi_period"]["observation_summary"] == summary
    assert issue(repo, "hot-preview")["multi_period"]["observation_summary"] == summary


@pytest.mark.parametrize("historical", ["joint-period-report-4.30.0", "joint-period-report-4.31.0", "joint-period-report-4.31.1"])
def test_changing_generation_isolates_both_the_month_job_and_cached_publication(workspace, monkeypatch, historical):
    from healthzip.ui.report_jobs import request_scope
    from healthzip.workflows.report_versions import check_calendar_version

    def job():
        return request_scope(ZONE, "month", None, report_month="2026-11")

    current = job()
    with monkeypatch.context() as m:
        check_calendar_version(historical)
        m.setattr(period_report, "REPORT_VERSION", historical)
        assert job() != current
        previous = custom_issue(workspace, "before-upgrade")
    latest = custom_issue(workspace, "after-upgrade")
    assert previous["input_snapshot"] != latest["input_snapshot"]
    assert latest["version"] == "joint-period-report-4.32.0"
    assert custom_issue(workspace, "after-upgrade") == latest
    assert load_report(workspace, previous["report_id"])["markdown"] == previous["markdown"]
