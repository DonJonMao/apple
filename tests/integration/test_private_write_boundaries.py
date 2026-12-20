"""Independent reader checks for ownership, publication, and private backup."""

import os
import sqlite3
from contextlib import closing
from zipfile import ZipFile

import pytest

from healthzip.config import ImportLimits
from healthzip.db.backup import backup_database, restore_database
from healthzip.db.repository import SCHEMA, Repository
from healthzip.importers import apple_xml
from healthzip.importers.incremental import import_json_payload
from healthzip.training.service import TrainingService


def test_import_cannot_commit_a_callers_training_transaction(tmp_path):
    path = tmp_path / "outer.db"
    sample = dict(id="w", date="2026-09-02T04:00:00Z", type="weight_body_mass", value=80, unit="kg")
    with closing(Repository(path)) as repo:
        with pytest.raises(InterruptedError):
            with repo.transaction(immediate=True):
                TrainingService(repo).start_session("synthetic")
                import_json_payload({"samples": [sample]}, repo, source_name="synthetic")
                assert repo.count("health_sample") == repo.count("strength_session") == 1
                assert repo.conn.in_transaction
                raise InterruptedError
    with closing(Repository(path, read_only=True)) as observer:
        for table in (
            "strength_session", "training_event", "health_sample", "source_revision",
            "sync_source", "import_batch", "ingest_event",
        ):
            assert observer.one(f"SELECT COUNT(*) FROM {table}")[0] == 0, table


def test_nested_public_write_fails_without_leaking_half_an_edit(tmp_path):
    with closing(Repository(tmp_path / "legacy.db")) as repo:
        sid, _ = repo.create_strength_session(session_date="2026-09-02")
        repo.insert_strength_set(sid, dict(set_date="2026-09-02", reps=8))
        repo.conn.execute(
            "CREATE TRIGGER fail BEFORE UPDATE ON strength_set "
            "BEGIN SELECT RAISE(ABORT,'set failure'); END"
        )
        with repo.transaction():
            repo.create_strength_session(session_date="2026-09-03")
            with pytest.raises(sqlite3.IntegrityError, match="set failure"):
                repo.update_strength_session(
                    sid, session_date="2026-09-04", started_at="2026-09-04", name="changed", notes=""
                )
            assert repo.conn.in_transaction
        assert repo.count("strength_session") == 2
        assert repo.one("SELECT session_date FROM strength_session WHERE id=?", (sid,))[0] == "2026-09-02"
        # Soft deletion now goes through the same guarded child update.
        with pytest.raises(sqlite3.IntegrityError, match="set failure"):
            repo.delete_strength_session(sid)
        assert repo.count("strength_set") == 1
        assert repo.one("SELECT deleted_at FROM strength_session WHERE id=?", (sid,))[0] is None
        repo.conn.execute("DROP TRIGGER fail")
        assert repo.delete_strength_session(sid) == 1
        assert repo.one("SELECT count(*) FROM strength_set WHERE deleted_at IS NOT NULL")[0] == 1
        assert repo.count("strength_set") == 0


def test_legacy_mutations_cannot_change_versioned_training(tmp_path):
    with closing(Repository(tmp_path / "training.db")) as repo:
        service = TrainingService(repo)
        sid = service.start_session("event")["session_uuid"]
        service.add_exercise(sid, "psa.ex.smith_incline_press", {})
        row = repo.one("SELECT * FROM strength_session")
        before = list(repo.rows("SELECT * FROM training_event"))
        with pytest.raises(ValueError, match="修订"):
            repo.update_strength_session(
                row["id"], session_date="2026-09-01", started_at="2026-09-01", name="", notes=""
            )
        with pytest.raises(ValueError, match="修订"):
            repo.insert_strength_set(row["id"], dict(reps=10))
        with pytest.raises(ValueError, match="修订"):
            repo.create_strength_session(session_date="2026-09-01", fingerprint=row["fingerprint"])
        with pytest.raises(ValueError, match="修订"):
            repo.delete_strength_session(row["id"])
        with pytest.raises(ValueError):
            repo.insert_external("strength_set", dict(session_id=row["id"]), ["session_id"])
        assert repo.one("SELECT * FROM strength_session") == row
        assert repo.rows("SELECT * FROM training_event") == before
        assert repo.count("strength_set") == 0


@pytest.mark.parametrize("failure", [KeyboardInterrupt, sqlite3.OperationalError])
def test_stream_interruption_cannot_publish_a_chunk(tmp_path, monkeypatch, failure):
    path, archive = tmp_path / "live.db", tmp_path / "synthetic.zip"
    xml = (
        '<HealthData><Record type="HKQuantityTypeIdentifierRestingHeartRate" '
        'startDate="2022-06-21 07:00:00 +0800" endDate="2022-06-21 07:00:00 +0800" '
        'value="57" unit="count/min" sourceName="device"/></HealthData>'
    )
    with ZipFile(archive, "w") as package:
        package.writestr("export.xml", xml)
    original = apple_xml._iter_export
    with closing(Repository(path)) as writer, closing(Repository(path, read_only=True)) as reader:
        def interrupt(*args):
            yield from original(*args)
            assert writer.count("health_sample") == 1
            assert reader.count("health_sample") == 0
            raise failure

        with monkeypatch.context() as patch:
            patch.setattr(apple_xml, "_iter_export", interrupt)
            with pytest.raises(failure):
                apple_xml.import_apple_zip(archive, writer, limits=ImportLimits(batch_size=1))
        assert not writer.conn.in_transaction
        assert reader.one("SELECT COUNT(*) FROM import_batch")[0] == 0
        assert reader.one("SELECT COUNT(*) FROM source_revision")[0] == 0
        receipt = apple_xml.import_apple_zip(archive, writer)
        assert receipt.status == "completed" and receipt.records_inserted == 1
        assert reader.count("health_sample") == 1
        assert reader.one("SELECT import_batch_id FROM health_sample")[0] == receipt.batch_id


@pytest.mark.parametrize("kind", ["empty", "unrelated", "future", "missing", "foreign_key"])
def test_restore_refuses_invalid_private_snapshots(tmp_path, kind):
    source, target = tmp_path / "copy.db", tmp_path / "restored.db"
    if kind in {"empty", "unrelated"}:
        source.touch()
        if kind == "unrelated":
            with closing(sqlite3.connect(source)) as conn:
                conn.execute("CREATE TABLE other (id INTEGER)")
    else:
        Repository(source).close()
        with closing(sqlite3.connect(source)) as conn:
            if kind == "future":
                conn.execute("UPDATE schema_meta SET value='999' WHERE key='repository_migration_revision'")
            elif kind == "missing":
                conn.execute("DROP TABLE training_event")
            else:
                conn.execute("INSERT INTO strength_set(session_id,reps) VALUES (999,8)")
            conn.commit()
    with pytest.raises(ValueError):
        restore_database(source, target)
    assert not target.exists()


def test_restore_supports_old_schema_without_implicitly_migrating(tmp_path):
    old, restored = tmp_path / "legacy.db", tmp_path / "restored.db"
    with closing(sqlite3.connect(old)) as conn:
        conn.executescript(SCHEMA)
    restore_database(old, restored)
    with closing(sqlite3.connect(restored)) as conn:
        assert conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0] == "1"
    Repository(restored).close()


def test_backup_interrupted_or_lost_race_never_exposes_an_empty_file(tmp_path, monkeypatch):
    path, target = tmp_path / "live.db", tmp_path / "backup.db"
    Repository(path).close()
    link = os.link

    def interrupt(source, dest):
        assert not target.exists()
        assert source.stat().st_size > 0
        raise KeyboardInterrupt

    def race(source, dest):
        target.write_bytes(b"another writer")
        link(source, dest)

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", interrupt)
        with pytest.raises(KeyboardInterrupt):
            backup_database(path, target)
        assert not target.exists()
        patch.setattr(os, "link", race)
        with pytest.raises(FileExistsError):
            backup_database(path, target)
    assert target.read_bytes() == b"another writer"
    assert not list(tmp_path.glob(".healthzip-*"))
