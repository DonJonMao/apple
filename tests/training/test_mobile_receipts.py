"""Phone delivery contracts. Expected outcomes use only the user actions below."""
from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.training.offline import apply_event_batch, browser_bootstrap
from healthzip.training.offline_basis import observe_deferred
from healthzip.ui.training_bridge import handle_command


@pytest.fixture
def service(tmp_path):
    with closing(Repository(tmp_path / "receiver.db")) as repo:
        svc = TrainingService(repo)
        svc.start_session(session_id="s")
        svc.add_exercise("s", "psa.ex.smith_incline_press",
                         {"load_basis": "external_total_kg", "load_basis_confirmed": True},
                         session_exercise_id="x")
        svc.add_set("x", {"completion_state": "completed", "load_value": 50,
                          "load_unit": "kg", "reps": 7}, set_id="r")
        yield svc


def event(identity, operation, **args):
    return {"event_id": identity, "operation": operation, "arguments": args}


def send(svc, *commands):
    return apply_event_batch(svc.repo, list(commands), device_id="phone")["results"][0]


def deletion(svc):
    seen = observe_deferred(svc, "delete_set", {"set_id": "r"})
    svc.edit_set("r", {"reps": 12}, base_revision=1)
    return send(svc, event("old", "delete_set", set_id="r", base_revision=1, expected_basis=seen))


def decide(receipt, choice, identity="decision"):
    return event(identity, "resolve_conflict", conflict_id=receipt["conflict_id"],
                 choice=choice, expected_revision=receipt["authoritative"]["revision"],
                 expected_basis={"decision": receipt["decision_basis"]})


@pytest.mark.parametrize("choice", ["keep_current", "apply_proposed"])
def test_delete_preview_receipt_after_restart_and_real_undo(service, choice):
    svc = service
    preview = deletion(svc)
    assert preview["status"] == "conflicted" and preview["action"] == "delete_set"
    assert preview["authoritative"]["reps"] == 12 and preview["candidate"]["deleted"]
    assert preview["candidate"]["set_uuid"] == "r"
    assert preview["candidate"]["set_number"] == 1
    request = decide(preview, choice)
    send(svc, request)
    with closing(Repository(svc.repo.path)) as repo:
        another = TrainingService(repo)
        reply = send(another, request)
        assert reply["result"]["replayed"] and reply["status"] == "applied"
        target = reply["undo_target"]
        if choice == "keep_current":
            assert not target and not reply["authoritative"]["deleted_at"]
        else:
            assert target and target not in ("old", "decision")
            assert reply["authoritative"]["deleted_at"]
            assert reply["result"]["offline_basis"] == reply["authoritative"]["offline_basis"]
            args = {"original_event_id": target, "base_revision": 3}
            args["expected_basis"] = observe_deferred(another, "undo_event", args)
            undo = send(another, event("undo", "undo_event", **args))
            assert undo["status"] == "applied"
            repeat = send(another, request)
            assert repeat["result"]["deleted_at"] and not repeat["authoritative"]["deleted_at"]
            assert repeat["authoritative"]["revision"] == 4
    row = svc.get_set("r")
    assert row["reps"] == 12 and not row["deleted_at"] and not svc.list_conflicts()


@pytest.mark.parametrize("choice", ["keep_current", "apply_proposed"])
def test_review_changes_when_only_another_conflict_arrives(service, choice):
    svc = service
    preview = deletion(svc)
    svc.edit_set("r", {"reps": 11}, base_revision=1)
    stale = send(svc, decide(preview, choice))
    assert stale["status"] == "failed" and stale["decision_basis"] != preview["decision_basis"]
    assert len(svc.list_conflicts()) == 2 and svc.get_set("r")["revision"] == 2
    assert send(svc, decide(stale, choice, "fresh"))["status"] == "applied"
    assert len(svc.list_conflicts()) == 1


def test_changed_observation_not_idempotent_and_current_independent(service):
    svc = service
    seen = observe_deferred(svc, "edit_set", {"set_id": "r"})
    command = event("one", "edit_set", set_id="r", changes={"reps": 8},
                    base_revision=1, expected_basis=seen)
    assert send(svc, command)["status"] == "applied"
    svc.edit_set("r", {"reps": 9}, base_revision=2)
    retry = send(svc, command)
    assert retry["result"]["reps"] == 8 and retry["current"]["reps"] == 9
    seen["record"] = "other-branch"
    assert send(svc, command)["status"] == "failed"
    assert svc.get_set("r")["revision"] == 3


def test_persistent_predecessor_out_of_order_reopen_and_activation(service):
    svc = service
    seen = observe_deferred(svc, "edit_set", {"set_id": "r"})
    first = event("first", "edit_set", set_id="r", changes={"reps": 8},
                  base_revision=1, expected_basis=seen)
    after = {**seen, "record": {"after": "first"}}
    next_edit = event("next", "edit_set", set_id="r", changes={"reps": 9},
                      base_revision=2, expected_basis=after)
    assert send(svc, next_edit)["status"] == "blocked"
    assert send(svc, first)["status"] == "applied"
    with closing(Repository(svc.repo.path)) as reopened:
        assert send(TrainingService(reopened), next_edit)["status"] == "applied"
    assert svc.get_set("r")["reps"] == 9
    target = browser_bootstrap(svc.repo)
    with pytest.raises(ValueError):
        apply_event_batch(svc.repo, [event("late", "start_session", session_id="wrong")],
                          protocol=2, workspace_uuid=target["workspace_uuid"], activation_id="retired")
    assert svc.count_sessions() == 1


def test_validate_entire_envelope_before_first_commit(service):
    svc = service
    with pytest.raises(ValueError):
        send(svc, event("create", "start_session", session_id="new"), {"bad": True})
    assert svc.count_sessions() == 1
    for value in (2**64, float("inf"), [1], True):
        with pytest.raises(ValueError):
            send(svc, event("create", "start_session", session_id="new"),
                 event("invalid", "edit_set", set_id=value))
        assert svc.count_sessions() == 1
    refusal = event("invalid", "edit_set", base_revision=1, set_id="r",
                    expected_basis=observe_deferred(svc, "edit_set", {"set_id": "r"}),
                    changes={"reps": 0})
    commands = [refusal, event("later", "end_session", session_id="s"),
                event("other", "start_session", session_id="other")]
    batch = apply_event_batch(svc.repo, commands)
    assert [r["status"] for r in batch["receipts"]] == ["failed", "blocked", "applied"]
    assert svc.get_session("s")["session_status"] == "in_progress"
    assert svc.count_sessions() == 2


def test_pending_publication_is_not_rejection(tmp_path):
    path = tmp_path / "contended.db"
    command = {"id": "start", "action": "start_session", "payload": {"name": "synthetic"}}
    with closing(Repository(path)) as db, closing(sqlite3.connect(path)) as peer:
        db.conn.execute("PRAGMA busy_timeout=30")
        sealed = []

        def compete(sql):
            if "UPDATE FACT_PUBLICATION SET SEALED=1 WHERE SEALED=0" in sql.upper():
                sealed.append(sql)
            if sealed and sql.strip().upper() == "BEGIN IMMEDIATE" and not peer.in_transaction:
                peer.execute("BEGIN IMMEDIATE")

        db.conn.set_trace_callback(compete)
        receipt = handle_command(db, command, {})
        db.conn.set_trace_callback(None)
        assert peer.in_transaction
        assert peer.execute("SELECT COUNT(*) FROM strength_session").fetchone()[0] == 1
        assert receipt["status"] == "publication_pending" and "已保存" in receipt["message"]
        blocked = handle_command(db, {**command, "id": "different"}, {})
        assert blocked["status"] != "publication_pending" and "已保存" not in blocked["message"]
        peer.rollback()
    with closing(Repository(path)) as db:
        assert handle_command(db, command, {})["replayed"] and db.count("strength_session") == 1


@pytest.mark.parametrize("choice", ["keep_current", "apply_proposed"])
def test_desktop_stale_choice_shows_current_before_decision(service, choice):
    from streamlit.testing.v1 import AppTest

    svc = service
    svc.edit_set("r", {"reps": 9}, base_revision=1)
    conflict = svc.edit_set("r", {"reps": 10}, base_revision=1)["conflict_id"]
    app = AppTest.from_string(f"""
from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.ui.training_page import _conflicts
from contextlib import closing
with closing(Repository({str(svc.repo.path)!r})) as db:
    _conflicts(TrainingService(db))
""", default_timeout=30).run()
    assert not app.exception
    app.selectbox(key=f"conflict_choice_{conflict}_2").select(choice).run()
    svc.edit_set("r", {"reps": 12}, base_revision=2)
    app.button(key=f"conflict_resolve_{conflict}_2").click().run()
    assert not app.exception and svc.get_set("r")["reps"] == 12 and svc.list_conflicts()
    assert app.selectbox(key=f"conflict_choice_{conflict}_3").value == "keep_current"
    app.selectbox(key=f"conflict_choice_{conflict}_3").select(choice).run()
    app.button(key=f"conflict_resolve_{conflict}_3").click().run()
    assert not app.exception and not svc.list_conflicts()
    assert svc.get_set("r")["reps"] == (12 if choice == "keep_current" else 10)


def test_six_connections_same_request_and_independent_identical_click(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = tmp_path / "concurrent.db"
    with closing(Repository(path)) as db:
        TrainingService(db)
    command = {"id": "launch", "action": "start_session", "payload": {"name": "synthetic"}}
    barrier = Barrier(6)

    def send_on_new_connection(_):
        with closing(Repository(path)) as db:
            barrier.wait(20)
            return handle_command(db, command, {})

    with ThreadPoolExecutor(max_workers=6) as pool:
        replies = list(pool.map(send_on_new_connection, range(6)))
    assert all(reply["status"] == "saved" for reply in replies)
    assert sum(reply["replayed"] for reply in replies) == 5
    assert len({reply["data"]["session_uuid"] for reply in replies}) == 1
    with closing(Repository(path)) as db:
        assert db.count("strength_session") == 1
        other = handle_command(db, {**command, "payload": {"name": "changed"}}, {})
        assert other["status"] == "error" and db.count("strength_session") == 1
        assert handle_command(db, {**command, "id": "other"}, {})["status"] == "saved"
        assert db.count("strength_session") == 2


def test_pending_clock_retries_never_confirm_an_unpublished_event(service):
    from datetime import datetime, timedelta
    from unittest.mock import patch

    from healthzip.db import publication
    from healthzip.training.offline import inspect_training

    class Slow(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) - timedelta(days=1)

    db = service.repo
    command = {"id": "desktop", "action": "start_session", "payload": {"name": "workbench"}}
    packet = event("mobile", "start_session", session_id="mobile", expected_basis={})
    query = {"event_id": "mobile", "device_id": "phone", "packet": packet}
    with patch.object(publication, "datetime", Slow):
        for _ in range(2):
            desktop = handle_command(db, command, {})
            mobile = send(service, packet)
            inspected = inspect_training(db, query)
            assert desktop["status"] == mobile["status"] == inspected["status"] == "publication_pending"
            assert "发布时间待核" in desktop["message"] and "发布时间待核" in mobile["error"]
            assert inspected["verified"] and mobile["publication"] == inspected["publication"] == "pending"
            assert db.count("strength_session") == 3
    db.conn.recover_publications()
    assert handle_command(db, command, {})["replayed"]
    assert send(service, packet)["result"]["replayed"]
    assert inspect_training(db, query)["status"] == "applied"
    assert db.count("strength_session") == 3
