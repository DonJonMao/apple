"""File, replay and conflict boundaries exercised against real transactions."""
import ast
import json
import os
import sqlite3
import subprocess
import sys
from collections import Counter
from contextlib import closing
from decimal import Decimal
from pathlib import Path

import pytest

from healthzip.db.repository import Repository
from healthzip.importers.incremental import (
    import_json_file,
    import_json_payload,
    import_jsonl_file,
    sync_folder,
)
from tests import source_model
from tests.integration.test_incremental_lineage import active, payload, write


def test_thirty_six_months_of_reordered_source_history(tmp_path):
    tree = ast.parse(Path(source_model.__file__).read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.module in {"__future__", "collections", "dataclasses", "decimal", "random"}
        assert not isinstance(node, ast.Import)
    db = tmp_path / "sources.db"
    ledger = source_model.SourceBook()
    results = Counter()
    for step, (name, body, ordered) in enumerate(source_model.deliveries(1774), 1):
        ledger.advance(ordered)
        expected = ledger.snapshot()
        box = tmp_path / name
        box.mkdir(exist_ok=True)
        write(box / "batch.json", body)
        with closing(Repository(db)) as repo:
            result = sync_folder(box, repo, source_name=name)
        print(json.dumps(dict(step=step, source=name, payload=body, receipt=result)))
        assert result["status"] == "completed"
        batch, = result["batches"]
        results.update({key: batch[key] for key in ("new", "updated", "deleted", "stale", "duplicate", "invalid")})
        assert results == ledger.results
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
            rows = []
            for table, kind, field in (("health_sample", "sample", "normalized_value"),
                                       ("workout", "workout", "energy_value")):
                for source, key, value, metadata in conn.execute(f"""SELECT s.name,t.source_record_id,t.{field},t.metadata_json
                    FROM {table} t JOIN sync_source s ON s.id=(
                        SELECT DISTINCT source_id FROM ingest_event WHERE batch_id=t.import_batch_id)
                    WHERE record_status='active'"""):
                    raw = json.loads(metadata)
                    rows.append((source, kind, key, Decimal(str(value)), raw.get("raw", raw)["sync_version"]))
            assert sorted(rows) == expected
            assert conn.execute("SELECT count(*) FROM ingest_event").fetchone()[0] == sum(results.values())
            assert not conn.execute("PRAGMA foreign_key_check").fetchall()
    assert (step, len(ledger.accepted), len(rows), sum(results.values())) == (36, 144, 72, 1896)
    assert all(hist[-1].version == 9 for hist in ledger.accepted.values())
    print(json.dumps(dict(steps=step, entities=len(ledger.accepted), rows=len(rows), results=results)))


@pytest.mark.parametrize("workout", [True, False])
@pytest.mark.parametrize("value", [75, None])
@pytest.mark.parametrize("early", [True, False])
def test_no_cross_file_order_from_a_verified_prefix(tmp_path, workout, value, early):
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    first = payload(80, key="other", workout=workout)
    db = tmp_path / "phone.db"

    def scan():
        with closing(Repository(db)) as repo:
            result = sync_folder(tmp_path, repo)
            print(json.dumps(result))
            return result, active(repo, workout)
    if early:
        write(a, first)
        scan()
    write(b, payload(85, workout=workout))
    scan()
    write(a, first, payload(value, workout=workout))
    result, rows = scan()
    assert result["status"] == "partial_failed"
    assert rows == [("phone_export:other", 80), ("phone_export:x", 85)]
    conflict, = [c for item in result["batches"] for c in item["conflicts"]]
    assert conflict["reason"] == "unknown_sync_order"
    with closing(Repository(db)) as repo:
        proposal = repo.one("SELECT review_json FROM ingest_event WHERE error='unknown_sync_order'")[0]
        assert json.loads(proposal)["incoming"]["source_record_id"] == "phone_export:x"
        kept = sync_folder(tmp_path, repo, confirm_change=conflict["keep_current"])
        assert kept["status"] == "completed" and sum(b["kept"] for b in kept["batches"]) == 1
        assert rows == active(repo, workout)
    # A retransmission after a rename cannot reopen the resolved disagreement.
    a.rename(tmp_path / "other-name.jsonl")
    assert scan()[0]["status"] == "completed"
    assert scan()[1] == rows


@pytest.mark.parametrize("workout", [True, False])
def test_delete_replay_recovery_split_then_numbered(tmp_path, workout):
    path = tmp_path / "feed.jsonl"
    before, delete = payload(80, workout=workout), payload(None, workout=workout)
    write(path, before, before, delete)
    with closing(Repository(tmp_path / "db")) as repo:
        def load(path, confirmation=None):
            return import_jsonl_file(path, repo, source_name="watch", confirm_change=confirmation)
        one, two, pending = load(path)
        assert one.new == two.duplicate == pending.invalid == 1
        token = pending.conflicts[0]["confirm_change"]
        assert load(path, token)[-1].deleted == 1
        assert active(repo, workout) == []
        part = tmp_path / "split.jsonl"
        write(part, before)
        repeated, = load(part)
        assert repeated.duplicate == 1 and not active(repo, workout)
        restore = repeated.conflicts[0]["confirm_change"]
        assert load(part, restore)[-1].new == 1
        assert active(repo, workout) == [("watch:x", 80)]
        combined = tmp_path / "combined.jsonl"
        write(combined, before, delete)
        assert not load(combined, token)[-1].deleted
        assert active(repo, workout) == [("watch:x", 80)]
        direct = dict(source_kind="health_auto_export_jsonl", source_name="watch")
        proposal = payload(81, workout=workout, sync_version=3)
        # Numbering alone does not prove continuity with a legacy stream.
        conflict, = import_json_payload(proposal, repo, **direct).conflicts
        accepted = import_json_payload(proposal, repo, confirm_change=conflict["confirm_change"], **direct)
        assert accepted.updated == 1
        assert import_json_payload(payload(79, workout=workout, sync_version=2), repo, **direct).stale == 1
        assert active(repo, workout) == [("watch:x", 81)]


@pytest.mark.parametrize("nested", ["outer", "alias", "duplicate", "type", "identity", "samples"])
def test_ambiguous_line_stops_before_any_side_effect(tmp_path, nested):
    path = tmp_path / "feed.jsonl"
    first = payload(80, sync_version=1)
    insert = payload(88, key="y", sync_version=1)
    delete = payload(None, sync_version=2)
    clean = dict(**insert, **delete)
    mixed = {
        "outer": dict(data=insert, **delete),
        "alias": dict(**insert, deleted=[], deleted_samples=delete["deleted"]),
        "duplicate": dict(**insert, **delete),
        "type": dict(**insert, deleted={}),
        "identity": dict(samples=[dict(insert["samples"][0], uuid="z")], **delete),
        "samples": dict(**insert, **delete, health_samples=[]),
    }[nested]
    line = json.dumps(mixed)
    if nested == "duplicate":
        line = line[:-1] + ', "deleted":[]}'
    write(path, first)
    offset = path.stat().st_size
    with closing(Repository(tmp_path / "db")) as repo:
        def scan():
            return sync_folder(tmp_path, repo)
        scan()
        with path.open("a") as stream:
            stream.write(line)
        assert scan()["batches"] == []
        with path.open("a") as stream:
            stream.write("\n")
        for _ in range(2):
            result = scan()
            print(json.dumps(result))
            assert result["status"] == "partial_failed"
            assert repo.one("SELECT last_offset FROM sync_file")[0] == offset
            assert active(repo) == [("phone_export:x", 80)]
        write(path, first, clean)
        repaired = scan()
        assert repaired["status"] == "completed"
        assert repaired["batches"][-1]["new"] == repaired["batches"][-1]["deleted"] == 1
        assert active(repo) == [("phone_export:y", 88)]
        assert scan()["batches"] == []


def test_ordered_contract_requires_continuous_stream(tmp_path):
    db, a, b = tmp_path / "db", tmp_path / "a.json", tmp_path / "b.json"
    with closing(Repository(db)) as repo:
        def read(path):
            return import_json_file(path, repo, source_name="source", ordered=True)
        write(a, payload(77))
        assert read(a).new == 1
        write(a, payload(78))
        assert read(a).updated == 1
        a.rename(b)
        write(b, payload(79))
        assert read(b).errors == ["unknown_sync_order"]
        assert import_json_payload(payload(None), repo, source_name="source").invalid == 1
        assert active(repo) == [("source:x", 78)]


@pytest.mark.parametrize("versioned", [True, False])
def test_exit_after_business_commit_before_cursor(tmp_path, versioned):
    db, path = tmp_path / "exit.db", tmp_path / "feed.jsonl"
    write(path, payload(80, **({"sync_version": 1} if versioned else {})))
    # Terminate a real interpreter at the checkpoint call, after the batch commit.
    code = """
import os, sys
from healthzip.db.repository import Repository
from healthzip.importers.incremental import import_jsonl_file
repo = Repository(sys.argv[1])
repo.upsert_sync_file = lambda *a, **kw: os._exit(71)
import_jsonl_file(sys.argv[2], repo, source_name='watch')
"""
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"))
    assert subprocess.run([sys.executable, "-c", code, str(db), str(path)], env=env).returncode == 71
    with closing(Repository(db)) as repo:
        assert repo.one("SELECT count(*) FROM sync_file")[0] == 0
        assert active(repo) == [("watch:x", 80)]
        reply, = import_jsonl_file(path, repo, source_name="watch")
        assert reply.duplicate == 1 and active(repo) == [("watch:x", 80)]
        assert repo.count("health_sample") == 1
        assert repo.one("SELECT last_offset FROM sync_file")[0] == path.stat().st_size


def test_keep_is_terminal_for_old_button_and_replays(tmp_path):
    path = tmp_path / "replace.json"
    with closing(Repository(tmp_path / "db")) as repo:
        def read(value, token=None):
            write(path, payload(value))
            return import_json_file(path, repo, source_name="source", confirm_change=token)
        read(90)
        pending, = read(75).conflicts
        assert read(75, pending["keep_current"]).kept == 1
        assert read(75, pending["confirm_change"]).kept == 1
        assert active(repo) == [("source:x", 90)]
        next_decision, = read(72).conflicts
        assert read(72, next_decision["confirm_change"]).updated == 1
        assert read(75, pending["confirm_change"]).invalid == 1
        assert active(repo) == [("source:x", 72)]


def test_cross_stream_review_token_cannot_be_reused_after_matching_value_returns(tmp_path):
    path = tmp_path / "replace.json"
    with closing(Repository(tmp_path / "db")) as repo:
        def read(value, token=None):
            write(path, payload(value, sync_version=7))
            return import_json_file(path, repo, source_name="source", confirm_change=token)
        assert read(90).new == 1
        initial, = read(75).conflicts
        assert initial["reason"] == "same_version_conflict"
        for value in (66, 90):
            pending, = read(value).conflicts
            assert read(value, pending["confirm_change"]).updated == 1
        assert read(75, initial["confirm_change"]).invalid == 1
        assert active(repo) == [("source:x", 90)]


def test_health_receiver_rejects_raw_alias_loss_before_business_write(tmp_path):
    with closing(Repository(tmp_path / "http.db")) as repo:
        body = payload(90)
        raw = json.dumps(body).replace('{"samples":', '{"deleted": [{"id":"x"}], "deleted":[], "samples":').encode()
        with pytest.raises(ValueError, match="duplicate_json_field"):
            import_json_payload(json.loads(raw), repo, source_name="watch",
                                source_ref="receiver.json", raw_bytes=raw)
        assert repo.count("health_sample") == 0
        assert repo.one("SELECT count(*) FROM ingest_event")[0] == 0


@pytest.mark.parametrize("attrs", [{"sync_version": None}, {"sync_version": -1}, {"sync_version": True}])
def test_invalid_versions_do_not_claim_an_order(tmp_path, attrs):
    with closing(Repository(tmp_path / "test.db")) as repo:
        assert import_json_payload(payload(80, **attrs), repo, source_name="watch").invalid == 1
        assert repo.count("health_sample") == 0


@pytest.mark.parametrize("broken", [b"{", b"\xff", b'{"samples":{}}', b'{"samples":[],"samples":[]}',
                                    b'{"samples":[null]}'])
def test_unreadable_line_keeps_checkpoint_and_processes_later_records(tmp_path, broken):
    path = tmp_path / "records.jsonl"
    first, fixed, later = (json.dumps(payload(n, key=k)).encode() + b"\n"
                           for k, n in (("a", 71), ("b", 72), ("c", 73)))
    path.write_bytes(first + broken + b"\n" + later)
    with closing(Repository(tmp_path / "records.db")) as repo:
        for _ in range(2):
            result = sync_folder(tmp_path, repo)
            assert result["status"] == "partial_failed"
            assert sum(row["invalid"] for row in result["batches"]) == 1
            assert repo.one("SELECT last_offset FROM sync_file")[0] == len(first)
            assert active(repo) == [("phone_export:a", 71), ("phone_export:c", 73)]
        path.write_bytes(first + fixed + later)
        assert sync_folder(tmp_path, repo)["status"] == "completed"
        assert repo.one("SELECT last_offset FROM sync_file")[0] == len(first + fixed + later)
        assert active(repo) == [("phone_export:a", 71), ("phone_export:b", 72), ("phone_export:c", 73)]
        assert repo.count("health_sample") == 3


def test_storage_decoding_error_does_not_skip_a_valid_line(tmp_path, monkeypatch):
    from healthzip.importers import incremental

    def unavailable(*args, **kwargs):
        raise json.JSONDecodeError("database state unreadable", "", 0)

    monkeypatch.setattr(incremental, "import_json_payload", unavailable)
    path = tmp_path / "source.jsonl"
    path.write_text(json.dumps(payload(88)) + "\n")
    with closing(Repository(tmp_path / "failed.db")) as repo:
        with pytest.raises(json.JSONDecodeError, match="database state unreadable"):
            import_jsonl_file(path, repo, source_name="source")
        assert tuple(repo.one("SELECT status,last_offset FROM sync_file")) == ("error", 0)
