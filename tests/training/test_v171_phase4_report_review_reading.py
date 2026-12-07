"""Read issued candidates through the frozen report and recheck current rights."""

import json
from contextlib import closing
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from healthzip.advice import save_profile
from healthzip.db.repository import Repository
from healthzip.knowledge import KnowledgeWorkbench, store
from healthzip.training import service, session_review
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from healthzip.workflows.calendar_facts import read_report_day
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_catalog import read_report_session_review
from healthzip.workflows.report_objects import audit_bundle
from tests.integration.test_daily_training_page import ordinary_setup


def test_report_bound_candidates_are_immutable_and_permission_checked_on_every_read(tmp_path, monkeypatch):
    repo, svc, action, *_ = ordinary_setup(tmp_path, monkeypatch)
    with closing(repo):
        save_profile(repo, {"training_goal": "strength"})
        zone = ZoneInfo("Asia/Shanghai")
        day = datetime.now(zone).date() + timedelta(days=1)
        morning = datetime.combine(day, time(9), zone)
        now = morning

        def clock(value=None):
            return timestamp(value) if value is not None else now.isoformat()

        monkeypatch.setattr(service, "timestamp", clock)
        monkeypatch.setattr(session_review, "timestamp", clock)
        monkeypatch.setattr(store, "now", clock)
        knowledge = tmp_path / ".local/knowledge"
        sid = action["session_id"]

        def issue(token, *, refresh=False):
            request = session_review.capture_request(repo, sid, request_id=token,
                                                     refresh=refresh, knowledge_root=knowledge)
            return session_review.issue_review(repo, request)["review"]

        earlier = issue("report-v1")
        now = morning + timedelta(minutes=30)
        later = issue("report-v2", refresh=True)
        now = morning + timedelta(hours=1)
        target = action["sets"][0]
        svc.edit_set(target["set_uuid"], {"completion_state": "completed", "reps": 9, "load_value": 55,
            "load_unit": "kg", "started_at": (morning + timedelta(minutes=20)).isoformat(),
            "ended_at": (morning + timedelta(minutes=21)).isoformat()}, base_revision=target["revision"])
        svc.end_session(sid, ended_at=(morning + timedelta(minutes=25)).isoformat())
        second = svc.start_session("Second session without a review")
        svc.end_session(second["id"], ended_at=now.isoformat())
        outsider = TrainingService(repo, user_id="synthetic-other").start_session("Other owner")

        now += timedelta(minutes=1)
        day = day.isoformat()
        report = create_report(repo, {"timezone": str(zone), "cutoff_time": now.isoformat()},
                               period="day", report_date=day, knowledge_root=knowledge)
        report_id = report["report_id"]
        view = read_report_day(repo, report, day)
        frozen = next(row for row in view["sessions"] if row["session_id"] == sid)
        assert frozen["binding"]["review_id"] == earlier["review_id"] != later["review_id"]
        assert not any("groups" in row for row in frozen["review"]["actions"])
        group, = frozen["actions"][0]["groups"]
        assert (group["set_uuid"], group["load_value"], group["reps"]) == (target["set_uuid"], "55", 9)

        def state():
            return (tuple(repo.one("SELECT count(*) FROM training_event WHERE action='issue_session_pretraining_review'")),
                    tuple(repo.one("SELECT count(*) FROM analysis_run")),
                    tuple(repo.one("SELECT count(*) FROM workflow_run")), svc.get_set(target["set_uuid"]))

        before = state()
        bound = read_report_session_review(repo, report_id, day, sid)
        assert bound["status"] == "permitted"
        assert (bound["review_id"], bound["generated_at"]) == (earlier["review_id"], morning.isoformat())
        options = bound["actions"][0]["options"]
        assert bound["actions"][0]["instance_id"] == action["id"]
        assert [(row["load"], row["load_unit"], row["reps"]) for row in options] == [(60, "kg", 8), (60, "kg", 8), (55, "kg", 8)]
        assert len({(row["set_number"], row["option_number"]) for row in options}) == 3
        assert all(row["reasons"] for row in options)
        assert read_report_session_review(repo, report_id, day, sid) == bound
        with closing(Repository(repo.path)) as reopened:
            assert read_report_session_review(reopened, report_id, day, sid) == bound
        assert read_report_session_review(repo, report_id, day, second["id"])["status"] == "unbound"
        for unrelated in (outsider["id"], later["review_id"]):
            with pytest.raises(ValueError, match="report_session_not_found"):
                read_report_session_review(repo, report_id, day, unrelated)
        with pytest.raises(ValueError, match="joint_report_not_found"):
            read_report_session_review(repo, report_id, day, sid, user_id="synthetic-other")
        assert session_review.load_review(repo, sid, later["review_id"]) == later
        assert state() == before

        original_audit = audit_bundle(repo, report_id)
        serialized = json.dumps(original_audit, ensure_ascii=False)
        assert all(row["reasons"][0] not in serialized for row in options)
        now += timedelta(minutes=1)
        with closing(KnowledgeWorkbench(knowledge)) as library:
            library.lib.theory_state("TC-progression-load-repetition-options", "0.1.0", "revoked",
                                     actor="Synthetic reader", rationale="Read-time permission fixture")
        restricted = {"status": "restricted", "review_id": earlier["review_id"], "actions": []}
        assert read_report_session_review(repo, report_id, day, sid) == restricted
        with closing(Repository(repo.path)) as reopened:
            assert read_report_session_review(reopened, report_id, day, sid) == restricted
            assert load_report(reopened, report_id)["markdown"] == report["markdown"]
            assert audit_bundle(reopened, report_id) == original_audit
        assert read_report_day(repo, load_report(repo, report_id), day) == view
        assert state() == before


def test_report_can_read_a_bound_review_that_had_no_numerical_options(tmp_path):
    with closing(Repository(tmp_path / "no-candidates.sqlite3")) as repo:
        svc = TrainingService(repo)
        session = svc.start_session("No candidates")
        action = svc.add_exercise(session["id"], "psa.ex.barbell_bench_press", {})
        issued = session_review.issue_review(repo, session_review.capture_request(repo, session["id"],
            request_id="no-candidates", knowledge_root=tmp_path / "no-knowledge"))["review"]
        row = svc.add_set(action["id"], {"completion_state": "completed", "reps": 8,
                          "ended_at": timestamp()})
        cutoff = timestamp()
        day = datetime.fromisoformat(cutoff).astimezone(ZoneInfo("Asia/Shanghai")).date().isoformat()
        report = create_report(repo, {"timezone": "Asia/Shanghai", "cutoff_time": cutoff}, period="day",
                               report_date=day, knowledge_root=tmp_path / "no-knowledge")
        result = read_report_session_review(repo, report["report_id"], day, session["id"])
        assert row["set_uuid"] and result["review_id"] == issued["review_id"]
        assert result["status"] == "no_numerical_options" and result["actions"] == []
