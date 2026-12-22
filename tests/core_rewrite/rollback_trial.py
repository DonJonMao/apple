"""S7 synthetic drill. Run python -B -m tests.core_rewrite.rollback_trial ../old.

The old writer only receives a disposable restore of the latest candidate backup.
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from collections import Counter
from contextlib import ExitStack, closing
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest

from healthzip.db import workspace
from healthzip.db.backup import backup_database, restore_database
from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.offline import apply_event_batch, inspect_training
from healthzip.training.offline_basis import observe_deferred
from healthzip.workflows.period_report import (
    create_report,
    explain_month,
    load_report,
    open_month,
    report_identity_for_request,
)
from healthzip.workflows.report_catalog import month_explanations, month_request
from healthzip.workflows.report_objects import audit_bundle, reconstruct_report
from tests.core_rewrite.compare_programs import CANDIDATE, build_start, run_isolated
from tests.core_rewrite.test_baseline import check_baseline
from tests.integration.test_muscle_judgment_issuance import _checked, _runtime
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    EQUIPMENT,
    _items,
    report_clock,
    training_clock,
)
from tests.muscle_judgment_knowledge_fixture import seed_muscle_judgment_knowledge
from tests.synthetic_arrival import publication_at

OLD = "f2066797b9f4a8eb356117b35841c806b1ad67c2"
DAYS = (23, 25, 27, 29)
ISSUED = "2027-01-01T00:05:00+08:00"
OLD_EDIT = "2027-01-02T13:15:00+08:00"
ORIGINALS = ("month_archive", "joint_period_report", "report_publication", "month_request",
             "report_content_object", "analysis_run")


def _snapshot(path):
    """Independent multiset of exact columns including raw UTF-8 and NULLs."""
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        db.text_factory = bytes
        return {name: Counter(db.execute(f'SELECT * FROM "{name}"')) for name, in tables}


def _equal(first, second):
    changed = sorted(name for name in first.keys() | second.keys() if first.get(name) != second.get(name))
    assert not changed, changed


def _check_prefix(before, after):
    for table in (*ORIGINALS, "source_revision", "source_publication", "fact_publication",
                  "training_event", "training_publication", "training_effect", "training_condition",
                  "training_outbox", "training_conflict", "legacy_identity", "training_session_exercise",
                  "strength_session", "strength_set", "health_sample", "ingest_event"):
        assert before[table] <= after[table], table


def _check_old_edit(path, before, after):
    """A note invalidates currently fresh runs. All issued bytes stay frozen."""
    extra = {"training_event", "training_event_set_candidate", "training_effect", "training_invalidation",
             "training_publication", "fact_publication"}
    updates = {"analysis_run", "schema_meta", "sqlite_sequence", "strength_set"}
    assert before.keys() == after.keys()
    assert {t for t in before if before[t] != after[t]} == extra | updates
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        def change(table):
            columns = [r[1] for r in db.execute(f"PRAGMA table_info({table})")]
            removed, = (before[table] - after[table]).elements()
            added, = (after[table] - before[table]).elements()
            old, new = (dict(zip(columns, row, strict=True)) for row in (removed, added))
            return old, {k: (old[k], new[k]) for k in old if old[k] != new[k]}

        for table in extra:
            assert before[table] <= after[table]
            row, = (after[table] - before[table]).elements()
            assert table == "fact_publication" or b"old-note" in row
        stamp = OLD_EDIT.encode()
        old, fields = change("analysis_run")
        assert old["cutoff_time"] == b"2027-01-01T00:00:00+08:00"
        assert fields == {"invalidated_at": (None, stamp)}
        old, fields = change("strength_set")
        assert old["set_uuid"] == b"set29"
        assert fields == {"notes": (None, "旧版核对".encode()), "revision": (4, 5),
                          "available_at": (b"2026-12-29T18:05:45+08:00", stamp)}
        old, fields = change("schema_meta")
        assert old["key"] == b"training_data_version"
        assert fields == {"value": (old["value"], str(int(old["value"]) + 1).encode())}
        old, fields = change("sqlite_sequence")
        assert old["name"] == b"fact_publication" and fields == {"seq": (old["seq"], old["seq"] + 1)}


def _initial(root):
    seed = root / "origin"
    original = seed / "synthetic.db"
    before = _snapshot(original)
    initial = backup_database(original, root / "before.db")
    candidate = restore_database(initial, root / "candidate.db")
    _equal(before, _snapshot(initial))
    _equal(before, _snapshot(candidate))
    check_baseline(candidate, json.loads((seed / "report.json").read_bytes()))
    client = root / "client"
    client.mkdir()
    (client / "pending-before.json").write_bytes((seed / "phone.json").read_bytes())
    with closing(Repository(candidate)) as repo:
        args = dict(set_id="P2", changes={"notes": "未提交草稿"}, base_revision=1)
        args["expected_basis"] = observe_deferred(TrainingService(repo), "edit_set", args)
        draft = dict(workspace_uuid=repo.workspace_uuid, activation_id=repo.activation_id,
                     operation="edit_set", arguments=args)
        (client / "draft.json").write_text(json.dumps(draft, ensure_ascii=False))
    _equal(before, _snapshot(candidate))


def _write_sets(repo, root):
    service = TrainingService(repo)
    key, kind, *_ = EQUIPMENT[BENCH]
    with training_clock("2026-12-23T17:00:00+08:00"):
        service.create_equipment(key, kind, equipment_id=key, event_id="fixture-equipment")
    item, = _items([BENCH], CHEST)
    for reps, day in enumerate(DAYS, 8):
        start = f"2026-12-{day}T18:"
        session, exercise, uid = f"session{day}", f"exercise{day}", f"set{day}"
        with training_clock(start + "00:00+08:00") as clock:
            service.start_session("切换演练", started_at=start + "00:00+08:00",
                session_id=session, event_id=f"start{day}", session_goals={"muscle_target_ids": [CHEST]})
            service.add_exercise(session, BENCH, item["condition"], item["targets"], populate_sets=False,
                                 session_exercise_id=exercise, event_id=f"bench{day}")
            clock[0] = datetime.fromisoformat(start + "05:45+08:00")
            actual = dict(set_type="work", completion_state="completed", load_value=60, load_unit="kg",
                          reps=reps, rir=2, quality_status="acceptable", pain_flag=False,
                          started_at=start + "03:00+08:00", ended_at=start + "03:40+08:00")
            args = dict(session_exercise_id=exercise, set_id=uid, actual=actual, expected_exercise_revision=1)
            if day != 29:
                service.add_set(**args, event_id=f"add{day}")
            else:
                args["expected_basis"] = observe_deferred(service, "add_set", args)
                packet = dict(protocol=2, device_id="phone", workspace_uuid=repo.workspace_uuid,
                              activation_id=repo.activation_id, events=[dict(event_id="add29",
                              operation="add_set", arguments=args)])
                (root / "client/pending-after.json").write_text(json.dumps(packet))
                apply_event_batch(repo, **packet)  # Device never receives the response.
                service.edit_set(uid, {"reps": 12}, base_revision=1, event_id="replace29")
                service.delete_set(uid, base_revision=2, event_id="remove29")
                service.undo_event("remove29", base_revision=3, event_id="restore29")
                service.add_set(exercise, dict(actual, reps=4, rir=0, started_at=start + "05:00+08:00",
                    ended_at=start + "05:44+08:00"), set_id="tombstone", event_id="new-extra")
                service.delete_set("tombstone", base_revision=1, event_id="delete-extra")
            clock[0] = datetime.fromisoformat(start + "25:00+08:00")
            service.end_session(session, ended_at=start + "25:00+08:00", event_id=f"end{day}")


def _reports(repo, root, *, issue=False):
    def month(name, key):
        original = name == "2026-11"
        cutoff = ("2026-12" if original else "2027-01") + "-01T00:00:00+08:00"
        knowledge = root / ("origin/missing" if original else "knowledge")
        return create_report(repo, dict(cutoff_time=cutoff, timezone="Asia/Shanghai"),
            report_month=name, period="month", request_id=key, knowledge_root=knowledge, include_details=True)

    old = json.loads((root / "origin/report.json").read_bytes())
    assert month("2026-11", "original") == month("2026-11", "reopen") == old
    new = month("2026-12", "candidate")
    assert month("2026-12", "candidate-reopen") == new
    for report in (old, new):
        rid = report["report_id"]
        assert open_month(repo, report["report_month"], include_details=True) == report
        bundle = audit_bundle(repo, rid)
        assert load_report(repo, rid, include_details=True) == reconstruct_report(bundle) == report
        raw = repo.one("SELECT CAST(markdown AS BLOB) FROM joint_period_report WHERE report_id=?", (rid,))[0]
        assert raw == report["markdown"].encode() and report["fact_evidence"]
        assert bundle["content_objects"] and report["publication_snapshot"]["sequence"] > 0
        if issue:
            print(json.dumps(dict(month=report["report_month"], report_id=rid, objects=len(bundle["content_objects"]),
                signature=report["receipt_digest"], body_sha256=sha256(raw).hexdigest(),
                fact_evidence=report["fact_evidence"], publication=report["publication_snapshot"])))
    expected = {f"set{day}" for day in DAYS}
    assert expected == set(new["calendar_facts"]["periods"][-1]["training"]["work_set_ids"])
    calls = []

    def controlled(_endpoint, _config, body, _timeout):
        assert issue and not calls, "duplicate explanation request"
        calls.append(body)
        return _checked(body)

    rid = new["report_id"]
    request = _runtime(controlled)

    def explain():
        return explain_month(repo, rid, judgment_request=request, request_id="explain",
            request_owner="trial", request_scope="month", knowledge_root=root / "knowledge")

    if issue:
        assert explain() == explain() == open_month(repo, "2026-12")
    else:
        # A new process has a different, in-memory browser grant. The old
        # receipt remains readable but a different grant cannot reuse its ID.
        with pytest.raises(ValueError, match="identity_reused_with_different_inputs"):
            explain()
    receipt = month_request(repo, report_identity_for_request("explain"))
    assert receipt["explanation_status"] == "completed", receipt
    assert len(calls) == int(issue)
    attachment, = month_explanations(repo, new)
    judgment, = attachment["muscle_judgments"]
    assert judgment["source_refs"] and judgment["status"] == "completed"
    assert expected <= {entry["id"] for entry in judgment["input_record_refs"].values()}
    if issue:
        print(json.dumps(dict(explanations=1, simulated_calls=len(calls), sources=len(judgment["source_refs"]),
                              records=len(judgment["input_record_refs"]), request=receipt["request_key"])))
    assert [repo.one(f"SELECT count(*) FROM {t}")[0] for t in ORIGINALS[:4]] == [2, 2, 2, 3]


def _issue(root):
    from healthzip.knowledge import KnowledgeWorkbench

    # Keep synthetic method approvals before the synthetic reporting month
    # even when the drill is repeated on a later calendar date.
    with ExitStack() as seed:
        for module in ("healthzip.knowledge.store", "healthzip.knowledge.core",
                       "healthzip.knowledge.muscle_judgment", "tests.muscle_judgment_knowledge_fixture"):
            seed.enter_context(patch(f"{module}.now", return_value="2026-10-01T00:00:00+00:00"))
        seed_muscle_judgment_knowledge(root / "knowledge")
    with closing(Repository(root / "candidate.db")) as repo:
        _write_sets(repo, root)
        with report_clock(ISSUED), publication_at(ISSUED), patch("healthzip.knowledge.KnowledgeWorkbench",
                lambda path, **kw: KnowledgeWorkbench(path, environment_kind="synthetic_test", **kw)):
            _reports(repo, root, issue=True)
    _check_prefix(_snapshot(root / "before.db"), _snapshot(root / "candidate.db"))


def _expectations(old_write):
    events = {"fixture-equipment": ("create_equipment", "equipment", EQUIPMENT[BENCH][0], 1)}
    for day in DAYS:
        session = f"session{day}"
        action = "close_session_pretraining_review"
        boundary = sha256(json.dumps(["session-pretraining-review-1.0.0", "local", action, session]).encode()).hexdigest()
        events[boundary] = (action, "session_pretraining_review", session, None)
        events[f"start{day}"] = ("start_session", "session", session, 1)
        events[f"bench{day}"] = ("add_exercise", "session_exercise", f"exercise{day}", 1)
        events[f"add{day}"] = ("add_set", "set", f"set{day}", 1)
        events[f"end{day}"] = ("update_session", "session", session, 2)
    events.update({
        "replace29": ("edit_set", "set", "set29", 2),
        "remove29": ("delete_set", "set", "set29", 3),
        "restore29": ("undo_event", "set", "set29", 4),
        "new-extra": ("add_set", "set", "tombstone", 1),
        "delete-extra": ("delete_set", "set", "tombstone", 2),
    })
    if old_write:
        events["old-note"] = ("edit_set", "set", "set29", 5)
    return events


def _ledger(path, *, old_write=False):
    expected = _expectations(old_write)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("ATTACH DATABASE ? AS prior", (path.with_name("before.db").as_uri() + "?mode=ro",))
        assert dict(db.execute("SELECT key,value FROM schema_meta WHERE key IN "
            "('schema_version','repository_migration_revision')")) == {
                "schema_version": "5", "repository_migration_revision": "18"}
        assert db.execute("SELECT event_id FROM training_conflict WHERE resolved_by_event_id IS NULL").fetchall() == [
            ("stale",)]
        effects = db.execute("""SELECT kind,identity,revision,event_id FROM training_effect
            EXCEPT SELECT kind,identity,revision,event_id FROM prior.training_effect""").fetchall()
        assert set(effects) == {(kind, uid, rev, event) for event, (_, kind, uid, rev) in expected.items()
                                if kind in {"set", "session", "session_exercise"}}
        entries = db.execute("""SELECT event_id,action,entity_type,entity_id,base_revision,result_json,status,
            sealed,published_at,publication_id,recorded_at FROM training_event LEFT JOIN training_publication
            USING(event_id) LEFT JOIN fact_publication USING(sequence)
            WHERE event_id NOT IN (SELECT event_id FROM prior.training_event) ORDER BY sequence""").fetchall()
        assert {row[0] for row in entries} == expected.keys()
        for event, action, kind, uid, base, raw, status, sealed, published, proof, recorded in entries:
            receipt = json.loads(raw)
            rev = receipt.get("revision")
            assert (action, kind, uid, rev) == expected[event], event
            assert (base, status, sealed) == (rev - 1 if rev and rev > 1 else None, "applied", 1)
            assert proof and published == recorded
            assert receipt["event_id"] == receipt["request_event_id"] == event
            if kind == "set":
                assert receipt["set_uuid"] == uid and receipt["load_unit"] == "kg"
                assert bool(receipt["deleted_at"]) == (event in ("remove29", "delete-extra"))
                if uid == "set29":
                    assert receipt["reps"] == (11 if rev == 1 else 12)
            elif kind == "session_pretraining_review":
                assert receipt["boundary"]["event_id"] == "add" + uid[-2:]
        actual = db.execute("""SELECT session_uuid,x.session_exercise_id,set_uuid,x.revision,x.reps,x.load_value,
            x.load_unit,x.rir,x.deleted_at IS NOT NULL,x.notes,x.started_at,x.ended_at FROM strength_set x
            JOIN strength_session s ON s.id=x.session_id JOIN training_session_exercise t
            ON t.id=x.session_exercise_id AND t.session_id=s.id JOIN training_effect e
            ON e.kind='set' AND e.identity=x.set_uuid AND e.revision=x.revision JOIN training_condition c
            ON c.version_id=e.condition_version_id AND c.instance_id=t.id AND c.snapshot=x.condition_json
            WHERE s.session_status='completed' AND s.revision=2 AND s.session_uuid LIKE 'session%'
            ORDER BY x.id""").fetchall()
        expected_rows = []
        for reps, day in zip((8, 9, 10, 12), DAYS, strict=True):
            stamp = f"2026-12-{day}T18:03:"
            expected_rows.append((f"session{day}", f"exercise{day}", f"set{day}", 4 + old_write if day == 29 else 1,
                reps, "60", "kg", 2, 0, "旧版核对" if old_write and day == 29 else None,
                stamp + "00+08:00", stamp + "40+08:00"))
        expected_rows.append(("session29", "exercise29", "tombstone", 2, 4, "60", "kg", 0, 1, None,
                              "2026-12-29T18:05:00+08:00", "2026-12-29T18:05:44+08:00"))
        assert actual == expected_rows, actual
        assert db.execute("SELECT count(*) FROM strength_set").fetchone()[0] == 11
        assert not db.execute("SELECT 1 FROM fact_publication WHERE sealed<>1 OR published_us IS NULL").fetchall()
    with closing(Repository(path, read_only=True)) as reader:
        for event, *_, raw, status, sealed, published, proof, recorded in entries:
            original = json.loads(raw)
            response = inspect_training(reader, {"event_id": event})
            assert response["status"] == status and {k: response["result"][k] for k in original} == original
    print(json.dumps(dict(new_events=len(entries), effects=len(effects), work_sets=len(actual)-1,
                          old_write=old_write, latest_rev=expected_rows[-2][3])))


def _phone(repo, root, *, revision=4, restored=False):
    for phase, event, target, reps in (("before", "E", "P1", 8), ("after", "add29", "set29", 11)):
        packet = json.loads((root / "client" / f"pending-{phase}.json").read_bytes())
        command, = packet["events"]
        assert command["event_id"] == event and packet["workspace_uuid"] == repo.workspace_uuid
        if restored:
            assert packet["activation_id"] != repo.activation_id
            try:
                apply_event_batch(repo, **packet)
            except TrainingError as error:
                assert "启用代次" in str(error)
            else:
                raise AssertionError("old activation accepted")
        else:
            assert packet["activation_id"] == repo.activation_id
        receipt = inspect_training(repo, dict(event_id=event, device_id=packet["device_id"], packet=command))
        assert receipt["verified"] and receipt["status"] == "applied"
        result, current = receipt["result"], receipt["current"]
        assert (result["set_uuid"], result["revision"], result["reps"]) == (target, 1, reps)
        assert current["set_uuid"] == target and current["revision"] == (4 if phase == "before" else revision)
        raw = json.loads(repo.one("SELECT result_json FROM training_event WHERE event_id=?", (event,))[0])
        assert {key: result[key] for key in raw} == raw
        retry, = apply_event_batch(repo, **dict(packet, activation_id=repo.activation_id))["results"]
        assert retry["result"] == dict(result, replayed=True)
        assert retry["digest"] == receipt["digest"] and retry["current"] == current


def _restart(root):
    candidate = root / "candidate.db"
    committed = _snapshot(candidate)
    with closing(Repository(candidate)) as repo:
        _phone(repo, root)
        _reports(repo, root)
    _equal(committed, _snapshot(candidate))
    _ledger(candidate)
    latest = backup_database(candidate, root / "latest.db")
    scratch = restore_database(latest, root / "scratch.db")
    _equal(committed, _snapshot(latest))
    _equal(committed, _snapshot(scratch))


def _old_writer(root):
    path = root / "scratch.db"
    saved = _snapshot(path)
    with closing(Repository(path, read_only=True)) as reader:
        _reports(reader, root)
    _equal(saved, _snapshot(path))
    with closing(Repository(path)) as repo:
        _phone(repo, root)
        _reports(repo, root)
        _equal(saved, _snapshot(path))
        with training_clock(OLD_EDIT):
            answer = TrainingService(repo).edit_set("set29", {"notes": "旧版核对"}, base_revision=4, event_id="old-note")
            assert answer["revision"] == 5 and answer["reps"] == 12
    _ledger(path, old_write=True)


def _reopen(root):
    scratch = root / "scratch.db"
    latest, after = _snapshot(root / "latest.db"), _snapshot(scratch)
    _equal(latest, _snapshot(root / "candidate.db"))
    _check_old_edit(scratch, latest, after)
    with closing(Repository(scratch)) as repo:
        _phone(repo, root, revision=5)
        _reports(repo, root)
        replay = TrainingService(repo).edit_set("set29", {"notes": "旧版核对"}, base_revision=4, event_id="old-note")
        assert replay["replayed"] and replay["revision"] == 5
    _equal(after, _snapshot(scratch))
    _ledger(scratch, old_write=True)


def _recover(root):
    restored = restore_database(root / "latest.db", root / "repaired.db")
    before = _snapshot(root / "latest.db")
    _equal(before, _snapshot(restored))
    state = workspace.activate(restored)
    with closing(Repository(restored, expected_activation=state["activation_id"])) as repo:
        _phone(repo, root, restored=True)
        _reports(repo, root)
    after = _snapshot(restored)
    _equal({k: v for k, v in before.items() if k != "schema_meta"},
           {k: v for k, v in after.items() if k != "schema_meta"})
    changed = {key for key, value in after["schema_meta"] - before["schema_meta"]}
    assert changed == {b"selector", b"activation_source", b"activation_id"}, changed
    _ledger(restored)


def run(old_root, root):
    actual = subprocess.check_output(["git", "-C", str(old_root), "rev-parse", "HEAD"], text=True).strip()
    assert actual == OLD, actual
    build_start(old_root, root / "origin")
    pending = {}
    for name in PHASES:
        print(name, flush=True)
        checkout = old_root if name == "old_writer" else CANDIDATE
        run_isolated(checkout, root / name, __file__, "--phase", name)
        preserved = {p.name: p.read_bytes() for p in (root / "client").iterdir()}
        assert all(preserved[k] == v for k, v in pending.items())
        pending = preserved
    assert pending.keys() == {"draft.json", "pending-before.json", "pending-after.json"}
    _equal(_snapshot(root / "before.db"), _snapshot(root / "origin/synthetic.db"))
    _equal(_snapshot(root / "latest.db"), _snapshot(root / "candidate.db"))
    print("S7 passed", OLD, flush=True)


PHASES = dict(initial=_initial, issue=_issue, restart=_restart, old_writer=_old_writer,
              reopen=_reopen, recover=_recover)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--phase"]:
        import os

        from healthzip.db import repository

        def offline(event, args):
            if event in {"socket.connect", "socket.getaddrinfo"}:
                raise AssertionError("network forbidden in rollback drill")

        sys.addaudithook(offline)
        assert Path(repository.__file__).resolve().is_relative_to(Path(os.environ["HEALTHZIP_CHECKOUT"]))
        assert Path.home() == Path.cwd() and Path.home().name == sys.argv[2]
        PHASES[sys.argv[2]](Path.home().parent)
    else:
        with TemporaryDirectory(prefix="rollback-synthetic-") as folder:
            run(Path(sys.argv[1]).resolve(), Path(folder))
