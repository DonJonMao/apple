"""P2/P5 use the same observed scope. Only server-assigned clocks and IDs may differ."""
from contextlib import closing

import pytest

from healthzip.db.backup import backup_database, restore_database
from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.exchange import export_training, import_training
from healthzip.training.offline import apply_event_batch, inspect_training
from healthzip.training.offline_basis import decision_state, observe_deferred, session_with_basis
from healthzip.training.workbench import execute_command


@pytest.fixture
def svc(tmp_path):
    with closing(Repository(tmp_path / "main.db")) as repo:
        service = TrainingService(repo)
        service.start_session("Chest", session_id="s")
        service.add_exercise("s", "psa.ex.smith_incline_press",
                             {"load_basis": "external_total_kg", "load_basis_confirmed": True},
                             session_exercise_id="x")
        service.add_set("x", {"completion_state": "completed", "load_value": 50,
                              "load_unit": "kg", "reps": 7}, set_id="r")
        yield service


def _phone(svc, key, operation, args, device="A"):
    return apply_event_batch(
        svc.repo, [dict(event_id=key, operation=operation, arguments=args)],
        protocol=2, device_id=device, workspace_uuid=svc.repo.workspace_uuid,
        activation_id=svc.repo.activation_id,
    )["results"][0]


def _end(svc):
    row = session_with_basis(svc, svc.get_session("s"))
    inventory = {"r:" + r["set_uuid"]: r["offline_basis"] for r in row["sets"]}
    inventory.update({"x:" + x["id"]: x["offline_basis"] for x in row["exercises"]})
    return dict(session_id="s", base_revision=row["revision"],
                expected_basis=dict(session=row["offline_basis"], inventory=inventory))


def _decision(svc, view, key, mobile=False, choice="apply_proposed"):
    args = dict(conflict_id=view["conflict_id"], choice=choice,
                expected_revision=view["authoritative"]["revision"])
    if not mobile:
        return svc.resolve_conflict(event_id=key, decision_basis=view["decision_basis"], **args)
    args["expected_basis"] = {"decision": view["decision_basis"]}
    reply = _phone(svc, key, "resolve_conflict", args)
    assert reply["status"] == "applied", reply.get("error")
    return reply["result"]


def _dispute(svc, uid="r"):
    svc.edit_set(uid, {"notes": "desk"}, base_revision=1)
    return svc.edit_set(uid, {"reps": 10, "completion_state": "completed"},
                        base_revision=1)["conflict_id"]


@pytest.mark.parametrize("route", ["desktop", "abort", "legacy", "update", "mobile", "discard"])
def test_p2_unresolved_children_block_only_the_affected_transition(svc, route):
    if route == "discard":
        svc.add_set("x", set_id="draft")
    uid = "draft" if route == "discard" else "r"
    cid = _dispute(svc, uid)
    preview = decision_state(svc, cid)
    assert "apply_proposed" in preview["allowed_decisions"]
    before = svc.get_session("s")
    payload = dict(session_id="s", base_revision=1)
    if route == "mobile":
        refused = _phone(svc, "denied", "end_session", _end(svc))
        assert refused["status"] == "failed" and "冲突" in refused["error"]
    else:
        with pytest.raises(TrainingError, match="冲突"):
            if route == "legacy":
                svc.end_session(**payload)
            elif route == "update":
                svc.update_session(changes={"session_status": "completed"}, **payload)
            else:
                if route == "discard":
                    payload["discard_drafts"] = {"draft": 2}
                action = "abort_session" if route == "abort" else "end_session"
                execute_command(svc, "denied", action, payload, {})
    assert svc.get_session("s") == before
    assert decision_state(svc, cid) == preview
    assert svc.start_session(session_id="other")["revision"] == 1
    assert svc.end_session("other")["session_status"] == "completed"
    svc.update_session("s", {"session_status": "paused"}, base_revision=1)
    svc.update_session("s", {"session_status": "in_progress"}, base_revision=2)
    svc.resolve_conflict(cid, choice="keep_current")
    assert svc.end_session("s", event_id="fresh")["revision"] == 4
    assert svc.end_session("s", event_id="fresh")["replayed"]


@pytest.mark.parametrize("mobile", [False, True])
def test_p5_finish_rechecks_disputes_after_preview_even_without_revision_change(svc, mobile):
    stale = _end(svc)
    svc.update_session("s", {"name": "Changed"}, base_revision=1)
    reply = _phone(svc, "finish", "end_session", stale)
    cid = reply["conflict_id"]
    first = decision_state(svc, cid)
    assert "apply_proposed" in first["allowed_decisions"]
    other = svc.edit_set("r", {"reps": 10}, base_revision=0)["conflict_id"]
    with pytest.raises(TrainingError):
        _decision(svc, first, "late")
    locked = decision_state(svc, cid)
    assert locked["allowed_decisions"] == ["keep_current"] and "冲突" in locked["preview_warning"]
    with pytest.raises(TrainingError):
        svc.resolve_conflict(cid, choice="apply_proposed", expected_revision=2)
    assert {c["id"] for c in svc.list_conflicts()} == {other, cid}
    assert svc.get_session("s")["session_status"] == "in_progress"
    svc.resolve_conflict(other, choice="keep_current")
    view = decision_state(svc, cid)
    result = _decision(svc, view, "approved", mobile)
    assert (result["session_status"], result["revision"]) == ("completed", 3)
    assert not svc.list_conflicts()
    assert _decision(svc, view, "approved", mobile)["replayed"]


def test_p5_discard_is_atomic_and_replays_without_new_effects(svc, monkeypatch):
    for uid in ("d1", "d2"):
        svc.add_set("x", set_id=uid)
    payload = dict(session_id="s", base_revision=1, discard_drafts={"d1": 1, "d2": 1})
    before = svc.get_session("s")
    history = svc.audit_events()
    delete = svc.delete_set
    calls = []

    def fail_second(uid, **kwargs):
        calls.append(uid)
        if len(calls) == 2:
            raise RuntimeError("injected")
        return delete(uid, **kwargs)

    with monkeypatch.context() as fault:
        fault.setattr(svc, "delete_set", fail_second)
        with pytest.raises(RuntimeError, match="injected"):
            execute_command(svc, "discard", "end_session", payload, {})
    assert svc.get_session("s") == before and svc.audit_events() == history
    saved = execute_command(svc, "discard", "end_session", payload, {})
    assert saved["data"]["discarded_draft_count"] == 2
    assert {e["identity"] for e in saved["effects"]} == {"d1", "d2", "s"}
    assert all(svc.get_set(uid)["deleted_at"] for uid in ("d1", "d2"))
    assert not svc.get_set("r")["deleted_at"]
    count = len(svc.audit_events())
    assert execute_command(svc, "discard", "end_session", payload, {})["replayed"]
    assert len(svc.audit_events()) == count


def _rename_conflict(svc):
    edit = svc.update_session("s", {"name": "Chest new"}, base_revision=1)
    svc.update_session("s", {"notes": "late note"}, base_revision=2)
    old = svc.undo_event(edit["event_id"], base_revision=2)
    return decision_state(svc, old["conflict_id"])


def test_p2_p5_every_session_undo_choice_on_the_same_snapshot(svc, tmp_path):
    view = _rename_conflict(svc)
    assert view["differences"] == {"name": ["Chest new", "Chest"]}
    assert set(view["allowed_decisions"]) == {"keep_current", "apply_proposed"}
    for mobile in (False, True):
        for choice in view["allowed_decisions"]:
            path = backup_database(svc.repo, tmp_path / f"{mobile}-{choice}.db")
            with closing(Repository(path)) as repo:
                branch = TrainingService(repo)
                result = _decision(branch, view, "confirm", mobile, choice)
                applied = choice == "apply_proposed"
                expected = ("Chest" if applied else "Chest new", "late note", 3 + applied)
                assert tuple(repo.one("SELECT name,notes,revision FROM strength_session")) == expected
                assert not branch.list_conflicts()
                target = result["undo_target"]
                if applied:
                    assert target != "confirm" and result["applied_event_ids"] == [target]
                    assert branch.undo_event(target, base_revision=4)["name"] == "Chest new"
                else:
                    assert target is None and not result["applied_event_ids"]
                count = len(branch.audit_events())
                assert _decision(branch, view, "confirm", mobile, choice)["replayed"]
                assert len(branch.audit_events()) == count


@pytest.mark.parametrize("change", ["child", "outside", "feedback", "same", "aba"])
def test_p5_recheck_original_field_and_observed_dependencies(svc, change):
    view = _rename_conflict(svc)
    if change == "outside":
        svc.start_session(session_id="other")
    elif change == "child":
        svc.edit_set("r", {"reps": 8}, base_revision=1)
    elif change == "feedback":
        svc.update_session("s", {"feedback": {"notes": "late"}}, base_revision=3)
    else:
        if change == "aba":
            svc.update_session("s", {"name": "different"}, base_revision=3)
        svc.update_session("s", {"name": "Chest new"}, base_revision=3 + (change == "aba"))
    if change != "outside":
        with pytest.raises(TrainingError):
            _decision(svc, view, "stale")
    fresh = decision_state(svc, view["conflict_id"])
    if change in {"same", "aba"}:
        assert fresh["allowed_decisions"] == ["keep_current"]
        return
    result = _decision(svc, view if change == "outside" else fresh, "ok")
    assert result["name"] == "Chest" and result["notes"] == "late note"
    if change == "feedback":
        assert result["feedback"]["notes"] == "late"


@pytest.mark.parametrize(("action", "text"), [
    ("update_session", "训练改"), ("update_session", ""),
    ("revise_session_feedback", "反馈改"), ("revise_session_feedback", ""),
])
def test_p3_two_independent_text_fields_and_nested_values(svc, action, text):
    survey = {"quality": 4, "pain": False, "fatigue": 0}
    old = svc.end_session("s", notes="训练", feedback={"notes": "反馈", "survey": survey},
                          session_rpe=0, rpe_scale="cr10")
    payload = dict(session_id="s", base_revision=2)
    if action == "update_session":
        payload["changes"] = {"notes": text}
    else:
        payload["notes"] = text
    command = execute_command(svc, "edit", action, payload, {})
    after = svc.get_session("s")
    expected = (text, "反馈") if action == "update_session" else ("训练", text)
    assert (after["notes"], after["feedback"]["notes"]) == expected
    assert after["feedback"]["survey"] == survey and after["session_rpe"] == 0
    assert old["ended_at"] == after["ended_at"]
    assert execute_command(svc, "edit", action, payload, {})["replayed"]
    restored = svc.undo_event(command["data"]["undo_target"], base_revision=3)
    assert restored["notes"] == "训练" and restored["feedback"] == old["feedback"]


@pytest.mark.parametrize("fmt", ["csv", "json"])
def test_p2_import_finish_cannot_hide_local_dispute(svc, tmp_path, fmt):
    with closing(Repository(tmp_path / "peer.db")) as repo:
        path = tmp_path / ("records." + fmt)
        import_training(repo, export_training(svc.repo, path))
        peer = TrainingService(repo)
        _dispute(peer)
        svc.end_session("s", feedback={"notes": "finished"})
        result = import_training(repo, export_training(svc.repo, path))
        assert result["invalid"] or result["conflicted"]
        assert peer.get_session("s")["session_status"] == "in_progress"
        assert peer.get_set("r")["reps"] == 7 and len(peer.list_conflicts()) >= 1


def test_p2_p4_p5_two_devices_discard_undo_lost_reply_and_restore(svc, tmp_path):
    svc.add_set("x", set_id="draft")
    a = dict(session_id="s", base_revision=1, changes={"name": "Chest new"})
    b = dict(session_id="s", base_revision=1, changes={"feedback": {"notes": "late"}})
    for packet in (a, b):
        packet["expected_basis"] = observe_deferred(svc, "update_session", packet)
    assert _phone(svc, "rename", "update_session", a)["status"] == "applied"
    reply = _phone(svc, "text", "update_session", b, "B")
    assert reply["status"] == "conflicted"
    assert _decision(svc, reply, "confirm-text")["revision"] == 3
    cid = _dispute(svc, "draft")
    payload = dict(session_id="s", base_revision=3, discard_drafts={"draft": 2})
    with pytest.raises(TrainingError):
        execute_command(svc, "discard", "end_session", payload, {})
    view = decision_state(svc, cid)
    result = _decision(svc, view, "accept", mobile=True)
    assert result["reps"] == 10 and result["revision"] == 3
    target = result["undo_target"]
    assert target != "accept" and target == inspect_training(svc.repo, {"event_id": "accept"})["undo_target"]
    restored = svc.undo_event(target, base_revision=3)
    assert restored["completion_state"] == "draft" and restored["revision"] == 4
    payload.update(discard_drafts={"draft": 4}, notes="结束")
    ack = execute_command(svc, "finish", "end_session", payload, {})
    assert ack["data"]["revision"] == 4
    snapshot = backup_database(svc.repo, tmp_path / "backup.db")
    path = restore_database(snapshot, tmp_path / "copy.db")
    with closing(Repository(path)) as repo:
        copy = TrainingService(repo)
        count = len(copy.audit_events())
        assert _decision(copy, view, "accept", mobile=True)["replayed"]
        assert execute_command(copy, "finish", "end_session", payload, {})["replayed"]
        assert len(copy.audit_events()) == count and not copy.list_conflicts()
        state = copy.get_session("s")
        assert state["name"] == "Chest new" and state["feedback"]["notes"] == "结束"
        assert state["notes"] == "" and state["completed_sets"] == 1
        assert copy.get_set("draft")["revision"] == 5
        assert copy.get_set("draft")["deleted_at"] and copy.get_set("r")["reps"] == 7


def test_p5_draft_completion_preview_has_no_fabricated_clock(svc):
    svc.add_set("x", set_id="new")
    cid = _dispute(svc, "new")
    first = decision_state(svc, cid)
    second = decision_state(svc, cid)
    assert first == second
    assert first["differences"]["ended_at"] == [None, "提交时确定"]
    assert first["candidate"]["reps"] == 10
    saved = _decision(svc, first, "confirm")
    assert saved["ended_at"] != "提交时确定" and saved["reps"] == 10


@pytest.mark.parametrize("operation", ["end_session", "abort_session"])
def test_p5_workbench_review_expires_on_new_child(svc, operation):
    payload = dict(session_id="s", base_revision=1, expected_children=svc.get_session("s")["child_digest"])
    svc.add_set("x", set_id="extra")
    with pytest.raises(TrainingError, match="变化"):
        execute_command(svc, "late", operation, payload, {})
    assert svc.get_session("s")["revision"] == 1
    payload["expected_children"] = svc.get_session("s")["child_digest"]
    assert execute_command(svc, "fresh", operation, payload, {})["status"] == "saved"


def test_p2_undo_cannot_reclose_around_a_conflict(svc):
    done = svc.end_session("s")
    reopened = svc.undo_event(done["event_id"], base_revision=2)
    assert reopened["session_status"] == "in_progress"
    _dispute(svc)
    with pytest.raises(TrainingError, match="冲突"):
        svc.undo_event(reopened["event_id"], base_revision=3)
    assert svc.get_session("s")["revision"] == 3


def test_p5_repeated_session_rename_undo_and_receipt(svc):
    revision = 1
    for turn in range(100):
        edit = svc.update_session("s", {"name": str(turn)}, base_revision=revision)
        args = dict(original_event_id=edit["event_id"], base_revision=revision + 1, event_id=f"u{turn}")
        applied = svc.undo_event(**args)
        revision += 2
        assert applied["name"] == "Chest" and applied["revision"] == revision
        assert svc.undo_event(**args)["replayed"]
        assert tuple(svc.repo.one("SELECT name,revision FROM strength_session")) == ("Chest", revision)
