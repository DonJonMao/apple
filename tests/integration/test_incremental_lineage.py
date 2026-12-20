"""Cross-file delivery must not manufacture a revision or a causal order."""

import json
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.importers.incremental import (
    import_json_file,
    import_json_payload,
    import_jsonl_file,
    sync_folder,
)


def payload(value, *, key="x", workout=False, **event):
    item = dict(id=key, **event)
    if value is None:
        return {"deleted": [dict(item, kind="workout" if workout else "sample")]}
    start = "2024-03-05T16:00:00Z"
    if workout:
        return {"workouts": [dict(item, start=start, end="2024-03-05T16:45:00Z",
                                  name="Walk", energy={"qty": value, "units": "kcal"})]}
    return {"samples": [dict(item, type="weight_body_mass", date=start, unit="kg", value=value)]}


def event(value, event_id, previous, **kwargs):
    return payload(value, sync_event_id=event_id, sync_previous_event_id=previous, **kwargs)


def active(repo, workout=False):
    table, column = ("workout", "energy_value") if workout else ("health_sample", "normalized_value")
    return [tuple(row) for row in repo.rows(
        f"SELECT source_record_id,{column} FROM {table} WHERE record_status='active' ORDER BY 1"
    )]


def write(path, *records):
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf8")


@pytest.mark.parametrize("ext", ["json", "jsonl"])
@pytest.mark.parametrize("workout", [True, False])
@pytest.mark.parametrize("replacement", [85, None])
def test_renamed_legacy_unit_cannot_revert_a_later_change(tmp_path, ext, workout, replacement):
    first = tmp_path / f"first.{ext}"
    write(first, payload(80, workout=workout))
    with closing(Repository(tmp_path / "db")) as repo:
        sync_folder(tmp_path, repo)
        # Crossing from a file to a direct call now requires an explicit handover.
        change = payload(replacement, workout=workout)
        pending = import_json_payload(change, repo, source_name="phone_export")
        assert pending.errors == ["unknown_sync_order"]
        approved = import_json_payload(change, repo, source_name="phone_export",
                                       confirm_change=pending.conflicts[0]["confirm_change"])
        assert approved.updated + approved.deleted == 1
        before = repo.one("SELECT count(*) FROM source_revision")[0]
    moved = first.rename(tmp_path / f"renamed.{ext}")
    # Repacking changes the whole payload and byte offset, not the observation.
    extra = payload(78, key="other", workout=workout)
    original = payload(80, workout=workout)
    if ext == "json":
        name = next(iter(original))
        write(moved, {name: extra[name] + original[name]})
    else:
        write(moved, extra, original)
    with closing(Repository(tmp_path / "db")) as repo:
        scan = sync_folder(tmp_path, repo)
        assert sum(b["duplicate"] for b in scan["batches"]) == 1
        assert active(repo, workout) == [("phone_export:other", 78)] + (
            [] if replacement is None else [("phone_export:x", replacement)]
        )
        assert repo.one("SELECT count(*) FROM source_revision")[0] == before + 1


@pytest.mark.parametrize("workout", [True, False])
def test_event_chain_orders_replays_deletes_and_forks(tmp_path, workout):
    with closing(Repository(tmp_path / "db")) as repo:
        def send(value, identity, previous, source="phone", **kwargs):
            return import_json_payload(event(value, identity, previous, workout=workout, **kwargs),
                                       repo, source_name=source)

        assert send(85, "B", "A").errors == ["missing_sync_predecessor"]
        assert active(repo, workout) == []
        assert send(80, "A", None).new == 1
        assert send(85, "B", "A").updated == 1
        assert send(85, "B", "A").duplicate == 1
        assert send(80, "A", None).duplicate == 1
        assert send(85, "B", None).errors == ["sync_event_conflict"]
        assert send(90, "B", "A").errors == ["sync_event_conflict"]
        assert send(88, "B", None, key="other").errors == ["sync_event_conflict"]
        assert send(90, "fork", "A").errors == ["sync_predecessor_conflict"]
        assert active(repo, workout) == [("phone:x", 85)]
        assert send(None, "C", "B").deleted == 1
        assert send(85, "B", "A").duplicate == 1
        assert send(90, "fork", "B").invalid == 1
        assert active(repo, workout) == []
        assert send(80, "D", "C").new == 1
        assert send(None, "C", "B").duplicate == 1
        assert send(81, "A", None, source="another").new == 1
        assert active(repo, workout) == [("another:x", 81), ("phone:x", 80)]
        assert import_json_payload(payload(None, workout=workout), repo, source_name="phone").invalid
        assert active(repo, workout) == [("another:x", 81), ("phone:x", 80)]


@pytest.mark.parametrize("data", [
    {"sync_event_id": "A"}, {"sync_previous_event_id": None},
    {"sync_event_id": "A", "sync_previous_event_id": "A"},
    {"sync_event_id": "", "sync_previous_event_id": None},
    {"sync_event_id": "A", "sync_previous_event_id": 3},
    {"sync_event_id": 2, "sync_previous_event_id": None},
    {"sync_event_id": "A", "sync_previous_event_id": None, "sync_version": 1},
])
def test_invalid_event_cannot_fall_back_to_legacy(tmp_path, data):
    with closing(Repository(tmp_path / "db")) as repo:
        assert import_json_payload(payload(80, **data), repo, source_name="phone").invalid == 1
        assert not active(repo)


def test_jsonl_waits_for_parent_across_restart(tmp_path):
    path = tmp_path / "observations.jsonl"
    write(path, event(85, "B", "A"), event(None, "C", "B"))
    with closing(Repository(tmp_path / "db")) as repo:
        assert import_jsonl_file(path, repo, source_name="phone")[0].invalid == 1
        assert repo.one("SELECT last_offset FROM sync_file")[0] == 0
        assert not active(repo)
    with closing(Repository(tmp_path / "db")) as repo:
        import_json_payload(event(80, "A", None), repo, source_name="phone",
                            source_kind="health_auto_export_jsonl")
        first, second = import_jsonl_file(path, repo, source_name="phone")
        assert first.updated == second.deleted == 1
        assert not active(repo)
        assert import_jsonl_file(path, repo, source_name="phone") == []


def test_unknown_legacy_replacement_can_be_confirmed_only_against_the_same_head(tmp_path):
    first, second = tmp_path / "first.json", tmp_path / "second.json"
    with closing(Repository(tmp_path / "db")) as repo:
        def read(path, data, *, ordered=False):
            write(path, data)
            return import_json_file(path, repo, source_name="phone", ordered=ordered)

        assert read(first, payload(80)).new == 1
        conflict = read(second, payload(90))
        assert conflict.errors == ["unknown_sync_order"]
        previous = conflict.conflicts[0]["current_event_id"]
        assert active(repo) == [("phone:x", 80)]
        assert read(first, payload(82), ordered=True).updated == 1
        assert read(second, event(90, "confirmed", previous)).invalid == 1
        assert active(repo) == [("phone:x", 82)]
        updated = read(second, payload(90)).conflicts[0]["current_event_id"]
        assert updated != previous
        assert read(second, event(90, "confirmed-again", updated)).updated == 1
        assert active(repo) == [("phone:x", 90)]


@pytest.mark.parametrize("value", [85, None])
def test_first_scan_file_order_cannot_authorize_changes(tmp_path, value):
    one, two = tmp_path / "01.json", tmp_path / "02.json"
    write(one, payload(80))
    write(two, payload(value))
    with closing(Repository(tmp_path / "db")) as repo:
        initial = sync_folder(tmp_path, repo)
        assert initial["status"] == "partial_failed"
        assert active(repo) == [("phone_export:x", 80)]
        review = initial["batches"][1]["conflicts"][0]
        assert review["file"] == two.name
        assert review["reason"] == "unknown_sync_order"
        # Authorization is bound to the proposed value or deletion, and current history.
        write(two, payload(90))
        assert sync_folder(tmp_path, repo, confirm_change=review["confirm_change"])["status"] == "partial_failed"
        assert active(repo) == [("phone_export:x", 80)]
        write(two, payload(value))
        assert sync_folder(tmp_path, repo, confirm_change=review["confirm_change"])["status"] == "completed"
        assert active(repo) == ([] if value is None else [("phone_export:x", value)])


def test_cli_confirmation_and_inapplicable_repeated_code(tmp_path, capsys):
    from healthzip.cli import main

    path = tmp_path / "input.json"
    args = ["--db-path", str(tmp_path / "db"), "import-json", str(path)]
    write(path, payload(80))
    assert main(args) == 0
    capsys.readouterr()
    write(path, payload(85))
    assert main(args) == 1
    review = json.loads(capsys.readouterr().out)["conflicts"][0]
    assert "--confirm-change" in review["guidance"]
    args += ["--confirm-change", review["confirm_change"]]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["updated"] == 1
    write(path, payload(None))
    assert main(args) == 1
    assert json.loads(capsys.readouterr().out)["deleted"] == 0


def test_rollback_cannot_consume_receipt(tmp_path):
    import sqlite3

    with closing(Repository(tmp_path / "db")) as repo:
        def push(data):
            return import_json_payload(data, repo, source_name="phone")

        push(event(80, "A", None))
        repo.conn.execute("""CREATE TRIGGER fail_receipt BEFORE INSERT ON sync_event_receipt
                             BEGIN SELECT RAISE(ABORT, 'simulated storage failure'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="simulated"):
            push(event(85, "B", "A"))
        assert active(repo) == [("phone:x", 80)]
        assert repo.one("SELECT COUNT(*) FROM sync_event_receipt")[0] == 1
        assert repo.one("SELECT COUNT(*) FROM source_revision")[0] == 1
        repo.conn.execute("DROP TRIGGER fail_receipt")
        assert push(event(85, "B", "A")).updated == 1


def test_source_event_collisions_do_not_depend_on_arrival_order_within_a_batch(tmp_path):
    with closing(Repository(tmp_path / "db")) as repo:
        rows = [event(v, "A", None)["samples"][0] for v in (80, 85)]
        for order in (rows, rows[::-1]):
            result = import_json_payload({"samples": order}, repo, source_name="phone")
            assert result.errors == ["sync_event_conflict"] * 2
            assert not active(repo)
        assert import_json_payload(event(80, "A", None), repo, source_name="phone").new == 1


def test_only_one_of_two_competing_successors_can_advance_history(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = tmp_path / "db"
    with closing(Repository(path)) as repo:
        import_json_payload(event(80, "A", None), repo, source_name="phone")
    start = Barrier(2)

    def concurrent_update(value):
        with closing(Repository(path)) as repo:
            start.wait(timeout=30)
            return import_json_payload(event(value, str(value), "A"), repo, source_name="phone")

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(concurrent_update, [81, 82]))
    assert sum(r.updated for r in results) == 1
    assert [r.errors for r in results if r.invalid] == [["sync_predecessor_conflict"]]
    with closing(Repository(path)) as repo:
        assert repo.one("SELECT COUNT(*) FROM sync_event_receipt")[0] == 2
        winner = 81 if results[0].updated else 82
        assert active(repo) == [("phone:x", winner)]


def test_middle_rewrite_cannot_pass_as_verified_append(tmp_path):
    path = tmp_path / "stream.jsonl"
    first = dict(payload(70, key="first"), padding=" " * 20_000)
    last = dict(payload(70, key="last"), padding=" " * 20_000)
    write(path, first, payload(80), last)
    with closing(Repository(tmp_path / "db")) as repo:
        assert sync_folder(tmp_path, repo)["status"] == "completed"
        write(path, first, payload(81), last, payload(90))
        scan = sync_folder(tmp_path, repo)
        assert scan["status"] == "partial_failed"
        assert scan["batches"][-1]["errors"] == ["unknown_sync_order"]
        assert active(repo)[-1] == ("phone_export:x", 80)
        assert repo.one("SELECT last_offset FROM sync_file")[0] == len(json.dumps(first)) + 1


def test_retry_does_not_convert_an_http_replay_into_an_ordered_local_command(tmp_path):
    with closing(Repository(tmp_path / "db")) as repo:
        def push(value, filename):
            return import_json_payload(payload(value), repo, source_name="phone", source_ref=filename)

        assert push(80, "first.json").new == 1
        assert push(90, "inbox.json").errors == ["unknown_sync_order"]
        pending = import_json_payload(payload(None), repo, source_name="phone")
        assert pending.errors == ["unknown_sync_order"]
        approved = import_json_payload(payload(None), repo, source_name="phone",
                                       confirm_change=pending.conflicts[0]["confirm_change"])
        assert approved.deleted == 1
        assert push(80, "another.json").duplicate == 1
        assert not active(repo)


def test_first_numeric_version_must_not_replace_unknown_legacy_head(tmp_path):
    path = tmp_path / "export.json"
    with closing(Repository(tmp_path / "db")) as repo:
        def read(value, **options):
            write(path, value)
            return import_json_file(path, repo, source_name="phone", **options)

        read(payload(80))
        proposed = payload(81, sync_version=5)
        conflict = read(proposed).conflicts[0]
        assert "80" in conflict["current"] and "81" in conflict["incoming"]
        assert active(repo) == [("phone:x", 80)]
        assert read(proposed, confirm_change=conflict["confirm_change"]).updated == 1
        assert read(payload(75, sync_version=4)).stale == 1
        assert read(payload(85, sync_version=6)).updated == 1
        assert read(payload(None)).errors == ["missing_sync_version"]


def test_deletion_before_first_observation_survives_legacy_upgrade(tmp_path):
    path = tmp_path / "legacy.db"
    with closing(Repository(path)) as repo:
        assert import_json_payload(payload(None), repo, source_name="phone").duplicate == 1
        # Simulate the previous schema, which had only the generic ingest receipt.
        with repo.transaction():
            repo.conn.execute("DROP TABLE sync_event_receipt")
            repo.conn.execute("UPDATE schema_meta SET value='14' WHERE key='repository_migration_revision'")
    renamed = tmp_path / "late.json"
    write(renamed, payload(80))
    with closing(Repository(path)) as repo:
        assert import_json_file(renamed, repo, source_name="phone").errors == ["unknown_sync_order"]
        assert not active(repo)


def test_stable_entity_and_immutable_event_are_both_required(tmp_path):
    import sqlite3

    with closing(Repository(tmp_path / "db")) as repo:
        anonymous = event(80, "A", None)
        del anonymous["samples"][0]["id"]
        result = import_json_payload(anonymous, repo, source_name="phone")
        assert result.errors == ["missing_sync_entity_id"]
        assert import_json_payload(event(80, "A", None), repo, source_name="phone").new == 1
        for sql in ("UPDATE sync_event_receipt SET event_id='B'", "DELETE FROM sync_event_receipt"):
            with pytest.raises(sqlite3.IntegrityError, match="immutable_sync_receipt"), repo.transaction():
                repo.conn.execute(sql)
        assert import_json_payload(event(85, "B", "A"), repo, source_name="phone").updated == 1
