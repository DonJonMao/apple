"""The inverse of an event must never erase a later, independent observation."""

from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.training.offline import apply_event_batch
from healthzip.training.offline_basis import observe_deferred
from healthzip.training.semantics import TrainingError


@pytest.fixture()
def session(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "history.sqlite3")) as repo:
        svc = TrainingService(repo)
        start = svc.start_session()
        yield svc, start


def record(svc, start):
    move = svc.add_exercise(start["id"], "psa.ex.smith_incline_press", {})
    return svc.add_set(
        move["id"], dict(completion_state="completed", reps=8, load_value=60, load_unit="kg")
    )


def test_reverse_only_the_selected_edit_and_retry(session):
    svc, start = session
    uid = record(svc, start)["set_uuid"]
    edit = svc.edit_set(uid, {"reps": 10}, base_revision=1)
    svc.edit_set(
        uid, dict(pain_flag=True, stop_reason="pain", rir=1, notes="后补"), base_revision=2
    )

    def undo():
        return svc.undo_event(edit["event_id"], base_revision=3, event_id="undo-once")

    assert undo()["reps"] == 8
    assert undo()["replayed"]
    assert tuple(
        svc.repo.one("SELECT revision,reps,rir,pain_flag,stop_reason,notes FROM strength_set")
    ) == (4, 8, 1, 1, "pain", "后补")
    assert not svc.list_conflicts()
    with pytest.raises(TrainingError):
        svc.undo_event(edit["event_id"], base_revision=4)
    assert svc.get_set(uid)["revision"] == 4
    result = svc.undo_event("undo-once", base_revision=4)
    assert (result["reps"], result["notes"], result["pain_flag"]) == (10, "后补", 1)


@pytest.mark.parametrize("later", [[9], [9, 10]])
def test_overlapping_edits_even_if_the_value_returns_cannot_be_undone_blindly(session, later):
    svc, start = session
    uid = record(svc, start)["set_uuid"]
    edit = svc.edit_set(uid, {"reps": 10}, base_revision=1)
    for i, count in enumerate(later):
        svc.edit_set(uid, {"reps": count}, base_revision=2 + i)
    expected = svc.get_set(uid)
    with pytest.raises(TrainingError):
        svc.undo_event(edit["event_id"], base_revision=expected["revision"])
    assert svc.get_set(uid) == expected


@pytest.mark.parametrize("source", ["start", "add", "restore"])
def test_inverse_delete_requires_original_scope(session, source):
    svc, start = session
    if source == "restore":
        deleted = svc.delete_session(start["id"], base_revision=1,
                                     expected_children=svc.get_session(start["id"])["child_digest"])
        restored = svc.undo_event(deleted["event_id"], base_revision=2)
    row = record(svc, start)
    if source == "add":
        svc.edit_set(row["id"], {"reps": 11}, base_revision=1)
        event, rev = row["event_id"], 2
    elif source == "restore":
        event, rev = restored["event_id"], 3
    else:
        event, rev = start["event_id"], 1
    version = svc.data_version()
    with pytest.raises(TrainingError):
        svc.undo_event(event, base_revision=rev)
    assert svc.data_version() == version
    assert svc.get_session(start["id"])["completed_sets"] == 1
    assert not svc.get_set(row["id"])["deleted_at"]


def test_offline_undo_start_checks_children_and_empty_control(session):
    svc, start = session
    record(svc, start)
    empty = svc.start_session()

    def run(s, key):
        return apply_event_batch(
            svc.repo,
            [
                dict(
                    event_id=key,
                    operation="undo_event",
                    arguments=dict(original_event_id=s["event_id"], base_revision=1,
                                   expected_basis=observe_deferred(svc, "undo_event", {"original_event_id": s["event_id"]})),
                )
            ],
        )["results"][0]

    assert run(start, "stale")["status"] == "failed"
    assert run(empty, "fresh")["status"] == "applied"
    assert svc.get_session(empty["id"])["deleted_at"]
    assert svc.get_session(start["id"])["completed_sets"] == 1


def test_session_notes_inverse_does_not_overwrite_later_feedback(session):
    svc, start = session
    edit = svc.update_session(start["id"], {"notes": "note"}, base_revision=1)
    svc.update_session(start["id"], {"feedback": {"changed": True}}, base_revision=2)
    row = svc.undo_event(edit["event_id"], base_revision=3)
    assert not row["notes"]
    assert row["feedback"] == {"changed": True}


def test_explicit_confirmation_is_a_write_even_when_the_value_is_same(session):
    svc, start = session
    uid = record(svc, start)["set_uuid"]
    edit = svc.edit_set(uid, {"pain_flag": True}, base_revision=1)
    svc.edit_set(uid, {"pain_flag": True, "notes": "确认不适"}, base_revision=2)
    expected = svc.get_set(uid)
    with pytest.raises(TrainingError):
        svc.undo_event(edit["event_id"], base_revision=None)
    assert svc.get_set(uid) == expected


def test_confirmed_session_feedback_is_protected_across_versions(session):
    svc, start = session
    sid = start["id"]
    edit = svc.update_session(sid, {"feedback": {"changed": True}}, base_revision=1)
    svc.update_session(sid, {"feedback": {"changed": True}, "notes": "确认"}, base_revision=2)
    expected = svc.get_session(sid)
    with pytest.raises(TrainingError):
        svc.undo_event(edit["event_id"], base_revision=None)
    assert svc.get_session(sid) == expected
