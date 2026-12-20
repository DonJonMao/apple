"""Independent files from a single backup, exported via the user-facing API."""

import csv
import json
from contextlib import ExitStack, closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.training.exchange import export_training, import_training


@pytest.fixture(params=[("csv", "csv"), ("json", "json"), ("csv", "json"), ("json", "csv")])
def forks(request, tmp_path):
    with ExitStack() as stack:
        src, fork, dst = [
            TrainingService(stack.enter_context(closing(Repository(tmp_path / f"{name}.db"))))
            for name in ("source", "restored", "target")
        ]
        sid = src.start_session()["session_uuid"]
        exercise = src.add_exercise(sid, "psa.ex.smith_incline_press", {})
        uid = src.add_set(exercise["id"], {"completion_state": "completed", "reps": 8})["set_uuid"]
        src.end_session(sid)
        src.conn.backup(fork.conn)

        def send(service, *, first=False):
            suffix = request.param[0 if first else 1]
            return import_training(dst.repo, export_training(service.repo, tmp_path / f"sync.{suffix}"))

        yield src, fork, dst, sid, uid, send


def _change_session(service, sid, **changes):
    service.update_session(sid, changes, base_revision=service.get_session(sid)["revision"])


def _read(dst, uid):
    return tuple(dst.repo.one(
        "SELECT reps, pain_flag, notes FROM strength_set WHERE set_uuid=?", (uid,)
    ))


@pytest.mark.parametrize("action", ["rename", "delete", "rename_while_pending"])
def test_session_conflict_cannot_be_bypassed_by_the_next_export(forks, action):
    src, fork, dst, sid, _, send = forks
    _change_session(src, sid, notes="A 端补记不适")
    _change_session(fork, sid, notes="B 端备注")
    assert send(src, first=True)["new"] == 1
    assert send(fork)["conflicted"] == 1
    (original,) = dst.list_conflicts()
    if action != "rename_while_pending":
        dst.resolve_conflict(original["id"], choice="keep_current")
        assert not dst.list_conflicts()
        assert not send(fork)["conflicted"]
    if action == "delete":
        fork.delete_session(sid, base_revision=fork.get_session(sid)["revision"],
                            expected_children=fork.get_session(sid)["child_digest"])
    else:
        _change_session(fork, sid, name="B 端更名")
    for _ in range(2):
        receipt = send(fork)
        assert dst.count_sessions() == 1
        assert dst.get_session(sid)["notes"] == "A 端补记不适"
        assert not receipt["sessions_deleted"]
        assert receipt["conflicted"] or receipt["invalid"]
    # Retries of the same file must not open duplicate decisions.
    assert 1 <= len(dst.list_conflicts()) <= (2 if action == "rename_while_pending" else 1)


@pytest.mark.parametrize("entity", ["set", "session"])
def test_larger_revision_of_a_fork_cannot_replace_an_unseen_edit(forks, entity):
    src, fork, dst, sid, uid, send = forks
    if entity == "set":
        src.edit_set(uid, {"reps": 11, "pain_flag": True, "notes": "A"}, base_revision=1)
        fork.edit_set(uid, {"reps": 7}, base_revision=1)
        fork.edit_set(uid, {"reps": 6}, base_revision=2)
    else:
        _change_session(src, sid, notes="A 端补记不适")
        _change_session(fork, sid, notes="B 端备注")
        _change_session(fork, sid, name="B 端更名")
    assert send(src, first=True)["new"] == 1
    for _ in range(2):
        receipt = send(fork)
        if entity == "set":
            assert _read(dst, uid) == (11, 1, "A")
        else:
            assert dst.get_session(sid)["notes"] == "A 端补记不适"
        assert receipt["conflicted"] == 1 and not receipt["invalid"]
        (conflict,) = dst.list_conflicts()
        assert conflict["entity_type"] == entity
    dst.resolve_conflict(conflict["id"], choice="apply_proposed")
    assert not dst.list_conflicts()
    assert not send(fork)["conflicted"]
    if entity == "set":
        assert _read(dst, uid)[0] == 6
    else:
        assert dst.get_session(sid)["notes"] == "B 端备注"


def test_skipped_versions_of_a_single_source_still_apply_once(forks):
    src, _, dst, sid, uid, send = forks
    src.edit_set(uid, {"reps": 11, "pain_flag": True, "notes": "A"}, base_revision=1)
    _change_session(src, sid, notes="A 端补记不适")
    assert send(src, first=True)["new"] == 1
    src.edit_set(uid, {"reps": 10}, base_revision=2)
    src.edit_set(uid, {"reps": 9}, base_revision=3)
    _change_session(src, sid, notes="确认")
    _change_session(src, sid, name="上肢")
    for attempt in range(2):
        receipt = send(src)
        assert not receipt["invalid"] and not receipt["conflicted"]
        assert receipt["updated"] == int(attempt == 0)
        assert _read(dst, uid) == (9, 1, "A")
        assert dst.get_session(sid)["notes"] == "确认"
        assert dst.get_session(sid)["name"] == "上肢"
    src.delete_session(sid, base_revision=src.get_session(sid)["revision"],
                       expected_children=src.get_session(sid)["child_digest"])
    assert send(src)["sessions_deleted"] == 1
    assert not send(src)["sessions_deleted"] and dst.count_sessions() == 0


def test_unproven_legacy_replacement_can_be_reviewed_and_then_retried(forks, tmp_path, request):
    src, _, dst, sid, uid, send = forks
    assert send(src, first=True)["new"] == 1
    src.edit_set(uid, {"reps": 10}, base_revision=1)
    _change_session(src, sid, notes="旧格式")
    fmt = request.node.callspec.params["forks"][1]
    path = export_training(src.repo, tmp_path / f"historical.{fmt}")
    if fmt == "json":
        data = json.loads(path.read_text())
        data.pop("source_events")
        path.write_text(json.dumps(data))
    else:
        with path.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        for row in rows:
            row.pop("source_bases_json", None)
            session = json.loads(row["session_json"])
            session.pop("source_bases", None)
            row["session_json"] = json.dumps(session)
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    for _ in range(2):
        result = import_training(dst.repo, path)
        assert result["conflicted"] == 2 and not result["invalid"]
        assert _read(dst, uid)[0] == 8
        assert dst.get_session(sid)["notes"] != "旧格式"
    conflicts = {c["entity_type"]: c["id"] for c in dst.list_conflicts()}
    for kind in ("session", "set"):
        dst.resolve_conflict(conflicts[kind], choice="apply_proposed")
    assert not import_training(dst.repo, path)["conflicted"]
    assert _read(dst, uid)[0] == 10 and dst.get_session(sid)["notes"] == "旧格式"
