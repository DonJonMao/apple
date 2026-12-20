"""One desktop, two offline forks and a clean receiving database, all synthetic."""

import csv
import io
import json
from contextlib import ExitStack, closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.exchange import export_training, import_training, preview_import

PRESS = "psa.ex.smith_incline_press"
TOTAL = {"load_basis": "external_total_kg", "load_basis_confirmed": True}
ACTUAL = {"completion_state": "completed", "load_value": "60.00", "load_unit": "kg", "reps": 8}


@pytest.fixture(params=["csv", "json"])
def world(tmp_path, request):
    with ExitStack() as stack:
        a, b, c = [
            TrainingService(stack.enter_context(closing(Repository(tmp_path / f"{name}.db"))))
            for name in "abc"
        ]
        a.start_session("合成", session_id="session")
        a.add_exercise("session", PRESS, TOTAL, session_exercise_id="press")
        a.add_set("press", ACTUAL, set_id="set")

        def file(device, name="copy", **options):
            return export_training(device.repo, tmp_path / f"{name}.{request.param}", **options)

        assert import_training(b.repo, file(a, "original"))["new"] == 1
        yield a, b, c, file


def _reps(svc):
    return sorted(r["reps"] for r in svc.history_as_of(cutoff_time="2099-01-01T00:00:00Z"))


@pytest.mark.parametrize("delete", [False, True])
def test_unsettled_branch_never_relayed_as_fact(world, delete):
    a, b, c, file = world
    assert import_training(c.repo, file(b))["new"] == 1
    a.edit_set("set", {"reps": 9}, base_revision=1)
    if delete:
        b.delete_set("set", base_revision=1)
    else:
        b.edit_set("set", {"reps": 5}, base_revision=1)
    assert import_training(b.repo, file(a))["conflicted"] == 1
    with pytest.raises(TrainingError, match="冲突"):
        file(b, session_ids=["session"])
    with pytest.raises(TrainingError, match="冲突"):
        b.export_session("session")
    other = b.start_session("独立训练")
    summary = {}
    partial = file(b, "partial", summary=summary)
    assert summary["blocked"][0]["session_uuid"] == "session"
    assert summary["exported"] == [other["session_uuid"]]
    assert preview_import(partial)["blocked"] == summary["blocked"]
    assert not import_training(c.repo, partial)["invalid"]
    assert _reps(c) == [8]
    (conflict,) = b.list_conflicts()
    b.resolve_conflict(conflict["id"], choice="apply_proposed")
    assert _reps(b) == [9]
    for attempt in range(2):
        result = import_training(c.repo, file(b, f"renamed{attempt}"))
        assert not result["conflicted"] and not result["invalid"], result
        assert _reps(c) == [9]
    assert not import_training(c.repo, partial)["invalid"]
    assert _reps(c) == [9]


@pytest.mark.parametrize("restore", [False, True])
def test_conditions_travel_with_set_through_replacement_and_undo(world, restore):
    a, _, c, file = world
    deletion = a.delete_set("set", base_revision=1)
    replacement = a.replace_exercise(
        "press", PRESS, {**TOTAL, "load_basis": "plates_per_side_kg"},
        base_revision=1, reason="改用单边",
    )
    a.add_set(replacement["id"], {**ACTUAL, "load_value": 20}, set_id="new")
    if restore:
        a.undo_event(deletion["event_id"], base_revision=2)
    output = file(a)
    assert preview_import(output)["load_bases"] == ["external_total_kg", "plates_per_side_kg"]
    result = import_training(c.repo, output)
    assert result["new"] == 2 and not result["invalid"], result
    for svc in (a, c):
        for uid, parent, value, basis in (
            ("set", "press", "60.00", "external_total_kg"),
            ("new", replacement["id"], "20", "plates_per_side_kg"),
        ):
            row = svc.get_set(uid)
            assert (row["session_exercise_id"], row["load_value"], row["load_basis"]) == (parent, value, basis)
            assert row["condition"]["load_basis"] == basis and row["load_unit"] == "kg"
            assert bool(row["deleted_at"]) == (uid == "set" and not restore)
        assert _reps(svc) == [8] * (1 + restore)


def test_restore_new_group_without_intermediate_file(world):
    a, b, c, file = world
    deletion = a.delete_session("session", base_revision=1, expected_children=a.get_session("session")["child_digest"])
    old = file(a, "removed")
    assert import_training(b.repo, old)["sessions_deleted"] == 1
    assert _reps(b) == []
    a.undo_event(deletion["event_id"], base_revision=2)
    a.add_set("press", {**ACTUAL, "reps": 7})
    latest = file(a)
    for svc in b, c:
        accepted = import_training(svc.repo, latest)
        assert not accepted["invalid"] and not accepted["conflicted"], accepted
        assert _reps(svc) == [7, 8] and svc.count_sessions() == 1
        assert not import_training(svc.repo, old)["sessions_deleted"]
        assert _reps(svc) == [7, 8] and not svc.list_conflicts()
        assert import_training(svc.repo, latest)["duplicate"] == 2


@pytest.mark.parametrize("choice,expected", [
    ("apply_proposed", [8, 9]), ("keep_current", [5, 8]), ("keep_both", [5, 8, 9]),
])
def test_replacement_resolution_is_a_graph_decision(world, choice, expected):
    a, b, c, file = world
    for service, name, reps in (
        (a, "psa.ex.barbell_bench_press", 9),
        (b, "psa.ex.dumbbell_incline_press", 5),
    ):
        successor = service.replace_exercise("press", name, TOTAL, base_revision=1, reason="器械")
        service.add_set(successor["id"], {**ACTUAL, "reps": reps}, set_id=name)
    proposal = file(a)
    assert import_training(b.repo, proposal)["conflicted"] == 1
    (conflict,) = b.list_conflicts()
    branches = conflict["proposed"]["source_structure"]["branch_review"]
    assert [r["reps"] for r in branches["retire"]] == [5]
    assert [r["reps"] for r in branches["incoming"]] == [9]
    assert [r["reps"] for r in branches["keep"]] == [8]
    b.resolve_conflict(conflict["id"], choice=choice)
    assert not import_training(b.repo, proposal)["conflicted"]
    b.add_exercise("session", PRESS, TOTAL)
    ids = [i["id"] for i in b.get_session("session")["exercises"] if not i["deleted_at"]]
    b.reorder_exercises("session", ids[::-1], base_revision=b.get_session("session")["revision"])
    result = import_training(c.repo, file(b, "received"))
    assert not result["invalid"] and not result["conflicted"], result
    for service in b, c:
        assert _reps(service) == expected
        assert service.get_session("session")["completed_sets"] == len(expected)
        moves = [i for i in service.get_session("session")["exercises"] if not i["deleted_at"]]
        assert len(set(x["position"] for x in moves)) == len(moves)
        assert {x["id"] for x in moves if x["replaced_from_exercise_id"]} == {
            x["replaced_by_instance_id"] for x in moves if x["replaced_by_instance_id"]
        }
    if choice == "apply_proposed":
        assert b.get_set("psa.ex.dumbbell_incline_press")["deleted_at"]


def test_preview_binds_the_input_and_target_read_set(world):
    a, b, c, file = world
    a.edit_set("set", {"reps": 12}, base_revision=1)
    path = file(a)
    preview = preview_import(path, repo=b.repo)
    assert preview["plan"][0]["session_uuid"] == "session"
    with pytest.raises(TrainingError, match="重新预览"):
        import_training(c.repo, path, preview=preview)
    assert c.count_sessions() == 0
    pending = b.edit_set("set", {"reps": 4}, base_revision=0)
    with pytest.raises(TrainingError, match="重新预览"):
        import_training(b.repo, path, preview=preview)
    b.resolve_conflict(pending["conflict_id"], choice="keep_current")
    assert _reps(b) == [8]
    result = import_training(b.repo, path, preview=preview_import(path, repo=b.repo))
    assert result["updated"] == 1 and _reps(b) == [12]


def test_missing_complete_row_does_not_import_an_incomplete_session(world):
    a, _, c, file = world
    a.add_set("press", {**ACTUAL, "reps": 5})
    path = file(a)
    if path.suffix == ".json":
        data = json.loads(path.read_bytes())
        data["sessions"][0]["exercises"][0]["sets"].pop()
        path.write_text(json.dumps(data))
    else:
        path.write_bytes(b"".join(path.read_bytes().splitlines(keepends=True)[:-1]))
    with pytest.raises(TrainingError):
        preview_import(path)
    result = import_training(c.repo, path)
    assert result["invalid"] and not result["new"]
    assert c.count_sessions() == 0
    assert import_training(c.repo, file(a))["new"] == 2
    assert _reps(c) == [5, 8]


def test_csv_shape_and_tail_preserve_unknowns_and_restrictions(tmp_path):
    with closing(Repository(tmp_path / "a.db")) as source, closing(Repository(tmp_path / "c.db")) as destination:
        a = TrainingService(source)
        sid = a.start_session()["id"]
        move = a.add_exercise(sid, PRESS, TOTAL)
        actual = {**ACTUAL, "quality_status": "technique_limited", "pain_flag": True, "notes": "谨慎",
                  "quality_note": "技术受限", "rir": None}
        uid = a.add_set(move["id"], actual)["set_uuid"]
        path = export_training(source, tmp_path / "record.csv")
        raw = path.read_bytes()
        header, body = raw.split(b"\r\n", 1)
        for fragment in (
            raw[:raw.rindex(b",1,")], raw[:-2], header + b",notes\r\n" + body,
            header + b",other\r\n" + body, header.replace(b",pain_flag", b"") + b"\r\n" + body,
        ):
            path.write_bytes(fragment)
            with pytest.raises(TrainingError):
                preview_import(path)
            with pytest.raises(TrainingError):
                import_training(destination, path)
            assert not destination.count("strength_set")
        # Well formed CSV can still contain missing data.
        rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
        rows[0]["pain_flag"] = ""
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        assert import_training(destination, path)["invalid"] == 1
        path.write_bytes(raw)
        assert import_training(destination, path)["new"] == 1
        assert import_training(destination, path)["duplicate"] == 1
        local = TrainingService(destination).get_set(uid)
        for key in actual:
            assert local[key] == actual[key], (key, local[key], actual[key])


def test_a_changed_file_or_sidecar_cannot_satisfy_previous_preview(tmp_path):
    with closing(Repository(tmp_path / "a.db")) as source, closing(Repository(tmp_path / "c.db")) as target:
        raw = tmp_path / "raw.csv"
        raw.write_text("date,exercise_name,weight,reps\n2026-11-22,合成,60,9\n")
        assert import_training(source, raw)["inserted"] == 1
        path = export_training(source, tmp_path / "export.csv")
        review = preview_import(path, repo=target)
        assert review["legacy_unassigned_sets"] == 1
        sidecar = tmp_path / "export.csv.legacy.json"
        original = sidecar.read_bytes()
        sidecar.rename(tmp_path / "moved.json")
        with pytest.raises(TrainingError, match="旁件"):
            import_training(target, path, preview=review)
        sidecar.write_bytes(original.replace(b"60", b"30"))
        with pytest.raises(TrainingError, match="旁件"):
            preview_import(path)
        assert target.count("strength_set") == 0
        sidecar.write_bytes(original)
        assert import_training(target, path, preview=review)["new"] == 1
        assert import_training(target, sidecar)["duplicate"] == 1


def test_interrupted_delivery_of_restore_and_new_group_is_atomic(world):
    import subprocess
    import sys

    a, b, _, file = world
    deletion = a.delete_session("session", base_revision=1, expected_children=a.get_session("session")["child_digest"])
    assert import_training(b.repo, file(a))["sessions_deleted"] == 1
    a.undo_event(deletion["event_id"], base_revision=2)
    a.add_set("press", {**ACTUAL, "reps": 7}, set_id="other")
    latest = file(a)
    script = """
import os, sys
from healthzip.db.repository import Repository
from healthzip.training.exchange import import_training
repo = Repository(sys.argv[1])
def abort(sql):
    if sql.startswith("INSERT INTO strength_set("):
        os._exit(78)
repo.conn.set_trace_callback(abort)
import_training(repo, sys.argv[2])
"""
    marker = list(map(tuple, b.conn.execute("SELECT * FROM training_import_record ORDER BY source_uuid")))
    child = subprocess.run([sys.executable, "-c", script, b.repo.path, latest], timeout=30)
    assert child.returncode == 78
    assert not b.count_sessions() and not _reps(b)
    assert marker == list(map(tuple, b.conn.execute("SELECT * FROM training_import_record ORDER BY source_uuid")))
    assert not import_training(b.repo, latest)["invalid"]
    assert _reps(b) == [7, 8]


def test_legacy_disputed_or_mixed_session_requires_real_evidence(world, tmp_path):
    a, _, c, file = world
    if file(a).suffix == ".json":
        a.add_exercise("session", PRESS, {**TOTAL, "load_basis": "plates_per_side_kg"},
                       session_exercise_id="second")
        a.add_set("second", {**ACTUAL, "load_value": "20"}, set_id="new")
        data = json.loads(file(a).read_text())
        session = data["sessions"][0]
        original, later = session["exercises"]
        # Model the 1.3 failure without writing invalid facts to a database.
        later["sets"].extend(original["sets"])
        later["sets"][-1]["session_exercise_id"] = "second"
        session["exercises"] = [later]
        old = tmp_path / "legacy.json"
        legacy = {"schema_version": "1.3.0", "format": "healthzip.training.bundle", "sessions": [session]}
        old.write_text(json.dumps(legacy))
        assert import_training(c.repo, old)["invalid"] == 1
        receipt = preview_import(old, repo=c.repo)
        fixes = receipt["plan"][0]["condition_recovery"]
        assert len(fixes) == 1 and fixes[0]["set_uuid"] == "set"
        assert import_training(c.repo, old, preview=receipt)["new"] == 2
        assert c.get_set("set")["load_basis"] == "external_total_kg"
        assert c.get_set("new")["load_basis"] == "plates_per_side_kg"
        assert c.get_set("set")["session_exercise_id"] != c.get_set("new")["session_exercise_id"]
    else:
        path = file(a)
        with path.open(encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        old = tmp_path / "legacy.csv"
        row = rows[0]
        row["schema_version"] = "1.3.0"
        for field in ("condition_json", "set_meta_json", "manifest_json"):
            del row[field]
        move = json.loads(row["instance_json"])
        move["condition"]["load_basis"] = "plates_per_side_kg"
        row["instance_json"] = json.dumps(move)
        with old.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(row))
            writer.writeheader()
            writer.writerow(row)
        assert import_training(c.repo, old)["invalid"] == 1
        assert not c.count_sessions()


def test_two_sessions_isolate_the_damaged_member(world):
    a, _, c, file = world
    a.start_session(session_id="other")
    path = file(a)
    if path.suffix == ".json":
        raw = json.loads(path.read_text())
        session = next(x for x in raw["sessions"] if x["session_uuid"] == "session")
        session["exercises"][0]["sets"][0].pop("pain_flag")
        path.write_text(json.dumps(raw))
    else:
        with path.open(encoding="utf-8-sig") as stream:
            rows = list(csv.DictReader(stream))
        next(row for row in rows if row["set_uuid"])["reps"] = "4"
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    result = import_training(c.repo, path)
    assert result["invalid"] == 1 and not result["new"]
    assert [s["session_uuid"] for s in c.list_sessions()] == ["other"]
    assert import_training(c.repo, file(a))["new"] == 1
    assert _reps(c) == [8]


@pytest.mark.parametrize("basis,extra", [
    ("per_dumbbell_kg", {"implement_count": 1}),
    ("per_dumbbell_kg", {"implement_count": 2}),
    ("plates_per_side_kg", {"effective_bar_mass_kg": 18, "symmetric_loading": True}),
    ("unknown", {}),
])
def test_original_unit_and_unknowns_are_preserved(world, basis, extra):
    a, _, c, file = world
    conditions = {"load_basis": basis, "load_basis_confirmed": basis != "unknown", **extra}
    move = a.add_exercise("session", PRESS, conditions)
    actual = {**ACTUAL, "load_unit": "lb", "load_value": "45.00", "notes": "", "rir": None,
              "pain_flag": False}
    row = a.add_set(move["id"], actual)
    result = import_training(c.repo, file(a))
    assert result["new"] == 2 and not result["invalid"], result
    received = c.get_set(row["set_uuid"])
    assert row["condition"] == received["condition"]
    assert {k: received[k] for k in actual} == actual
    assert received["load_basis"] == basis


def test_export_never_clobbers_the_database_or_journal(world):
    from healthzip.db.workspace import WorkspaceError

    a, _, _, _ = world
    for suffix in ("", "-wal", "-shm", "-journal"):
        with pytest.raises(WorkspaceError):
            export_training(a.repo, str(a.repo.path) + suffix, format="json")
    assert _reps(a) == [8]


def test_deletion_proof_omits_prior_private_notes(world):
    a, _, c, file = world
    a.edit_set("set", {"notes": "private-revision"}, base_revision=1)
    a.edit_set("set", {"notes": "visible"}, base_revision=2)
    a.delete_set("set", base_revision=3)
    output = file(a)
    assert b"private-revision" not in output.read_bytes()
    assert import_training(c.repo, output)["deleted"] == 1
    assert not _reps(c)

def test_window_shift_and_actual_time_are_one_candidate(world):
    source, target, _, file = world
    left = "2026-11-30T23:54:00+08:00"
    old = "2026-11-30T23:59:00+08:00"
    right = "2026-12-01T00:04:00+08:00"
    uid = source.start_session(started_at=left)["session_uuid"]
    move = source.add_exercise(uid, PRESS, TOTAL)
    row = source.add_set(move["id"], {**ACTUAL, "ended_at": old})
    source.end_session(uid, ended_at=old)
    assert import_training(target.repo, file(source))["new"] == 1
    source.update_session(uid, {"ended_at": right}, base_revision=2)
    source.edit_set(row["set_uuid"], {"ended_at": right}, base_revision=1)
    source.update_session(uid, {"started_at": "2026-12-01T00:00:00+08:00"}, base_revision=3)
    receipt = import_training(target.repo, file(source))
    assert receipt["updated"] == 1 and not receipt["invalid"], receipt
    assert target.get_set(row["set_uuid"])["ended_at"] == right
    assert target.get_session(uid)["session_date"] == "2026-12-01"
    assert import_training(target.repo, file(source))["duplicate"] == 2


def test_dependent_edits_do_not_partially_commit_when_one_group_forks(world):
    a, b, _, file = world
    a.add_set("press", {**ACTUAL, "reps": 10}, set_id="extra")
    assert import_training(b.repo, file(a))["new"] == 1
    b.edit_set("extra", {"reps": 11}, base_revision=1)
    a.edit_set("extra", {"reps": 12}, base_revision=1)
    a.edit_set("set", {"reps": 9}, base_revision=1)
    receipt = import_training(b.repo, file(a))
    assert receipt["conflicted"] and not receipt["updated"], receipt
    assert _reps(b) == [8, 11]
    (decision,) = b.list_conflicts()
    assert decision["entity_type"] == "session"
    b.resolve_conflict(decision["id"], choice="apply_proposed")
    assert _reps(b) == [9, 12]
    assert import_training(b.repo, file(a))["duplicate"] == 2


def test_wire_representation_and_prior_file_survive_failed_staging(world, monkeypatch):
    from healthzip.training import exchange_codec

    a, _, c, file = world
    path = file(a)
    original = path.read_bytes()
    path.write_bytes(original + b"\n")
    with pytest.raises(TrainingError):
        preview_import(path)
    assert import_training(c.repo, path)["invalid"] == 1
    assert not c.count_sessions()
    path.write_bytes(original)
    a.edit_set("set", {"reps": 9}, base_revision=1)

    def fail_write(path, encoded):
        path.write_bytes(encoded[:len(encoded) // 2])
        raise OSError("synthetic disk quota")

    with monkeypatch.context() as patch:
        patch.setattr(exchange_codec, "_write", fail_write)
        with pytest.raises(OSError, match="synthetic disk quota"):
            file(a)
    assert path.read_bytes() == original
    assert import_training(c.repo, path)["new"] == 1
    assert _reps(c) == [8]
    assert import_training(c.repo, file(a))["updated"] == 1
    assert _reps(c) == [9]


def test_previously_disputed_legacy_package_cannot_override_a_resolution(world, tmp_path):
    a, b, c, file = world
    assert import_training(c.repo, file(b))["new"] == 1
    a.edit_set("set", {"reps": 9}, base_revision=1)
    b.edit_set("set", {"reps": 5}, base_revision=1)
    assert import_training(b.repo, file(a))["conflicted"] == 1
    pending = tmp_path / "disputed.json"
    pending.write_text(json.dumps({
        "schema_version": "1.3.0",
        "format": "healthzip.training.bundle",
        "sessions": [b.get_session("session")],
        "source_events": b.audit_events(),
    }))
    with pytest.raises(TrainingError, match="冲突"):
        preview_import(pending)
    (decision,) = b.list_conflicts()
    b.resolve_conflict(decision["id"], choice="apply_proposed")
    assert import_training(c.repo, file(b))["updated"] == 1
    assert import_training(c.repo, pending)["invalid"] == 1
    assert _reps(c) == [9] and not c.list_conflicts()
