"""A scan retry cannot change the meaning of a previously accepted file record."""

import json
import os
from contextlib import closing

import pytest

from healthzip.cli import main
from healthzip.db.repository import Repository
from healthzip.importers.incremental import import_json_payload, import_jsonl_file, sync_folder

START = "2021-02-13T22:40:00Z"
END = "2021-02-13T23:00:00Z"


def sample(value, key="x"):
    return dict(id=key, type="weight_body_mass", date=START, unit="kg", value=value)


def write(path, *payloads):
    path.write_text("".join(json.dumps(p) + "\n" for p in payloads), encoding="utf-8")


def active(repo):
    return [tuple(row) for row in repo.rows(
        "SELECT source_record_id, normalized_value FROM health_sample "
        "WHERE record_status='active' ORDER BY source_record_id"
    )]


@pytest.mark.parametrize("ext", ["json", "jsonl"])
@pytest.mark.parametrize("remove", [False, True])
def test_file_retry_and_repair_leave_newer_facts_intact(tmp_path, ext, remove):
    first = tmp_path / f"01.{ext}"
    second = tmp_path / f"02.{ext}"
    write(first, {"samples": [sample(80), sample("bad", "y")]})
    write(second, {"deleted": [{"id": "x"}]} if remove else {"samples": [sample(85)]})
    expected = [] if remove else [("phone_export:x", 85)]
    db = tmp_path / "db"
    with closing(Repository(db)) as repo:
        # This fixture explicitly defines 01 then 02 as a producer-ordered feed.
        result = sync_folder(tmp_path, repo, ordered=True)
        assert [row["status"] for row in result["batches"]] == ["partial_failed", "completed"]
        assert active(repo) == expected
        before = repo.one("SELECT COUNT(*) FROM source_revision")[0]
    with closing(Repository(db)) as repo:
        retried = sync_folder(tmp_path, repo)
        assert active(repo) == expected
        assert repo.one("SELECT COUNT(*) FROM source_revision")[0] == before
        assert retried["status"] == "partial_failed"
        assert retried["batches"][0]["duplicate"] == 1
        write(first, {"samples": [sample(80), sample(77, "y")]})
        assert sync_folder(tmp_path, repo)["status"] == "completed"
        assert active(repo) == [*expected, ("phone_export:y", 77)]
        assert repo.one("SELECT COUNT(*) FROM source_revision")[0] == before + 1


@pytest.mark.parametrize("reason", ["mtime", "copy", "rescan"])
def test_rechecking_old_jsonl_does_not_resurrect_deleted_record(tmp_path, reason):
    first, second = tmp_path / "01.jsonl", tmp_path / "02.jsonl"
    write(first, {"samples": [sample(79)]}, {"samples": [sample(80)]})
    write(second, {"deleted": [{"id": "x"}]})
    with closing(Repository(tmp_path / "db")) as repo:
        scan = sync_folder(tmp_path, repo, ordered=True)
        assert active(repo) == []
        assert [b["status"] for b in scan["batches"]] == ["completed"] * 3
        before = repo.one("SELECT COUNT(*) FROM source_revision")[0]
        if reason == "mtime":
            stat = first.stat()
            os.utime(first, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
        elif reason == "copy":
            copy = tmp_path / "copy"
            copy.write_bytes(first.read_bytes())
            copy.replace(first)
        import_jsonl_file(first, repo, source_name="phone_export",
                          source_kind="health_auto_export", rescan=reason == "rescan")
        assert active(repo) == []
        assert repo.one("SELECT COUNT(*) FROM source_revision")[0] == before
        # A different byte offset cannot prove that the source intended to restore.
        with first.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"samples": [sample(80)]}) + "\n")
        replay = sync_folder(tmp_path, repo)
        assert active(repo) == []
        token = replay["batches"][-1]["conflicts"][0]["confirm_change"]
        assert sync_folder(tmp_path, repo, confirm_change=token)["status"] == "completed"
        assert active(repo) == [("phone_export:x", 80)]


@pytest.mark.parametrize("kind", ["samples", "workouts"])
@pytest.mark.parametrize("case", ["missing_start", "bad_end", "reversed", "bad_type"])
def test_invalid_time_cannot_supersede_or_claim_version(tmp_path, kind, case):
    good = (dict(sample(71), end=END) if kind == "samples"
            else dict(id="x", name="Walk", start=START, end=END))
    start = "date" if kind == "samples" else "start"
    bad = dict(good)
    if case == "missing_start":
        del bad[start]
    elif case == "bad_end":
        bad["end"] = "unknown"
    elif case == "reversed":
        bad[start], bad["end"] = END, START
    else:
        bad[start] = 20210213
    with closing(Repository(tmp_path / "db")) as repo:
        def push(record, version):
            return import_json_payload({kind: [dict(record, sync_version=version)]},
                                       repo, source_name="phone")
        assert push(good, 1).new == 1
        result = push(bad, 2)
        assert result.status == "partial_failed"
        assert result.errors == ["invalid_timestamp"]
        assert repo.one("SELECT COUNT(*) FROM source_revision")[0] == 1
        assert push(good, 2).updated == 1


@pytest.mark.parametrize("command", ["sync-folder", "import-json"])
def test_cli_does_not_acknowledge_invalid_update_as_success(tmp_path, command, capsys):
    path = tmp_path / "01.json"
    write(path, {"samples": [sample(71), sample("bad", "y")]})
    args = ["--db-path", str(tmp_path / "db"), command,
            str(tmp_path if command == "sync-folder" else path)]
    assert main(args) != 0
    assert json.loads(capsys.readouterr().out)["status"] == "partial_failed"
    write(path, {"samples": [sample(71), sample(72, "y")]})
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "completed"


def test_jsonl_legacy_receipts_only_cover_previously_seen_lines(tmp_path):
    first = tmp_path / "01.jsonl"
    write(first, {"samples": [sample(79)]}, {"samples": [sample(80)]})
    with closing(Repository(tmp_path / "db")) as repo:
        def scan(*, ordered=False):
            return import_jsonl_file(first, repo, source_name="watch", rescan=True, ordered=ordered)
        scan(ordered=True)
        # Existing installations stored the path without the line position.
        with repo.transaction():
            repo.conn.execute("UPDATE import_batch SET source_ref=file_name")
        change = {"deleted": [{"id": "x"}]}
        source = dict(source_name="watch", source_kind="health_auto_export_jsonl")
        pending = import_json_payload(change, repo, **source)
        assert pending.invalid == 1
        approved = import_json_payload(change, repo, **source, confirm_change=pending.conflicts[0]["confirm_change"])
        assert approved.deleted == 1
        assert [r.duplicate for r in scan()] == [1, 1]
        assert active(repo) == []
        with first.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"samples": [sample(79)]}) + "\n")
        repeated = scan()
        assert not repeated[-1].new and active(repo) == []
        confirmation = repeated[-1].conflicts[0]["confirm_change"]
        restored = import_jsonl_file(first, repo, source_name="watch", confirm_change=confirmation)
        assert sum(r.new for r in restored) == 1
        assert active(repo) == [("watch:x", 79)]


def test_same_path_real_changes_can_return_to_an_earlier_value(tmp_path):
    path = tmp_path / "01.json"
    with closing(Repository(tmp_path / "db")) as repo:
        for value in (80, 85, 80):
            write(path, {"samples": [sample(value)]})
            assert sync_folder(tmp_path, repo, ordered=True)["status"] == "completed"
            assert active(repo) == [("phone_export:x", value)]
        assert repo.count("health_sample") == 3


def test_intervals_require_end_but_point_measurements_do_not(tmp_path):
    with closing(Repository(tmp_path / "db")) as repo:
        sleep = dict(id="sleep", type="HKCategoryTypeIdentifierSleepAnalysis",
                     start=START, categoryValue="HKCategoryValueSleepAnalysisAsleepCore")
        workout = dict(id="walk", name="Walk", start=START)
        result = import_json_payload({"samples": [sleep, sample(80)], "workouts": [workout]},
                                     repo, source_name="watch")
        assert result.errors == ["invalid_timestamp", "invalid_timestamp"]
        assert active(repo) == [("watch:x", 80)]
        assert repo.count("workout") == 0
