"""Synthetic receiver packets checked against independent SQLite reads after restart."""
from contextlib import closing
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from healthzip.db import publication, workspace
from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.offline import apply_event_batch, inspect_training
from healthzip.training.offline_basis import observe_deferred
from tests.reliability.test_entry_authority import TOKEN, receiver
from tests.unit.test_sync_server import _request


@pytest.fixture
def db(tmp_path):
    with closing(Repository(tmp_path / "receiver.db")) as repo:
        svc = TrainingService(repo)
        svc.start_session(session_id="base")
        svc.add_exercise("base", "psa.ex.smith_incline_press", {}, session_exercise_id="x")
        svc.add_set("x", {"reps": 7}, set_id="row")
        yield repo


def packet(identity, operation, **args):
    return {"event_id": identity, "operation": operation, "arguments": args}


def send(db, *commands, protocol=2, device="phone"):
    return apply_event_batch(db, list(commands), device_id=device, protocol=protocol,
                             workspace_uuid=db.workspace_uuid, activation_id=db.activation_id,
                             include_session=True)


def edit(svc, identity, key, revision, reps):
    return packet(identity, "edit_set", set_id=key, changes={"reps": reps}, base_revision=revision,
                  expected_basis=observe_deferred(svc, "edit_set", {"set_id": key}))


@pytest.mark.parametrize("protocol", [1, 2])
def test_empty_id_in_tail_rejects_packet_before_any_write(db, protocol):
    first = packet("first", "start_session", session_id="new")
    invalid = packet("last", "start_session", session_id="")
    with pytest.raises(TrainingError):
        send(db, first, invalid, protocol=protocol)
    with closing(Repository(db.path, read_only=True)) as read:
        assert read.count("strength_session") == 1
        assert not read.one("SELECT 1 FROM training_event WHERE event_id IN ('first','last')")
        assert not read.one("SELECT 1 FROM training_outbox")


def test_missing_session_uuid_is_not_an_existing_row_number(db):
    assert inspect_training(db, {"session_uuid": "1"})["session"] is None
    TrainingService(db).start_session(session_id="1")
    assert inspect_training(db, {"session_uuid": "1"})["session"]["id"] == 2


def test_missing_set_uuid_is_not_an_existing_row_number(db):
    with pytest.raises(TrainingError, match="找不到此训练组"):
        inspect_training(db, {"set_uuid": "1"})
    TrainingService(db).add_set("x", {"reps": 10}, set_id="1")
    assert inspect_training(db, {"set_uuid": "1"})["current"]["id"] == 2


def test_start_projection_and_retry_stay_on_created_session(db):
    command = packet("new", "start_session", session_id="1")
    receipt, = send(db, command)["results"]
    assert receipt["session"]["session_uuid"] == receipt["result"]["session_uuid"] == "1"
    with closing(Repository(db.path)) as reopened:
        retry, = send(reopened, command)["results"]
        assert retry["result"]["replayed"] and retry["session"] == receipt["session"]
        assert reopened.count("strength_session") == 2


@pytest.mark.parametrize("command", [
    packet("missing-template", "start_session", session_id="1", template_id="missing"),
    packet("missing-basis", "add_set", set_id="1", session_exercise_id="x"),
])
def test_failed_creation_never_projects_another_row_with_matching_number(db, command):
    for _ in range(2):
        receipt, = send(db, command)["results"]
        assert receipt["status"] == "failed" and not receipt.get("current")
    assert db.count("strength_session") == db.count("strength_set") == 1


@pytest.mark.parametrize("protocol", [1, 2])
def test_same_set_alias_waits_but_distinct_numeric_uuid_can_pass(db, protocol):
    svc = TrainingService(db)
    stale = edit(svc, "stale", "row", 1, 9)
    svc.edit_set("row", {"reps": 11}, base_revision=1)
    alias = edit(svc, "alias", "1", 2, 17)
    distinct = packet("distinct", "add_set", set_id="1", session_exercise_id="x",
                      actual={"reps": 6}, expected_exercise_revision=1,
                      expected_basis=observe_deferred(svc, "add_set", {"session_exercise_id": "x"}))
    finish = packet("finish", "end_session", session_id="base", base_revision=1)
    batch = send(db, stale, alias, distinct, finish, protocol=protocol)
    receipts = batch["receipts" if protocol == 1 else "results"]
    assert [r["status"] for r in receipts] == ["conflicted", "blocked", "applied", "blocked"]
    assert (batch["processed"], batch["submitted"]) == (2, 4)
    assert batch["results"] == (receipts[::2] if protocol == 1 else receipts)
    with closing(Repository(db.path, read_only=True)) as read:
        assert [tuple(row) for row in read.rows("SELECT set_uuid,reps FROM strength_set ORDER BY id")] == [
            ("row", 11), ("1", 6)]
        assert read.one("SELECT session_status FROM strength_session")[0] == "in_progress"
        for table in ("training_event", "training_effect", "training_outbox"):
            assert not read.one(f"SELECT 1 FROM {table} WHERE event_id IN ('alias','finish')")


def test_legacy_row_change_never_changes_basis_of_another_set_with_same_text_id(db):
    legacy = dict(fingerprint="legacy", exercise_name="legacy", reps=5)
    db.insert_external("strength_set", legacy, legacy.keys())
    svc = TrainingService(db)
    svc.add_set("x", {"reps": 7}, set_id="2")
    command = edit(svc, "modern", "2", 1, 12)
    svc.edit_legacy_set(2, {"reps": 4}, base_revision=1)
    receipt, = send(db, command)["results"]
    assert receipt["status"] == "applied"
    with closing(Repository(db.path, read_only=True)) as read:
        assert [tuple(row) for row in read.rows("SELECT set_uuid,reps FROM strength_set ORDER BY id")] == [
            ("row", 7), (None, 4), ("2", 12)]


@pytest.mark.parametrize("expected", ["applied", "conflicted"])
def test_original_receipt_when_another_session_later_uses_the_old_alias(db, expected):
    svc = TrainingService(db)
    command = edit(svc, "before", "1", 1, 8)
    if expected == "conflicted":
        svc.edit_set("row", {"reps": 10}, base_revision=1)
    original, = send(db, command)["results"]
    assert original["status"] == expected
    svc.start_session(session_id="other")
    svc.add_exercise("other", "psa.ex.smith_incline_press", {}, session_exercise_id="xx")
    svc.add_set("xx", {"reps": 13}, set_id="1")
    with closing(Repository(db.path)) as reopened:
        receipt = inspect_training(reopened, dict(event_id="before", device_id="phone", packet=command))
        assert receipt["verified"] and receipt["current"]["set_uuid"] == "row"
        retry, = send(reopened, command)["results"]
        assert retry["status"] == receipt["status"] == expected
        assert retry["result"] == {**original["result"], "replayed": True}
        assert retry["current"] == receipt["current"]
        assert retry["session"]["session_uuid"] == "base"
        assert send(reopened, command, device="other")["results"][0]["status"] == "failed"
    with closing(Repository(db.path, read_only=True)) as read:
        assert tuple(read.one("SELECT reps,revision FROM strength_set WHERE set_uuid='1'")) == (13, 1)
        assert read.one("SELECT count(*) FROM training_event WHERE event_id='before'")[0] == 1


def test_predecessor_and_retrieved_receipt_bind_device_and_original_intent(db):
    svc = TrainingService(db)
    first = edit(svc, "first", "row", 1, 8)
    next_edit = edit(svc, "next", "row", 2, 9)
    next_edit["previous_event_id"] = "first"
    next_edit["arguments"]["expected_basis"]["record"] = {"after": "first"}
    assert send(db, next_edit)["results"][0]["status"] == "blocked"
    assert send(db, first)["results"][0]["status"] == "applied"
    original = tuple(db.one("SELECT result_json,payload_hash FROM training_event WHERE event_id='first'"))
    with closing(Repository(db.path)) as reopened:
        assert send(reopened, next_edit, device="other")["results"][0]["status"] == "blocked"
        assert send(reopened, next_edit)["results"][0]["status"] == "applied"
    with closing(Repository(db.path)) as reopened:
        lookup = dict(event_id="first", device_id="phone", packet=first)
        receipt = inspect_training(reopened, lookup)
        assert receipt["verified"] and receipt["result"]["reps"] == 8 and receipt["current"]["reps"] == 9
        assert not inspect_training(reopened, dict(lookup, device_id="other"))["verified"]
        retry, = send(reopened, first)["results"]
        assert retry["result"]["replayed"] and retry["digest"] == receipt["digest"]
        changed = dict(first, arguments=dict(first["arguments"], changes={"reps": 42}))
        assert not inspect_training(reopened, dict(lookup, packet=changed))["verified"]
        assert send(reopened, changed)["results"][0]["status"] == "failed"
    with closing(Repository(db.path, read_only=True)) as read:
        assert tuple(read.one("SELECT result_json,payload_hash FROM training_event WHERE event_id='first'")) == original
        assert tuple(read.one("SELECT reps,revision FROM strength_set")) == (9, 3)
        assert read.one("SELECT count(*) FROM training_outbox")[0] == 2


def test_pending_publication_survives_retry_and_reopen_without_second_write(db):
    class Slow(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) - timedelta(days=1)

    command = edit(TrainingService(db), "pending", "row", 1, 10)
    query = dict(event_id="pending", device_id="phone", packet=command)
    with patch.object(publication, "datetime", Slow):
        for _ in range(2):
            reply, = send(db, command)["results"]
            receipt = inspect_training(db, query)
            assert receipt["verified"] and receipt["status"] == reply["status"] == "publication_pending"
            assert receipt["publication"] == reply["publication"] == "pending"
    with closing(Repository(db.path)) as reopened:
        assert inspect_training(reopened, query)["status"] == "applied"
        retry, = send(reopened, command)["results"]
        assert retry["result"]["replayed"] and retry["publication"] == "confirmed"
    with closing(Repository(db.path, read_only=True)) as read:
        assert tuple(read.one("SELECT reps,revision FROM strength_set")) == (10, 2)
        assert read.one("SELECT count(*) FROM training_effect WHERE event_id='pending'")[0] == 1
        assert read.one("SELECT count(*) FROM training_outbox")[0] == 1


def test_return_to_same_path_rejects_stale_receiver_and_stale_targets(tmp_path):
    path = tmp_path / "initial.db"
    route = "/v1/training/events"
    command = packet("late", "start_session", session_id="old")
    with receiver(path) as old:
        before = workspace.active()
        middle = workspace.activate(tmp_path / "other.db", create=True, expected=before["activation_id"])
        now = workspace.activate(path, expected=middle["activation_id"])
        assert before["workspace_uuid"] == now["workspace_uuid"]
        assert before["activation_id"] != now["activation_id"]
        unbound = dict(events=[command], device_id="phone")
        stale = dict(unbound, protocol=2, workspace_uuid=before["workspace_uuid"],
                     activation_id=before["activation_id"])
        code, response = _request(old, route, stale, TOKEN)
        assert code == 409 and response["processed"] == 0
        with receiver(path) as live:
            for request in [stale, unbound]:
                code, response = _request(live, route, request, TOKEN)
                assert code == 400 and response["processed"] == 0
            fresh = dict(stale, activation_id=now["activation_id"],
                         events=[packet("fresh", "start_session", session_id="active")])
            code, response = _request(live, route, fresh, TOKEN)
            assert code == 200 and response["results"][0]["status"] == "applied"
    with closing(Repository(path, read_only=True)) as read:
        assert [r[0] for r in read.rows("SELECT session_uuid FROM strength_session")] == ["active"]
        assert [r[0] for r in read.rows("SELECT event_id FROM training_outbox")] == ["fresh"]
