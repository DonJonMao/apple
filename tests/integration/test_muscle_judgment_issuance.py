"""Run the new task through the signed period and pretraining transactions."""
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from contextvars import ContextVar
from datetime import datetime, timedelta
from threading import Event
from urllib.error import URLError

import pytest

from healthzip.ai.client import AIConfig
from healthzip.ai.consent import NetworkConsent
from healthzip.ai.muscle_judgment import MuscleJudgmentClient
from healthzip.db.repository import Repository
from healthzip.knowledge import KnowledgeWorkbench
from healthzip.science.contracts import instant
from healthzip.training import session_review
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingError, TrainingService
from healthzip.workflows import report_objects
from healthzip.workflows.muscle_judgment import JudgmentRequest
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import (
    audit_bundle,
    read_muscle_judgment,
    reconstruct_report,
)
from tests.muscle_judgment_fixture import (
    BACK,
    BENCH,
    CHEST,
    EQUIPMENT,
    MONTH_CUTOFF,
    PULLDOWN,
    ROW,
    SESSION_CUTOFF,
    WEEK_CUTOFF,
    ZONE,
    _condition,
    _selection,
    _session,
    append_judgment_followup,
    seed_judgment_user,
    training_clock,
)
from tests.muscle_judgment_knowledge_fixture import ENDPOINT, seed_muscle_judgment_knowledge
from tests.muscle_judgment_model_fixture import controlled_response
from tests.synthetic_arrival import publication_at

_SIGNED_AT = ContextVar("test_report_signed_at", default=None)


class _ReportClock(datetime):
    @classmethod
    def now(cls, tz=None):
        signed_at = _SIGNED_AT.get()
        return datetime.now(tz) if signed_at is None else instant(signed_at).astimezone(tz)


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
    monkeypatch.setattr("healthzip.workflows.period_report.datetime", _ReportClock)
    with closing(Repository(database)) as repo:
        fixture = seed_judgment_user(repo)
    return database, knowledge, fixture


def _runtime(transport, *, consent=None):
    consent = NetworkConsent(True) if consent is None else consent
    client = MuscleJudgmentClient(AIConfig(ENDPOINT, "controlled", "synthetic"), transport=transport)
    return JudgmentRequest(client, consent.grant())


def _make_report(seeded, request, *, period="week", identity=None, signed_at=None):
    database, knowledge, _ = seeded
    cutoff = WEEK_CUTOFF if period == "week" else MONTH_CUTOFF
    token = _SIGNED_AT.set(signed_at or cutoff)
    try:
        with closing(Repository(database)) as repo:
            result = create_report(repo, {"cutoff_time": cutoff, "timezone": ZONE}, period=period,
                knowledge_root=knowledge, judgment_request=request, request_id=identity)
            return result, read_muscle_judgment(repo, result, CHEST)
    finally:
        _SIGNED_AT.reset(token)


def _new_review(seeded, monkeypatch, runtime, *, target=CHEST, request_id="strict-pretraining", at=SESSION_CUTOFF):
    database, knowledge, fixture = seeded
    at = datetime.fromisoformat(at)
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


def test_comparison_follows_latest_evidence_cutoff_and_earlier_signed_pretraining(seeded, monkeypatch):
    def answer(_endpoint, _config, request, _timeout):
        return _checked(request)

    runtime = _runtime(answer)
    database, _, _ = seeded
    november, monthly = _make_report(seeded, runtime, period="month", identity="newer-cutoff-first")
    _, weekly = _make_report(seeded, runtime, identity="older-cutoff-last", signed_at="2026-12-01T00:00:00+08:00")
    assert monthly["status"] == weekly["status"] == "completed"

    draft, capture = _new_review(seeded, monkeypatch, runtime)
    with closing(Repository(database)) as repo:
        with training_clock(SESSION_CUTOFF):
            first = session_review.issue_review(repo, capture, judgment_request=runtime)
        judgment, = first["review"]["muscle_judgments"]
        assert judgment["status"] == "completed"
        assert judgment["prior_report_id"] == november["report_id"]
        with training_clock("2026-12-02T19:00:00+08:00"):
            TrainingService(repo).end_session(draft["id"])

    _, capture = _new_review(seeded, monkeypatch, runtime, at="2026-12-03T17:00:00+08:00",
                             request_id="next-pretraining")
    with closing(Repository(database)) as repo, training_clock("2026-12-03T17:00:00+08:00"):
        second = session_review.issue_review(repo, capture, judgment_request=runtime)
        judgment, = second["review"]["muscle_judgments"]
        assert judgment["status"] == "completed"
        assert judgment["prior_report_id"] is None and judgment["prior_review_id"] == first["review_id"]
        assert judgment["change"]["status"] == "unchanged"

    cutoff = "2026-12-05T17:00:00+08:00"
    token = _SIGNED_AT.set(cutoff)
    try:
        with closing(Repository(database)) as repo:
            added = append_judgment_followup(repo, day="2026-12-04")
            report = create_report(repo, {"cutoff_time": cutoff, "timezone": ZONE}, period="month",
                                   knowledge_root=seeded[1], judgment_request=runtime, request_id="month-after-review")
            month = read_muscle_judgment(repo, report, CHEST)
    finally:
        _SIGNED_AT.reset(token)
    assert month["status"] == "completed"
    assert month["prior_review_id"] == second["review_id"]
    assert month["prior_comparison"]["period"] == "pretraining"
    assert {row["set_uuid"] for row in added.values()} == {
        row["set_uuid"] for row in month["prior_original_changes"] if row["change_kind"] == "new"}


def test_withdrawn_original_is_explained_without_forwarding_as_evidence(seeded, monkeypatch):
    sent = []

    def answer(_endpoint, _config, request, _timeout):
        sent.append(json.loads(request["messages"][1]["content"]))
        return _checked(request)

    runtime = _runtime(answer)
    database, _, _ = seeded
    _, previous = _make_report(seeded, runtime, period="month", identity="before-work-withdrawal")
    identity = next(point["id"] for point in previous["personal_refs"].values()
                    if point.get("date") == "2026-11-23" and point.get("exercise_id") == BENCH)
    recorded = "2026-12-01T08:00:00+08:00"
    published = "2026-12-01T08:01:00+08:00"
    with closing(Repository(database)) as repo, training_clock(recorded):
        service = TrainingService(repo)
        original = service.get_set(identity)
        with publication_at(published):
            removed = service.delete_set(identity, base_revision=original["revision"])
        assert removed["available_at"] == recorded
    assert len(sent) == 1

    _, capture = _new_review(seeded, monkeypatch, runtime)
    with closing(Repository(database)) as repo:
        issued = session_review.issue_review(repo, capture, judgment_request=runtime)
    result, = issued["review"]["muscle_judgments"]
    assert result["status"] == "completed"
    assert identity not in {point.get("id") for point in result["input_record_refs"].values()}
    assert sent[-1]["case"]["prior_judgment"]["withdrawn_inputs"] == 1
    assert identity not in json.dumps(sent[-1])
    assert result["prior_record_withdrawals"] == [{"set_uuid": identity, "event_id": removed["event_id"],
        "recorded_at": recorded, "published_at": published, "set_revision": removed["revision"],
        "change_kind": "withdrawn"}]


def test_late_same_window_actuals_and_corrections_respect_signed_cutoffs(seeded, monkeypatch):
    calls = []

    def transport(_endpoint, _config, request, _timeout):
        calls.append(request)
        return _checked(request, direction="indeterminate")

    runtime = _runtime(transport)
    database, knowledge, fixture = seeded

    def historical_session(service, at, exercise, target):
        session = service.start_session("合成迟录", started_at=at.isoformat(),
                                        session_goals={"muscle_target_ids": [target]})
        action = service.add_exercise(session["id"], exercise, _condition(exercise), _selection(target, 1),
                                      populate_sets=False)
        service.end_session(session["id"], ended_at=(at + timedelta(minutes=25)).isoformat())
        return action

    def log_historical_actual(service, action, at, exercise):
        _, _, _, unit, load = EQUIPMENT[exercise]
        return service.add_set(action["id"], {"set_type": "work", "completion_state": "completed",
            "started_at": (at + timedelta(minutes=3)).isoformat(), "ended_at": (at + timedelta(minutes=4)).isoformat(),
            "load_value": load, "load_unit": unit, "reps": 11, "rir": 2, "quality_status": "acceptable",
            "pain_flag": False}, allow_completed_session=True)

    late_day = datetime.fromisoformat("2026-11-27T18:00:00+08:00")
    with closing(Repository(database)) as repo:
        for day, reps in zip(("2026-10-27", "2026-11-03", "2026-11-10", "2026-11-17", "2026-11-24"),
                             (8, 8, 9, 10, 11), strict=True):
            _session(repo, day, {PULLDOWN: reps, ROW: reps}, order=(PULLDOWN, ROW), target=BACK,
                     representative=PULLDOWN)
        with training_clock(late_day):
            late_action = historical_session(TrainingService(repo), late_day, BENCH, CHEST)

    frozen, original = _make_report(seeded, runtime, identity="late-initial-week")
    assert original["status"] == "completed" and len(calls) == 2
    old = fixture["records"]["2026-11-23"][BENCH]
    old_refs = {row["id"]: row["revision"] for row in original["input_record_refs"].values() if row.get("revision")}
    assert old_refs[old["set_uuid"]] == old["revision"]

    first_arrival = "2026-12-01T12:00:00+08:00"
    with closing(Repository(database)) as repo, training_clock(first_arrival):
        service = TrainingService(repo)
        late = log_historical_actual(service, late_action, late_day, BENCH)
        assert late["ended_at"].startswith("2026-11-27") and late["available_at"] == first_arrival
        assert load_report(repo, frozen["report_id"])["markdown"].encode() == frozen["markdown"].encode()
    assert late["set_uuid"] not in old_refs and len(calls) == 2

    def latest(identity):
        with closing(Repository(database)) as repo:
            report = create_report(repo, {"cutoff_time": SESSION_CUTOFF, "timezone": ZONE}, period="week",
                                   knowledge_root=knowledge, judgment_request=runtime, request_id=identity)
            return report, {target: read_muscle_judgment(repo, report, target) for target in (CHEST, BACK)}

    later, before = latest("late-visible-week")
    assert all(row["status"] == "completed" for row in before.values()) and len(calls) == 4
    assert any(row["id"] == late["set_uuid"] for row in before[CHEST]["input_record_refs"].values())

    correction_time = "2026-12-01T12:05:00+08:00"
    with closing(Repository(database)) as repo, training_clock(correction_time):
        service = TrainingService(repo)
        with pytest.raises(TrainingError, match="组条件不能"):
            service.edit_set(old["set_uuid"], {"muscle_target_ids": ["muscle.deltoid"]}, base_revision=old["revision"])
        corrected = service.edit_set(old["set_uuid"], {"reps": 12}, base_revision=old["revision"],
                                     event_id="j08-correct-original-completed-group")
        orphan_day = datetime.fromisoformat("2026-10-01T18:00:00+08:00")
        orphan_action = historical_session(service, orphan_day, PULLDOWN, BACK)
        orphan = log_historical_actual(service, orphan_action, orphan_day, PULLDOWN)
        assert corrected["revision"] > old["revision"] and corrected["available_at"] == correction_time

    with closing(Repository(database)) as repo:
        before_publish = _ledger(repo)[0]

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(latest, "late-corrected-week") for _ in range(2)]
        first, second = [future.result(timeout=90) for future in futures]
    revised, after = first
    assert revised["report_id"] == second[0]["report_id"] != later["report_id"]
    assert all(row["status"] == "completed" for row in after.values()), {
        target: (row.get("reason_code"), row.get("audit", {}).get("fact_conflict")) for target, row in after.items()}
    assert len(calls) == 5 and after[BACK]["input_record_refs"] == before[BACK]["input_record_refs"]
    assert after[BACK]["audit"]["cache_hit"] and after[BACK]["audit"]["model_calls"] == 0
    assert all(row["id"] != orphan["set_uuid"] for row in after[BACK]["input_record_refs"].values())
    refs = {row["id"]: row["revision"] for row in after[CHEST]["input_record_refs"].values() if row.get("revision")}
    assert refs[corrected["set_uuid"]] == corrected["revision"]

    session, request = _new_review(seeded, monkeypatch, runtime, request_id="late-corrected-pretraining")
    with closing(Repository(database)) as repo:
        counts = _ledger(repo)
        assert counts[0] == before_publish + 1
        for report in frozen, later:
            assert load_report(repo, report["report_id"])["markdown"].encode() == report["markdown"].encode()
        assert _ledger(repo) == counts and len(calls) == 5
        result = session_review.issue_review(repo, request, judgment_request=runtime)
        assert result["status"] == "ready"
        judgment, = result["review"]["muscle_judgments"]
        assert judgment["status"] == "completed"
        refs = {row["id"]: row["revision"] for row in judgment["input_record_refs"].values() if row.get("revision")}
        assert refs[corrected["set_uuid"]] == corrected["revision"] and refs[late["set_uuid"]] == late["revision"]
        assert session_review.load_review(repo, session["id"], result["review_id"]) == result["review"]
        assert len(calls) == 6

    reissued, as_of_original = _make_report(seeded, runtime, identity="late-reissue-at-original-cutoff")
    assert reissued["report_id"] != frozen["report_id"]
    assert as_of_original["input_record_refs"] == original["input_record_refs"] and len(calls) == 6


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


def test_duplicate_failed_provider_reply_freezes_one_result(seeded):
    calls = []

    def offline(_endpoint, _config, request, _timeout):
        calls.append(request)
        raise URLError("controlled provider unavailable")

    runtime = _runtime(offline)
    with ThreadPoolExecutor(max_workers=2) as pool:
        repeated = [pool.submit(_make_report, seeded, runtime, identity="single-offline-report") for _ in range(2)]
        first, second = [future.result(timeout=90) for future in repeated]
    assert first == second
    assert first[1]["status"] == "unavailable" and len(calls) == 1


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


@pytest.mark.parametrize("domain", ["sources", "theories"])
@pytest.mark.parametrize("changed", [False, True])
def test_first_reader_cannot_reinstall_stale_knowledge_tracking(seeded, monkeypatch, domain, changed):
    from threading import local

    from healthzip.knowledge import revisions
    from healthzip.workflows import period_report
    from tests.muscle_judgment_knowledge_fixture import register_method

    root = seeded[1]
    lane, observed, captured = local(), Event(), Event()
    schema, assemble = revisions._schema, period_report._assemble_for_freeze
    calls = []

    def paused_schema(conn, kind):
        value = schema(conn, kind)
        if getattr(lane, "peer", False) and kind == domain and not observed.is_set():
            observed.set()
            assert captured.wait(20)
        return value

    def peer():
        lane.peer = True
        with closing(KnowledgeWorkbench(root, environment_kind="synthetic_test")) as workbench:
            revisions.prepare_retrieval_revisions(workbench)
            if changed:
                register_method(workbench, "later", "specificity")

    def overlap(*args, **kwargs):
        before = period_report._knowledge_identity(root)
        captured.set()
        pending.result(timeout=20)
        assert (before != period_report._knowledge_identity(root)) is changed
        return assemble(*args, **kwargs)

    def offline(*args):
        calls.append(1)
        raise URLError("controlled provider unavailable")

    monkeypatch.setattr(revisions, "_schema", paused_schema)
    monkeypatch.setattr(period_report, "_assemble_for_freeze", overlap)
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(peer)
        try:
            assert observed.wait(20)
            if changed:
                with pytest.raises(ValueError, match="concurrent_joint_report_inputs_changed"):
                    _make_report(seeded, _runtime(offline), identity="verify-knowledge")
                assert not calls
            else:
                _, entry = _make_report(seeded, _runtime(offline), identity="verify-knowledge")
                assert entry["status"] == "unavailable" and calls == [1]
        finally:
            captured.set()


def test_duplicate_report_arriving_between_commit_and_confirmation(seeded, monkeypatch):
    from contextlib import contextmanager
    from threading import local

    from healthzip.db import publication
    from healthzip.workflows import muscle_judgment

    lane, ready, committed, waiting = local(), Event(), Event(), Event()
    confirm, guard = publication._confirm, muscle_judgment.issuance_guard
    calls = []

    def offline(*args):
        calls.append(1)
        raise URLError("controlled provider unavailable")

    runtime = _runtime(offline)

    @contextmanager
    def observe_request(repo, key):
        if getattr(lane, "peer", False):
            waiting.set()
        with guard(repo, key):
            yield

    def pause_confirmation(conn, *args, **kwargs):
        if not committed.is_set() and conn.execute("SELECT 1 FROM joint_period_report").fetchone():
            committed.set()
            assert waiting.wait(20)
        return confirm(conn, *args, **kwargs)

    def peer():
        lane.peer = True
        with closing(Repository(seeded[0])) as repo:
            ready.set()
            assert committed.wait(20)
            return create_report(repo, {"cutoff_time": WEEK_CUTOFF, "timezone": ZONE}, period="week",
                                 knowledge_root=seeded[1], judgment_request=runtime, request_id="commit-window")

    monkeypatch.setattr(publication, "_confirm", pause_confirmation)
    monkeypatch.setattr(muscle_judgment, "issuance_guard", observe_request)
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(peer)
        assert ready.wait(20)
        first, _ = _make_report(seeded, runtime, identity="commit-window")
        assert pending.result(timeout=20) == first
    assert committed.is_set() and waiting.is_set() and calls == [1]
    with closing(Repository(seeded[0])) as repo:
        assert _ledger(repo)[0] == 1
