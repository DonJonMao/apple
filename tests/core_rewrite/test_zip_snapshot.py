"""An Apple batch and its digest must describe exactly one synthetic export."""

import hashlib
import json
import os
import stat
from contextlib import closing
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from healthzip.config import ImportLimits
from healthzip.db.repository import Repository
from healthzip.importers import apple_zip
from healthzip.importers.apple_xml import import_apple_zip

STEP = "HKQuantityTypeIdentifierStepCount"
CYCLE = "HKCategoryTypeIdentifierMenstrualFlow"
WHEN = "2024-03-05 14:30:00 +0530"


def row(raw=STEP, value="100", when=WHEN):
    return (
        f'<Record type="{raw}" sourceName="Synthetic" device="test-device" value="{value}" '
        f'unit="count" startDate="{when}" endDate="{when}">'
        '<MetadataEntry key="note" value="first"/><MetadataEntry key="note" value="second"/>'
        '</Record>'
    )


def package(path, records, *, pad=False):
    with ZipFile(path, "w") as archive:
        archive.writestr("nested/导出.xml", f"<HealthData>{records}</HealthData>")
        if pad:
            archive.writestr("padding", b"x" * (2 * 1024 * 1024))
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def snapshots(tmp_path, monkeypatch):
    original = apple_zip.TemporaryFile
    handles = []

    def capture(*args, **kwargs):
        handle = original(*args, **kwargs, dir=tmp_path)
        handles.append(handle)
        if os.name == "posix":
            assert not stat.S_IMODE(os.fstat(handle.fileno()).st_mode) & 0o077
        return handle

    monkeypatch.setattr(apple_zip, "TemporaryFile", capture)
    yield handles
    assert handles and all(handle.closed for handle in handles)
    assert not list(tmp_path.glob("healthzip-apple-*"))


def trace_reads(monkeypatch, path, on_first):
    original = Path.open
    requests = []

    def watch(self, *args, **kwargs):
        stream = original(self, *args, **kwargs)
        if self == path and stream.mode == "rb":
            assert not requests, "source reopened"
            read = stream.read

            def chunk(n=-1):
                assert 0 < n <= 1024 * 1024
                data = read(n)
                requests.append(len(data))
                if len(requests) == 1:
                    on_first()
                return data

            stream.read = chunk
        return stream

    monkeypatch.setattr(Path, "open", watch)
    return requests


@pytest.mark.parametrize("inspect", [False, True])
def test_reads_original_once_in_bounded_blocks(tmp_path, monkeypatch, snapshots, inspect):
    path = tmp_path / "file.zip"
    expected = package(path, row(), pad=True)
    size = path.stat().st_size
    with closing(Repository(tmp_path / "zip.db")) as db:
        def before_write():
            assert not db.conn.in_transaction
            assert not snapshots[-1].closed

        reads = trace_reads(monkeypatch, path, before_write)
        if inspect:
            report = apple_zip.inspect_zip(path)
            assert report.sha256 == expected and report.file_size_bytes == size
            assert report.path == str(path) and report.record_types == {STEP: 1}
        else:
            imported = import_apple_zip(path, db)
            assert imported.records_inserted == 1
            assert tuple(db.one("SELECT file_sha256, file_size_bytes FROM import_batch")) == (
                expected, size
            )
        assert len(reads) >= 3 and sum(reads) == size


@pytest.mark.parametrize("change", ["replace", "rewrite", "append", "truncate", "unlink"])
def test_mutation_during_capture_rejects_the_entire_input(tmp_path, monkeypatch, snapshots, change):
    path, other = tmp_path / "file.zip", tmp_path / "second.zip"
    package(path, row(), pad=True)
    package(other, row(value="200"), pad=True)
    size = path.stat().st_size
    assert other.stat().st_size == size

    def mutate():
        if change == "replace":
            other.replace(path)
        elif change == "unlink":
            path.unlink()
        elif change == "rewrite":
            stamp = path.stat().st_mtime_ns + 1_000_000_000
            with path.open("r+b") as file:
                file.seek(-100, 2)
                file.write(b"y")
            os.utime(path, ns=(stamp, stamp))
        elif change == "append":
            with path.open("ab") as file:
                file.write(b"more")
        else:
            path.write_bytes(b"")

    db = tmp_path / "zip.db"
    reads = trace_reads(monkeypatch, path, mutate)
    with closing(Repository(db)) as writer, pytest.raises(apple_zip.UnsafeZipError, match="changed"):
        import_apple_zip(path, writer)
    assert reads[0] < size
    with closing(Repository(db, read_only=True)) as reader:
        assert reader.count("health_sample") == 0
        assert not reader.rows("SELECT * FROM import_batch")
        assert not reader.rows("SELECT * FROM source_revision")


def test_path_replaced_after_capture_cannot_relabel_new_bytes(tmp_path, snapshots):
    db, path, other = tmp_path / "zip.db", tmp_path / "file.zip", tmp_path / "other.zip"
    first = package(path, row())
    raw = path.read_bytes()
    second = package(other, row(value="200"))

    def replace(sql):
        if "SELECT * FROM import_batch WHERE file_sha256" in sql and other.exists():
            other.replace(path)

    with closing(Repository(db)) as writer:
        writer.conn.set_trace_callback(replace)
        try:
            item = import_apple_zip(path, writer)
        finally:
            writer.conn.set_trace_callback(None)
        assert item.status == "completed" and not other.exists()
    with closing(Repository(db, read_only=True)) as reader:
        batch = reader.one("SELECT * FROM import_batch")
        assert batch["file_sha256"] == first and batch["file_name"] == path.name
        assert batch["file_size_bytes"] == len(raw)
        assert batch["xml_member_path"] == "nested/导出.xml"
        record, = reader.rows("SELECT * FROM health_sample")
        assert (record["raw_value"], record["utc_offset_minutes"], record["device"]) == (
            "100", 330, "test-device"
        )
        assert json.loads(record["metadata_json"])["MetadataEntry"] == [
            {"key": "note", "value": "first"}, {"key": "note", "value": "second"}
        ]
        assert reader.one("SELECT count(*) FROM source_revision WHERE table_name='health_sample'")[0] == 1
    with closing(Repository(db)) as writer:
        assert import_apple_zip(path, writer).records_inserted == 1
        path.write_bytes(raw)
        retry = import_apple_zip(path, writer)
        assert retry.status == "already_imported" and retry.batch_id == item.batch_id
    with closing(Repository(db, read_only=True)) as reader:
        assert [tuple(r) for r in reader.rows(
            "SELECT b.file_sha256,h.raw_value FROM health_sample h "
            "JOIN import_batch b ON b.id=h.import_batch_id ORDER BY b.id"
        )] == [(first, "100"), (second, "200")]


def test_duplicate_digest_can_expand_a_previously_narrow_scope(tmp_path, snapshots):
    db, path = tmp_path / "zip.db", tmp_path / "file.zip"
    digest = package(path, row() + row(CYCLE, "sensitive-value") + row("Unknown"))
    for allowed, expected in [
        (False, "completed"), (False, "already_imported"),
        (True, "completed"), (True, "already_imported"),
    ]:
        with closing(Repository(db)) as writer:
            result = import_apple_zip(path, writer, include_cycle=allowed)
            assert result.status == expected
            if expected == "already_imported":
                assert result.records_seen == 3
                assert result.records_deduplicated == 1 + allowed
                assert result.records_skipped == 2 - allowed
                assert result.skipped_by_reason == (
                    {"unknown_type": 1} if allowed else {"unknown_type": 1, "cycle_disabled": 1}
                )
            elif allowed:
                assert result.records_seen == result.records_inserted == 1
        with closing(Repository(db, read_only=True)) as reader:
            batches = reader.rows("SELECT * FROM import_batch ORDER BY id")
            assert len(batches) == 1 + allowed
            assert all(b["records_new"] == 1 and b["file_sha256"] == digest for b in batches)
            assert json.loads(batches[-1]["apple_scope_json"])["cycle_scanned"] is allowed
            assert reader.count("cycle_event") == int(allowed)
            assert reader.count("health_sample") == 1 + allowed
            if allowed:
                assert batches[-1]["source_ref"] == f"typed_backfill_of_batch:{batches[0]['id']}"
            else:
                assert not reader.rows("SELECT 1 FROM source_revision WHERE payload_json LIKE '%sensitive-value%'")


def test_corrupt_stream_rolls_back_and_invalid_timestamp_has_a_partial_receipt(tmp_path, snapshots):
    db, path = tmp_path / "zip.db", tmp_path / "file.zip"
    package(path, row() + "<!--" + "x" * 200_000 + "-->")
    raw = bytearray(path.read_bytes())
    raw[raw.index(b"xxxx") + 150_000] = ord("y")
    path.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    with closing(Repository(db)) as writer, pytest.raises(apple_zip.UnsafeZipError, match=digest):
        import_apple_zip(path, writer)
    with closing(Repository(db, read_only=True)) as reader:
        assert not reader.rows("SELECT * FROM import_batch")
        assert not reader.rows("SELECT * FROM source_revision")
        assert reader.count("health_sample") == 0
    corrected = package(path, row() + row(when="not-a-date"))
    with closing(Repository(db)) as writer:
        assert import_apple_zip(path, writer).status == "partial_failed"
    with closing(Repository(db, read_only=True)) as reader:
        batch = reader.one("SELECT * FROM import_batch")
        assert batch["file_sha256"] == corrected
        assert (batch["records_new"], batch["records_invalid"], batch["records_skipped"]) == (1, 1, 1)
        assert "invalid Record timestamp" in batch["error_samples_json"]
        assert reader.count("health_sample") == 1


@pytest.mark.parametrize("limit", [
    {"max_members": 0}, {"max_member_uncompressed_bytes": 8},
    {"max_total_uncompressed_bytes": 8}, {"max_compression_ratio": 1},
])
def test_limits_apply_to_the_captured_stream_before_receipt(tmp_path, snapshots, limit):
    path = tmp_path / "file.zip"
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("export.xml", f"<HealthData>{row()}</HealthData>")
    with closing(Repository(tmp_path / "zip.db")) as writer:
        with pytest.raises(apple_zip.UnsafeZipError) as failure:
            import_apple_zip(path, writer, limits=ImportLimits(**limit))
        assert hashlib.sha256(path.read_bytes()).hexdigest() in " ".join(failure.value.__notes__)
        assert not writer.rows("SELECT * FROM import_batch")


@pytest.mark.parametrize("error", [ValueError, TypeError, KeyError])
def test_writer_error_after_weight_insert_does_not_commit_any_part(tmp_path, monkeypatch, snapshots, error):
    from healthzip.importers import apple_xml

    path, db = tmp_path / "file.zip", tmp_path / "zip.db"
    digest = package(path, row() + row("HKQuantityTypeIdentifierBodyMass", "78"))
    original = apple_xml.insert_apple_weight

    def stop(*args):
        assert original(*args)
        assert args[0].count("health_sample") == 2
        raise error("synthetic write interruption")

    with monkeypatch.context() as patch, closing(Repository(db)) as writer:
        patch.setattr(apple_xml, "insert_apple_weight", stop)
        with pytest.raises(error, match="synthetic write interruption") as failure:
            import_apple_zip(path, writer)
        assert digest in " ".join(failure.value.__notes__)
        assert not writer.conn.in_transaction
    with closing(Repository(db, read_only=True)) as reader:
        assert reader.count("health_sample") == 0
        assert not reader.rows("SELECT * FROM import_batch")
        assert not reader.rows("SELECT * FROM source_revision")
    with closing(Repository(db)) as writer:
        assert import_apple_zip(path, writer).records_inserted == 2
