"""Cross-device time corrections, including conflicting and reversed write orders."""

from contextlib import closing
from datetime import datetime

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.offline import apply_event_batch
from healthzip.training.offline_basis import observe_deferred
from tests.muscle_judgment_fixture import BENCH, training_clock

OPEN = "2026-11-30T23:50:00+08:00"
CLOSE = "2026-11-30T23:59:00+08:00"
LATE = "2026-12-01T00:02:00+08:00"


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with (
        closing(Repository(tmp_path / "clock.db")) as repo,
        training_clock("2026-12-02T17:00:00+08:00"),
    ):
        service = TrainingService(repo)
        sid = service.start_session(started_at=OPEN)["session_uuid"]
        move = service.add_exercise(sid, BENCH, {})
        uid = service.add_set(move["id"])["set_uuid"]
        yield service, sid, uid


@pytest.mark.parametrize("same_batch", [False, True])
@pytest.mark.parametrize("close_first", [False, True])
@pytest.mark.parametrize("when", ["2026-11-30T23:58:00+08:00", "2026-11-30T15:59:00Z", LATE])
def test_close_and_completion_keep_a_valid_interval_after_retries(
    session, when, close_first, same_batch
):
    svc, sid, uid = session
    complete = dict(completion_state="completed", reps=9, ended_at=when)
    events = [
        dict(
            operation="end_session",
            event_id="close",
            arguments=dict(session_id=sid, ended_at=CLOSE, base_revision=1),
        ),
        dict(
            operation="edit_set",
            event_id="complete",
            arguments=dict(set_id=uid, changes=complete, base_revision=1),
        ),
    ]
    for event in events:
        args = event["arguments"]
        args["expected_basis"] = observe_deferred(svc, event["operation"], args)
    if not close_first:
        events.reverse()
    batches = [events] if same_batch else [[event] for event in events]
    for _ in range(2):
        receipts = [r for batch in batches for r in apply_event_batch(svc.repo, batch)["results"]]
        assert [r["status"] for r in receipts] == [
            "applied",
            "failed" if when == LATE else "applied",
        ]
    parent = svc.repo.one("SELECT revision,ended_at FROM strength_session")
    child = svc.repo.one("SELECT revision,reps FROM strength_set")
    assert tuple(parent) == ((1, None) if when == LATE and not close_first else (2, CLOSE))
    assert tuple(child) == ((1, None) if when == LATE and close_first else (2, 9))
    if when == LATE:
        # Both orders can be reconciled to the same user-confirmed cross-midnight interval.
        if close_first:
            svc.update_session(sid, {"ended_at": LATE}, base_revision=2)
            svc.edit_set(uid, complete, base_revision=1)
        else:
            svc.end_session(sid, ended_at=LATE, base_revision=1)
    rows = svc.history_as_of(cutoff_time="2027-01-01T00:00:00+08:00")
    assert [(r["reps"], datetime.fromisoformat(r["ended_at"])) for r in rows] == [
        (9, datetime.fromisoformat(when))
    ]


@pytest.mark.parametrize("state", ["completed", "aborted", "in_progress"])
def test_parent_boundaries_validate_both_child_endpoints_without_writing_on_failure(session, state):
    svc, sid, uid = session
    actual = dict(completion_state=state, started_at=CLOSE, reps=8)
    if state != "in_progress":
        actual["ended_at"] = LATE
    svc.edit_set(uid, actual, base_revision=1)
    for changes in [
        {"started_at": "2026-11-30T23:59:00.000001+08:00"},
        {"session_status": "aborted", "ended_at": "2026-11-30T23:58:00+08:00"},
    ]:
        version = svc.data_version()
        with pytest.raises(TrainingError, match="超出"):
            svc.update_session(sid, changes, base_revision=1, event_id="bad")
        assert svc.data_version() == version and svc.get_session(sid)["revision"] == 1
        assert not svc.repo.one("SELECT 1 FROM training_event WHERE event_id='bad'")


def test_restore_must_recheck_shortened_session(session):
    svc, sid, uid = session
    svc.edit_set(uid, dict(completion_state="completed", reps=9, ended_at=LATE), base_revision=1)
    deleted = svc.delete_set(uid, base_revision=2)
    svc.end_session(sid, ended_at=CLOSE)
    with pytest.raises(TrainingError, match="超出"):
        svc.undo_event(deleted["event_id"], base_revision=3)
    assert svc.get_set(uid)["deleted_at"]
    svc.update_session(sid, {"ended_at": LATE}, base_revision=2)
    assert svc.undo_event(deleted["event_id"], base_revision=3)["reps"] == 9


def test_session_undo_cannot_shrink_around_newly_recorded_work(session):
    svc, sid, uid = session
    svc.end_session(sid, ended_at=CLOSE)
    expanded = svc.update_session(sid, {"ended_at": LATE}, base_revision=2)
    svc.edit_set(uid, dict(completion_state="completed", reps=9, ended_at=LATE), base_revision=1)
    with pytest.raises(TrainingError):
        svc.undo_event(expanded["event_id"], base_revision=3)
    assert svc.get_session(sid)["ended_at"] == LATE


def test_open_session_checks_lower_bound_and_completion_after_implicit_time(session):
    svc, sid, uid = session
    for changes in [
        dict(completion_state="in_progress", started_at="2026-11-30T23:49:00+08:00"),
        dict(completion_state="completed", reps=9, started_at="2026-12-03T08:00:00+08:00"),
    ]:
        with pytest.raises(TrainingError):
            svc.edit_set(uid, changes, base_revision=1)
    assert svc.get_set(uid)["completion_state"] == "draft"


def test_closed_session_extension_invalidated_by_competing_correction(session):
    svc, sid, uid = session
    svc.end_session(sid, ended_at=LATE)
    conflict = svc.update_session(sid, {"ended_at": CLOSE}, base_revision=1)
    svc.edit_set(uid, dict(completion_state="completed", reps=9, ended_at=LATE), base_revision=1)
    with pytest.raises(TrainingError, match="超出"):
        svc.resolve_conflict(conflict["conflict_id"], choice="apply_proposed", expected_revision=2)
    assert len(svc.list_conflicts()) == 1
    assert svc.get_session(sid)["ended_at"] == LATE


def test_implicit_open_allows_backfill_but_cannot_close_before_correcting_the_session(session):
    svc, _, _ = session
    sid = svc.start_session()["session_uuid"]
    move = svc.add_exercise(sid, BENCH, {})
    row = svc.add_set(move["id"], dict(completion_state="completed", reps=7, ended_at=OPEN))
    with pytest.raises(TrainingError, match="超出"):
        svc.end_session(sid)
    assert svc.get_set(row["set_uuid"])["reps"] == 7
    corrected = svc.update_session(sid, {"started_at": OPEN}, base_revision=1)
    closed = svc.end_session(sid, ended_at=CLOSE, base_revision=corrected["revision"])
    assert closed["session_status"] == "completed"
    with pytest.raises(TrainingError, match="超出"):
        svc.edit_set(row["id"], {"ended_at": LATE}, base_revision=1)


def test_open_entry_with_explicit_end_still_checks_its_start(session):
    svc, _, _ = session
    sid = svc.start_session()["session_uuid"]
    move = svc.add_exercise(sid, BENCH, {})
    svc.update_session(sid, {"ended_at": "2026-12-03T08:00:00+08:00"}, base_revision=1)
    with pytest.raises(TrainingError, match="超出"):
        svc.add_set(move["id"], dict(completion_state="completed", reps=7, ended_at=OPEN))
