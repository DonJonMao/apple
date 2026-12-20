"""Run with python -m tests.reliability.condition_upgrade OUT OLD14_ROOT OLD15_ROOT.

Create every legacy file using that release's Python modules in a separate
process. Work only on copies of those synthetic originals.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from healthzip.db.backup import backup_database
from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.exchange import export_training, import_training, preview_import

PRESS = "psa.ex.smith_incline_press"
TOTAL = {"load_basis": "external_total_kg", "load_basis_confirmed": True, "side": "bilateral",
         "rom_protocol": "consistent", "repetition_semantics": "full_repetitions",
         "equipment_instance_id": "smith", "settings_confirmed": True, "settings": {"rack": 3}}
SIDE = {**TOTAL, "load_basis": "plates_per_side_kg"}
ACTUAL = {"load_value": "60.00", "load_unit": "kg", "reps": 8, "completion_state": "completed"}
CUTOFF = "2099-01-01T00:00:00+00:00"


def emit(**data):
    print(json.dumps(data, ensure_ascii=False), flush=True)


def legacy(folder, revision):
    def send(repo, label):
        for fmt in ("json", "csv"):
            export_training(repo, folder / f"{label}.{fmt}")

    with closing(Repository(folder / "old.db")) as db:
        assert int(db.one("SELECT value FROM schema_meta WHERE key='repository_migration_revision'")[0]) == revision
        emit(revision=revision, source=str(sys.modules[Repository.__module__].__file__))
        svc = TrainingService(db)
        svc.create_equipment("合成", "smith", equipment_id="smith")
        svc.start_session(session_id="session")
        svc.add_exercise("session", PRESS, TOTAL, session_exercise_id="press")
        svc.add_set("press", ACTUAL, set_id="original")
        send(db, "clean")
        with closing(Repository(folder / "fork.db")) as fork, closing(Repository(folder / "other.db")) as other:
            for peer in (fork, other):
                assert import_training(peer, folder / "clean.json")["new"] == 1
            send(fork, "second")
            TrainingService(fork).edit_set("original", {"reps": 5}, base_revision=1)
            TrainingService(other).edit_set("original", {"reps": 9}, base_revision=1)
            send(other, "proposal")
            assert import_training(fork, folder / "proposal.json")["conflicted"] == 1
            send(fork, "pending")
        svc.delete_set("original", base_revision=1, event_id="remove")
        svc.update_condition("press", SIDE, base_revision=1)
        svc.add_set("press", {**ACTUAL, "load_value": "20", "reps": 9}, set_id="added",
                    **({"expected_exercise_revision": 2} if revision >= 15 else {}))
        for label in ("deleted", "restored"):
            if label == "restored":
                svc.undo_event("remove", base_revision=2)
            send(db, label)
            backup_database(db, folder / (label + ".db"))


def app(path, section):
    from streamlit.testing.v1 import AppTest

    tested = AppTest.from_string(f"""
from contextlib import closing
from healthzip.ui import training_page
from healthzip.db.repository import Repository
from healthzip.training import TrainingService
with closing(Repository({str(path)!r})) as repo:
    svc = TrainingService(repo)
    training_page.{section}(svc)
""", default_timeout=40).run()
    assert not tested.exception
    return tested


def facts(svc, deleted):
    expected = {"original": ("60.00", "external_total_kg", 8, deleted),
                "added": ("20", "plates_per_side_kg", 9, False)}
    actual = svc.history_as_of(cutoff_time=CUTOFF, include_deleted=True)
    observed = {r["set_uuid"]: (r["load_value"], r["load_basis"], r["reps"], bool(r["deleted_at"]))
                for r in actual}
    assert len(actual) == 2 and expected == observed
    assert not any(r["conflicted"] for r in actual)
    assert len({r["session_exercise_id"] for r in actual}) == 2
    for r in actual:
        parent = svc.get_session_exercise(r["session_exercise_id"])
        assert parent["condition"] == r["condition"]
    return observed


def old_files(folder, label):
    path = folder / (label + "-destination.db")
    legacy = folder / (label + ".json")
    csv = legacy.with_suffix(".csv")
    with closing(Repository(path)) as db:
        result = import_training(db, csv, preview=preview_import(csv, repo=db), verified_legacy_source=True)
        assert result["invalid"] and not db.count("strength_set")
        emit(file=csv.name, rejected=result["errors"])
        assert import_training(db, legacy)["invalid"] and not db.count("strength_set")
    view = app(path, "_exchange")
    view.text_input(key="training_import_path").input(str(legacy))
    view.button(key="training_import_preview").click().run()
    preview = view.session_state["training_import_preview_result"]["preview"]
    fix, = preview["plan"][0]["condition_recovery"]
    assert fix["set_uuid"] == "original"
    view.button(key="training_import_apply").click().run()
    assert not view.exception and not view.error
    with closing(Repository(path)) as db:
        emit(file=legacy.name, approved_in_ui=facts(TrainingService(db), label == "deleted"))
        assert import_training(db, legacy, preview=preview_import(legacy, repo=db))["duplicate"] == 2


def migrated(folder, label):
    from healthzip.training.exchange import condition_review, repair_condition_owners

    path = folder / (label + "-upgraded.db")
    backup_database(folder / (label + ".db"), path)
    deleted = label == "deleted"
    with closing(Repository(path)) as db:
        svc = TrainingService(db)
        prior = svc.get_set("original")
        assert bool(prior["deleted_at"]) == deleted
        try:
            export_training(db, folder / "blocked.json")
        except TrainingError:
            pass
        else:
            raise AssertionError("mismatch exported without review")
        svc.start_session(session_id="next")
        svc.add_exercise("next", PRESS, TOTAL, session_exercise_id="probe")
        assert svc.last_values("probe")["status"] == "insufficient"
        before = datetime.now(timezone.utc).isoformat()
        old = svc.history_as_of(cutoff_time=before, include_deleted=True)
        assert [r["set_uuid"] for r in old if r["conflicted"]] == ["original"]
        review = condition_review(svc, svc.get_session("session"))
        with closing(Repository(path)) as writer:
            TrainingService(writer).edit_set("added", {"notes": "核对"}, base_revision=1)
        try:
            repair_condition_owners(svc, review)
        except TrainingError:
            pass
        else:
            raise AssertionError("stale preview applied")
        assert svc.get_set("original") == prior
        review = condition_review(svc, svc.get_session("session"))
    view = app(path, "_history")
    view.selectbox(key="training_history_session").select(prior["session_id"]).run()
    assert any("原组口径" in alert.value for alert in view.warning)
    next(b for b in view.button if b.label == "按原组口径分开定位").click().run()
    assert not view.exception and not view.error
    with closing(Repository(path)) as db:
        svc = TrainingService(db)
        result = repair_condition_owners(svc, review)
        assert result["replayed"]
        current = svc.get_set("original")
        assert current["id"] == prior["id"] and current["revision"] == prior["revision"] + 1
        assert current["condition"] == prior["condition"] and current["deleted_at"] == prior["deleted_at"]
        assert svc.history_as_of(cutoff_time=before, include_deleted=True) == old
        emit(upgrade=label, repaired=facts(svc, deleted), changed=result["effects"])
        for ext in ("json", "csv"):
            transfer = export_training(db, folder / f"{label}-new.{ext}", session_ids=["session"])
            with closing(Repository(folder / f"{label}-received-{ext}.db")) as dest:
                receipt = import_training(dest, transfer)
                assert receipt["new"] == 2 and not receipt["invalid"], receipt
                emit(transfer=transfer.name, received=facts(TrainingService(dest), deleted))
    if deleted:
        view.button(key="undo_remove").click().run()
        assert not view.exception and not view.error, [x.value for x in view.error]
    with closing(Repository(path)) as db:
        svc = TrainingService(db)
        assert svc.last_values("probe")["source_set_id"] == "original"
        emit(reopened=label, final=facts(svc, False))


def relay(folder, ext):
    path = folder / f"branch-{ext}.db"
    backup_database(folder / "fork.db", path)
    with closing(Repository(path)) as fork, closing(Repository(folder / f"third-{ext}.db")) as third:
        clean = folder / f"second.{ext}"
        if ext == "csv":
            review = preview_import(clean, repo=third)
            assert review["requires_legacy_review"]
            assert import_training(third, clean, preview=review)["invalid"]
            receipt = import_training(third, clean, preview=review, verified_legacy_source=True)
        else:
            receipt = import_training(third, clean)
        if ext == "csv" and folder.name == "14":
            # Revision 14 kept superseded hashes only, never the original
            # condition or the head. Use the old matching JSON as evidence.
            assert receipt["invalid"] and not third.count("strength_set")
            emit(unproven_csv=receipt["errors"], resumed_with="second.json")
            receipt = import_training(third, folder / "second.json")
        assert receipt["new"] == 1, receipt
        third_svc = TrainingService(third)
        pending = folder / f"renamed.{ext}"
        shutil.copyfile(folder / f"pending.{ext}", pending)
        for name in ("legacy", "second-name"):
            receipt = import_training(third, pending, source_name=name)
            assert receipt["invalid"] and third_svc.get_set("original")["reps"] == 8
            assert not third_svc.list_conflicts()
        if ext == "csv":
            review = preview_import(pending, repo=third)
            assert review["requires_legacy_review"] and import_training(third, pending, preview=review)["invalid"]
            assert third_svc.get_set("original")["reps"] == 8
            view = app(third.path, "_exchange")
            view.text_input(key="training_import_path").input(str(pending))
            view.button(key="training_import_preview").click().run()
            assert view.button(key="training_import_apply").disabled
            emit(pending_without_evidence="blocked", verified_reps=third_svc.get_set("original")["reps"])
        svc = TrainingService(fork)
        conflict, = svc.list_conflicts()
        svc.resolve_conflict(conflict["id"], choice="apply_proposed")
        assert svc.get_set("original")["reps"] == 9
        approved = export_training(fork, folder / f"approved.{ext}")
        receipt = import_training(third, approved)
        assert not receipt["invalid"] and not receipt["conflicted"], receipt
        assert third_svc.get_set("original")["reps"] == 9
        assert import_training(third, pending)["invalid"]
        assert import_training(third, approved, source_name="renamed")["duplicate"] == 1
        assert third_svc.get_set("original")["reps"] == 9 and not third_svc.list_conflicts()
        emit(relay=ext, prior=8, rejected=5, approved=9, renamed_replay="unchanged")


def run(root, source, revision):
    folder = root / str(revision)
    folder.mkdir()
    environment = dict(os.environ, PYTHONPATH=os.pathsep.join([str(source / "src"), str(source)]))
    subprocess.run([sys.executable, str(Path(__file__).resolve()), "legacy", str(folder), str(revision)],
                   check=True, env=environment, cwd=folder)
    for ext in ("json", "csv"):
        relay(folder, ext)
    for label in ("deleted", "restored"):
        old_files(folder, label)
        migrated(folder, label)


if __name__ == "__main__":
    if sys.argv[1] == "legacy":
        legacy(Path(sys.argv[2]), int(sys.argv[3]))
    else:
        out = Path(sys.argv[1]).resolve()
        out.mkdir()
        for revision, source in enumerate(sys.argv[2:], 14):
            run(out, Path(source).resolve(), revision)
