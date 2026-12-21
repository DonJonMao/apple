"""A proposed restoration must be executable on the exact reviewed version."""

from contextlib import ExitStack, closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.exchange import export_training, import_training
from healthzip.training.offline_basis import decision_state
from healthzip.training.workbench import execute_command


def stamp(m):
    return f"2026-11-01T10:{m:02}:00+08:00"


def done(start, end, **fields):
    return dict(completion_state="completed", load_value=60, load_unit="kg",
                reps=8, started_at=stamp(start), ended_at=stamp(end), **fields)


@pytest.fixture
def local(tmp_path):
    with closing(Repository(tmp_path / "local.db")) as repo:
        service = TrainingService(repo)
        service.start_session("Push", session_id="day", started_at=stamp(0))
        service.add_exercise("day", "psa.ex.smith_incline_press",
                             {"load_basis": "external_total_kg", "load_basis_confirmed": True},
                             session_exercise_id="press")
        service.add_set("press", done(1, 2), set_id="row", event_id="add")
        yield service


def proposal(local, tmp_path, mode, fmt):
    with closing(Repository(tmp_path / "other.db")) as repo:
        local.conn.backup(repo.conn)
        peer = TrainingService(repo)
        peer.edit_set("row", {"reps": 10}, base_revision=1)
        path = export_training(repo, tmp_path / ("rev." + fmt))
    if mode == "undo":
        local.undo_event("add", base_revision=1, event_id="remove")
    else:
        local.delete_set("row", base_revision=1, event_id="remove")
        if mode == "twice":
            local.undo_event("remove", base_revision=2, event_id="restore")
            local.undo_event("restore", base_revision=3, event_id="remove-again")
    assert import_training(local.repo, path)["conflicted"] == 1
    (pending,) = local.list_conflicts()
    return pending["id"], path


@pytest.mark.parametrize("mode", ["delete", "undo", "twice"])
@pytest.mark.parametrize("fmt", ["json", "csv"])
def test_import_restores_effective_deletion_then_edits(local, tmp_path, mode, fmt):
    cid, path = proposal(local, tmp_path, mode, fmt)
    before = local.get_set("row")
    history = local.audit_events()
    preview = decision_state(local, cid)
    assert "apply_proposed" in preview["allowed_decisions"]
    assert preview["differences"]["deleted"] == [True, False]
    assert preview["differences"]["reps"] == [8, 10]
    assert local.audit_events() == history and local.get_set("row") == before
    with ExitStack() as stack:
        for choice in preview["allowed_decisions"]:
            branch = stack.enter_context(closing(Repository(tmp_path / f"{choice}.db")))
            local.conn.backup(branch.conn)
            svc = TrainingService(branch)
            args = dict(choice=choice, decision_basis=preview["decision_basis"], event_id="confirm")
            receipt = svc.resolve_conflict(cid, **args)
            accepted = choice == "apply_proposed"
            final = svc.get_set("row")
            assert (final["reps"], bool(final["deleted_at"])) == ((10, False) if accepted else (8, True))
            assert not svc.list_conflicts()
            if accepted:
                assert final["revision"] == before["revision"] + 2 == preview["candidate"]["revision"]
                assert [e["new_revision"] for e in receipt["effects"]] == [
                    before["revision"] + 1, final["revision"]]
                assert receipt["undo_target"] == receipt["effects"][-1]["event_id"]
            else:
                assert not receipt["effects"] and not receipt["undo_target"]
            count = len(svc.audit_events())
            assert svc.resolve_conflict(cid, **args)["replayed"]
            assert not import_training(branch, path)["conflicted"]
            assert len(svc.audit_events()) == count and svc.get_set("row") == final


@pytest.mark.parametrize("damage", ["missing", "wrong", "parent", "pending"])
def test_reject_unproven_restore_before_confirmation(local, tmp_path, damage):
    cid, _ = proposal(local, tmp_path, "undo", "csv")
    reviewed = decision_state(local, cid)
    if damage == "parent":
        with pytest.raises(TrainingError, match="冲突"):
            local.delete_session("day", base_revision=1,
                                 expected_children=local.get_session("day")["child_digest"])
        local.update_session("day", {"started_at": stamp(7)}, base_revision=1)
    elif damage == "pending":
        local.update_session("day", {"notes": "stale"}, base_revision=0)
    else:
        # Reconstruct an incomplete old history on this isolated copy.
        if damage == "missing":
            local.conn.execute("UPDATE training_event SET before_json=NULL WHERE event_id='remove'")
        else:
            local.conn.execute("UPDATE training_event SET entity_id='different' WHERE event_id='add'")
        local.conn.commit()
    view = decision_state(local, cid)
    assert view["allowed_decisions"] == ["keep_current"] and view["preview_warning"]
    with pytest.raises(TrainingError):
        local.resolve_conflict(cid, choice="apply_proposed", decision_basis=reviewed["decision_basis"])
    assert local.get_set("row")["deleted_at"] and local.list_conflicts()


@pytest.mark.parametrize("undo", [False, True])
def test_restore_session_uses_the_same_causal_check(local, tmp_path, undo):
    start = local.start_session("Other", session_id="empty", started_at=stamp(0))
    with closing(Repository(tmp_path / "peer.db")) as other:
        local.conn.backup(other.conn)
        TrainingService(other).update_session("empty", {"notes": "remote"}, base_revision=1)
        path = export_training(other, tmp_path / "session.json", session_ids=["empty"])
    if undo:
        local.undo_event(start["event_id"], base_revision=1)
    else:
        local.delete_session("empty", base_revision=1,
                             expected_children=local.get_session("empty")["child_digest"])
    assert import_training(local.repo, path)["conflicted"] == 1
    (pending,) = local.list_conflicts()
    preview = decision_state(local, pending["id"])
    assert preview["differences"]["deleted"] == [True, False]
    assert preview["candidate"]["notes"] == "remote"
    result = local.resolve_conflict(pending["id"], choice="apply_proposed",
                                    decision_basis=preview["decision_basis"])
    assert not result["deleted_at"] and result["notes"] == "remote"
    assert not local.list_conflicts() and not import_training(local.repo, path)["conflicted"]


def _discard_proposal(local, mode):
    ids = ("a", "b") if mode == "both" else ("a",)
    for i, key in enumerate(ids):
        fields = {} if mode == "draft" else {"completion_state": "in_progress", "started_at": stamp(3 + i)}
        local.add_set("press", fields, set_id=key)
    local.add_set("press", done(5, 6, rest_recorded_s=173,
                                rest_recorded_method="stopwatch"), set_id="last")
    payload = dict(session_id="day", base_revision=1, ended_at=stamp(9),
                   discard_drafts={key: local.get_set(key)["revision"] for key in ids},
                   expected_children=local.get_session("day")["child_digest"])
    local.update_session("day", {"name": "Push II"}, base_revision=1)
    reply = execute_command(local, "finish", "end_session", payload, {})["data"]
    return reply["conflict_id"], ids


@pytest.mark.parametrize("mode", ["draft", "started", "both"])
def test_discard_uses_one_final_context_for_all_revisions(local, mode):
    cid, ids = _discard_proposal(local, mode)
    before = local.get_session("day")
    preview = decision_state(local, cid)
    assert "apply_proposed" in preview["allowed_decisions"]
    assert local.get_session("day") == before
    expected = set(ids) | ({"last"} if mode != "draft" else set())
    changes = {c["set_uuid"]: c for c in preview["related_changes"]}
    assert changes.keys() == expected
    if mode != "draft":
        assert changes["last"]["rest_actual_s"] == [None, 180]
        assert changes["last"]["revision"] == [1, 2]
        assert changes["last"]["rest_derivation"][1]["previous_set_uuid"] == "row"
    receipt = local.resolve_conflict(cid, choice="apply_proposed", decision_basis=preview["decision_basis"])
    assert {e["identity"] for e in receipt["effects"]} == expected | {"day"}
    after = local.get_set("last")
    assert after["revision"] == (1 if mode == "draft" else 2)
    assert (after["rest_actual_s"], after["rest_recorded_s"]) == (180, 173)
    assert all(local.get_set(key)["deleted_at"] for key in ids)


@pytest.mark.parametrize("where", ["a", "b", "last", "day"])
@pytest.mark.parametrize("before", [False, True])
def test_discard_rolls_back_at_each_child(local, monkeypatch, where, before):
    cid, _ = _discard_proposal(local, "both")
    view = decision_state(local, cid)
    current, events = local.get_session("day"), local.audit_events()
    update = local._write_entity

    def fail(kind, old, changes):
        if old[kind + "_uuid"] != where:
            return update(kind, old, changes)
        if not before:
            update(kind, old, changes)
        raise RuntimeError("simulated I/O error")

    kwargs = dict(choice="apply_proposed", decision_basis=view["decision_basis"], event_id="retry")
    with monkeypatch.context() as inject:
        inject.setattr(local, "_write_entity", fail)
        with pytest.raises(RuntimeError, match="simulated"):
            local.resolve_conflict(cid, **kwargs)
    assert local.get_session("day") == current and local.audit_events() == events
    assert decision_state(local, cid) == view
    assert local.resolve_conflict(cid, **kwargs)["status"] == "saved"
    assert local.resolve_conflict(cid, **kwargs)["replayed"]


@pytest.mark.parametrize("local_deleted", [True, False])
@pytest.mark.parametrize("source_deleted", [True, False])
def test_import_publishes_only_the_final_neighbour_rest(local, tmp_path, local_deleted, source_deleted):
    with closing(Repository(tmp_path / "peer.db")) as remote:
        local.conn.backup(remote.conn)
        peer = TrainingService(remote)
        peer.edit_set("row", {"reps": 10, "ended_at": stamp(3)}, base_revision=1)
        if source_deleted:
            peer.delete_set("row", base_revision=2)
        path = export_training(remote, tmp_path / "changed.json")
    local.add_set("press", done(4, 5), set_id="last")
    if local_deleted:
        local.delete_set("row", base_revision=1)
    else:
        local.edit_set("row", {"reps": 7}, base_revision=1)
    before = local.get_set("last")
    assert before["rest_actual_s"] == (None if local_deleted else 120)
    assert import_training(local.repo, path)["conflicted"] == 1
    pending, = local.list_conflicts()
    cid = pending["id"]
    view = decision_state(local, cid)
    assert view["action"] == "import_set_revision" and "apply_proposed" in view["allowed_decisions"]
    kwargs = dict(choice="apply_proposed", decision_basis=view["decision_basis"], event_id="accept")
    receipt = local.resolve_conflict(cid, **kwargs)
    after = local.get_set("last")
    assert local.get_set("row")["reps"] == 10
    assert bool(local.get_set("row")["deleted_at"]) == source_deleted
    assert after["rest_actual_s"] == (None if source_deleted else 60)
    effects = [e for e in receipt["effects"] if e["identity"] == "last"]
    if local_deleted and source_deleted:
        assert after == before and not effects and not view["related_changes"]
    else:
        item, = view["related_changes"]
        assert item["set_uuid"] == "last"
        assert item["rest_actual_s"] == [before["rest_actual_s"], after["rest_actual_s"]]
        assert item["revision"] == [before["revision"], after["revision"]]
        assert after["revision"] == before["revision"] + 1 and len(effects) == 1
    assert local.resolve_conflict(cid, **kwargs)["replayed"]
    assert local.get_set("last") == after


def test_first_import_of_a_deleted_row_does_not_change_neighbours(local, tmp_path):
    local.add_set("press", done(4, 5), set_id="last")
    earlier = local.get_set("last")
    with closing(Repository(tmp_path / "peer.db")) as remote:
        local.conn.backup(remote.conn)
        peer = TrainingService(remote)
        peer.add_set("press", done(2, 3), set_id="hidden")
        peer.delete_set("hidden", base_revision=1)
        file = export_training(remote, tmp_path / "once.csv")
    answer = import_training(local.repo, file)
    assert answer["new"] == answer["deleted"] == 1 and not answer["conflicted"], answer
    assert local.get_set("hidden")["deleted_at"]
    assert local.get_set("last") == earlier
