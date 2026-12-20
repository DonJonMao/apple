"""Advice generation can span the actual start of an exercise."""

import json
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from healthzip.db.publication import publication_snapshot
from healthzip.db.repository import Repository
from healthzip.science.contracts import canonical_hash
from healthzip.training import current
from healthzip.training.service import TrainingService
from tests.integration.test_current_training_flow import fixture


def now():
    return datetime.now(timezone.utc).isoformat()


def test_generation_in_progress_cannot_authorize_a_set_even_after_publication(tmp_path, monkeypatch):
    repo, svc, instance, target, _ = fixture(tmp_path, monkeypatch)
    with closing(repo), closing(Repository(repo.path, read_only=True)) as reader:
        captured = []
        original = current._validate_freeze

        def before_insert(*args, **kwargs):
            original(*args, **kwargs)
            started = now()
            assert current._advice_versions(reader, instance["id"], started) == ([], [])
            captured.append((started, publication_snapshot(reader, started)))

        with monkeypatch.context() as patch:
            patch.setattr(current, "_validate_freeze", before_insert)
            advice = current.current_advice(repo, instance["id"])
        (started, previous), = captured
        assert current._advice_versions(reader, instance["id"], started) == ([], [])
        assert publication_snapshot(reader, started) == previous
        assert publication_snapshot(reader, now())["sequence"] > previous["sequence"]
        stamps, _ = current._advice_versions(reader, instance["id"], now())
        (uid, published), = stamps
        assert uid == advice["advice_id"] and advice["created_at"] <= started < published
        assert current.current_advice(repo, instance["id"]) == advice
        running = svc.edit_set(target["id"], {"completion_state": "in_progress", "started_at": started},
                               base_revision=target["revision"])
        cutoff = now()
        for at in (None, cutoff):
            result = current.objective_comparison(repo, instance["id"], cutoff_time=at)
            row, = result["rows"]
            assert row["status"] == "no_prior_applicable_advice" and row["advice_id"] is None
            assert current.objective_comparison(repo, instance["id"], cutoff_time=at) == result
        svc.edit_set(running["id"], {"started_at": published}, base_revision=running["revision"])
        assert current.objective_comparison(repo, instance["id"])["rows"][0]["advice_id"] == uid
        assert current.objective_comparison(repo, instance["id"], cutoff_time=cutoff) == result


def test_equipment_creation_settings_and_rollback_preserve_one_visibility_boundary(tmp_path):
    with closing(Repository(tmp_path / "settings.db")) as repo, closing(Repository(repo.path, read_only=True)) as reader:
        svc = TrainingService(repo)
        with repo.transaction(immediate=True):
            machine = svc.create_equipment("Synthetic bar", "barbell", configuration={
                "step_basis": "external_total_kg", "step_source": "synthetic", "available_loads": [30, 35]})
            session = svc.start_session("Synthetic")
            item = svc.add_exercise(session["id"], "psa.ex.barbell_bench_press", {
                "equipment_instance_id": machine["id"], "load_basis": "external_total_kg",
                "load_basis_confirmed": True, "settings_confirmed": True, "settings": {}, "side": "both",
                "repetition_semantics": "simultaneous", "rom_protocol": "declared_full"})
            creating = now()

        def review(at):
            return current._equipment_as_of(reader, item, datetime.fromisoformat(at), "local")

        assert not review(creating)["equipment"]
        assert not current.equipment_loads(reader, item, cutoff_time=creating)["available_loads"]
        baseline = review(now())
        assert baseline["available_loads"] == [30, 35]
        assert baseline["availability_receipt"]["available_at"] > creating
        with repo.transaction(immediate=True):
            current.save_equipment_loads(repo, item["id"], [32, 37], load_unit="kg")
            current.save_equipment_loads(repo, item["id"], [32, 37], load_unit="kg")
            editing = now()
            assert review(editing) == baseline
            assert repo.conn.in_transaction
        assert review(editing) == baseline
        assert current.equipment_loads(reader, item, cutoff_time=editing)["available_loads"] == [30, 35]
        saved = review(now())
        assert saved["available_loads"] == [32, 37]
        assert saved["availability_receipt"]["available_at"] > editing
        with pytest.raises(InterruptedError), repo.transaction():
            current.save_equipment_loads(repo, item["id"], [40, 45], load_unit="kg")
            raise InterruptedError
        assert review(now()) == saved
        assert reader.one("SELECT COUNT(*) FROM equipment_setting_publication")[0] == 1


def test_migrated_equipment_settings_use_visible_time_then_stable_id_not_rowid(tmp_path):
    path = tmp_path / "legacy.db"
    with closing(Repository(path)) as repo:
        machine = TrainingService(repo).create_equipment("Synthetic", "barbell")
        item = {"condition": {"equipment_instance_id": machine["id"], "load_basis": "external_total_kg"}}
        captured = datetime.now(timezone.utc)
        earlier, later = captured.isoformat(), (captured + timedelta(microseconds=1)).isoformat()
        with repo.transaction():
            # Recreate the pre-publication settings store with an out-of-order
            # import and two receipts declared at exactly the same time.
            repo.conn.execute("DROP TRIGGER publish_equipment_setting")
            repo.conn.execute("DROP TABLE equipment_setting_publication")
            repo.conn.execute("UPDATE schema_meta SET value='14' WHERE key='repository_migration_revision'")
            for uid, load, at in (("c", 35, later), ("a", 32, later), ("z", 27, earlier)):
                repo.conn.execute("INSERT INTO training_advice_equipment VALUES(?,?,?,?,?)", (
                    uid, "local", canonical_hash(item["condition"]), json.dumps({"available_loads": [load]}), at))
    with closing(Repository(path)) as repo:
        assert repo.one("SELECT count(*) FROM equipment_setting_publication WHERE sequence IS NULL")[0] == 3
        assert current.equipment_loads(repo, item)["available_loads"] == [35]
        for at, expected, uid in ((earlier, 27, "z"), (later, 35, "c")):
            assert current.equipment_loads(repo, item, cutoff_time=at)["available_loads"] == [expected]
            review = current._equipment_as_of(repo, item, datetime.fromisoformat(at), "local")
            assert review["available_loads"] == [expected]
            assert review["availability_receipt"] == {"setting_id": uid, "available_at": at}
