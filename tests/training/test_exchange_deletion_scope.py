"""A deletion from a second copy must be evaluated against the pre-file ledger."""

import json
from contextlib import ExitStack, closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.exchange import export_training, import_training


@pytest.fixture
def copies(tmp_path):
    with ExitStack() as stack:
        a, b, t = [
            TrainingService(stack.enter_context(closing(Repository(tmp_path / f"{name}.db"))))
            for name in "abt"
        ]
        sid = a.start_session()["session_uuid"]
        move = a.add_exercise(sid, "psa.ex.smith_incline_press", {})
        uid = a.add_set(move["id"], {"completion_state": "completed", "reps": 8})["set_uuid"]
        a.end_session(sid)
        a.conn.backup(b.conn)
        a.edit_set(uid, {"reps": 11}, base_revision=1)

        def send(source, fmt="json"):
            path = export_training(source.repo, tmp_path / f"exchange.{fmt}")
            return import_training(t.repo, path)

        assert send(a)["new"] == 1
        yield a, b, t, sid, uid, send


def _delete(source, sid):
    return source.delete_session(sid, base_revision=source.get_session(sid)["revision"],
                                 expected_children=source.get_session(sid)["child_digest"])


def _ledger(target, uid):
    return tuple(
        target.repo.one(
            "SELECT source_revision, local_revision, payload_hash, raw_json "
            "FROM training_import_record WHERE source_uuid=?",
            (uid,),
        )
    )


def _reps(target):
    return [r["reps"] for r in target.history_as_of(cutoff_time="2099-01-01T00:00:00Z")]


@pytest.mark.parametrize("fmt", ["csv", "json"])
@pytest.mark.parametrize("edits", [(), (9,), (9, 6), (9, 11)])
def test_delete_needs_same_applied_child_snapshot(copies, fmt, edits):
    _, fork, dst, sid, uid, send = copies
    for revision, n in enumerate(edits, 1):
        fork.edit_set(uid, {"reps": n}, base_revision=revision)
    _delete(fork, sid)
    before = _ledger(dst, uid)
    assert before[0] == 2
    for _ in range(2):
        receipt = send(fork, fmt)
        assert receipt["sessions_deleted"] == receipt["updated"] == receipt["invalid"] == 0
        assert receipt["conflicted"] == 1
        assert _ledger(dst, uid) == before
        assert _reps(dst) == [11]
        (conflict,) = dst.list_conflicts()
        assert conflict["entity_type"] == "session"
        assert uid in conflict["proposed"]["divergent_children"]
    dst.resolve_conflict(conflict["id"], choice="keep_current")
    assert not send(fork, fmt)["conflicted"]
    assert _reps(dst) == [11]
    assert _ledger(dst, uid) == before


def test_explicit_delete_review_expires_on_further_edit(copies):
    _, fork, dst, sid, uid, send = copies
    _delete(fork, sid)
    assert send(fork)["conflicted"] == 1
    (conflict,) = dst.list_conflicts()
    dst.edit_set(uid, {"reps": 12}, base_revision=1)
    with pytest.raises(TrainingError):
        dst.resolve_conflict(conflict["id"], choice="apply_proposed")
    assert _reps(dst) == [12]


@pytest.mark.parametrize("fmt", ["csv", "json"])
def test_legitimate_tombstone_uses_source_revision_not_local_index(copies, fmt):
    src, _, dst, sid, uid, send = copies
    assert _ledger(dst, uid)[:2] == (2, 1)
    event = _delete(src, sid)
    assert send(src, fmt)["sessions_deleted"] == 1
    assert not send(src, fmt)["sessions_deleted"]
    assert not _reps(dst)
    src.undo_event(event["event_id"], base_revision=event["revision"])
    assert send(src, fmt)["sessions_restored"] == 1
    assert not send(src, fmt)["sessions_restored"]
    assert _reps(dst) == [11]


@pytest.mark.parametrize("mode", ["missing", "no_version", "different_instance", "pending"])
def test_deletion_is_checked_before_any_child_or_ledger_write(copies, tmp_path, mode):
    src, _, dst, sid, uid, _ = copies
    if mode == "pending":
        dst.edit_set(uid, {"reps": 6}, base_revision=0)
    _delete(src, sid)
    path = export_training(src.repo, tmp_path / "proposal.json")
    data = json.loads(path.read_text())
    (move,) = data["sessions"][0]["exercises"]
    (row,) = move["sets"]
    if mode == "missing":
        move["sets"].clear()
    elif mode == "no_version":
        row["revision"] = None
    elif mode == "different_instance":
        move["id"] = "another"
    path.write_text(json.dumps(data))
    before = _ledger(dst, uid)
    result = import_training(dst.repo, path)
    assert result["sessions_deleted"] == 0
    assert result["conflicted"] or result["invalid"]
    assert _ledger(dst, uid) == before
    assert _reps(dst) == [11]
    assert len(dst.get_session(sid)["exercises"]) == 1


def test_tombstone_waits_for_unresolved_parent(copies):
    src, _, dst, sid, _, send = copies
    dst.update_session(sid, {"notes": "另一个端的补录"}, base_revision=0)
    _delete(src, sid)
    result = send(src)
    assert not result["sessions_deleted"] and (result["invalid"] or result["conflicted"])
    assert _reps(dst) == [11]


@pytest.mark.parametrize("fmt", ["json", "csv"])
def test_conflicting_duplicate_parent_in_one_file_cannot_authorise_its_own_delete(
    copies, tmp_path, fmt
):
    src, fork, dst, sid, uid, _ = copies
    # Two pre-deletion edits on the fork put its rev above the shared ledger.
    fork.edit_set(uid, {"reps": 7}, base_revision=1)
    fork.edit_set(uid, {"reps": 6}, base_revision=2)
    first = export_training(fork.repo, tmp_path / f"first.{fmt}")
    _delete(fork, sid)
    extra = fork.start_session()
    second = export_training(fork.repo, tmp_path / f"second.{fmt}")
    if fmt == "json":
        data = json.loads(second.read_text())
        data["sessions"] = json.loads(first.read_text())["sessions"] + data["sessions"]
        second.write_text(json.dumps(data))
    else:
        second.write_text(first.read_text() + second.read_text().split("\n", 1)[1])
    before = _ledger(dst, uid)
    receipt = import_training(dst.repo, second)
    assert receipt["invalid"] and not receipt["sessions_deleted"]
    assert _ledger(dst, uid) == before
    assert _reps(dst) == [11]
    assert dst.get_session(extra["session_uuid"])["session_uuid"] == extra["session_uuid"]


def test_an_older_live_file_cannot_silently_edit_a_hidden_group(copies, tmp_path):
    src, fork, _, sid, uid, _ = copies
    _delete(fork, sid)
    with closing(Repository(tmp_path / "reverse.db")) as target:
        old = export_training(fork.repo, tmp_path / "deleted.json")
        new = export_training(src.repo, tmp_path / "edit.csv")
        assert import_training(target, old)["sessions_deleted"] == 1
        dst = TrainingService(target)
        before = _ledger(dst, uid)
        receipt = import_training(target, new)
        assert receipt["invalid"] or receipt["conflicted"]
        assert _ledger(dst, uid) == before and dst.get_set(uid)["reps"] == 8
        assert not _reps(dst)


@pytest.mark.parametrize("fmt", ["csv", "json"])
@pytest.mark.parametrize("forked", [False, True])
def test_single_set_tombstone_does_not_overwrite_a_different_base(copies, fmt, forked):
    src, fork, dst, _, uid, send = copies
    if forked:
        # Same revision number, different values at the moment of deletion.
        fork.edit_set(uid, {"reps": 6}, base_revision=1)
        src = fork
    src.delete_set(uid, base_revision=2)
    receipt = send(src, fmt)
    assert receipt["deleted"] == int(not forked)
    assert receipt["conflicted"] == int(forked)
    assert dst.get_set(uid)["reps"] == 11
    assert _reps(dst) == ([11] if forked else [])


@pytest.mark.parametrize("fmt", ["csv", "json"])
def test_child_conflict_after_delete_proposal_prevents_hiding_the_group(copies, fmt):
    _, fork, dst, sid, uid, send = copies
    _delete(fork, sid)
    assert send(fork, fmt)["conflicted"] == 1
    (parent,) = dst.list_conflicts()
    before = dst.get_session(sid)
    child = dst.edit_set(uid, {"reps": 6, "pain_flag": True}, base_revision=0)
    assert child["status"] == "conflicted"
    assert dst.get_session(sid)["child_digest"] == before["child_digest"]
    with pytest.raises(TrainingError):
        dst.resolve_conflict(parent["id"], choice="apply_proposed")
    assert _reps(dst) == [11]
    assert {c["id"] for c in dst.list_conflicts()} == {parent["id"], child["conflict_id"]}
    dst.resolve_conflict(child["conflict_id"], choice="keep_current")
    dst.resolve_conflict(parent["id"], choice="apply_proposed")
    assert not _reps(dst) and not dst.list_conflicts()
