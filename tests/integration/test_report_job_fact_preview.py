"""A pending explanation exposes its frozen original only to the owning browser."""
from contextlib import closing
from threading import Event
from time import monotonic, sleep

import pytest

from healthzip.ai.consent import NetworkConsent
from healthzip.db.repository import Repository
from healthzip.ui import health_explanation, report_jobs
from healthzip.ui.report_jobs import poll_report, submit_report
from healthzip.workflows.report_catalog import month_explanations
from tests.integration.test_muscle_judgment_issuance import _checked, _runtime
from tests.integration.test_muscle_judgment_issuance import seeded as seeded


class AuthorizedRequest:
    def identity(self):
        return "synthetic-browser-authority"

    def allowed(self):
        return True


@pytest.mark.parametrize("revoke", [False, True])
def test_pending_explanation_uses_the_same_original_and_keeps_owner_boundary(seeded, tmp_path, monkeypatch, revoke):
    database, knowledge, _ = seeded
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".local").mkdir(exist_ok=True)
    (tmp_path / ".local" / "knowledge").symlink_to(knowledge)
    waiting, release = Event(), Event()
    captured = []

    def transport(_endpoint, _config, request, _timeout):
        captured.append(request)
        waiting.set()
        assert release.wait(15)
        return _checked(request)

    consent = NetworkConsent(True)
    request = _runtime(transport, consent=consent)
    options = dict(cutoff_time="2026-12-01T00:00:00+08:00", timezone_name="Asia/Shanghai",
                   period="month", report_month="2026-11", context_id=None, revision={}, judgment_request=request)
    key = submit_report(database, **options)

    def settled(job):
        deadline = monotonic() + 20
        while monotonic() < deadline:
            status = poll_report(job, database=database, judgment_authority=request.identity())
            if status["status"] != "pending":
                return status
            sleep(.01)
        raise AssertionError("Timed out waiting for the controlled explanation")

    try:
        assert waiting.wait(20)
        assert submit_report(database, **options) == key
        status = poll_report(key, database=database, judgment_authority=request.identity())
        assert status["status"] == "pending"
        preview = status["fact_preview"]
        assert preview["archive_kind"] == "official" and preview["markdown"]
        assert poll_report(key, database=database, judgment_authority="another-browser")["status"] == "expired"
        assert poll_report(key, database=str(tmp_path / "another.db"), judgment_authority=request.identity())["status"] == "expired"
        if revoke:
            consent.set_allowed(False)
    finally:
        release.set()
    status = settled(key)
    assert status["status"] == "ready"
    result = status["result"]
    assert result["report_id"] == result["fact_preview_report_id"] == preview["report_id"]
    assert result["markdown"].encode() == preview["markdown"].encode()
    assert result["receipt_digest"] == preview["receipt_digest"]
    with report_jobs._LOCK:
        report_jobs._OWNERS.pop(key)
        report_jobs._FACT_PREVIEWS.pop(key)
    with health_explanation._LOCK:
        health_explanation._JOBS.pop(key)
    assert settled(key)["result"]["report_id"] == preview["report_id"]
    assert poll_report(key, database=database, judgment_authority="foreign")["status"] == "expired"
    reopened = submit_report(database, **options, attempt=1)
    assert settled(reopened)["result"]["report_id"] == preview["report_id"]
    assert len(captured) == 1
    with closing(Repository(database)) as repo:
        assert repo.one("SELECT COUNT(*) FROM joint_period_report")[0] == 1
        assert len(list(month_explanations(repo, result))) == int(not revoke)
