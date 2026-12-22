"""The cursor covers the exact bytes of complete, acknowledged JSONL batches."""
import hashlib
import json
import os
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from healthzip.db import publication, workspace
from healthzip.db.repository import Repository
from healthzip.importers import incremental
from healthzip.normalize import stable_fingerprint


def line(key, value, **fields):
    record = dict(type="weight_body_mass", date="2026-12-20T23:30:00+08:00", id=key,
                  source="合成手表", value=value, unit="kg", **fields)
    return json.dumps({"samples": [record]}, ensure_ascii=False).encode() + b"\n"


def event(key, value):
    return line(key, value, sync_event_id="手机-" + key, sync_previous_event_id=None)


def cursor(repo, path):
    return repo.one("SELECT * FROM sync_file WHERE path=?", (str(path.resolve()),))


def verify(db, path, prefix, expected, status="completed"):
    with closing(Repository(db, read_only=True)) as repo:
        row = cursor(repo, path)
        assert (row["last_offset"], row["status"]) == (len(prefix), status)
        assert row["last_offset"] <= row["size_bytes"] and path.read_bytes().startswith(prefix)
        assert [tuple(r) for r in repo.rows(
            "SELECT source_record_id,normalized_value FROM health_sample WHERE record_status='active' ORDER BY 1"
        )] == sorted(("phone_export:" + k, v) for k, v in expected.items())
        assert repo.one("PRAGMA integrity_check")[0] == "ok" and not repo.rows("PRAGMA foreign_key_check")


def scan(db, **kwargs):
    with closing(Repository(db)) as repo:
        return incremental.sync_folder(db.parent, repo, **kwargs)


@pytest.mark.parametrize("bad", [
    b"\n", b" \t\r\n", b"\xff\n", b'{"unexpected":true}\n', b'{"samples":[],"samples":[]}\n',
    b'{"samples":[null]}\n',
])
def test_gap_repair_checks_bytes_batches_and_original_receipts(tmp_path, bad):
    path, db = tmp_path / "中文.jsonl", tmp_path / "facts.db"
    first, fixed, last = event("甲", 76), event("乙", 77), event("丙", 78)
    empty = b'{"samples":[]}\r\n'
    path.write_bytes(first + empty + bad + last)
    result = scan(db)
    prefix = first + empty
    assert result["status"] == "partial_failed"
    assert [r["invalid"] for r in result["batches"]] == [0, 0, 1, 0]
    verify(db, path, prefix, {"甲": 76, "丙": 78}, "partial_failed")
    with closing(Repository(db, read_only=True)) as repo:
        batches = repo.rows("SELECT file_sha256,file_size_bytes,status,source_ref FROM import_batch ORDER BY id")
        assert len(batches) == 4
        offset = 0
        for batch, raw in zip(batches, (first, empty, bad, last), strict=True):
            assert tuple(batch) == (
                hashlib.sha256(raw).hexdigest(), len(raw),
                "partial_failed" if raw == bad else "completed", f"{path.as_uri()}#byte={offset}",
            )
            offset += len(raw)
        if not bad.strip():
            assert "empty_jsonl_line" in cursor(repo, path)["last_error"]
        old = repo.one("SELECT ingest_event_id FROM sync_event_receipt WHERE event_id='手机-丙'")[0]
        assert repo.one("SELECT count(*) FROM source_revision")[0] == 2
    again = scan(db)
    assert [b["duplicate"] for b in again["batches"]] == [0, 1]
    path.write_bytes(prefix + fixed + last)
    repaired = scan(db)
    assert [(b["new"], b["duplicate"]) for b in repaired["batches"]] == [(1, 0), (0, 1)]
    verify(db, path, path.read_bytes(), {"甲": 76, "乙": 77, "丙": 78})
    assert scan(db)["batches"] == []
    with closing(Repository(db, read_only=True)) as repo:
        assert repo.one("SELECT ingest_event_id FROM sync_event_receipt WHERE event_id='手机-丙'")[0] == old
        assert repo.one("SELECT count(*) FROM source_revision")[0] == 3


def test_unterminated_utf8_and_later_newline(tmp_path):
    path, db = tmp_path / "数据.jsonl", tmp_path / "facts.db"
    first, second = event("甲", 70), event("乙", 71)
    cut = second.index("乙".encode()) + 1
    path.write_bytes(first + second[:cut])
    assert len(scan(db)["batches"]) == 1
    verify(db, path, first, {"甲": 70})
    with path.open("ab") as stream:
        stream.write(second[cut:-1])
    assert scan(db)["batches"] == []
    verify(db, path, first, {"甲": 70})
    with path.open("ab") as stream:
        stream.write(b"\n")
    assert scan(db)["batches"][0]["new"] == 1
    verify(db, path, first + second, {"甲": 70, "乙": 71})


def test_old_false_success_is_not_a_verified_checkpoint(tmp_path):
    path, db = tmp_path / "feed.jsonl", tmp_path / "facts.db"
    invalid = b'{"raw_row":123}\n'
    path.write_bytes(invalid)
    with closing(Repository(db)) as repo:
        source = repo.get_or_create_sync_source("phone_export", "health_auto_export")
        stat = path.stat()
        repo.upsert_sync_file(source["id"], str(path), dict(
            format="jsonl", status="completed", inode=stat.st_ino, mtime_ns=stat.st_mtime_ns,
            size_bytes=stat.st_size, last_offset=stat.st_size,
            content_hash=stable_fingerprint(["jsonl-prefix-v2", source["kind"], hashlib.sha256(invalid).hexdigest()]),
        ))
    assert scan(db)["status"] == "partial_failed"
    verify(db, path, b"", {}, "partial_failed")


def test_rereading_old_ordered_prefix_cannot_replace_newer_facts(tmp_path):
    path, db = tmp_path / "feed.jsonl", tmp_path / "facts.db"
    previous = line("甲", 71) + line("甲", 72)
    path.write_bytes(previous)
    assert scan(db, ordered=True)["batches"][-1]["updated"] == 1
    with closing(Repository(db)) as repo, repo.transaction():
        # Early installations recorded a file name without a line location.
        repo.conn.execute("UPDATE import_batch SET source_ref=file_name")
        repo.conn.execute("UPDATE sync_file SET content_hash=?", (stable_fingerprint(
            ["jsonl-prefix-v2", "health_auto_export", hashlib.sha256(previous).hexdigest()]),))
    with path.open("ab") as stream:
        stream.write(line("甲", 73))
    batches = scan(db, ordered=True)["batches"]
    assert [(b["duplicate"], b["updated"]) for b in batches] == [(1, 0), (1, 0), (0, 1)]
    verify(db, path, path.read_bytes(), {"甲": 73})
    with closing(Repository(db, read_only=True)) as repo:
        assert [tuple(r) for r in repo.rows("""
            SELECT json_extract(payload_json,'$.normalized_value'),json_extract(payload_json,'$.record_status')
            FROM source_revision ORDER BY revision_id""")] == [
                (71, "active"), (71, "superseded"), (72, "active"), (72, "superseded"), (73, "active")]


def test_excludes_only_the_actual_workspace_selector(tmp_path):
    db = tmp_path / "facts.db"
    workspace.activate(db, create=True)
    (tmp_path / "active.json").write_bytes(event("甲", 70))
    result = scan(db)
    assert result["status"] == "completed" and result["files_seen"] == 1
    assert result["batches"][0]["new"] == 1
    with closing(Repository(db, read_only=True)) as repo:
        assert repo.one("SELECT count(*) FROM import_batch")[0] == 1


def test_displaced_or_truncated_file_keeps_source_order(tmp_path):
    path, db = tmp_path / "old.jsonl", tmp_path / "facts.db"
    initial = line("甲", 70, sync_version=2)
    path.write_bytes(initial + event("乙", 73))
    scan(db)
    path = path.rename(tmp_path / "new.jsonl")
    assert [b["duplicate"] for b in scan(db)["batches"]] == [1, 1]
    path.write_bytes(line("甲", 66, sync_version=1))
    assert scan(db)["batches"][0]["stale"] == 1
    original = path.stat()
    for version, value, replace in ((3, 75, True), (4, 78, False)):
        replacement = tmp_path / "next" if replace else path
        replacement.write_bytes(line("甲", value, sync_version=version))
        os.utime(replacement, ns=(original.st_atime_ns, original.st_mtime_ns))
        if replace:
            replacement.replace(path)
        assert scan(db)["batches"][0]["updated"] == 1
        verify(db, path, path.read_bytes(), {"甲": value, "乙": 73})


def test_append_during_scan_waits_for_the_next_boundary(tmp_path, monkeypatch):
    path, db = tmp_path / "feed.jsonl", tmp_path / "facts.db"
    first, second = event("甲", 70), event("乙", 71)
    path.write_bytes(first)
    original = incremental.import_json_payload

    def append(*args, **kwargs):
        result = original(*args, **kwargs)
        if path.stat().st_size == len(first):
            with path.open("ab") as stream:
                stream.write(second)
        return result

    monkeypatch.setattr(incremental, "import_json_payload", append)
    assert len(scan(db)["batches"]) == 1
    verify(db, path, first, {"甲": 70})
    assert scan(db)["batches"][0]["new"] == 1
    verify(db, path, first + second, {"甲": 70, "乙": 71})


@pytest.mark.parametrize("swap_inode", [True, False])
def test_replaced_during_scan_reports_error_without_skipping_new_file(tmp_path, monkeypatch, swap_inode):
    path, db = tmp_path / "feed.jsonl", tmp_path / "facts.db"
    path.write_bytes(event("甲", 70))
    original = incremental.import_json_payload

    def change(*args, **kwargs):
        result = original(*args, **kwargs)
        target = tmp_path / "next" if swap_inode else path
        target.write_bytes(event("乙", 71))
        if swap_inode:
            target.replace(path)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(incremental, "import_json_payload", change)
        result = scan(db)
    assert result["status"] == "partial_failed" and "sync_file_changed" in result["errors"][0]
    assert result["batches"][0]["new"] == 1
    verify(db, path, b"", {"甲": 70}, "error")
    assert scan(db)["batches"][0]["new"] == 1
    verify(db, path, path.read_bytes(), {"甲": 70, "乙": 71})


def test_directory_fatal_keeps_committed_prefix_and_its_batch(tmp_path):
    path, db = tmp_path / "feed.jsonl", tmp_path / "facts.db"
    first = event("甲", 70)
    path.write_bytes(first + event("乙", 71))
    with closing(Repository(db)) as repo:
        repo.conn.execute("""CREATE TRIGGER fail_second BEFORE INSERT ON health_sample
                             WHEN NEW.source_record_id='phone_export:乙'
                             BEGIN SELECT RAISE(ABORT, 'synthetic_abort'); END""")
    failed = scan(db)
    assert failed["status"] == "partial_failed" and "synthetic_abort" in failed["errors"][0]
    assert failed["batches"][0]["new"] == 1
    verify(db, path, first, {"甲": 70}, "error")
    with closing(Repository(db)) as repo:
        assert [r[0] for r in repo.rows("SELECT status FROM import_batch ORDER BY id")] == [
            "completed", "partial_failed"]
        repo.conn.execute("DROP TRIGGER fail_second")
    assert scan(db)["batches"][0]["new"] == 1
    verify(db, path, path.read_bytes(), {"甲": 70, "乙": 71})


def test_publication_pending_stops_the_scan_before_cursor_or_next_file(tmp_path, monkeypatch):
    path, db = tmp_path / "a.jsonl", tmp_path / "facts.db"
    first = event("甲", 70)
    path.write_bytes(first)
    scan(db)
    path.write_bytes(first + event("乙", 71))
    (tmp_path / "b.jsonl").write_bytes(event("丙", 72))
    confirm = publication._confirm
    interrupted = []

    def interrupt(conn, **kwargs):
        if not interrupted and conn.execute("SELECT 1 FROM sync_event_receipt WHERE event_id='手机-乙'").fetchone():
            interrupted.append(True)
            return False
        return confirm(conn, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(publication, "_confirm", interrupt)
        with pytest.raises(publication.PublicationPending):
            scan(db)
    verify(db, path, first, {"甲": 70, "乙": 71})
    assert [(r["new"], r["duplicate"]) for r in scan(db)["batches"]] == [(0, 1), (1, 0)]
    verify(db, path, path.read_bytes(), {"甲": 70, "乙": 71, "丙": 72})


def test_exit_after_two_commits_before_next_checkpoint(tmp_path):
    path, db = tmp_path / "feed.jsonl", tmp_path / "facts.db"
    first, second, last = event("甲", 70), event("乙", 71), event("丙", 72)
    path.write_bytes(first)
    scan(db)
    path.write_bytes(first + second + last)
    code = """
import os, sys
from healthzip.db.repository import Repository
from healthzip.importers.incremental import sync_folder
db = Repository(sys.argv[1])
db.upsert_sync_file = lambda *a, **kw: os._exit(79)
sync_folder(sys.argv[2], db)
"""
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src")}
    assert subprocess.run([sys.executable, "-c", code, str(db), str(tmp_path)], env=env).returncode == 79
    expected = {"甲": 70, "乙": 71, "丙": 72}
    verify(db, path, first, expected)
    assert [b["duplicate"] for b in scan(db)["batches"]] == [1, 1]
    verify(db, path, first + second + last, expected)
    with closing(Repository(db, read_only=True)) as repo:
        assert repo.one("SELECT count(*) FROM source_revision")[0] == 3
        assert repo.one("SELECT count(*) FROM sync_event_receipt")[0] == 3
