"""Receiver-side invariants for the actual edit -> end sequence from the recorder."""

from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.training.offline import apply_event_batch
from healthzip.training.offline_basis import observe_deferred

CLOSED = "2026-11-22T16:42:00+08:00"


def command(label, method, **args):
    return {"event_id": label, "operation": method, "arguments": args}


@pytest.fixture()
def training(tmp_path):
    with closing(Repository(tmp_path / "receiver.sqlite3")) as repo:
        svc = TrainingService(repo)
        session = svc.start_session(started_at="2026-11-22T16:05:00+08:00")
        uid = session["session_uuid"]
        item = svc.add_exercise(
            uid,
            "psa.ex.smith_incline_press",
            {"load_basis": "plates_per_side_kg", "load_basis_confirmed": True},
        )
        for minute, reps in [(7, 11), (10, 7)]:
            svc.add_set(
                item["id"],
                dict(
                    load_value="45",
                    load_unit="kg",
                    reps=reps,
                    rir=2,
                    completion_state="completed",
                    ended_at=f"2026-11-22T16:{minute:02d}:00+08:00",
                ),
                planned={"reps_min": 8, "reps_max": 12},
            )
        before = svc.get_session(uid)
        before["session_basis"] = observe_deferred(svc, "end_session", {"session_id": uid})
        before["set_basis"] = observe_deferred(svc, "edit_set", {"set_id": before["sets"][0]["set_uuid"]})
        yield svc, before


def finish(session):
    return command(
        "end-426",
        "end_session",
        session_id=session["session_uuid"],
        ended_at=CLOSED,
        expected_basis=session["session_basis"],
        feedback={"notes": "合成复核"},
        session_rpe=5,
        rpe_scale="cr10",
        rpe_collected_at=CLOSED,
        duration_seconds=2220,
        duration_protocol="user_elapsed_including_rest",
        base_revision=session["revision"],
    )


def edit(session, changes):
    row = session["sets"][0]
    return command(
        "edit-426",
        "edit_set",
        set_id=row["set_uuid"],
        expected_basis=session["set_basis"],
        base_revision=row["revision"],
        changes=changes,
    )


@pytest.mark.parametrize(
    "changes",
    [{}, {"reps": 8}, {"stop_reason": "pain"}, {"reps": 8, "stop_reason": "pain", "rir": 0}],
)
def test_finish_replay_and_sparse_set_changes(training, changes):
    svc, original = training
    events = ([edit(original, changes)] if changes else []) + [finish(original)]
    receipts = apply_event_batch(svc.repo, events)["results"]
    assert [r["event_id"] for r in receipts] == [e["event_id"] for e in events]
    assert all(r["status"] == "applied" for r in receipts)
    with closing(Repository(svc.repo.path)) as repo:
        other = TrainingService(repo)
        s = other.get_session(original["session_uuid"])
        assert s["session_status"] == "completed" and s["revision"] == original["revision"] + 1
        assert s["ended_at"] == CLOSED and s["duration_seconds"] == 2220
        assert s["session_rpe"] == 5 and s["feedback"] == {"notes": "合成复核"}
        assert len(s["sets"]) == 2 and s["sets"][1] == original["sets"][1]
        initial, first = original["sets"][0], s["sets"][0]
        assert first["revision"] == initial["revision"] + int(bool(changes))
        for key in (
            "set_uuid",
            "planned",
            "load_value",
            "load_unit",
            "ended_at",
            "reps",
            "rir",
            "stop_reason",
        ):
            assert first[key] == changes.get(key, initial[key])
        previous = other.audit_events()
        retry = apply_event_batch(repo, events)["results"]
        assert all(row["result"]["replayed"] for row in retry)
        assert previous == other.audit_events()
        assert s == other.get_session(s["session_uuid"])


@pytest.mark.parametrize("outcome", ["conflicted", "failed"])
def test_rejected_group_edit_blocks_end(training, outcome):
    svc, session = training
    first = session["sets"][0]
    if outcome == "conflicted":
        with closing(Repository(svc.repo.path)) as repo:
            TrainingService(repo).edit_set(
                first["set_uuid"], {"reps": 13}, base_revision=first["revision"]
            )
    commands = [edit(session, {"reps": 8 if outcome == "conflicted" else 0}), finish(session)]
    receipts = apply_event_batch(svc.repo, commands)["results"]
    assert [(r["event_id"], r["status"]) for r in receipts] == [("edit-426", outcome)]
    with closing(Repository(svc.repo.path)) as repo:
        other = TrainingService(repo)
        current = other.get_session(session["session_uuid"])
        assert current["session_status"] == "in_progress" and current["ended_at"] is None
        assert current["revision"] == session["revision"]
        assert current["sets"][0]["reps"] == (13 if outcome == "conflicted" else 11)
        assert current["sets"][1] == session["sets"][1]
        assert all(r["event_id"] != "end-426" for r in other.audit_events())


def test_row_retry_can_refresh_session_without_changing_write_identity(training):
    svc, before = training
    request = [edit(before, {"reps": 8})]
    target = dict(protocol=2, workspace_uuid=svc.repo.workspace_uuid, activation_id=svc.repo.activation_id)
    first = apply_event_batch(svc.repo, request, **target)["results"][0]
    assert first["status"] == "applied" and "session" not in first
    second = before["sets"][1]
    svc.edit_set(second["set_uuid"], {"reps": 12}, base_revision=second["revision"])
    svc.end_session(before["session_uuid"], base_revision=before["revision"], ended_at=CLOSED)
    retry = apply_event_batch(svc.repo, request, **target, include_session=True)["results"][0]
    assert retry["digest"] == first["digest"]
    assert retry["result"]["revision"] == first["result"]["revision"]
    current = retry["session"]
    assert current["session_status"] == "completed" and not current["pending_conflicts"]
    assert [row["reps"] for row in current["exercises"][0]["sets"]] == [8, 12]
