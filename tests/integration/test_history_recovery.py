"""Recovery always addresses the selected session and a reviewed version."""

from contextlib import closing

import pytest
from streamlit.testing.v1 import AppTest

from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from tests.muscle_judgment_fixture import BENCH, training_clock


@pytest.fixture
def history(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "test.db")) as repo:
        yield TrainingService(repo)


def page():
    app = AppTest.from_string(
        """
from pathlib import Path
from contextlib import closing
from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.ui.training_page import _history
with closing(Repository(Path("test.db"))) as repo:
    _history(TrainingService(repo))
""",
        default_timeout=30,
    ).run()
    assert not app.exception
    return app


def record(svc, name):
    session = svc.start_session(name)
    move = svc.add_exercise(session["id"], BENCH, {})
    row = svc.add_set(move["id"], dict(completion_state="completed", reps=8))
    return session, row


def test_selecting_one_session_cannot_undo_another_even_after_thirty_newer_events(history):
    svc = history
    session, row = record(svc, "上周")
    removed = svc.delete_set(row["id"], base_revision=1)
    deletion = svc.delete_session(
        session["id"], base_revision=1,
        expected_children=svc.get_session(session["id"])["child_digest"],
    )
    other, last = record(svc, "今天")
    for i in range(30):
        last = svc.edit_set(last["id"], {"notes": str(i)}, base_revision=last["revision"])
    app = page()
    app.selectbox(key="training_history_session").select(session["id"]).run()
    assert not app.exception
    assert "undo_" + last["event_id"] not in {b.key for b in app.button}
    app.button(key="undo_" + deletion["event_id"]).click().run()
    app.button(key="undo_" + removed["event_id"]).click().run()
    assert not app.exception
    assert svc.get_session(session["id"])["completed_sets"] == 1
    assert svc.get_session(other["id"])["completed_sets"] == 1
    assert svc.get_set(last["id"])["revision"] == last["revision"]


def test_older_deleted_set_remains_reachable_in_same_session(history):
    svc = history
    session, row = record(svc, "上周")
    removed = svc.delete_set(row["id"], base_revision=1)
    with training_clock("2027-01-03T14:00:00+08:00"):
        for i in range(30):
            svc.update_session(session["id"], {"notes": str(i)}, base_revision=i + 1)
    app = page()
    assert "undo_" + removed["event_id"] not in {b.key for b in app.button}
    next(n for n in app.number_input if n.label == "本场操作页码").set_value(2).run()
    app.button(key="undo_" + removed["event_id"]).click().run()
    assert not app.exception
    assert svc.get_session(session["id"])["completed_sets"] == 1


def test_implicit_open_never_traps_a_deleted_session_with_earlier_backfill(history):
    svc = history
    with training_clock("2026-12-02T17:00:00+08:00"):
        session = svc.start_session()
        move = svc.add_exercise(session["id"], BENCH, {})
        actual = "2026-12-02T16:58:00+08:00"
        row = svc.add_set(move["id"], dict(completion_state="completed", reps=10, ended_at=actual))
        deletion = svc.delete_session(
            session["id"], base_revision=1,
            expected_children=svc.get_session(session["id"])["child_digest"],
        )
        restored = svc.undo_event(deletion["event_id"], base_revision=2)
        assert svc.get_session(session["id"])["completed_sets"] == 1
        assert svc.get_set(row["id"])["ended_at"] == actual
        with pytest.raises(TrainingError, match="超出"):
            svc.end_session(session["id"])
        corrected = svc.update_session(
            session["id"], {"started_at": actual}, base_revision=restored["revision"]
        )
        assert svc.end_session(
            session["id"], base_revision=corrected["revision"]
        )["session_status"] == "completed"


def test_delete_decision_cannot_hide_an_edit_since_conflict_without_new_review(history):
    svc = history
    session, row = record(svc, "今天")
    svc.edit_set(row["id"], {"reps": 11}, base_revision=1)
    conflict = svc.delete_set(row["id"], base_revision=1)["conflict_id"]
    updated = svc.edit_set(row["id"], {"reps": 12, "pain_flag": True}, base_revision=2)
    with pytest.raises(TrainingError):
        svc.resolve_conflict(conflict, choice="apply_proposed")
    assert len(svc.list_conflicts()) == 1
    assert svc.get_session(session["id"])["completed_sets"] == 1
    svc.resolve_conflict(conflict, choice="apply_proposed", expected_revision=updated["revision"])
    assert svc.get_set(row["id"])["deleted_at"]
    assert not svc.list_conflicts()


def test_stale_delete_confirmation_does_not_follow_the_new_revision(history):
    svc = history
    session, row = record(svc, "今天")
    svc.edit_set(row["id"], {"reps": 11}, base_revision=1)
    conflict = svc.delete_set(row["id"], base_revision=1)["conflict_id"]
    app = page()
    app.selectbox(key=f"conflict_choice_{conflict}_2").select("apply_proposed").run()
    svc.edit_set(row["id"], {"reps": 12, "pain_flag": True}, base_revision=2)
    app.button(key=f"conflict_resolve_{conflict}_2").click().run()
    assert not app.exception and len(svc.list_conflicts()) == 1
    assert svc.get_session(session["id"])["completed_sets"] == 1
    assert app.selectbox(key=f"conflict_choice_{conflict}_3").value == "keep_current"
    app.selectbox(key=f"conflict_choice_{conflict}_3").select("apply_proposed").run()
    app.button(key=f"conflict_resolve_{conflict}_3").click().run()
    assert not app.exception and not svc.list_conflicts()
    assert svc.get_set(row["id"])["deleted_at"]
