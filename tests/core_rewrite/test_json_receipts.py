"""Compare exporter bytes, input receipts and facts through a separate connection."""
import hashlib
import json
import sqlite3
from contextlib import closing

import pytest

from healthzip.db import publication
from healthzip.db.repository import Repository
from healthzip.importers.incremental import import_json_file, import_json_payload
from healthzip.importers.sync_order import Delivery
from healthzip.normalize import stable_fingerprint

WHEN = "2025-11-30T08:20:50+05:30"


def sample(identity, value=65):
    return dict(id=identity, type="weight_body_mass", unit="kg", value=value, date=WHEN)


@pytest.mark.parametrize("body", [{}, {"data": {}}, {"samples": []}, {"data": {"workouts": []}},
                                  {"metrics": [{"name": "heart_rate", "data": []}]}])
def test_supported_empty_input_has_a_real_zero_count_receipt(tmp_path, body):
    path = tmp_path / "empty.json"
    raw = json.dumps(body, indent=3).encode() + b"\r\n"
    path.write_bytes(raw)
    with closing(Repository(tmp_path / "db")) as db:
        receipt = import_json_file(path, db, source_name="phone")
        assert receipt.status == "completed" and not receipt.records_seen
        assert import_json_file(path, db, source_name="phone").status == "unchanged"
    with closing(Repository(tmp_path / "db", read_only=True)) as read:
        batch, = read.rows("SELECT * FROM import_batch")
        assert (batch["id"], batch["file_sha256"]) == (receipt.batch_id, hashlib.sha256(raw).hexdigest())
        assert (batch["records_seen"], batch["errors_count"]) == (0, 0)
        assert tuple(read.one("SELECT last_offset,status FROM sync_file")) == (len(raw), "completed")
        assert not read.one("SELECT 1 FROM ingest_event")


@pytest.mark.parametrize("raw,reason", [
    (json.dumps(sample("raw")).encode(), "unknown_incremental_envelope"),
    (b'{"data":{"new_format":[]}}', "unknown_incremental_envelope"),
    (b'{"samples":[{"id":"left","id":"right"}]}', "duplicate_json_field"),
    (b'{"samples":[],"deleted":[],"deleted":[]}', "duplicate_json_field"),
    (b'{"samples":[{"value":1,"qty":true}]}', "conflicting_incremental_aliases"),
    (b'{"workouts":[{"energy":{"qty":0,"value":false}}]}', "conflicting_incremental_aliases"),
    (b'{"samples":', "Expecting value"),
])
def test_invalid_structure_records_failed_bytes_but_no_facts_or_item_receipts(tmp_path, raw, reason):
    path = tmp_path / "input.json"
    path.write_bytes(raw)
    with closing(Repository(tmp_path / "db")) as db:
        with pytest.raises(ValueError, match=reason):
            import_json_file(path, db, source_name="phone")
    with closing(Repository(tmp_path / "db", read_only=True)) as read:
        batch, = read.rows("SELECT * FROM import_batch")
        assert batch["file_sha256"] == hashlib.sha256(raw).hexdigest() and batch["file_size_bytes"] == len(raw)
        assert batch["status"] == "partial_failed" and batch["errors_count"] == 1
        assert reason in json.loads(batch["error_samples_json"])[0]
        assert tuple(read.one("SELECT last_offset,status FROM sync_file")) == (0, "error")
        assert reason in read.one("SELECT last_error FROM sync_source")[0]
        for table in ("ingest_event", "health_sample", "source_revision", "sync_event_receipt"):
            assert not read.one(f"SELECT 1 FROM {table}")


def test_previously_acknowledged_unknown_file_is_rechecked_and_repairable(tmp_path):
    path = tmp_path / "old.json"
    raw = json.dumps(sample("raw")).encode()
    path.write_bytes(raw)
    with closing(Repository(tmp_path / "db")) as db:
        kind = "health_auto_export"
        source = db.get_or_create_sync_source("phone", kind)
        old = stable_fingerprint([kind, hashlib.sha256(raw).hexdigest()])
        db.upsert_sync_file(source["id"], str(path.resolve()), dict(
            content_hash=old, format="json", last_offset=len(raw), status="completed"))
        with pytest.raises(ValueError, match="unknown_incremental_envelope"):
            import_json_file(path, db, source_name="phone")
        assert db.one("SELECT last_offset FROM sync_file")[0] == 0
        path.write_text(json.dumps({"samples": [sample("raw")]}))
        assert import_json_file(path, db, source_name="phone").new == 1
        assert import_json_file(path, db, source_name="phone").status == "unchanged"


@pytest.mark.parametrize("delivery,wire", [(None, True), (Delivery("file", False), 17)])
def test_raw_bytes_must_match_typed_values_even_for_internal_delivery(tmp_path, delivery, wire):
    raw = json.dumps({"samples": [sample("a", wire)]}).encode()
    with closing(Repository(tmp_path / "db")) as db:
        with pytest.raises(ValueError, match="incremental_payload_mismatch"):
            import_json_payload({"samples": [sample("a", 1)]}, db, raw_bytes=raw,
                                source_name="phone", _delivery=delivery)
    with closing(Repository(tmp_path / "db", read_only=True)) as read:
        assert not read.one("SELECT 1 FROM ingest_event")
        assert not read.one("SELECT 1 FROM source_revision")
        assert tuple(read.one("SELECT file_sha256,errors_count FROM import_batch")) == (
            hashlib.sha256(raw).hexdigest(), 1)


def test_invalid_values_do_not_abort_valid_siblings_or_claim_a_version(tmp_path):
    valid = dict(sample("good", "65.00"), sourceName="手表", device="synthetic", sourceVersion="7",
                 metadata={"note": "原始"}, sync_version=1)
    invalid = [dict(sample("bad", "wrong"), categoryValue="other", sync_version=2),
               dict(sample("units"), unit={"key": "kg"}), dict(sample("bad-device"), device=[]),
               dict(sample("bad-source"), source={"name": "unknown"}), dict(sample("id"), id=[])]
    body = dict(samples=[valid, *invalid], workouts=[
        dict(name="Walk", start=WHEN, end=WHEN, distance={"qty": "wrong", "unit": "m"})])
    raw = json.dumps(body, ensure_ascii=False, indent=1).encode() + b"\n"
    with closing(Repository(tmp_path / "db")) as db:
        receipt = import_json_payload(body, db, source_name="phone", raw_bytes=raw)
        assert (receipt.status, receipt.records_seen, receipt.new, receipt.invalid) == ("partial_failed", 7, 1, 6)
    with closing(Repository(tmp_path / "db", read_only=True)) as read:
        row, = read.rows("SELECT * FROM health_sample")
        assert (row["raw_value"], row["raw_unit"], row["utc_offset_minutes"]) == ("65.00", "kg", 330)
        assert (row["source_name"], row["device"], row["source_version"]) == ("手表", "synthetic", "7")
        metadata = json.loads(row["metadata_json"])
        assert metadata["metadata"] == valid["metadata"] and metadata["original_timestamps"]["start"] == WHEN
        assert not read.one("SELECT 1 FROM workout")
        assert tuple(read.one("SELECT records_seen,records_new,records_invalid FROM import_batch")) == (7, 1, 6)
        events = read.rows("SELECT * FROM ingest_event ORDER BY id")
        assert len(events) == 7 and all(r["payload_hash"] == hashlib.sha256(raw).hexdigest() for r in events)
        assert [(r["event_kind"], r["status"], r["upstream_id"], r["error"], r["sync_version"])
                for r in events] == [
            ("workout", "invalid", None, "invalid_distance", None),
            ("new", "processed", "phone:good", None, 1),
            ("sample", "invalid", "bad", "invalid_value", None),
            ("sample", "invalid", "units", "invalid_record_fields", None),
            ("sample", "invalid", "bad-device", "invalid_record_fields", None),
            ("sample", "invalid", "bad-source", "invalid_record_fields", None),
            ("sample", "invalid", None, "invalid_record_identity", None),
        ]
    with closing(Repository(tmp_path / "db")) as db:
        fixed = dict(sample("bad", 70), sync_version=1)
        assert import_json_payload({"samples": [fixed]}, db, source_name="phone").new == 1


def test_storage_failure_rolls_back_business_and_leaves_failed_batch_with_reason(tmp_path):
    body = {"samples": [sample("one"), sample("two", 77)]}
    raw = json.dumps(body).encode()
    with closing(Repository(tmp_path / "db")) as db:
        db.conn.execute("""CREATE TEMP TRIGGER fail_second BEFORE INSERT ON ingest_event
            WHEN NEW.upstream_id='phone:two' BEGIN SELECT RAISE(ABORT,'synthetic_storage_failure'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="synthetic_storage_failure"):
            import_json_payload(body, db, source_name="phone", raw_bytes=raw)
    with closing(Repository(tmp_path / "db", read_only=True)) as read:
        batch, = read.rows("SELECT * FROM import_batch")
        assert (batch["status"], batch["errors_count"], batch["records_inserted"]) == ("partial_failed", 1, 0)
        assert batch["file_sha256"] == hashlib.sha256(raw).hexdigest()
        assert "IntegrityError" in json.loads(batch["error_samples_json"])[0]
        for table in ("ingest_event", "health_sample", "source_revision", "sync_event_receipt"):
            assert not read.one(f"SELECT 1 FROM {table}")
    with closing(Repository(tmp_path / "db")) as db:
        assert import_json_payload(body, db, source_name="phone", raw_bytes=raw).new == 2


def test_pending_publication_preserves_last_confirmed_cursor(tmp_path, monkeypatch):
    path = tmp_path / "mobile.json"
    path.write_text(json.dumps({"samples": [sample("first")]}))
    with closing(Repository(tmp_path / "db")) as db:
        import_json_file(path, db, source_name="phone")
        original = tuple(db.one("SELECT * FROM sync_file"))
        path.write_text(json.dumps({"samples": [sample("second", 72)]}))
        with monkeypatch.context() as patch:
            patch.setattr(publication, "_confirm", lambda *args, **kwargs: False)
            with pytest.raises(publication.PublicationPending):
                import_json_file(path, db, source_name="phone")
    with closing(Repository(tmp_path / "db", read_only=True)) as read:
        assert tuple(read.one("SELECT * FROM sync_file")) == original
        assert read.one("SELECT count(*) FROM import_batch WHERE status='completed'")[0] == 2
    with closing(Repository(tmp_path / "db")) as db:
        assert import_json_file(path, db, source_name="phone").duplicate == 1
        assert db.one("SELECT count(*) FROM source_revision")[0] == 2


def test_source_version_text_never_goes_through_sqlite_integer_conversion(tmp_path):
    version = 2**80 + 7
    body = {"samples": [sample("good"), dict(sample("wide"), sourceVersion=version)]}
    with closing(Repository(tmp_path / "db")) as db:
        assert import_json_payload(body, db, source_name="phone").new == 2
    with closing(Repository(tmp_path / "db")) as db:
        assert db.one("SELECT source_version FROM health_sample WHERE source_record_id='phone:wide'")[0] == str(version)
        assert import_json_payload(body, db, source_name="phone").duplicate == 2


def test_unrepresentable_numeric_metadata_is_an_invalid_item(tmp_path):
    raw = json.dumps({"samples": [sample("good"), dict(sample("bad"), metadata={"raw": "over"})]}).encode()
    raw = raw.replace(b'"over"', b'1e700')
    with closing(Repository(tmp_path / "db")) as db:
        receipt = import_json_payload(json.loads(raw), db, source_name="phone", raw_bytes=raw)
        assert (receipt.new, receipt.invalid, receipt.status) == (1, 1, "partial_failed")
    with closing(Repository(tmp_path / "db", read_only=True)) as read:
        assert [tuple(r) for r in read.rows("SELECT source_record_id,json_valid(metadata_json) FROM health_sample")] == [
            ("phone:good", 1)]


def test_version_and_keep_survive_rename_and_reopen(tmp_path):
    path = tmp_path / "new.json"
    initial = dict(sample("versioned", 61), sync_version=3)
    proposal = dict(initial, value=62)
    with closing(Repository(tmp_path / "db")) as db:
        assert import_json_payload({"samples": [initial]}, db, source_name="phone").new == 1
        path.write_text(json.dumps({"samples": [dict(initial, value=58, sync_version=1)]}))
        assert import_json_file(path, db, source_name="phone").stale == 1
        path.write_text(json.dumps({"samples": [proposal]}))
        pending = import_json_file(path, db, source_name="phone")
        assert pending.status == "partial_failed" and pending.errors == ["same_version_conflict"]
        conflict, = pending.conflicts
    path = path.rename(tmp_path / "renamed.json")
    with closing(Repository(tmp_path / "db")) as db:
        kept = import_json_file(path, db, source_name="phone", confirm_change=conflict["keep_current"])
        assert kept.kept == 1
        assert import_json_file(path, db, source_name="phone", confirm_change=conflict["confirm_change"]).kept == 1
    with closing(Repository(tmp_path / "db", read_only=True)) as read:
        assert [tuple(r) for r in read.rows("SELECT normalized_value,record_status FROM health_sample")] == [
            (61, "active")]
        assert [tuple(r) for r in read.rows("SELECT event_kind,status FROM ingest_event ORDER BY id")] == [
            ("new", "processed"), ("stale", "processed"), ("sample", "invalid"),
            ("kept", "processed"), ("kept", "processed")]
        assert read.one("SELECT count(*) FROM source_revision")[0] == 1
