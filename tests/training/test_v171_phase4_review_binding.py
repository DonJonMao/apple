"""The workbench and report share the same captured historical binding."""

from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest
from test_v171_session_review import _capture, _facts, _phase3_receipt, _plan

from healthzip.advice import save_profile
from healthzip.db.repository import Repository
from healthzip.knowledge import KnowledgeWorkbench, store
from healthzip.science.contracts import instant
from healthzip.training import service as training_service
from healthzip.training import session_review
from healthzip.training.semantics import TrainingError, timestamp
from healthzip.training.service import TrainingService
from healthzip.training.session_review import (
    binding_as_of,
    issue_review,
    load_review,
    review_reading_status,
)
from healthzip.ui.training_bridge import _session_review_reading
from tests.integration.test_daily_training_page import ordinary_setup
from tests.integration.test_multi_period_boundaries import revision


@pytest.fixture
def workspace(tmp_path):
    with closing(Repository(tmp_path / "synthetic.sqlite")) as repo:
        yield repo, tmp_path / "no-knowledge"


def clock(monkeypatch, start="2026-06-01T08:50:00+08:00"):
    current = instant(start)

    def record(value=None):
        return timestamp(value) if value is not None else current.isoformat()

    def move(minutes):
        nonlocal current
        current += timedelta(minutes=minutes)
        return record()

    monkeypatch.setattr(training_service, "timestamp", record)
    monkeypatch.setattr(session_review, "timestamp", record)
    return move


@pytest.mark.parametrize("aborted", [False, True], ids=["completed", "aborted"])
@pytest.mark.parametrize("issue_minute", [20, 45], ids=["eligible", "late"])
def test_p4_a1_backfilled_session_close_uses_actual_end_in_workbench_and_reports(workspace, monkeypatch, aborted, issue_minute):
    repo, _ = workspace
    move = clock(monkeypatch)
    svc, sid, action, _ = _plan(repo)
    warmup = svc.add_set(action, {"set_type": "warmup", "completion_state": "completed", "reps": 5,
                                  "quality_status": "acceptable", "pain_flag": False, "stop_reason": "plan_target"})
    actual = instant(move(0)) + timedelta(minutes=30)
    issued_at = move(issue_minute)
    review = issue_review(repo, _capture(workspace, sid, "closing-review"), build=_facts)["review"]
    assert review["generated_at"] == issued_at
    entered = move(70 - issue_minute)
    if aborted:
        done = svc.update_session(sid, {"session_status": "aborted", "ended_at": actual.isoformat()},
                                  base_revision=svc.get_session(sid)["revision"], event_id="close-aborted")
    else:
        done = svc.end_session(sid, ended_at=actual.isoformat(), event_id="close-completed")
    outcome = binding_as_of(repo, sid, cutoff_time=move(1))
    good = issue_minute < 30
    assert outcome["status"] == ("locked" if good else "locked_without_review")
    assert outcome["review_id"] == (review["review_id"] if good else None)
    assert outcome["boundary"]["ended_at"] == actual.isoformat()
    assert outcome["boundary"]["recorded_at"] == entered
    assert outcome["boundary"]["event_id"] == done["event_id"]
    assert svc.get_set(warmup["set_uuid"])["reps"] == 5
    bridge = _session_review_reading(repo, svc.get_session(sid), {})
    assert bridge["binding"] == outcome
    assert binding_as_of(repo, sid, cutoff_time=issued_at)["status"] == "open"
    assert load_review(repo, sid, review["review_id"]) == review
    original = _phase3_receipt(repo, review["review_id"], drop_session_end=True)
    with closing(Repository(repo.path)) as reopened:
        replay = binding_as_of(reopened, sid, cutoff_time=move(1))
        assert replay["review_id"] == outcome["review_id"]
        assert replay["boundary"]["ended_at"] == actual.isoformat()
        assert replay["original_review_id"] == review["review_id"]
        assert reopened.one("SELECT result_json FROM training_event WHERE event_id=?", (outcome["receipt_event_id"],))[0] == original


@pytest.mark.parametrize("end", [None, "2026-06-01T10:30:00+08:00"])
def test_closed_session_with_missing_or_conflicting_time_cannot_bind_or_reopen(workspace, monkeypatch, end):
    repo, _ = workspace
    move = clock(monkeypatch)
    svc, sid, _, _ = _plan(repo)
    move(20)
    review = issue_review(repo, _capture(workspace, sid, "pre-close"), build=_facts)["review"]
    move(50)
    closed = svc.update_session(sid, {"session_status": "aborted", "ended_at": end},
                                base_revision=svc.get_session(sid)["revision"])
    read = binding_as_of(repo, sid, cutoff_time=move(1))
    assert read["status"] == "unverified" and read["review_id"] is None
    assert read["boundary"]["event_id"] == closed["event_id"]
    assert read["reason_codes"] == ["boundary_time_conflict" if end else "actual_boundary_time_unknown"]
    assert load_review(repo, sid, review["review_id"]) == review
    assert issue_review(repo, _capture(workspace, sid, "refused", refresh=True), build=_facts)["status"] == "started"


@pytest.mark.parametrize("mode", ["late", "same-time", "all-too-late", "plan-before", "plan-after", "body-before", "body-after"])
def test_p4_a2_first_work_binds_latest_eligible_at_actual_time(workspace, monkeypatch, mode):
    repo, _ = workspace
    move = clock(monkeypatch)
    svc, sid, _, target = _plan(repo)
    if mode == "all-too-late":
        move(35)
    else:
        move(10)
    earlier = issue_review(repo, _capture(workspace, sid, "v1"), build=_facts)["review"]
    if mode in {"plan-before", "plan-after", "body-before", "body-after"}:
        at = move(5 if mode.endswith("before") else 15)
        if mode.startswith("plan"):
            target = svc.update_set_target(target["set_uuid"], {"reps_min": 7, "reps_max": 7}, base_revision=target["revision"])
        else:
            revision(repo, 1, "resting_heart_rate_bpm", 71, "2026-06-01T08:00:00+08:00", available=at)
            repo.conn.commit()
    # Both successful issues have the same time in this scenario. Ledger order
    # identifies the latest one without using result IDs as a timestamp.
    move(0 if mode == "same-time" else 30)
    later = issue_review(repo, _capture(workspace, sid, "v2", refresh=True), build=_facts)["review"]
    assert later["review_id"] != earlier["review_id"]
    actual = "2026-06-01T09:10:00+08:00" if mode.endswith("after") else "2026-06-01T09:20:00+08:00"
    previous_cutoff = move(1)
    entered = move(int((instant("2026-06-01T10:00:00+08:00") - instant(previous_cutoff)).total_seconds() / 60))
    updated = svc.edit_set(target["set_uuid"], {"completion_state": "completed", "reps": 8,
                           "started_at": actual, "ended_at": (instant(actual) + timedelta(minutes=1)).isoformat()},
                           base_revision=target["revision"], event_id="first-actual")
    current = binding_as_of(repo, sid, cutoff_time=move(1))
    expected = None if mode in {"all-too-late", "plan-before", "body-before"} else later if mode == "same-time" else earlier
    assert current["review_id"] == (expected["review_id"] if expected else None)
    assert current["boundary"]["recorded_at"] == entered
    assert current["boundary"]["event_id"] == updated["event_id"]
    assert binding_as_of(repo, sid, cutoff_time=previous_cutoff)["status"] == "open"
    assert _session_review_reading(repo, svc.get_session(sid), {})["binding"] == current
    # An old decision can be empty or falsely point to V2. Both read the same
    # historically eligible result while preserving the original receipt bytes.
    raw = _phase3_receipt(repo, later["review_id"] if mode == "late" else None)
    other = TrainingService(repo, user_id="synthetic-other")
    other_session = other.start_session("Other synthetic user")
    assert binding_as_of(repo, sid, cutoff_time=move(1), user_id="synthetic-other")["review_id"] is None
    assert binding_as_of(repo, other_session["id"], cutoff_time=move(1))["review_id"] is None
    with pytest.raises(TrainingError):
        load_review(repo, other_session["id"], earlier["review_id"], user_id="synthetic-other")
    with closing(Repository(repo.path)) as reopened:
        read = binding_as_of(reopened, sid, cutoff_time=move(1))
        assert read["review_id"] == current["review_id"]
        assert reopened.one("SELECT result_json FROM training_event WHERE event_id=?", (current["receipt_event_id"],))[0] == raw
        assert load_review(reopened, sid, later["review_id"]) == later
        retry = issue_review(reopened, _capture((reopened, workspace[1]), sid, "late-refresh", refresh=True))
        assert retry["status"] == "started"


@pytest.mark.parametrize("revoked_before_work", [False, True])
def test_p4_a2_historical_rule_revocation_and_current_reading_are_distinct(tmp_path, monkeypatch, revoked_before_work):
    repo, svc, instance, *_ = ordinary_setup(tmp_path, monkeypatch)
    with closing(repo):
        save_profile(repo, {"training_goal": "strength"})
        start = datetime.now(timezone.utc) + timedelta(minutes=1)
        move = clock(monkeypatch, start.isoformat())
        monkeypatch.setattr(store, "now", lambda: move(0))
        sid = instance["session_id"]
        v1 = issue_review(repo, session_review.capture_request(repo, sid, request_id="rules-v1"))["review"]
        assert any(option["load"] is not None for group in v1["actions"][0]["groups"] for option in group["options"])
        revoked = move(10)
        with closing(KnowledgeWorkbench(tmp_path / ".local/knowledge")) as library:
            library.lib.theory_state("TC-progression-load-repetition-options", "0.1.0", "revoked",
                                     actor="Synthetic authority fixture", rationale="Check dated historical permission")
        work = instant(revoked) + timedelta(minutes=2 if revoked_before_work else -2)
        move(5)
        revision(repo, 91, "resting_heart_rate_bpm", 71, (start - timedelta(minutes=10)).isoformat(), available=move(0))
        repo.conn.commit()
        target = instance["sets"][0]
        svc.edit_set(target["set_uuid"], {"completion_state": "completed", "reps": 8, "load_value": 55, "load_unit": "kg",
                     "started_at": work.isoformat(), "ended_at": (work + timedelta(minutes=1)).isoformat()},
                     base_revision=target["revision"])
        result = binding_as_of(repo, sid, cutoff_time=move(1))
        assert result["review_id"] == (None if revoked_before_work else v1["review_id"])
        assert review_reading_status(load_review(repo, sid, v1["review_id"])) != "permitted"
        assert _session_review_reading(repo, svc.get_session(sid), {})["binding"]["review_id"] == result["review_id"]


@pytest.mark.parametrize("before_work", [False, True], ids=["late-import", "visible-before-work"])
@pytest.mark.parametrize("legacy_body", [False, True], ids=["saved-baselines", "legacy-body"])
def test_historical_binding_checks_rmssd_when_the_issued_body_includes_it(tmp_path, monkeypatch, before_work, legacy_body):
    from healthzip.training.session_review_facts import build_session_review

    def build(*args, **kwargs):
        facts = build_session_review(*args, **kwargs)
        if legacy_body:
            facts["body"].pop("review_baselines")
        return facts

    repo, svc, instance, *_ = ordinary_setup(tmp_path, monkeypatch)
    with closing(repo):
        start = datetime.now(timezone.utc) + timedelta(minutes=1)
        move = clock(monkeypatch, start.isoformat())
        sid = instance["session_id"]
        issued = issue_review(repo, session_review.capture_request(repo, sid, request_id="rmssd-history"), build=build)["review"]
        assert ("review_baselines" in issued["body"]) is not legacy_body
        work = instant(move(10))
        available = (work + timedelta(minutes=-1 if before_work else 1)).isoformat()
        move(5)
        revision(repo, 91, "hrv_rmssd_ms", 44, (start - timedelta(minutes=10)).isoformat(), unit="ms", available=available)
        repo.conn.commit()
        target = instance["sets"][0]
        svc.edit_set(target["set_uuid"], {"completion_state": "completed", "reps": 8, "load_value": 55, "load_unit": "kg",
                     "started_at": work.isoformat(), "ended_at": (work + timedelta(minutes=1)).isoformat()},
                     base_revision=target["revision"])
        bound = binding_as_of(repo, sid, cutoff_time=move(1))
        candidate, = bound["candidates"]
        should_reject = before_work and not legacy_body
        assert bound["review_id"] == (None if should_reject else issued["review_id"])
        assert candidate["reason_codes"] == (["body_input_changed_before_boundary"] if should_reject else [])


def test_late_sleep_never_changes_first_work_binding_even_after_backup(workspace, monkeypatch, tmp_path):
    import sqlite3

    repo, _ = workspace
    move = clock(monkeypatch)
    svc, sid, _, row = _plan(repo)
    move(5)
    review = issue_review(repo, _capture(workspace, sid, "original"), build=_facts)["review"]
    move(10)
    # This trigger runs *after* the nested closure receipt. Both records must roll back.
    repo.conn.execute("""CREATE TEMP TRIGGER interrupt_work BEFORE INSERT ON training_event
        WHEN NEW.event_id='first-work' BEGIN SELECT RAISE(ABORT, 'interrupted'); END""")
    args = dict(set_id=row["set_uuid"], changes={"completion_state": "completed", "reps": 9},
                base_revision=1, event_id="first-work")
    with pytest.raises(sqlite3.IntegrityError, match="interrupted"):
        svc.edit_set(**args)
    assert not repo.one("SELECT 1 FROM training_event WHERE action='close_session_pretraining_review'")
    assert svc.get_set(row["set_uuid"])["completion_state"] == "draft"
    repo.conn.execute("DROP TRIGGER interrupt_work")
    first = svc.edit_set(**args)
    revision(repo, 51, "sleep_stage", "asleepcore", "2026-06-01T08:00:00+08:00",
             start="2026-06-01T01:00:00+08:00", available=move(45), unit="category")
    repo.conn.commit()
    changed = _capture(workspace, sid, "late", refresh=True)
    assert issue_review(repo, changed, build=_facts)["status"] == "started"
    dest = tmp_path / "saved.sqlite"
    with closing(sqlite3.connect(dest)) as copy:
        repo.conn.backup(copy)
    with closing(Repository(dest)) as reopened:
        locked = binding_as_of(reopened, sid, cutoff_time=move(180))
        assert locked["status"] == "locked" and locked["review_id"] == review["review_id"]
        assert locked["boundary"]["event_id"] == "first-work"
        assert locked["boundary"]["ended_at"] == first["ended_at"]
        assert load_review(reopened, sid, locked["review_id"]) == review
