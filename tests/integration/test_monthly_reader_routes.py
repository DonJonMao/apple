"""Frozen report UI boundaries use the real writer, synthetic events and no network."""
from contextlib import closing
from shutil import copyfile
from time import monotonic, sleep

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.ui import health_explanation, report_jobs
from healthzip.ui.review_page import report_history_labels
from healthzip.workflows import period_report
from healthzip.workflows.report_catalog import (
    report_finding_links,
    report_history_page,
    trajectory_detail,
)
from healthzip.workflows.report_objects import read_multi_period
from tests.integration.test_report_job_fact_preview import AuthorizedRequest
from tests.monthly_report_v3_fixture import BENCH, CUTOFF, FLY, seed_monthly_v3


def wait_for_report(database, key, authority):
    deadline = monotonic() + 40
    while monotonic() < deadline:
        current = report_jobs.poll_report(key, database=database, judgment_authority=authority)
        if current["status"] != "pending":
            return current
        sleep(.02)
    raise AssertionError("Synthetic report worker did not settle")


def test_signed_facts_survive_a_failed_explanation_and_task_eviction(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    database = tmp_path / "worker.sqlite3"
    with closing(Repository(database)) as repo:
        seeded = seed_monthly_v3(repo, "M01")
    request = AuthorizedRequest()
    create = period_report.create_report

    def fail_after_facts(*args, **kwargs):
        if kwargs.get("judgment_request") is not None:
            raise RuntimeError("synthetic controlled failure")
        return create(*args, **kwargs)

    monkeypatch.setattr(period_report, "create_report", fail_after_facts)
    options = {"timezone_name": "Asia/Shanghai", "period": "month", "report_month": "2026-11",
               "plan_session_id": seeded["plan_session_id"], "context_id": None, "display_count": 6}
    key = report_jobs.submit_report(database, **options, cutoff_time=CUTOFF, revision={}, judgment_request=request)
    outcome = wait_for_report(database, key, request.identity())
    assert outcome["status"] == "failed"
    facts = outcome["fact_preview"]
    assert facts["report_id"] == period_report.report_identity_for_request(key + ":facts")
    with report_jobs._LOCK:
        report_jobs._OWNERS.pop(key)
        report_jobs._FACT_PREVIEWS.pop(key)
    with health_explanation._LOCK:
        health_explanation._JOBS.pop(key)
    recovered = report_jobs.poll_report(key, database=database, judgment_authority=request.identity())
    assert recovered["fact_preview"]["markdown"] == facts["markdown"]
    assert recovered["status"] == "expired"
    scope = report_jobs.request_scope(**options)
    polled = report_jobs.poll_report(key, database=database, judgment_authority=request.identity(),
                                     request_scope=scope)
    assert polled["fact_preview"]["report_id"] == facts["report_id"]
    for changes in ({"display_count": 2}, {"plan_session_id": None}, {"report_month": "2026-10"},
                    {"timezone_name": "UTC"}, {"context_id": "different"}):
        assert report_jobs.poll_report(key, database=database, judgment_authority=request.identity(),
            request_scope=report_jobs.request_scope(**{**options, **changes})) == {"status": "expired"}
    assert report_jobs.poll_report(key, database=database, judgment_authority="wrong") == {"status": "expired"}
    backup = tmp_path / "other.sqlite3"
    copyfile(database, backup)
    assert report_jobs.poll_report(key, database=backup, judgment_authority=request.identity()) == {"status": "expired"}
    with closing(Repository(database)) as repo:
        assert repo.one("SELECT count(*) FROM joint_period_report")[0] == 1
        assert period_report.load_report(repo, facts["report_id"])["markdown"] == facts["markdown"]


def test_finding_routes_reach_peak_decline_sleep_and_stable_originals(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "routes.sqlite3")) as repo:
        seeded = seed_monthly_v3(repo)
        issued = period_report.create_report(repo, seeded["analysis"], period="month", report_month="2026-11")
        base = seeded["sessions"]["2026-11-25"]["records"][BENCH]
        TrainingService(repo).edit_set(base["set_uuid"], {"reps": 7}, base_revision=base["revision"])
        saved = period_report.load_report(repo, issued["report_id"])
        assert issued["markdown"] == saved["markdown"]
        links = [item for item in report_finding_links(repo, saved) if "observation_role" in item]
        assert links
        summary = read_multi_period(repo, saved, fields=("observation_summary",))["observation_summary"]
        records = {item["id"]: item for item in summary["records"]}
        selected, body = set(), set()
        for link in links:
            for location in link["observations"]:
                ref = location["record_ref"]
                point = records[ref]
                assert location["revision"] == point["revision"]
                result = trajectory_detail(repo, saved["report_id"], location["series_id"],
                    date=location["date"], session_id=location["session_id"], record_ref=ref)
                row, = result["items"]
                assert row["row"]["revision"] == point["revision"] and row["row"]["reps"] == point["value"]
                selected.add(ref)
                if link["observation_role"] == "body":
                    assert point["sleep"][0]["revisions"]
                    assert location["metric"] == "main_sleep_minutes"
                    assert location["body_refs"] == point["sleep"][0]["record_refs"]
                    body.add(ref)
        assert selected == set(records)
        assert sum(records[ref]["exercise_id"] == FLY for ref in selected) == 6
        for day in ("05", "10", "16", "21", "25"):
            assert seeded["sessions"]["2026-11-" + day]["records"][BENCH]["set_uuid"] in body
        labels = report_history_labels(report_history_page(repo)["items"], "Asia/Shanghai")
        label = labels[issued["report_id"]]
        assert all(s in label for s in ("2026-11", "2026-11-25", "事实版", "2026-12-01"))
