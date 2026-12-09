"""Run the new task through the signed period and pretraining transactions."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from threading import Event
from urllib.error import URLError

import pytest

from healthzip.ai.client import AIConfig
from healthzip.ai.consent import NetworkConsent
from healthzip.ai.muscle_judgment import MuscleJudgmentClient
from healthzip.db.repository import Repository
from healthzip.knowledge import KnowledgeWorkbench
from healthzip.training import session_review
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from healthzip.workflows import report_objects
from healthzip.workflows.muscle_judgment import JudgmentRequest
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import (
    audit_bundle,
    read_muscle_judgment,
    reconstruct_report,
)
from tests.muscle_judgment_fixture import (
    CHEST,
    MONTH_CUTOFF,
    SESSION_CUTOFF,
    WEEK_CUTOFF,
    ZONE,
    append_judgment_followup,
    seed_judgment_user,
    training_clock,
)
from tests.muscle_judgment_knowledge_fixture import ENDPOINT, seed_muscle_judgment_knowledge
from tests.muscle_judgment_model_fixture import controlled_response


@pytest.fixture
def seeded(tmp_path, monkeypatch):
    database = tmp_path / "synthetic.sqlite3"
    knowledge = tmp_path / "knowledge"
    # The production app uses a production source store. This integration case
    # uses the same ledger routines in their explicit synthetic test mode.
    from tests import muscle_judgment_knowledge_fixture

    def fixture_at():
        return "2026-10-01T00:00:00+00:00"

    with monkeypatch.context() as seed_time:
        for module in ("store", "core", "muscle_judgment"):
            seed_time.setattr(f"healthzip.knowledge.{module}.now", fixture_at)
        seed_time.setattr(muscle_judgment_knowledge_fixture, "now", fixture_at)
        seed_muscle_judgment_knowledge(knowledge)
    monkeypatch.setattr("healthzip.knowledge.KnowledgeWorkbench",
                        lambda root, **kwargs: KnowledgeWorkbench(root, environment_kind="synthetic_test", **kwargs))
    with closing(Repository(database)) as repo:
        fixture = seed_judgment_user(repo)
    return database, knowledge, fixture


def _runtime(transport, *, consent=None):
    consent = NetworkConsent(True) if consent is None else consent
    client = MuscleJudgmentClient(AIConfig(ENDPOINT, "controlled", "synthetic"), transport=transport)
    return JudgmentRequest(client, consent.grant())


def _make_report(seeded, request, *, period="week", identity=None):
    database, knowledge, _ = seeded
    cutoff = WEEK_CUTOFF if period == "week" else MONTH_CUTOFF
    with closing(Repository(database)) as repo:
        result = create_report(repo, {"cutoff_time": cutoff, "timezone": ZONE}, period=period,
            knowledge_root=knowledge, judgment_request=request, request_id=identity)
        return result, read_muscle_judgment(repo, result, CHEST)


def _new_review(seeded, monkeypatch, runtime, *, target=CHEST, request_id="strict-pretraining"):
    database, knowledge, fixture = seeded
    at = datetime.fromisoformat(SESSION_CUTOFF)
    monkeypatch.setattr(session_review, "timestamp", lambda value=None: timestamp(value) if value is not None else at.isoformat())
    with closing(Repository(database)) as repo, training_clock(at):
        session = TrainingService(repo).start_session(template_id=fixture["templates"][target])
        request = session_review.capture_request(repo, session["id"], request_id=request_id, knowledge_root=knowledge,
                                                 judgment_request=runtime)
        return session, request


def _ledger(repo):
    return tuple(repo.one(f"SELECT count(*) FROM {table}")[0] for table in
                 ("joint_period_report", "analysis_run", "workflow_run", "report_content_object"))


def _checked(request, *, direction="improving"):
    return controlled_response(request, direction=direction)


def test_signed_timeline_refreshes_from_actuals_and_preserves_old_download(seeded, monkeypatch):
    calls = []
    def transport(_endpoint, _config, request, timeout):
        calls.append(request)
        assert 0 < timeout <= 20
        return _checked(request)
    runtime = _runtime(transport)
    database, _, fixture = seeded
    week, entry = _make_report(seeded, runtime, identity="timeline-week")
    assert entry["status"] == "completed", (entry.get("reason_code"), entry.get("audit"))
    assert len(calls) == 1 and entry["direction"] == "improving"
    assert {item.get("id") for item in entry["input_record_refs"].values()} & {
        row["set_uuid"] for row in fixture["records"]["2026-11-23"].values()}
    month, monthly = _make_report(seeded, runtime, period="month", identity="timeline-month")
    assert monthly["status"] == "completed" and len(calls) == 2
    with closing(Repository(database)) as repo:
        new = append_judgment_followup(repo)
        new_ids = {row["set_uuid"] for row in new.values()}
        assert len(calls) == 2
        counts = _ledger(repo)
        assert load_report(repo, week["report_id"])["markdown"].encode() == week["markdown"].encode()
        assert load_report(repo, month["report_id"])["markdown"].encode() == month["markdown"].encode()
        assert _ledger(repo) == counts
        assert not new_ids & {row.get("id") for row in monthly["input_record_refs"].values()}
        bundle = audit_bundle(repo, month["report_id"])
        assert reconstruct_report(bundle) == load_report(repo, month["report_id"], include_details=True)
    session, request = _new_review(seeded, monkeypatch, runtime)
    with closing(Repository(database)) as repo:
        result = session_review.issue_review(repo, request, judgment_request=runtime)
        assert result["status"] == "ready"
        judgment, = result["review"]["muscle_judgments"]
        assert judgment["status"] == "completed" and judgment["prior_report_id"] == month["report_id"]
        assert new_ids & {row.get("id") for row in judgment["input_record_refs"].values()}
        assert judgment["next_step"]["exercise"]["exercise_id"] in {row["catalog_id"] for row in session["exercises"]}
        assert len(calls) == 3
        assert session_review.load_review(repo, session["id"], result["review_id"]) == result["review"]
        assert len(calls) == 3


def test_request_single_flight_replays_one_report_and_isolates_denied_session(seeded):
    calls = []
    def transport(_endpoint, _config, request, _timeout):
        calls.append(request)
        return _checked(request)
    runtime = _runtime(transport)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(_make_report, seeded, runtime, identity="same-movement-report") for _ in range(2)]
        reports = [item.result(timeout=90) for item in futures]
    assert reports[0][0]["report_id"] == reports[1][0]["report_id"]
    assert all(report[1]["status"] == "completed" for report in reports)
    assert len(calls) == 1
    denied = _runtime(transport, consent=NetworkConsent(False))
    denied_result, entry = _make_report(seeded, denied, identity="same-cutoff-denied-browser")
    assert entry["status"] == "unavailable" and "direction" not in entry
    assert denied_result["report_id"] != reports[0][0]["report_id"] and len(calls) == 1


def test_auth_revoked_before_send_and_after_return_cannot_be_reanimated(seeded):
    calls = []
    owner = NetworkConsent(True)
    def transport(_endpoint, _config, request, _timeout):
        calls.append(request)
        owner.set_allowed(False)
        owner.set_allowed(True)
        return _checked(request)
    runtime = _runtime(transport, consent=owner)
    first, entry = _make_report(seeded, runtime, identity="withdraw-at-return")
    assert entry["status"] == "unavailable" and "direction" not in entry
    assert "倾向进步" not in first["markdown"] and len(calls) == 1
    second, entry = _make_report(seeded, runtime, identity="withdraw-before-send")
    assert entry["status"] == "unavailable" and len(calls) == 1
    assert first["report_id"] != second["report_id"]


@pytest.mark.parametrize("failure", ["timeout", "offline", "json", "foreign-reference"])
def test_failure_freezes_facts_and_does_not_cache_as_success(seeded, failure):
    def transport(_endpoint, _config, request, _timeout):
        if failure == "timeout":
            raise TimeoutError
        if failure == "offline":
            raise URLError("isolated server unavailable")
        if failure == "json":
            return "{not-json"
        payload = _checked(request)
        payload["summary"]["records"] = ["P999"]
        return payload
    report, judgment = _make_report(seeded, _runtime(transport), identity="bad-response")
    assert judgment["status"] == "unavailable" and "direction" not in judgment
    assert "本期主要发现" in report["markdown"] and "部位表现研判" in report["markdown"]
    def good(_endpoint, _config, request, _timeout):
        return _checked(request)
    next_version, corrected = _make_report(seeded, _runtime(good), identity="provider-recovered")
    assert next_version["report_id"] != report["report_id"] and corrected["status"] == "completed"


def test_review_result_dropped_if_the_first_work_group_starts_in_flight(seeded, monkeypatch):
    entered, release = Event(), Event()
    def transport(_endpoint, _config, request, _timeout):
        entered.set()
        assert release.wait(20)
        return _checked(request)
    runtime = _runtime(transport)
    session, request = _new_review(seeded, monkeypatch, runtime)
    database = seeded[0]
    def worker():
        with closing(Repository(database)) as repo:
            return session_review.issue_review(repo, request, judgment_request=runtime)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(worker)
        try:
            assert entered.wait(20)
            at = datetime.fromisoformat(SESSION_CUTOFF) + timedelta(minutes=2)
            monkeypatch.setattr(session_review, "timestamp", lambda value=None: timestamp(value) if value is not None else at.isoformat())
            with closing(Repository(database)) as repo, training_clock(at):
                service = TrainingService(repo)
                first = session["exercises"][0]["sets"][0]
                result = service.edit_set(first["set_uuid"], {"completion_state": "in_progress", "started_at": at.isoformat()},
                                          base_revision=first["revision"])
                assert result["completion_state"] == "in_progress"
        finally:
            release.set()
        result = future.result(timeout=30)
    assert result["status"] == "started" and not result.get("review")


def test_mid_publication_failure_rolls_back_report_and_reuses_successful_verdict(seeded, monkeypatch):
    calls = []
    def transport(_endpoint, _config, request, _timeout):
        calls.append(request)
        return _checked(request)
    runtime = _runtime(transport)
    original = report_objects.save_object
    def fail(repo, kind, payload, **kwargs):
        reference = original(repo, kind, payload, **kwargs)
        if kind == "muscle-judgment":
            raise RuntimeError("synthetic judgment-member commit failure")
        return reference
    with closing(Repository(seeded[0])) as repo:
        before = _ledger(repo)
    with monkeypatch.context() as modifications:
        modifications.setattr(report_objects, "save_object", fail)
        with pytest.raises(RuntimeError, match="synthetic judgment-member commit failure"):
            _make_report(seeded, runtime, identity="atomic-model-report")
    with closing(Repository(seeded[0])) as repo:
        assert _ledger(repo) == before
    final, result = _make_report(seeded, runtime, identity="atomic-model-report")
    assert result["status"] == "completed" and len(calls) == 1
    with closing(Repository(seeded[0])) as repo:
        assert _ledger(repo)[0] == before[0] + 1
        assert reconstruct_report(audit_bundle(repo, final["report_id"])) == load_report(repo, final["report_id"], include_details=True)
