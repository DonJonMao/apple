"""A pending explanation exposes its frozen facts only to the owning browser."""
from threading import Event
from time import monotonic, sleep

from healthzip.ui.report_jobs import poll_report, submit_report


class AuthorizedRequest:
    def identity(self):
        return "synthetic-browser-authority"

    def allowed(self):
        return True


def test_pending_model_has_a_separate_fact_report_and_keeps_owner_boundary(tmp_path, monkeypatch):
    waiting, release = Event(), Event()
    captured = []

    def generate(repo, analysis, **kwargs):
        captured.append(kwargs)
        if kwargs.get("judgment_request"):
            waiting.set()
            assert release.wait(10)
            return {"report_id": "explanation", "markdown": "explained", "period": "month"}
        return {"report_id": "facts", "markdown": "frozen facts", "period": "month"}

    monkeypatch.setattr("healthzip.workflows.period_report.create_report", generate)
    database = str(tmp_path / "preview.db")
    request = AuthorizedRequest()
    key = submit_report(database, cutoff_time="2026-12-01T00:00:00+08:00", timezone_name="Asia/Shanghai",
                        period="month", report_month="2026-11", context_id=None, revision={},
                        judgment_request=request)
    try:
        assert waiting.wait(10)
        status = poll_report(key, database=database, judgment_authority=request.identity())
        assert status["status"] == "pending"
        assert status["fact_preview"]["markdown"] == "frozen facts"
        assert poll_report(key, database=database, judgment_authority="another-browser")["status"] == "expired"
        assert poll_report(key, database=str(tmp_path / "another.db"), judgment_authority=request.identity())["status"] == "expired"
    finally:
        release.set()
    deadline = monotonic() + 10
    while monotonic() < deadline:
        status = poll_report(key, database=database, judgment_authority=request.identity())
        if status["status"] != "pending":
            break
        sleep(0.01)
    assert status["status"] == "ready"
    assert status["result"]["report_id"] == "explanation"
    assert status["result"]["fact_preview_report_id"] == "facts"
    assert captured[1]["preceding_fact_report_id"] == "facts"
    assert captured[0]["request_id"] != captured[1]["request_id"]
