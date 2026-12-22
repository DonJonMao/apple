"""Evidence for each set transition, including failures after a write has begun."""
import json
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.offline_basis import decision_state
from healthzip.training.workbench import execute_command

PRESS = "psa.ex.smith_incline_press"
START = "2026-03-01T09:01:00+08:00"
END = "2026-03-01T09:02:00+08:00"


@pytest.fixture
def path(tmp_path):
    path = tmp_path / "sets.db"
    with closing(Repository(path)) as db:
        svc = TrainingService(db)
        svc.start_session("A", session_id="s", started_at="2026-03-01T09:00:00+08:00")
        svc.add_exercise("s", PRESS, {}, session_exercise_id="x")
    return path


def snapshot(path):
    with closing(Repository(path, read_only=True)) as db:
        return {table: [tuple(row) for row in db.rows(f"SELECT * FROM {table} ORDER BY rowid")]
                for table in ("strength_set", "training_event", "training_effect", "training_condition",
                              "training_conflict", "training_invalidation", "training_publication",
                              "fact_publication")}


def test_lifecycle_and_recovery_keep_the_original_tombstone(path):
    with closing(Repository(path)) as db:
        svc = TrainingService(db)
        svc.add_set("x", set_id="r", event_id="draft")
        subject = dict(session_id="s", instance_id="x", set_id="r")
        start = execute_command(svc, "start", "start_set", dict(subject, base_revision=1, started_at=START), {})
        actual = dict(reps=8, load_value="60.25", load_unit="kg", rir=0)
        done = execute_command(svc, "finish", "save_set", dict(
            subject, base_revision=2, complete=True, ended_at=END, changes=actual), {})
        svc.edit_set("r", {"reps": 11}, base_revision=3, event_id="correct")
        deletion = svc.delete_set("r", base_revision=4, event_id="delete")
    original = snapshot(path)
    with closing(Repository(path)) as db:
        svc = TrainingService(db)
        assert svc.delete_set("r", base_revision=4, event_id="delete") == {**deletion, "replayed": True}
        with pytest.raises(TrainingError, match="删除"):
            svc.delete_set("r", base_revision=5, event_id="again")
    assert snapshot(path) == original
    with closing(Repository(path)) as db:
        svc = TrainingService(db)
        event, inverse = svc._restore_source("set", svc.get_set("r"), svc._timestamp())
        assert (event["event_id"], inverse) == ("delete", {"deleted_at": None})
        svc.undo_event("delete", base_revision=5, event_id="restore")
    with closing(Repository(path, read_only=True)) as db:
        row = db.one("SELECT * FROM strength_set WHERE set_uuid='r'")
        assert (row["revision"], row["deleted_at"], row["reps"], row["rir"], row["load_value"]) == (
            6, None, 11, 0, "60.25")
        applied = db.rows("""SELECT f.revision,e.event_id,e.after_json,e.result_json,p.published_us
            FROM training_effect f JOIN training_event e USING(event_id)
            JOIN training_publication USING(event_id) JOIN fact_publication p USING(sequence)
            WHERE f.kind='set' AND f.identity='r' AND f.instance_id='x' ORDER BY f.revision""")
        assert [r[1] for r in applied] == ["draft", start["data"]["event_id"], done["data"]["event_id"],
                                           "correct", "delete", "restore"]
        for i, (rev, event_id, after, result, published) in enumerate(applied, 1):
            data = json.loads(result)
            assert published and data == json.loads(after)
            assert data["revision"] == rev == i and data["undo_target"] == event_id
            assert data["completion_state"] == ("draft" if i == 1 else "in_progress" if i == 2 else "completed")
            assert bool(data["deleted_at"]) == (i == 5)


@pytest.mark.parametrize("action", ["save_set", "delete_set"])
@pytest.mark.parametrize("wrong", [dict(instance_id="y"), dict(session_id="t")])
def test_workbench_rejects_mismatched_parent_before_writing(path, action, wrong):
    with closing(Repository(path)) as db:
        svc = TrainingService(db)
        svc.start_session("B", session_id="t")
        svc.add_exercise("t", PRESS, {}, session_exercise_id="y")
        svc.add_set("x", {"reps": 8}, set_id="r")
        payload = dict(set_id="r", base_revision=1, instance_id="x", session_id="s")
        if action == "save_set":
            payload["changes"] = {"reps": 11}
        original = snapshot(path)
        with pytest.raises(TrainingError):
            execute_command(svc, "misdirected", action, {**payload, **wrong}, {})
    assert snapshot(path) == original


@pytest.mark.parametrize("tamper", ["reps=99", "session_exercise_id='y'", "deleted_at='unexpected'"])
@pytest.mark.parametrize("operation", ["insert", "update"])
def test_write_result_must_match_the_edit_before_issue_of_receipt(path, tamper, operation):
    with closing(Repository(path)) as db:
        svc = TrainingService(db)
        svc.add_exercise("s", PRESS, {}, session_exercise_id="y")
        if operation == "update":
            svc.add_set("x", {"reps": 8}, set_id="r")
        original = snapshot(path)
        db.conn.execute(f"""CREATE TEMP TRIGGER changed AFTER {operation} ON strength_set
            WHEN NEW.reps=11 BEGIN UPDATE strength_set SET {tamper} WHERE id=NEW.id; END""")
        with pytest.raises(TrainingError):
            if operation == "insert":
                svc.add_set("x", {"reps": 11}, set_id="r", event_id="changed")
            else:
                svc.edit_set("r", {"reps": 11}, base_revision=1, event_id="changed")
    assert snapshot(path) == original


def test_inverse_follows_physical_versions_even_with_old_integer_alias(path):
    with closing(Repository(path)) as db:
        svc = TrainingService(db)
        legacy = {"fingerprint": "legacy", "exercise_name": "legacy", "reps": 6}
        assert db.insert_external("strength_set", legacy, legacy.keys())
        svc.add_set("x", {"reps": 8}, set_id="1")
        svc.edit_set("1", {"reps": 11}, base_revision=1, event_id="correct")
        svc.edit_legacy_set(1, {"reps": 10}, base_revision=1, event_id="legacy")
        svc.edit_set("1", {"notes": "保留", "pain_flag": True, "rir": 0}, base_revision=2, event_id="note")
    with closing(Repository(path)) as db:
        TrainingService(db).undo_event("correct", base_revision=None, event_id="undo")
    with closing(Repository(path, read_only=True)) as db:
        assert [tuple(row) for row in db.rows(
            "SELECT id,set_uuid,revision,reps,notes,pain_flag,rir FROM strength_set ORDER BY id"
        )] == [(1, None, 2, 10, None, None, None), (2, "1", 4, 8, "保留", 1, 0)]
        assert [r[0] for r in db.rows("SELECT event_id FROM training_effect WHERE kind='set' "
                                     "AND identity='1' AND revision>1 ORDER BY revision")] == ["correct", "note", "undo"]
        assert json.loads(db.one("SELECT result_json FROM training_event WHERE event_id='correct'")[0])["reps"] == 11


@pytest.mark.parametrize("later", [(11,), (9, 11)])
def test_reaffirming_or_reentering_the_same_value_blocks_undo(path, later):
    with closing(Repository(path)) as db:
        svc = TrainingService(db)
        svc.add_set("x", {"reps": 8}, set_id="r")
        svc.edit_set("r", {"reps": 11}, base_revision=1, event_id="correct")
        for revision, count in enumerate(later, 2):
            svc.edit_set("r", {"reps": count}, base_revision=revision)
        original = snapshot(path)
        with pytest.raises(TrainingError):
            svc.undo_event("correct", base_revision=None, event_id="undo")
    assert snapshot(path) == original


def test_decision_binds_exact_preview_and_replays_child_receipt(path):
    with closing(Repository(path)) as db:
        svc = TrainingService(db)
        svc.add_set("x", {"reps": 8}, set_id="r")
        svc.edit_set("r", {"reps": 9}, base_revision=1)
        stale = svc.edit_set("r", {"reps": 11}, base_revision=1, event_id="stale")
        cid = stale["conflict_id"]
        expired = decision_state(svc, cid)["decision_basis"]
        svc.update_session("s", {"notes": "新依据"}, base_revision=1)
    original = snapshot(path)
    with closing(Repository(path)) as db:
        svc = TrainingService(db)
        decision = dict(conflict_id=cid, choice="apply_proposed", expected_revision=2, event_id="resolve")
        with pytest.raises(TrainingError):
            svc.resolve_conflict(**decision, decision_basis=expired)
        assert snapshot(path) == original
        basis = decision_state(svc, cid)["decision_basis"]
        assert basis != expired
        saved = svc.resolve_conflict(**decision, decision_basis=basis)
        target = saved["undo_target"]
        assert target != saved["request_event_id"] == "resolve" and saved["applied_event_ids"] == [target]
    final = snapshot(path)
    with closing(Repository(path)) as db:
        svc = TrainingService(db)
        assert svc.resolve_conflict(**decision, decision_basis=basis) == {**saved, "replayed": True}
        with pytest.raises(TrainingError):
            svc.resolve_conflict(**decision, decision_basis=expired)
        with pytest.raises(TrainingError):
            svc.edit_set("r", {"reps": 12}, base_revision=1, event_id="stale")
        assert svc.edit_set("r", {"reps": 11}, base_revision=1, event_id="stale") == {**stale, "replayed": True}
        assert tuple(db.one("SELECT reps,revision FROM strength_set")) == (11, 3)
        assert tuple(db.one("SELECT event_id,resolved_by_event_id FROM training_conflict")) == ("stale", "resolve")
        assert db.one("SELECT event_id FROM training_effect WHERE kind='set' AND revision=3")[0] == target
        assert db.one("SELECT count(DISTINCT sequence) FROM training_publication WHERE event_id IN (?,?)",
                      (target, "resolve"))[0] == 1
    assert snapshot(path) == final
