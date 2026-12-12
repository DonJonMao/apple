"""Past pretraining cannot borrow advice from a report signed in its future."""
import json
from contextlib import closing
from datetime import datetime

import pytest

from healthzip.db.repository import Repository
from healthzip.science.contracts import instant
from healthzip.training import session_review
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report
from tests.monthly_report_v3_fixture import plan_items, seed_monthly_v3
from tests.muscle_judgment_fixture import CHEST, training_clock

SESSION_START = "2026-12-02T23:50:00+08:00"
PRETRAINING_CUTOFF = "2026-12-03T00:00:00+08:00"
LATE_SIGNATURE = "2026-12-11T11:00:00+08:00"


def _signed_report(repo, seeded, monkeypatch, *, signed_at, legacy):
    class ReportClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant(signed_at).astimezone(tz)

    monkeypatch.setattr("healthzip.workflows.period_report.datetime", ReportClock)
    report = create_report(repo, seeded["analysis"], period="month", report_month="2026-11",
                           knowledge_root=repo.path.parent / "no-knowledge")
    frozen = repo.one("SELECT * FROM joint_period_report WHERE report_id=?", (report["report_id"],))
    assert instant(frozen["created_at"]) == instant(signed_at)
    identity = report["report_id"]
    if legacy:
        manifest = json.loads(frozen["payload_json"])
        del manifest["observation_index"]
        identity = "legacy-published-observation"
        repo.conn.execute("INSERT INTO joint_period_report VALUES(?,?,?,?,?)",
            (identity, "local", frozen["created_at"], json.dumps(manifest), frozen["markdown"]))
        repo.conn.commit()
    return identity, dict(frozen)


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("signed_at,visible", [
    ("2026-12-02T15:49:59.999999+00:00", True),
    ("2026-12-02T15:50:00+00:00", False),
    ("2026-12-02T15:59:59.999999+00:00", False),
    ("2026-12-02T16:00:00+00:00", False),
    ("2026-12-02T16:00:00.000001+00:00", False),
    (LATE_SIGNATURE, False),
])
def test_formal_pretraining_checks_report_publication_time(tmp_path, monkeypatch, legacy, signed_at, visible):
    with closing(Repository(tmp_path / "pretraining-publication.db")) as repo:
        # The standard monthly fixture opens its plan on Nov 30. Open a fresh
        # session here so the earlier publication can actually precede it.
        seeded = seed_monthly_v3(repo, with_plan=False)
        before_start = instant(signed_at) < instant(SESSION_START)
        if before_start:
            identity, frozen = _signed_report(repo, seeded, monkeypatch, signed_at=signed_at, legacy=legacy)
        with training_clock(SESSION_START):
            service = TrainingService(repo)
            template = service.create_template("合成胸部计划", plan_items(), template_goals={"muscle_target_ids": [CHEST]})
            current = service.start_session(template_id=template["id"], started_at=SESSION_START)
        if not before_start:
            identity, frozen = _signed_report(repo, seeded, monkeypatch, signed_at=signed_at, legacy=legacy)
        assert (instant(frozen["created_at"]) < instant(current["started_at"])) is visible
        monkeypatch.setattr(session_review, "timestamp",
            lambda value=None: timestamp(value) if value is not None else PRETRAINING_CUTOFF)
        with training_clock(PRETRAINING_CUTOFF):
            request = session_review.capture_request(repo, current["id"],
                request_id="pretraining-publication-boundary", knowledge_root=tmp_path / "no-knowledge")
            assert request["status"] == "queued"
            issued = session_review.issue_review(repo, request)
        assert issued["status"] == "ready"
        entry, = issued["review"]["muscle_judgments"]
        assert entry["target_id"] == CHEST
        actions = entry["observation_actions"]
        assert actions
        if visible:
            assert {action["prior_observation"]["source_id"] for action in actions
                    if action.get("prior_observation")} == {identity}
        else:
            assert all("prior_observation" not in action for action in actions)
        assert dict(repo.one("SELECT * FROM joint_period_report WHERE report_id=?",
                             (frozen["report_id"],))) == frozen


@pytest.mark.parametrize("legacy", [False, True])
def test_retrospective_report_keeps_earlier_evidence_despite_later_publication(tmp_path, monkeypatch, legacy):
    with closing(Repository(tmp_path / "retrospective-publication.db")) as repo:
        seeded = seed_monthly_v3(repo)
        identity, frozen = _signed_report(repo, seeded, monkeypatch, signed_at=LATE_SIGNATURE, legacy=legacy)
        later = create_report(repo, {**seeded["analysis"], "cutoff_time": PRETRAINING_CUTOFF},
            period="month", report_month="2026-12", knowledge_root=tmp_path / "no-knowledge")
        actions = later["multi_period"]["observation_summary"]["actions"]
        assert actions
        assert {action["prior_observation"]["source_id"] for action in actions} == {identity}
        assert all(action["status"] == "awaiting_observation" for action in actions)
        assert dict(repo.one("SELECT * FROM joint_period_report WHERE report_id=?",
                             (frozen["report_id"],))) == frozen
