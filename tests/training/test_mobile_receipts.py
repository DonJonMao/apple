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


def target_conflict(svc):
    from healthzip.training.offline_basis import decision_state

    svc.add_set("x", set_id="target")
    svc.update_set_target("target", {"reps_min": 8, "reps_max": 8}, base_revision=1)
    result = svc.update_set_target("target", {"reps_min": 12, "reps_max": 12}, base_revision=1)
    return decision_state(svc, result["conflict_id"])


@pytest.mark.parametrize("choice,count", [("keep_current", 8), ("apply_proposed", 12)])
def test_target_conflict_preview_retry_and_undo(service, choice, count):
    old, new = ({"reps_min": n, "reps_max": n} for n in (8, 12))
    view = target_conflict(service)
    assert view["differences"] == {"planned": [old, new]}
    assert view["candidate"]["planned"] == new
    assert view["candidate"]["completion_state"] == "draft"
    assert view["candidate"]["reps"] is None
    # A changed local copy of the preview has no authority over the write.
    view["candidate"]["planned"]["reps_min"] = 99
    args = decide(view, choice)
    reply = send(service, args)
    target = reply["undo_target"]
    assert reply["status"] == "applied"
    current = service.get_set("target")
    assert current["planned"] == {"reps_min": count, "reps_max": count}
    assert current["reps"] is None and current["completion_state"] == "draft"
    assert send(service, args)["result"]["replayed"]
    assert service.get_set("target") == current
    if choice == "apply_proposed":
        assert target and target != args["event_id"]
        restored = service.undo_event(target, base_revision=current["revision"])
        assert restored["planned"] == old and restored["reps"] is None
    else:
        assert target is None


@pytest.mark.parametrize("choice", ["keep_current", "apply_proposed"])
@pytest.mark.parametrize("changed", ["target", "parent", "completed"])
def test_target_conflict_stale_basis(service, choice, changed):
    view = target_conflict(service)
    if changed == "target":
        service.update_set_target("target", {"reps_min": 9}, base_revision=2)
    elif changed == "completed":
        service.edit_set("target", {"reps": 5, "completion_state": "completed"}, base_revision=2)
    else:
        service.update_session("s", {"notes": "new"}, base_revision=1)
    before = service.get_set("target")
    reply = send(service, decide(view, choice))
    assert reply["status"] == "failed" and service.list_conflicts()
    assert service.get_set("target") == before
    if changed == "completed":
        assert reply["allowed_decisions"] == ["keep_current"]
        assert reply["preview_warning"] and reply["proposed"]["planned"]["reps_min"] == 12


@pytest.mark.parametrize("field,value", [
    ("quality_status", "technique_limited"), ("set_type", "assessment"), ("pain_flag", False),
])
def test_preview_preserves_sparse_changes_and_missing_vs_false(service, field, value):
    observed = observe_deferred(service, "edit_set", {"set_id": "r"})
    service.edit_set("r", {"notes": "pc"}, base_revision=1)
    view = send(service, event("changed", "edit_set", set_id="r", base_revision=1,
                              changes={field: value}, expected_basis=observed))
    assert view["differences"] == {field: ["work" if field == "set_type" else None, value]}
    assert view["candidate"]["notes"] == "pc"
    assert send(service, decide(view, "apply_proposed"))["status"] == "applied"
    assert service.get_set("r")[field] == value


@pytest.mark.parametrize("queue", ["phone", "desktop"])
def test_independent_group_passes_dispute_while_successors_wait(service, queue):
    seen = observe_deferred(service, "edit_set", {"set_id": "r"})
    stale = event("old", "edit_set", set_id="r", base_revision=1,
                  changes={"reps": 8}, expected_basis=seen)
    next_edit = event("after", "edit_set", set_id="r", base_revision=2,
                      changes={"reps": 9}, expected_basis={**seen, "record": {"after": "old"}})
    new = event("independent", "add_set", set_id="new", session_exercise_id="x",
                expected_exercise_revision=1, actual={"reps": 6, "completion_state": "completed"},
                expected_basis=observe_deferred(service, "add_set", {"session_exercise_id": "x"}))
    packets = [stale, next_edit, new]
    service.edit_set("r", {"reps": 12}, base_revision=1)
    if queue == "phone":
        result = apply_event_batch(service.repo, packets, device_id="phone")["receipts"]
        assert [r["status"] for r in result] == ["conflicted", "blocked", "applied"]
    else:
        for item in packets:
            service.queue_event(item["operation"], item["arguments"], event_id=item["event_id"])
        result = service.replay_outbox()
        assert [r["status"] for r in result] == ["conflicted", "applied"]
    service.resolve_conflict(result[0]["result"]["conflict_id"], choice="keep_current")
    if queue == "phone":
        assert send(service, next_edit)["status"] == "blocked"
        assert send(service, new)["result"]["replayed"]
    else:
        assert service.replay_outbox()[0]["status"] == "failed"
    assert [(r["set_uuid"], r["reps"]) for r in service.get_session("s")["sets"]] == [("r", 12), ("new", 6)]
    assert not service.list_conflicts()


def test_out_of_order_new_sets_and_early_finish_require_all_receipts(service):
    snapshot = browser_bootstrap(service.repo)
    target = {key: snapshot[key] for key in ("protocol", "workspace_uuid", "activation_id")}

    def deliver(command):
        return apply_event_batch(service.repo, [command], device_id="phone", **target)["results"][0]

    session = snapshot["sessions"][0]
    basis = {"session": session["offline_basis"]}
    missing = event("missing", "end_session", session_id="s", base_revision=1, expected_basis=basis)
    assert deliver(missing)["status"] == "failed"
    observed = observe_deferred(service, "add_set", {"session_exercise_id": "x"})
    first, second = [event(key, "add_set", session_exercise_id="x", set_id=key,
                           expected_exercise_revision=1, expected_basis=observed,
                           actual={"reps": reps, "completion_state": "completed"})
                     for key, reps in [("earlier", 6), ("later", 4)]]
    second["previous_event_id"] = "earlier"
    inventory = {"x:x": observed["exercise"], "r:r": session["sets"][0]["offline_basis"],
                 "r:earlier": {"after": "earlier"}, "r:later": {"after": "later"}}
    finish = event("finish", "end_session", session_id="s", base_revision=1,
                   expected_basis={**basis, "inventory": inventory})
    assert deliver(second)["status"] == "blocked"
    assert deliver(first)["status"] == "applied"
    assert deliver(finish)["status"] == "blocked"
    assert service.get_session("s")["session_status"] == "in_progress"
    assert deliver(second)["status"] == "applied"
    assert deliver(finish)["status"] == "applied"
    assert deliver(second)["result"]["replayed"]
    assert [(r["set_number"], r["reps"]) for r in service.get_session("s")["sets"]] == [(1, 7), (2, 6), (3, 4)]


def test_stale_session_delete_preview_checks_children_and_allows_exact_undo(service):
    from healthzip.training import TrainingError
    from healthzip.training.offline_basis import decision_state

    children = service.get_session("s")["child_digest"]
    service.update_session("s", {"notes": "updated"}, base_revision=1)
    conflict = service.delete_session("s", expected_children=children, base_revision=1)
    identity = conflict["conflict_id"]
    preview = decision_state(service, identity)
    assert preview["affected_children"] == ["r"] and preview["differences"] == {"deleted": [False, True]}
    with pytest.raises(TrainingError):
        service.resolve_conflict(identity, choice="apply_proposed")
    result = service.resolve_conflict(identity, choice="apply_proposed", decision_basis=preview["decision_basis"])
    assert result["deleted_at"] and result["undo_target"]
    restored = service.undo_event(result["undo_target"], base_revision=result["revision"])
    assert not restored["deleted_at"] and restored["notes"] == "updated"

    stale = service.delete_session("s", expected_children=children, base_revision=1)
    identity = stale["conflict_id"]
    preview = decision_state(service, identity)
    service.add_set("x", {"reps": 5}, set_id="late")
    with pytest.raises(TrainingError):
        service.resolve_conflict(identity, choice="apply_proposed", decision_basis=preview["decision_basis"])
    assert decision_state(service, identity)["allowed_decisions"] == ["keep_current"]
    assert not service.get_session("s")["deleted_at"]


def test_undo_preview_inverts_only_original_changes(service):
    from healthzip.training.offline_basis import decision_state

    edit = service.edit_set("r", {"reps": 10}, base_revision=1)
    service.edit_set("r", {"notes": "preserve"}, base_revision=2)
    conflict = service.undo_event(edit["event_id"], base_revision=2)
    view = decision_state(service, conflict["conflict_id"])
    assert view["differences"] == {"reps": [10, 7]}
    result = service.resolve_conflict(view["conflict_id"], choice="apply_proposed", decision_basis=view["decision_basis"])
    assert result["reps"] == 7 and result["notes"] == "preserve"
