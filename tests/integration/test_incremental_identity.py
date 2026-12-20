"""Independent event expectations for the JSON and JSONL sync adapters."""

import json
import sqlite3
from contextlib import closing
from itertools import permutations

import pytest

from healthzip.db.backup import backup_database, restore_database
from healthzip.db.repository import Repository
from healthzip.db.temporal_schema import samples_as_of
from healthzip.importers.incremental import import_json_file, import_json_payload, import_jsonl_file
from tests.synthetic_arrival import fixture_sql

START = "2021-02-13T22:40:00Z"
END = "2021-02-13T23:00:00Z"


def push(db, key, value, *, namespace="mobile", kind="sample", **fields):
    item = {"id": key, "source": "device", **fields}
    if value is None:
        body = {"deleted": [dict(item, kind=kind)]}
    elif kind == "workout":
        body = {"workouts": [dict(item, start=START, end=END, name="Walk", energy={"qty": value, "units": "kcal"},
                                  distance={"qty": value * 2, "units": "m"})]}
    else:
        body = {"samples": [dict(item, date=START, type="weight_body_mass", value=value, unit="kg")]}
    return import_json_payload(body, db, source_name=namespace)


@pytest.mark.parametrize("kind,table,column", [
    ("sample", "health_sample", "normalized_value"), ("workout", "workout", "energy_value")
])
def test_identity_history_and_zero(tmp_path, kind, table, column):
    # Compare each state and the final retrospective view of every cutoff against the input ledger.
    prior = {}
    expected = {}
    with closing(Repository(tmp_path / "case.db")) as db:
        sequence = [("mobile", "p", 77), ("mobile", "q", 89), ("mobile", "p", 73),
                    ("mobile", "q", 77), ("device", "p", 77), ("mobile", "p", 77),
                    ("mobile", "p", None), ("mobile", "p", 77), ("mobile", "q", 0)]
        for at, (owner, key, value) in enumerate(sequence, 1):
            stamp = f"2022-05-{at:02d}T05:00:00Z"
            receipt = push(db, key, value, namespace=owner, kind=kind)
            assert receipt.invalid == 0
            current = f"{owner}:{key}"
            if value is None:
                assert receipt.deleted == 1
                del expected[current]
            else:
                expected[current] = value
            fixture_sql(db.conn, "UPDATE source_revision SET available_at=? WHERE available_at>?", (stamp, stamp))
            db.conn.commit()
            prior[stamp] = sorted(expected.items())
            assert [tuple(row) for row in db.rows(f"SELECT source_record_id,{column} FROM {table} "
                                                  "WHERE record_status='active' ORDER BY 1")] == prior[stamp]
        for stamp, events in prior.items():
            assert sorted((r["source_record_id"], r[column]) for r in samples_as_of(db, stamp, table)) == events
        if kind == "workout":
            assert tuple(db.one("SELECT distance_value, energy_value FROM workout WHERE id=(SELECT max(id) FROM workout)")) == (0, 0)
        count = db.one("SELECT COUNT(*) FROM source_revision")[0]
        assert push(db, "q", 0, kind=kind).duplicate == 1
        assert db.one("SELECT COUNT(*) FROM source_revision")[0] == count


@pytest.mark.parametrize("order", list(permutations([1, 2, 3])))
def test_ordered_replay_against_versioned_tombstone(tmp_path, order):
    path = tmp_path / "ordered.db"
    values = {1: 73, 2: 82, 3: 73}
    for version in order:
        with closing(Repository(path)) as db:
            push(db, 0, values[version], sync_version=version)
            active = db.rows("SELECT normalized_value FROM health_sample WHERE record_status='active'")
            assert [r[0] for r in active] == [values[max(order[:order.index(version)+1])]]
    with closing(Repository(path)) as db:
        assert push(db, 0, 73, sync_version=3).duplicate == 1
        assert push(db, 0, 75, sync_version=3).invalid == 1
        assert push(db, 0, None, sync_version=4).deleted == 1
        push(db, 0, 82, sync_version=2)
        assert push(db, 0, 74).invalid == 1
        assert not db.one("SELECT 1 FROM health_sample WHERE record_status='active'")
        assert push(db, 0, 74, sync_version=5).new == 1


def test_namespace_and_fallback_id_do_not_overlap(tmp_path):
    with closing(Repository(tmp_path / "scope.db")) as db:
        for owner, key in (("a", "x:y"), ("a:x", "y"), ("a", None), ("b", None)):
            assert push(db, key, 52, namespace=owner).new == 1
        assert push(db, None, 53, namespace="b").updated == 1
        assert push(db, "y", None, namespace="a:x").deleted == 1
        assert sorted(r[0] for r in db.rows("SELECT normalized_value FROM health_sample WHERE record_status='active'")) == [52, 52, 53]


@pytest.mark.parametrize("ext", ["json", "jsonl"])
def test_partial_then_corrected_file(tmp_path, ext):
    path = tmp_path / ("records." + ext)
    with closing(Repository(tmp_path / "file.db")) as db:
        def write(v, *, ordered=False):
            path.write_text(json.dumps({"samples": [
                dict(id=name, type="weight_body_mass", date=START, value=weight, unit="kg")
                for name, weight in (("q", 73), ("p", v))]}) + "\n")
            if ext == "json":
                return import_json_file(path, db, source_name="files", ordered=ordered)
            return import_jsonl_file(path, db, source_name="files", ordered=ordered)[0]
        for _ in range(2):
            assert write("bad").status == "partial_failed"
            assert db.count("health_sample") == 1
            assert db.one("SELECT status,last_error FROM sync_file")[0] == "partial_failed"
        assert write(86).status == "completed"
        assert db.count("health_sample") == 2
        assert db.one("SELECT status FROM sync_file")[0] == "completed"
        # A same-path rewrite alone no longer proves that the observation is newer.
        assert write(87).errors == ["unknown_sync_order"]
        assert write(87, ordered=True).updated == 1
        assert db.one("SELECT normalized_value FROM health_sample WHERE source_record_id='files:p' AND record_status='active'")[0] == 87


def test_failed_write_leaves_no_orphan(tmp_path):
    with closing(Repository(tmp_path / "txn.db")) as db:
        push(db, "p", 65)
        db.conn.execute("CREATE TRIGGER fail BEFORE INSERT ON health_sample BEGIN SELECT RAISE(ABORT, 'fault'); END")
        with pytest.raises(sqlite3.IntegrityError, match="fault"):
            push(db, "p", 66)
        assert db.one("SELECT COUNT(*) FROM source_revision")[0] == 1
        assert db.one("SELECT record_status FROM health_sample")[0] == "active"
        db.conn.execute("DROP TRIGGER fail")
        assert push(db, "p", 66).updated == 1


def test_upgrade_backup_rollback(tmp_path, monkeypatch):
    legacy = tmp_path / "legacy.db"
    with closing(Repository(legacy)) as db:
        push(db, "q", 70)
        for row in db.rows("PRAGMA index_list(ingest_event)"):
            if row[1] != "idx_ingest_event_upstream":
                db.conn.execute(f"DROP INDEX {row[1]}")
        for column in ("entity_key", "sync_version", "record_digest"):
            db.conn.execute(f"ALTER TABLE ingest_event DROP COLUMN {column}")
        db.conn.execute("UPDATE schema_meta SET value='13' WHERE key='repository_migration_revision'")
        db.conn.commit()
        backup = backup_database(db, tmp_path / "copy.db")
    with monkeypatch.context() as patch:
        original = Repository._migrate_schema

        def fail(db):
            original(db)
            raise RuntimeError("fault")

        patch.setattr(Repository, "_migrate_schema", fail)
        with pytest.raises(RuntimeError, match="fault"):
            Repository(legacy)
    for path in (legacy, restore_database(backup, tmp_path / "restored.db")):
        with closing(Repository(path, read_only=True)) as db:
            assert db.one("SELECT value FROM schema_meta WHERE key='repository_migration_revision'")[0] == "13"
            assert "entity_key" not in {r[1] for r in db.rows("PRAGMA table_info(ingest_event)")}
            with pytest.raises(sqlite3.OperationalError):
                db.conn.execute("DELETE FROM ingest_event")
    for _ in range(2):
        with closing(Repository(legacy)) as db:
            assert push(db, "q", 70).duplicate == 1
            assert db.one("SELECT COUNT(*) FROM source_revision")[0] == 1


def test_read_only_diagnostics_for_preexisting_duplicate(tmp_path):
    from healthzip.importers.diagnostic import diagnose

    path = tmp_path / "diagnose.db"
    with closing(Repository(path)) as db:
        push(db, "p", 66)
        push(db, "p", 65)
        db.conn.execute("UPDATE health_sample SET record_status='active'")
        db.conn.commit()
        with pytest.raises(ValueError, match="ambiguous_active"):
            push(db, "p", 64)
    with closing(Repository(path, read_only=True)) as db:
        assert diagnose(db.conn)["confirmed"]["duplicate_active_identities"] == [
            {"table": "health_sample", "row_ids": [1, 2], "count": 2}
        ]
        assert db.conn.total_changes == 0


def test_failed_json_file_does_not_keep_last_success(tmp_path):
    with closing(Repository(tmp_path / "seen.db")) as db:
        data = tmp_path / "sample.json"
        data.write_text('{"samples":[]}')
        assert import_json_file(data, db, source_name="phone").status == "completed"
        data.write_text('{"samples":')
        with pytest.raises(json.JSONDecodeError):
            import_json_file(data, db, source_name="phone")
        assert db.one("SELECT status FROM sync_file")[0] == "error"
        data.write_text('{"samples":[null]}')
        assert import_json_file(data, db, source_name="phone").invalid == 1


def test_ambiguous_anonymous_candidates_are_retained(tmp_path):
    with closing(Repository(tmp_path / "ambiguous.db")) as db:
        push(db, "p", 66)
        anonymous = [dict(type="weight_body_mass", unit="kg", date=START, source="device", value=v)
                     for v in (69, 76)]
        for records in (anonymous, anonymous[::-1]):
            result = import_json_payload({"samples": records}, db, source_name="mobile")
            assert result.invalid == 2
            assert result.errors == ["ambiguous_sync_identity"] * 2
            assert [tuple(r) for r in db.rows("SELECT record_status, normalized_value FROM health_sample ORDER BY 2")] == [
                ("active", 66), ("ambiguous_sync_identity", 69), ("ambiguous_sync_identity", 76)]


@pytest.mark.parametrize("kind,table", [("sample", "health_sample"), ("workout", "workout")])
def test_direct_legacy_api_requires_unique_owner_before_deletion(tmp_path, kind, table):
    with closing(Repository(tmp_path / "old.db")) as repo:
        batch = repo.create_batch(file_sha256="ownerless", file_name="legacy", file_size=1, xml_member_path="")
        for raw in ("owner:one", "owner:has:separator"):
            data = dict(fingerprint=raw, source_kind="health_auto_export", source_record_id=raw,
                        start_utc=START, end_utc=END, source_name="other")
            if kind == "sample":
                result = repo.insert_incremental_sample(batch, dict(data, canonical_type="body_mass_kg",
                                                      raw_type="HKQuantityTypeIdentifierBodyMass", normalized_value=81, created_at=START))
            else:
                result = repo.insert_incremental_workout(batch, dict(data, activity_type="Walking"))
            assert result == "new"
        repo.conn.commit()
        assert push(repo, "one", None, namespace="other", kind=kind).deleted == 0
        assert push(repo, "separator", None, namespace="owner:has", kind=kind).deleted == 0
        assert push(repo, "has:separator", None, namespace="owner", kind=kind).deleted == 0
        assert push(repo, "one", None, namespace="owner", kind=kind).deleted == 1
        assert [row[0] for row in repo.rows(f"SELECT source_record_id FROM {table} WHERE record_status='active'")] == [
            "owner:has:separator"]
