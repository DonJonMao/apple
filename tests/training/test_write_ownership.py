"""Synthetic checks at transaction boundaries, independent of UI field checks."""

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from healthzip.db.measurements import record_measurement
from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.workbench import execute_command

PRESS = "psa.ex.smith_incline_press"
MEASURED = datetime.fromisoformat("2025-01-02T00:30:00+08:00")


@pytest.fixture
def repo(tmp_path):
    with closing(Repository(tmp_path / "local.db")) as db:
        yield db


@pytest.fixture
def opened(repo):
    svc = TrainingService(repo)
    session = svc.start_session()
    exercise = svc.add_exercise(session["session_uuid"], PRESS, {})
    return svc, session["id"], exercise["id"]


@pytest.mark.parametrize("value", [None, False, True, 0, -1, "58", float("nan"),
                                   float("inf"), 10**500])
def test_measurement_requires_a_real_quantity_at_the_write_boundary(repo, value):
    with pytest.raises(ValueError):
        record_measurement(repo, "body_mass_kg", value, MEASURED, request_id="a")
    assert repo.count("body_measurement") == 0
    assert not repo.one("SELECT 1 FROM source_revision WHERE table_name='body_measurement'")


@pytest.mark.parametrize("kind,when", [
    ("other", MEASURED),
    ("height_cm", MEASURED.replace(tzinfo=None)),
    ("height_cm", datetime(2025, 3, 9, 2, 10, tzinfo=ZoneInfo("America/New_York"))),
    ("height_cm", datetime.now(timezone.utc) + timedelta(days=1)),
])
def test_measurement_checks_kind_and_real_instants(repo, kind, when):
    with pytest.raises(ValueError):
        record_measurement(repo, kind, 176, when, request_id="a")
    assert repo.count("body_measurement") == 0


def test_measurement_scope_retry_and_rollback(repo):
    def save(value=73):
        return record_measurement(repo, "body_mass_kg", value, MEASURED, request_id="a")

    with pytest.raises(RuntimeError), repo.transaction():
        assert save()
        raise RuntimeError("synthetic cancellation")
    assert repo.count("body_measurement") == 0
    assert save()
    assert not save()
    with pytest.raises(ValueError):
        save(74)
    assert repo.count("body_measurement") == 1
    revisions = repo.rows("SELECT payload_json FROM source_revision WHERE table_name='body_measurement'")
    assert len(revisions) == 1
    row = json.loads(revisions[0][0])
    assert (row["value"], row["unit"], row["body_part"]) == (73, "kg", "body_mass")
    assert (row["measured_at"], row["local_date"]) == (MEASURED.isoformat(), "2025-01-02")
    # A separately submitted real observation may have the same value.
    assert record_measurement(repo, "body_mass_kg", 73, MEASURED, request_id="b")
    assert repo.count("body_measurement") == 2


def test_even_inside_a_transaction_raw_insertions_require_the_correct_event(opened):
    svc, sid, mid = opened
    before = svc.audit_events(), svc.get_session(sid)
    with svc.repo.transaction():
        with pytest.raises(TrainingError):
            svc._insert_exercise(sid, "other", PRESS, {}, {}, 1)
        with pytest.raises(TrainingError):
            svc._insert_set(mid, "new", {}, {}, MEASURED.isoformat())
        with pytest.raises(TrainingError):
            svc._advance_session_revision(svc._session(sid), MEASURED.isoformat())
        with pytest.raises(TrainingError):
            svc._apply_exercise_revision(svc.get_session_exercise(mid), position=1,
                                         replaced_by_instance_id=None, replacement_reason=None)
        with pytest.raises(TrainingError):
            svc._mutate("add_set", "set", "expected", {"session_exercise_id": mid},
                        lambda old, eid, now: svc._insert_set(mid, "different", {}, {}, now))
        with pytest.raises(TrainingError):
            svc._mutate("other", "session", str(sid), {},
                        lambda old, eid, now: svc._insert_set(mid, "different", {}, {}, now))
        # Failed callbacks also close their permissions.
        with pytest.raises(TrainingError):
            svc._insert_exercise(sid, "other", PRESS, {}, {}, 1)
    assert (svc.audit_events(), svc.get_session(sid)) == before


def test_verify_fields_cannot_disable_revision_checks_for_ordinary_edits(opened):
    svc, _, mid = opened
    row = svc.add_set(mid)
    with pytest.raises(TrainingError):
        svc._mutate("edit_set", "set", row["set_uuid"], {}, lambda *_: pytest.fail(),
                    before=lambda: svc.get_set(row["id"]), verify_fields=True)
    assert svc.get_set(row["id"])["revision"] == 1


def test_reorder_checks_membership_inside_the_writer_and_freezes_the_before_state(opened, monkeypatch):
    svc, sid, first = opened
    original = svc._mutate

    def concurrent_change(*args, **kwargs):
        monkeypatch.setattr(svc, "_mutate", original)
        with closing(Repository(svc.repo.path)) as second:
            TrainingService(second).add_exercise(sid, PRESS, {}, session_exercise_id="second")
        return original(*args, **kwargs)

    monkeypatch.setattr(svc, "_mutate", concurrent_change)
    with pytest.raises(TrainingError):
        svc.reorder_exercises(sid, [first], base_revision=1)
    assert svc._session(sid)["revision"] == 1
    svc.reorder_exercises(sid, ["second", first], base_revision=1, event_id="sorted")
    event = next(e for e in svc.audit_events() if e["event_id"] == "sorted")
    assert [x["id"] for x in event["before"]["exercises"]] == [first, "second"]
    assert [x["id"] for x in event["after"]["exercises"]] == ["second", first]


def test_order_change_refuses_tombstone_without_a_new_event(opened):
    svc, sid, mid = opened
    svc.delete_session(sid, base_revision=1, expected_children=svc.child_digest(sid))
    before = svc.audit_events(), svc.get_session(sid)
    with pytest.raises(TrainingError):
        svc.reorder_exercises(sid, [mid], base_revision=2)
    assert (svc.audit_events(), svc.get_session(sid)) == before


def test_outbox_receipt_failure_rolls_back_the_business_fact_and_all_side_effects(opened):
    svc, sid, mid = opened
    args = {"session_exercise_id": mid, "expected_exercise_revision": 1, "set_id": "draft"}
    svc.queue_event("add_set", args, event_id="first")
    before = svc.get_session(sid), svc.audit_events(), svc.data_version(), svc.list_outbox()
    svc.conn.execute("""CREATE TEMP TRIGGER break_receipt BEFORE UPDATE ON training_outbox
        BEGIN SELECT RAISE(ABORT, 'receipt lost'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="receipt lost"):
        svc.replay_outbox()
    assert (svc.get_session(sid), svc.audit_events(), svc.data_version(), svc.list_outbox()) == before
    svc.conn.execute("DROP TRIGGER break_receipt")
    assert svc.replay_outbox()[0]["status"] == "applied"
    assert svc.list_outbox()[0]["attempts"] == 1
    assert svc.repo.count("strength_set") == 1
    assert svc.replay_outbox() == []


def test_outbox_does_not_accept_swapped_request_ids(opened):
    svc, _, mid = opened
    args = {"session_exercise_id": mid, "expected_exercise_revision": 1}
    with pytest.raises(TrainingError):
        svc.queue_event("add_set", {**args, "event_id": "different"}, event_id="first")
    svc.queue_event("add_set", args, event_id="first")
    with svc.repo.transaction():
        svc.conn.execute("UPDATE training_outbox SET arguments_json=json_set("
                         "arguments_json,'$.event_id','different')")
    assert svc.replay_outbox()[0]["status"] == "failed"
    assert svc.repo.count("strength_set") == 0


def test_workbench_receipt_failure_does_not_change_selection_or_create_a_session(repo):
    svc = TrainingService(repo)
    state = {"session_id": "previous"}
    svc.conn.execute("""CREATE TEMP TRIGGER break_command BEFORE INSERT ON training_event
        WHEN NEW.action='workbench_command' BEGIN SELECT RAISE(ABORT, 'receipt lost'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        execute_command(svc, "start", "start_session", {}, state)
    assert state == {"session_id": "previous"}
    assert repo.count("strength_session") == 0
    assert svc.audit_events() == []


def test_conflict_with_wrong_original_request_cannot_authorize_a_write(opened):
    svc, _, mid = opened
    row = svc.add_set(mid, {"reps": 8})
    conflict = svc.edit_set(row["id"], {"reps": 5}, base_revision=0)
    with svc.repo.transaction():
        svc.conn.execute("UPDATE training_conflict SET event_id=?", (row["event_id"],))
    with pytest.raises(TrainingError):
        svc.resolve_conflict(conflict["conflict_id"], choice="apply_proposed")
    assert svc.get_set(row["id"])["reps"] == 8
    assert len(svc.list_conflicts()) == 1


def test_explicit_merge_cannot_redirect_an_undo_to_another_set(opened):
    svc, _, mid = opened
    first = svc.add_set(mid, {"reps": 8})
    second = svc.add_set(mid, {"reps": 7})
    conflict = svc.undo_event(first["event_id"], base_revision=0)
    with pytest.raises(TrainingError):
        svc.resolve_conflict(conflict["conflict_id"], choice="merge_explicit",
                             changes={"original_event_id": second["event_id"]})
    assert not svc.get_set(first["id"])["deleted_at"]
    assert not svc.get_set(second["id"])["deleted_at"]
    assert len(svc.list_conflicts()) == 1


def test_explicit_merge_cannot_turn_field_edit_into_deletion(opened):
    svc, _, mid = opened
    row = svc.add_set(mid, {"reps": 8})
    conflict = svc.delete_set(row["id"], base_revision=0)
    with pytest.raises(TrainingError):
        svc.resolve_conflict(conflict["conflict_id"], choice="merge_explicit", changes={"reps": 9})
    assert not svc.get_set(row["id"])["deleted_at"]
    assert len(svc.list_conflicts()) == 1


def test_swapping_proposal_cannot_change_what_is_approved(opened):
    svc, _, mid = opened
    row = svc.add_set(mid, {"reps": 8})
    conflict = svc.edit_set(row["id"], {"reps": 6}, base_revision=0)
    with svc.repo.transaction():
        svc.conn.execute("UPDATE training_conflict SET proposed_json=?", ('{"reps":99}',))
    with pytest.raises(TrainingError):
        svc.resolve_conflict(conflict["conflict_id"], choice="apply_proposed")
    assert svc.get_set(row["id"])["reps"] == 8
    assert len(svc.list_conflicts()) == 1


@pytest.mark.parametrize("table", ["strength_set", "strength_session", "training_session_exercise",
                                   "training_event", "training_conflict"])
def test_no_op_writes_are_never_acknowledged_as_success(opened, table):
    svc, sid, mid = opened
    row = svc.add_set(mid, {"reps": 7})
    before = svc.get_session(sid), svc.audit_events(), svc.data_version()
    operation = "INSERT" if table in {"training_event", "training_conflict"} else "UPDATE"
    svc.conn.execute(f"""CREATE TEMP TRIGGER skip_write BEFORE {operation} ON {table}
                         BEGIN SELECT RAISE(IGNORE); END""")
    with pytest.raises(TrainingError):
        if table == "strength_session":
            svc.delete_session(sid, base_revision=1, expected_children=svc.child_digest(sid))
        elif table == "training_session_exercise":
            svc.reorder_exercises(sid, [mid], base_revision=1)
        else:
            svc.edit_set(row["id"], {"reps": 8}, base_revision=0 if table == "training_conflict" else 1)
    assert (svc.get_session(sid), svc.audit_events(), svc.data_version()) == before
    assert not svc.list_conflicts()


def test_unchanged_child_revision_cannot_be_reused_for_a_second_update(opened):
    svc, sid, mid = opened
    row = svc.add_set(mid, {"reps": 7})
    before = svc.get_session(sid), svc.audit_events(), svc.data_version()

    def edit_twice(old, eid, now):
        svc._write_entity("set", old, {"reps": 8})
        svc._write_entity("set", old, {"reps": 9})

    with pytest.raises(TrainingError):
        svc._mutate("edit_set", "set", row["set_uuid"], {"reps": 8}, edit_twice,
                    base_revision=1, before=lambda: svc.get_set(row["id"]))
    assert (svc.get_session(sid), svc.audit_events(), svc.data_version()) == before


def test_child_changed_after_parent_read_rolls_back_entire_condition_change(opened):
    svc, sid, mid = opened
    svc.add_set(mid, {"reps": 7}, set_id="first")
    svc.add_set(mid, {"reps": 8}, set_id="second")
    before = svc.get_session(sid), svc.audit_events(), svc.data_version()
    # A nested writer changes a child after the parent snapshot is read.
    svc.conn.execute("""CREATE TEMP TRIGGER child_edit AFTER UPDATE ON training_session_exercise
        BEGIN UPDATE strength_set SET revision=revision+1, reps=10 WHERE set_uuid='second'; END""")
    condition = {"load_basis": "plates_per_side_kg", "load_basis_confirmed": True}
    with pytest.raises(TrainingError, match="身份和修订"):
        svc.update_condition(mid, condition, base_revision=1)
    assert (svc.get_session(sid), svc.audit_events(), svc.data_version()) == before
    svc.conn.execute("DROP TRIGGER child_edit")
    recorded = svc.update_condition(mid, condition, base_revision=1)
    assert [s["revision"] for s in recorded["sets"]] == [2, 2]


def test_numeric_session_and_set_uuids_do_not_shadow_physical_parent_ids(repo):
    svc = TrainingService(repo)
    left = svc.start_session("A", session_id="2")
    right = svc.start_session("B", session_id="other")
    assert (left["id"], right["id"]) == (1, 2)
    assert svc.get_session("2")["name"] == "A"
    assert svc.get_session(2)["name"] == "B"
    move = svc.add_exercise(2, PRESS, {})
    first = svc.add_set(move["id"], {"reps": 8}, set_id="2")
    second = svc.add_set(move["id"], {"reps": 6}, set_id="other")
    assert (first["id"], second["id"]) == (1, 2)
    assert [tuple(row) for row in repo.rows(
        "SELECT set_uuid,session_id,reps FROM strength_set ORDER BY id"
    )] == [("2", 2, 8), ("other", 2, 6)]
    svc.edit_set(2, {"reps": 5}, base_revision=1)
    assert svc.get_set("2")["reps"] == 8
    assert svc.get_set(2)["reps"] == 5
    assert not svc.get_session("2")["sets"]
    assert len(svc.get_session(2)["sets"]) == 2
    deletion = svc.delete_set("2", base_revision=1)
    svc.undo_event(deletion["event_id"], base_revision=2)
    assert not svc.get_set("2")["deleted_at"]
    assert svc.get_set(2)["revision"] == 2


def test_legacy_event_cannot_be_redirected_to_new_numeric_uuid(opened):
    svc, _, mid = opened
    values = {"fingerprint": "older", "exercise_name": "Legacy", "reps": 10}
    assert svc.repo.insert_external("strength_set", values, values.keys())
    legacy = svc.legacy_records()[0]
    assert legacy["id"] == 1
    original = svc.edit_legacy_set(1, {"reps": 9}, base_revision=1)
    pending = svc.delete_set(1, base_revision=1)
    svc.add_set(mid, {"reps": 7}, set_id="1")
    with pytest.raises(TrainingError):
        svc.resolve_conflict(pending["conflict_id"], choice="apply_proposed")
    for revision in (1, 2):
        # A stale alias cannot even register a proposal against a different row.
        with pytest.raises(TrainingError):
            svc.undo_event(original["event_id"], base_revision=revision)
    assert not svc.get_set("1")["deleted_at"]
    assert svc.get_set(1)["reps"] == 9
    assert len(svc.list_conflicts()) == 1


def test_receipt_is_not_reused_across_a_numeric_uuid_and_legacy_id(opened):
    svc, _, mid = opened
    values = {"fingerprint": "older", "exercise_name": "Legacy", "reps": 10}
    assert svc.repo.insert_external("strength_set", values, values.keys())
    svc.delete_set(1, base_revision=1, event_id="delete-legacy")
    svc.add_set(mid, {"reps": 7}, set_id="1")
    assert svc.delete_set(1, base_revision=1, event_id="delete-legacy")["replayed"]
    with pytest.raises(TrainingError):
        svc.delete_set("1", base_revision=1, event_id="delete-legacy")
    assert not svc.get_set("1")["deleted_at"]


def test_other_users_numeric_uuid_is_not_a_local_row_alias(repo):
    other = TrainingService(repo, user_id="other")
    other.start_session("other", session_id="2")
    svc = TrainingService(repo)
    owned = svc.start_session("owned", session_id="actual")
    assert owned["id"] == 2 and svc.get_session(2)["name"] == "owned"
    with pytest.raises(TrainingError):
        svc.get_session("2")
