"""Synthetic train/backup/receive flows, including renamed files and decisions."""

import json
from contextlib import ExitStack, closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.exchange import export_training, import_training

PRESS = "psa.ex.smith_incline_press"


@pytest.fixture
def sync(tmp_path):
    with ExitStack() as stack:
        src, fork, target = [
            TrainingService(stack.enter_context(closing(Repository(tmp_path / f"{n}.db"))))
            for n in ("a", "b", "t")
        ]
        sid = src.start_session()["session_uuid"]
        ids = [src.add_exercise(sid, PRESS, {})["id"] for _ in range(3)]
        src.conn.backup(fork.conn)
        initial = export_training(src.repo, tmp_path / "first.csv")
        assert not import_training(target.repo, initial, source_name="first")["invalid"]

        def send(device, fmt="json", name="another"):
            path = export_training(device.repo, tmp_path / f"{name}.{fmt}")
            return import_training(target.repo, path, source_name=name)

        yield src, fork, target, sid, ids, send


@pytest.mark.parametrize("operation", ["reorder", "replace", "both"])
@pytest.mark.parametrize("fmt", ["csv", "json"])
def test_proven_order_and_replacement_are_atomic_and_repeatable(sync, operation, fmt):
    src, _, target, sid, ids, send = sync
    if operation != "replace":
        src.reorder_exercises(sid, ids[::-1], base_revision=1)
    if operation != "reorder":
        instance = src.get_session_exercise(ids[1])
        new = src.replace_exercise(
            ids[1], PRESS, {}, base_revision=instance["revision"], reason="换器械",
        )
    actual = src.add_set(ids[0], {"completion_state": "completed", "reps": 10, "pain_flag": True},
                         expected_exercise_revision=src.get_session_exercise(ids[0])["revision"])
    src.end_session(sid)
    for retry, suffix in enumerate((fmt, "json", "csv")):
        result = send(src, suffix, f"renamed{retry}")
        assert result["new"] == int(not retry) and not result["invalid"], result
        assert not result["conflicted"]
        local = target.get_session(sid)
        assert local["session_status"] == "completed"
        assert [i["id"] for i in local["exercises"]] == [i["id"] for i in src.get_session(sid)["exercises"]]
        if operation != "reorder":
            assert target.get_session_exercise(ids[1])["replaced_by_instance_id"] == new["id"]
        assert target.get_set(actual["set_uuid"])["pain_flag"] == 1
    deletion = src.delete_session(sid, base_revision=src.get_session(sid)["revision"],
                                  expected_children=src.get_session(sid)["child_digest"])
    assert send(src, fmt, "renamed-again")["sessions_deleted"] == 1
    src.undo_event(deletion["event_id"], base_revision=deletion["revision"])
    assert send(src, fmt, "restored")["sessions_restored"] == 1


def test_local_edit_after_review_cannot_be_overwritten(sync):
    src, fork, dst, sid, ids, send = sync
    src.reorder_exercises(sid, ids[::-1], base_revision=1)
    assert not send(src)["invalid"]
    fork.reorder_exercises(sid, [ids[1], ids[2], ids[0]], base_revision=1)
    fork.add_set(ids[1], {"completion_state": "completed", "reps": 3, "pain_flag": True},
                 expected_exercise_revision=2)
    for fmt in ("json", "csv"):
        result = send(fork, fmt, fmt)
        assert result["conflicted"] == 1 and not result["new"]
        assert not dst.get_session(sid)["sets"]
        assert [i["id"] for i in dst.get_session(sid)["exercises"]] == ids[::-1]
    (decision,) = dst.list_conflicts()
    dst.add_set(ids[2], {"completion_state": "completed", "reps": 8}, expected_exercise_revision=2)
    with pytest.raises(TrainingError):
        dst.resolve_conflict(decision["id"], choice="apply_proposed")
    dst.resolve_conflict(decision["id"], choice="keep_current")
    assert not send(fork, "csv", "another-copy")["conflicted"]
    assert not dst.list_conflicts()
    assert [r["reps"] for r in dst.get_session(sid)["sets"]] == [8]


def test_same_values_on_independent_events_do_not_give_edit_permission(sync):
    src, fork, dst, sid, ids, send = sync
    for writer in (src, fork):
        writer.add_set(ids[0], {"completion_state": "completed", "reps": 8,
                                "ended_at": writer.get_session(sid)["started_at"]}, set_id="same")
    assert send(src)["new"] == 1
    assert send(fork, "csv", "copy")["duplicate"] == 1
    fork.edit_set("same", {"reps": 4}, base_revision=1)
    for fmt in ("csv", "json"):
        assert send(fork, fmt, fmt)["conflicted"] == 1
    assert len(dst.list_conflicts()) == 1 and dst.get_set("same")["reps"] == 8


def test_gap_in_history_does_not_authorize_same_filename_or_renamed_file(sync, tmp_path):
    src, _, dst, sid, ids, send = sync
    uid = src.add_set(ids[0], {"completion_state": "completed", "reps": 8})["set_uuid"]
    assert send(src)["new"] == 1
    src.edit_set(uid, {"reps": 10}, base_revision=1)
    src.edit_set(uid, {"reps": 13}, base_revision=2)
    path = export_training(src.repo, tmp_path / "renamed.json")
    data = json.loads(path.read_text())
    data["source_events"] = [e for e in data["source_events"]
                             if not (e["entity_id"] == uid and e["base_revision"] == 1)]
    path.write_text(json.dumps(data))
    for label in ["another", "new-name"]:
        assert import_training(dst.repo, path, source_name=label)["conflicted"] == 1
    assert dst.get_set(uid)["reps"] == 8
    assert len(dst.list_conflicts()) == 1


@pytest.mark.parametrize("fmt", ["csv", "json"])
def test_fresh_backup_import_accepts_only_proven_descendants(sync, tmp_path, fmt):
    src, fork, _, sid, ids, _ = sync
    uid = src.add_set(ids[1], {"completion_state": "completed", "reps": 10})["set_uuid"]
    src.conn.backup(fork.conn)
    src.edit_set(uid, {"reps": 12}, base_revision=1)
    src.reorder_exercises(sid, ids[::-1], base_revision=1)
    result = import_training(fork.repo, export_training(src.repo, tmp_path / f"backup.{fmt}"))
    assert result["updated"] == 1 and not result["conflicted"], result
    assert fork.get_set(uid)["reps"] == 12
    assert [i["id"] for i in fork.get_session(sid)["exercises"]] == ids[::-1]


def test_equal_local_and_foreign_events_do_not_rebind_origin(sync, tmp_path):
    src, fork, _, sid, ids, _ = sync
    for writer in (src, fork):
        writer.add_set(ids[0], {"completion_state": "completed", "reps": 8,
                                "ended_at": writer.get_session(sid)["started_at"]}, set_id="same")
    initial = export_training(src.repo, tmp_path / "initial.json")
    assert import_training(fork.repo, initial)["duplicate"] == 1
    src.edit_set("same", {"reps": 3}, base_revision=1)
    latest = export_training(src.repo, tmp_path / "renamed.csv")
    assert import_training(fork.repo, latest, source_name="mobile")["conflicted"] == 1
    assert fork.get_set("same")["reps"] == 8


@pytest.mark.parametrize("key", ["set_uuid", "session_exercise_id", "parent_set_uuid", "session_uuid"])
@pytest.mark.parametrize("nested", [False, True])
def test_legacy_rows_cannot_claim_a_canonical_identity(tmp_path, key, nested):
    path = tmp_path / "mixed.json"
    bundle = {"schema_version": "1.3.0", "format": "healthzip.training.bundle"}
    rows = [{"fingerprint": "synthetic", key: "foreign"}]
    if nested:
        bundle["legacy_sessions"] = [{"session": {"name": "legacy"}, "sets": rows}]
    else:
        bundle["legacy_unassigned_sets"] = rows
    path.write_text(json.dumps(bundle))
    with closing(Repository(tmp_path / "dst.db")) as dst:
        with pytest.raises(TrainingError, match="旧格式"):
            import_training(dst, path)
        assert not dst.count("strength_session") and not dst.count("strength_set")


@pytest.mark.parametrize("collision", ["set", "session", "moved"])
def test_legacy_fingerprint_never_reassigns_or_silently_replaces_a_record(tmp_path, collision):
    session = {"fingerprint": "same-session", "session_date": "2026-11-01", "name": "合成"}
    row = {"fingerprint": "same-set", "exercise_name": "卧推", "reps": 8}
    entry = {"session": session, "sets": [row]}
    bundle = {"schema_version": "1.3.0", "format": "healthzip.training.bundle",
              "legacy_sessions": [entry]}
    with closing(Repository(tmp_path / "dst.db")) as dst:
        def send(name):
            path = tmp_path / f"{name}.json"
            path.write_text(json.dumps(bundle))
            return import_training(dst, path, source_name=name)

        assert send("original")["new"] == 1
        assert send("copy")["duplicate"] == 1
        if collision == "set":
            row["reps"] = 12
        elif collision == "moved":
            session["fingerprint"] = "new-session"
        else:
            session["name"] = "另一场"
        entry["sets"].insert(0, {"fingerprint": "must-roll-back", "reps": 5})
        result = send("renamed")
        assert result["invalid"] == 1 and result["new"] == result["duplicate"] == 0, result
        assert dst.count("strength_session") == dst.count("strength_set") == 1
        assert dst.one("SELECT reps FROM strength_set")[0] == 8
        assert dst.one("SELECT name FROM strength_session")[0] == "合成"
        assert dst.one("SELECT COUNT(*) FROM training_import_record")[0] == 1


def test_multiple_pre_upgrade_labels_require_one_explicit_decision(sync):
    src, _, target, sid, ids, send = sync
    uid = src.add_set(ids[1], {"completion_state": "completed", "reps": 10})["set_uuid"]
    assert send(src)["new"] == 1
    # Recreate two historical transport-scoped receipts before the upgrade.
    target.conn.execute(
        "UPDATE training_import_record SET raw_json=json_remove(raw_json,'$.sync.unified') "
        "WHERE source_uuid=?", (uid,),
    )
    target.conn.execute(
        "INSERT INTO training_import_record SELECT 'other-label',source_uuid,source_revision,"
        "'different',local_uuid,local_revision,raw_json,imported_at FROM training_import_record "
        "WHERE source_uuid=?", (uid,),
    )
    target.conn.commit()
    src.edit_set(uid, {"reps": 6}, base_revision=1)
    assert send(src, "csv", "old")["conflicted"] == 1
    assert send(src, "json", "other-label")["conflicted"] == 1
    assert target.get_set(uid)["reps"] == 10
    (decision,) = target.list_conflicts()
    target.resolve_conflict(decision["id"], choice="apply_proposed")
    assert target.get_set(uid)["reps"] == 6
    src.edit_set(uid, {"reps": 5}, base_revision=2)
    assert send(src)["updated"] == 1
    assert target.get_set(uid)["reps"] == 5
    assert target.conn.execute(
        "SELECT count(*) FROM training_import_record WHERE source_uuid=?", (uid,),
    ).fetchone()[0] == 3


def test_replacement_chain_keeps_old_actuals_and_skips_old_pending_slots(sync, tmp_path):
    src, _, target, sid, ids, send = sync
    old = src.add_set(ids[0], {"completion_state": "completed", "reps": 8})["set_uuid"]
    draft = src.add_set(ids[0])["set_uuid"]
    assert send(src)["new"] == 2
    b = src.replace_exercise(ids[0], PRESS, {}, reason="乙", base_revision=1)
    c = src.replace_exercise(b["id"], PRESS, {}, reason="丙", base_revision=1)
    src.add_set(c["id"], {"completion_state": "completed", "reps": 7, "pain_flag": True})
    src.end_session(sid)
    result = send(src, "csv")
    assert result["new"] == 1 and result["updated"] == 1 and not result["invalid"], result
    assert target.get_set(old)["reps"] == 8
    assert target.get_set(draft)["completion_state"] == "skipped"
    assert target.get_session_exercise(ids[0])["replaced_by_instance_id"] == b["id"]
    assert target.get_session_exercise(b["id"])["replaced_by_instance_id"] == c["id"]
    assert target.get_session_exercise(c["id"])["sets"][0]["pain_flag"] == 1
    with closing(Repository(tmp_path / "fresh.db")) as fresh:
        result = import_training(fresh, export_training(src.repo, tmp_path / "all.json"))
        assert result["new"] == 3 and not result["invalid"], result
        assert TrainingService(fresh).get_set(old)["reps"] == 8


def test_review_binds_unknown_reorder_to_the_proposed_set_edits(sync, tmp_path):
    src, _, target, sid, ids, send = sync
    uid = src.add_set(ids[0], {"completion_state": "completed", "reps": 10})["set_uuid"]
    assert send(src)["new"] == 1
    src.edit_set(uid, {"reps": 6, "pain_flag": True}, base_revision=1)
    src.reorder_exercises(sid, ids[::-1], base_revision=1)
    path = export_training(src.repo, tmp_path / "old.json")
    data = json.loads(path.read_text())
    data.pop("source_events")
    path.write_text(json.dumps(data))
    assert import_training(target.repo, path)["conflicted"] == 1
    assert target.get_set(uid)["reps"] == 10
    (decision,) = target.list_conflicts()
    target.resolve_conflict(decision["id"], choice="apply_proposed")
    assert target.get_set(uid)["reps"] == 6
    assert target.get_set(uid)["pain_flag"]
    assert [i["id"] for i in target.get_session(sid)["exercises"]] == ids[::-1]


@pytest.mark.parametrize("fmt", ["csv", "json"])
def test_complete_draft_condition_transition_precedes_actuals(sync, fmt):
    src, _, target, _, ids, send = sync
    a, b = [src.add_set(ids[1])["set_uuid"] for _ in range(2)]
    assert send(src)["new"] == 2
    updated = src.update_condition(
        ids[1], {"settings_confirmed": True, "settings": {"bench_angle": 30}}, base_revision=1,
    )
    src.edit_set(a, {"completion_state": "completed", "reps": 8}, base_revision=2)
    outcome = send(src, fmt)
    assert not outcome["conflicted"] and not outcome["invalid"], outcome
    assert target.get_set(a)["reps"] == 8
    assert target.get_set(b)["completion_state"] == "draft"
    assert target.get_set(a)["condition"] == target.get_set(b)["condition"] == updated["condition"]
    assert send(src, "csv")["duplicate"] == 2


def test_changed_tombstone_and_reorder_wait_for_one_decision(sync):
    src, _, target, sid, ids, send = sync
    uid = src.add_set(ids[0], {"completion_state": "completed", "reps": 8})["set_uuid"]
    assert send(src)["new"] == 1
    src.edit_set(uid, {"reps": 9, "pain_flag": True}, base_revision=1)
    src.delete_set(uid, base_revision=2)
    src.reorder_exercises(sid, ids[::-1], base_revision=1)
    for fmt in ("csv", "json"):
        result = send(src, fmt)
        assert result["conflicted"] == 1 and result["deleted"] == 0
        assert [i["id"] for i in target.get_session(sid)["exercises"]] == ids
        assert target.get_set(uid)["reps"] == 8 and not target.get_set(uid)["deleted_at"]
    (decision,) = target.list_conflicts()
    assert decision["entity_type"] == "session"
    target.resolve_conflict(decision["id"], choice="apply_proposed")
    assert [i["id"] for i in target.get_session(sid)["exercises"]] == ids[::-1]
    assert target.get_set(uid)["reps"] == 9 and target.get_set(uid)["deleted_at"]
