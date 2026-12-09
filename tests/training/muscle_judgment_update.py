"""Follow one synthetic published verdict through new actuals and a new calendar month."""
import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from pytest import MonkeyPatch

from healthzip.db.repository import Repository
from healthzip.training import session_review
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_muscle_judgment
from tests.integration.test_muscle_judgment_issuance import (
    _make_report,
    _new_review,
    _runtime,
    seeded,
)
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    FLY,
    INCLINE,
    ZONE,
    _session,
    append_judgment_followup,
    training_clock,
)
from tests.muscle_judgment_model_fixture import controlled_response


def run(folder, patch):
    fixture = seeded.__wrapped__(folder, patch)
    database, knowledge, _ = fixture
    calls = []

    def answer(_endpoint, _config, request, _timeout):
        packet = json.loads(request["messages"][1]["content"])["case"]
        calls.append(packet)
        last_month = packet["entry"] == "month"
        return controlled_response(request, direction="declining" if last_month else "improving")

    request = _runtime(answer)
    week, earlier = _make_report(fixture, request, identity="j07-original-week")
    assert earlier["status"] == "completed" and earlier["direction"] == "improving"
    with closing(Repository(database)) as repo:
        first = append_judgment_followup(repo)
        assert len(calls) == 1
    session, capture = _new_review(fixture, patch, request, request_id="j07-followup-review")
    with closing(Repository(database)) as repo:
        issued = session_review.issue_review(repo, capture, judgment_request=request)
        pretraining, = issued["review"]["muscle_judgments"]
        assert pretraining["status"] == "completed" and pretraining["prior_report_id"] == week["report_id"]
        assert first[INCLINE]["set_uuid"] in {
            pretraining["input_record_refs"][alias]["id"] for alias in calls[1]["prior_judgment"]["new_records"]}
        with training_clock("2026-12-02T20:00:00+08:00"):
            TrainingService(repo).end_session(session["id"])
        changed = set()
        for index, day in enumerate(("2026-12-08", "2026-12-15", "2026-12-22")):
            originals = _session(repo, day, {BENCH: 8-index, INCLINE: 8-index, FLY: 12},
                                 order=(BENCH, INCLINE, FLY), target=CHEST, sleep_minutes=450)
            changed.update(originals[exercise]["set_uuid"] for exercise in (BENCH, INCLINE))
            assert len(calls) == 2
        month = create_report(repo, {"cutoff_time": "2026-12-31T23:59:59+08:00", "timezone": ZONE}, period="month",
                              knowledge_root=knowledge, judgment_request=request, request_id="j07-next-month")
        next_month = read_muscle_judgment(repo, month, CHEST)
        assert next_month["status"] == "completed" and next_month["change"]["status"] == "reversed"
        assert next_month["prior_review_id"] == issued["review_id"] and len(calls) == 3
        cited = {next_month["input_record_refs"][alias]["id"] for alias in next_month["change"]["statement"]["records"]}
        assert cited & changed and changed <= {value["id"] for value in next_month["input_record_refs"].values()}
        assert load_report(repo, week["report_id"])["markdown"].encode() == week["markdown"].encode()
        assert load_report(repo, month["report_id"])["markdown"].encode() == month["markdown"].encode()
        assert "方向反转" in month["markdown"]
        assert len(calls) == 3
    print(json.dumps({"scope": "controlled software issuance", "report": week["report_id"],
        "month": month["report_id"], "month_prior_review": issued["review_id"], "initial_direction": earlier["direction"], "later_direction": next_month["direction"],
        "later_change": next_month["change"]["status"], "reversed_record_ids": sorted(changed),
        "cited_reversed_record_ids": sorted(cited & changed), "saving_calls": 0, "reopen_calls": 0,
        "first_followup_in_pretraining": first[INCLINE]["set_uuid"], "model_calls": len(calls)},
        ensure_ascii=False, indent=2))


if __name__ == "__main__":
    with TemporaryDirectory(prefix="isolated-muscle-judgment-j07-") as directory, MonkeyPatch.context() as patch:
        run(Path(directory), patch)
