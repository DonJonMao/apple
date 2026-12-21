"""Run with python -m tests.reliability.calendar_run NEW_OUTPUT_DIRECTORY.

Compressed backfill, real transactions and wall clocks.  The calendar model
decides values, revisions and input identities before every product call.
"""
from __future__ import annotations

import hashlib
import json
import resource
import statistics
import sys
from collections import Counter
from contextlib import closing
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from time import perf_counter

from healthzip.db.backup import backup_database, restore_database
from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.training.workbench import execute_command
from healthzip.workflows.period_report import create_report, load_report

from .calendar_model import FIRST, TOTAL, cycle, week_slots
from .ledger import Book, Intent, Set


def now():
    return datetime.now(timezone.utc).isoformat()


def emit(**values):
    print(json.dumps(values, ensure_ascii=False), flush=True)


def fingerprint():
    files = [p for p in Path("src").rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    files.extend(Path(__file__).parent / f for f in ("ledger.py", "calendar_model.py", "calendar_run.py"))
    return hashlib.sha256(b"".join(p.read_bytes() for p in sorted(files))).hexdigest()


def check_condition(slot, condition):
    expected = {**slot.condition(), "exercise_id": slot.catalog, "definition_version": 1,
                "measurement_mode": "repetitions"}
    for key, value in expected.items():
        assert condition[key] == value, (slot, key, condition[key], value)


def check_set(slot, row, value, revision):
    expected = {
        **actual(value), "set_uuid": slot.uid, "exercise_id": slot.catalog,
        "set_number": slot.number + 1, "session_exercise_id": value.owner,
        "revision": revision, "load_basis": value.basis, "source_method": "manual",
        "pain_flag": None, "rpe": None, "stop_reason": None,
    }
    for k, v in expected.items():
        assert row[k] == v, (slot.uid, k, row[k], v)
    assert bool(row["deleted_at"]) == value.deleted
    assert Decimal(str(row["weight_kg"])) == value.kilograms
    check_condition(slot, row.get("condition") or json.loads(row["condition_json"]))


def actual(value):
    return {
        "started_at": value.actual.isoformat(),
        "ended_at": (value.actual + timedelta(seconds=38)).isoformat(),
        "load_unit": value.unit, "load_value": str(value.weight), "completion_state": value.state,
        "reps": value.reps, "set_type": "work", "rir": value.rir,
    }


def apply(svc, request, *, exact_base=True):
    uid = request.target
    kwargs = {"base_revision": request.base, "event_id": request.key}
    if request.action == "edit":
        return svc.edit_set(uid, {"reps": request.value}, **kwargs)
    if request.action == "delete":
        return svc.delete_set(uid, **kwargs)
    if request.action == "undo":
        return svc.undo_event(request.value, base_revision=request.base if exact_base else None,
                              event_id=request.key)
    assert request.action == "create"
    return svc.add_set(request.value.owner, actual(request.value), set_id=uid, event_id=request.key)


def check_history(rows, expected, *, report=False):
    assert len(rows) == len(expected), (len(rows), len(expected))
    assert {r["set_uuid"] for r in rows} == expected.keys()
    for r in rows:
        slot, value, rev, event = expected[r["set_uuid"]]
        check_set(slot, r, value, rev)
        assert r["session_started_at"] == slot.start.isoformat()
        assert not r["session_deleted_at"] and not r["conflicted"]
        assert r["session_status"] == "completed"
        if not report:
            assert r["source_training_event_id"] == event
            assert datetime.fromisoformat(r["source_training_event_at"]) <= datetime.fromisoformat(r["available_at"])


def verify_store(repo, book, heads, weeks):
    assert repo.one("PRAGMA integrity_check")[0] == "ok" and not repo.one("PRAGMA foreign_key_check")
    assert repo.one("SELECT count(*) FROM training_condition")[0] == weeks * 12
    assert repo.one("SELECT count(*) FROM strength_session")[0] == weeks * 4
    assert repo.one("SELECT count(*) FROM strength_set")[0] == len(heads)
    rows = repo.conn.execute("""SELECT g.*, s.session_uuid FROM strength_set g
        JOIN strength_session s ON s.id=g.session_id""")
    seen = set()
    for row in rows:
        slot, value, revision, _ = heads[row["set_uuid"]]
        assert slot.session == row["session_uuid"] and slot.uid not in seen
        check_set(slot, dict(row), value, revision)
        seen.add(slot.uid)
    assert seen == heads.keys()
    prior = 0
    receipts = repo.conn.execute("""SELECT e.event_id, e.identity, e.revision, e.instance_id, c.snapshot,
        f.sequence, f.published_at, t.status, t.after_json, t.entity_id
        FROM training_effect e JOIN training_event t ON t.event_id=e.event_id
        JOIN training_condition c ON c.version_id=e.condition_version_id
        JOIN training_publication p ON p.event_id=e.event_id
        JOIN fact_publication f ON f.sequence=p.sequence
        WHERE e.kind='set' ORDER BY f.sequence""")
    for row, key in zip(receipts, book.commits, strict=True):
        intent, _ = book.requests[key]
        assert (row["event_id"], row["identity"], row["entity_id"]) == (key, intent.target, intent.target)
        assert row["sequence"] > prior and row["published_at"] and row["status"] == "applied"
        prior = row["sequence"]
        rev = intent.base + 1
        slot = heads[intent.target][0]
        assert row["revision"] == rev and row["instance_id"] == slot.exercise
        check_condition(slot, json.loads(row["snapshot"]))
        check_set(slot, json.loads(row["after_json"]), book.sets[intent.target][intent.base], rev)
    total = repo.one("SELECT count(*) FROM training_event")[0]
    # For each session, start + three exercises + pretraining boundary + end.
    assert total == weeks * 24 + len(book.commits)
    emit(verified_revisions=len(book.commits), integrity="ok", events=total, physical_sets=len(seen),
         conditions=weeks * 12, sessions=weeks * 4)


def write_calendar(folder, weeks, trace):
    path = folder / "calendar.db"
    book, heads, checkpoints = Book(), {}, {}
    writes, counts = [], Counter()
    repo = Repository(path)
    start = perf_counter()
    try:
        svc = TrainingService(repo)
        for week in range(weeks):
            for slot in week_slots(week):
                if not slot.number:
                    if not slot.index:
                        svc.start_session(("胸", "背", "腿", "肩臂")[slot.day],
                                          session_id=slot.session, event_id=slot.session,
                                          started_at=slot.start.isoformat())
                    svc.add_exercise(slot.session, slot.catalog, slot.condition(),
                                     session_exercise_id=slot.exercise, event_id=slot.exercise)
                for request in slot.steps():
                    assert book.step(request) == "saved"
                    value = book.sets[slot.uid][-1]
                    rev = request.base + 1
                    heads[slot.uid] = slot, value, rev, request.key
                    counts[request.action] += 1
                    print(json.dumps({"slot": asdict(slot), "input": asdict(request),
                                      "expected": asdict(value)}, default=str), file=trace, flush=True)
                    before = perf_counter()
                    row = apply(svc, request)
                    elapsed = perf_counter() - before
                    if request.action == "create":
                        writes.append(elapsed)
                    assert row["status"] == "saved" and row["undo_target"] == request.key
                    check_set(slot, row, value, rev)
                    check_set(slot, svc.get_set(slot.uid), value, rev)
                    print(json.dumps({"receipt": row["request_event_id"], "seconds": elapsed,
                                      "effects": row["effects"]}), file=trace)
                    if request.action in {"delete", "undo"}:
                        cut = now()
                        span = svc.history_as_of(cutoff_time=cut, window_start=slot.start.isoformat(),
                                                 window_end=slot.end.isoformat())
                        snapshot = svc.session_as_of(slot.session, cutoff_time=cut)
                        assert len(span) == snapshot["completed_sets"] == 12 - int(value.deleted)
                        assert (slot.uid in {r["set_uuid"] for r in span}) == (not value.deleted)
                        emit(boundary=request.key, deleted=value.deleted, cutoff=cut, visible=len(span))
                if slot.index == 2 and slot.number == 3:
                    svc.end_session(slot.session, ended_at=slot.end.isoformat(), event_id=slot.session + "-end")
            if (week + 1) % 13 and week + 1 != weeks:
                continue
            cut = now()
            repo.close()
            before = perf_counter()
            repo = Repository(path)
            svc = TrainingService(repo)
            reopen = perf_counter() - before
            lower = max(0, week - 3)
            recent = {uid: h for uid, h in heads.items() if h[0].week >= lower}
            before = perf_counter()
            rows = svc.history_as_of(cutoff_time=cut, window_start=(FIRST + timedelta(weeks=lower)).isoformat(),
                                     window_end=cut, include_source_events=True)
            read = perf_counter() - before
            check_history(rows, recent)
            if week + 1 in {13, 91, weeks}:
                checkpoints[week + 1] = cut, heads.copy()
            emit(weeks=week + 1, sessions=svc.count_sessions(), recent=len(rows), **counts, cutoff=cut,
                 bytes=path.stat().st_size, reopen_s=reopen, read_s=read,
                 median_ms=1000 * statistics.median(writes[-624:]), elapsed=perf_counter() - start)
        if weeks == 156:
            assert counts == {"create": 7488, "edit": 624, "undo": 32, "delete": 32}
        before = perf_counter()
        backup_database(repo, folder / "copy.db")
    finally:
        repo.close()
    restored = folder / "restored.db"
    restore_database(folder / "copy.db", restored)
    emit(backup_restore_s=perf_counter() - before)
    with closing(Repository(restored)) as copy:
        svc = TrainingService(copy)
        verify_store(copy, book, heads, weeks)
        for week, (cut, expected) in checkpoints.items():
            before = perf_counter()
            rows = svc.history_as_of(cutoff_time=cut, include_source_events=True)
            read = perf_counter() - before
            check_history(rows, expected)
            emit(restored_week=week, verified=len(rows), cutoff=cut, seconds=read)
    return restored, heads


def check_month(path, heads, month="2026-11"):
    expected = {k: v for k, v in heads.items() if v[0].start.strftime("%Y-%m") == month}
    if month == "2026-11":
        assert len(expected) == 204 and len({r[0].session for r in expected.values()}) == 17

    def sign(repo, cutoff, key):
        start = perf_counter()
        report = create_report(repo, {"cutoff_time": cutoff, "timezone": "Asia/Shanghai"},
                               period="month", report_month=month, knowledge_root=path.parent / "empty",
                               request_id=key, include_details=True,
                               mode="retrospective" if key == "new-current" else "strict")
        raw = report["multi_period"]["raw_training_records"]
        rows = [r for r in raw if r["ended_at"][:7] == month]
        check_history(rows, expected, report=True)
        emit(month=month, request=key, cutoff=cutoff, report_id=report["report_id"], records=len(rows),
             sessions=len({row["session_id"] for row in rows}), seconds=perf_counter() - start,
             sequence=report["publication_snapshot"]["sequence"],
             markdown_sha256=hashlib.sha256(report["markdown"].encode()).hexdigest())
        return report

    uid = max(expected)
    slot, value, revision, _ = expected[uid]
    change = Intent("after-issued-month-edit", uid, "edit", revision, value.reps + 3)
    revised = replace(value, reps=change.value)
    with closing(Repository(path)) as db:
        cut = now()
        original = sign(db, cut, "original")
        saved = apply(TrainingService(db), change)
        check_set(slot, saved, revised, revision + 1)
    with closing(Repository(path)) as db:
        start = perf_counter()
        assert load_report(db, original["report_id"], include_details=True) == original
        emit(reopened=True, seconds=perf_counter() - start)
        assert sign(db, cut, "original") == original
        prior = sign(db, now(), "same-month-reopen")
        assert prior == original
        assert prior["archive_kind"] == "official"
        expected[uid] = slot, revised, revision + 1, change.key
        current = sign(db, now(), "new-current")
        assert current["publication_snapshot"]["sequence"] > original["publication_snapshot"]["sequence"]
        assert current["archive_kind"] == "custom" and current["report_id"] != original["report_id"]
        assert db.one("SELECT report_id FROM month_archive WHERE user_id='local' AND report_month=?", (month,))[0] == original["report_id"]
        assert load_report(db, original["report_id"], include_details=True) == original
        emit(prior_reopened=True, edited_set=uid, new_reps=change.value, previous_reps=value.reps,
             old_markdown_same=original["markdown"] == prior["markdown"],
             current_markdown_changed=current["markdown"] != original["markdown"])


def check_cycles(folder, rounds=100):
    book = Book()
    done = Set("press", TOTAL, FIRST + timedelta(minutes=2), 8, Decimal(60))
    book.sets["cycle"] = [replace(done, state="draft"), done]
    with closing(Repository(folder / "cycles.db")) as db, (folder / "cycles.jsonl").open("x") as trace:
        svc = TrainingService(db)
        svc.start_session("合成", session_id="session", started_at=FIRST.isoformat())
        svc.add_exercise("session", "psa.ex.smith_incline_press",
                         {"load_basis": TOTAL, "load_basis_confirmed": True}, session_exercise_id="press")
        svc.add_set("press", set_id="cycle")
        command = {"set_id": "cycle", "base_revision": 1, "complete": True,
                   "changes": {"reps": 8, "load_value": 60, "load_unit": "kg"},
                   "ended_at": done.actual.isoformat()}
        execute_command(svc, "complete", "save_set", command, {})
        svc.end_session("session", ended_at=(FIRST + timedelta(hours=1)).isoformat())
        digests = set()
        for number in range(1, rounds + 1):
            for request in cycle(number):
                replay = request.key in book.requests
                assert book.step(request) == "saved"
                expected = book.sets["cycle"][-1]
                revision = len(book.sets["cycle"])
                print(json.dumps({"request": asdict(request), "replay": replay,
                                  "revision": revision, "value": asdict(expected)}, default=str),
                      file=trace, flush=True)
                result = apply(svc, request, exact_base=False)
                assert result["revision"] == revision and bool(result.get("replayed")) == replay
                assert result["reps"] == expected.reps and bool(result["deleted_at"]) == expected.deleted
                assert result["undo_target"] == request.key and result["source_method"] == "manual"
                assert result["ended_at"] == done.actual.isoformat()
                assert result["load_value"] == str(done.weight) and result["load_basis"] == done.basis
                assert result["pain_flag"] is None and result["rir"] is None
                if expected.deleted or revision == 2 + number * 6:
                    cut = now()
                    history = svc.history_as_of(cutoff_time=cut, include_source_events=True)
                    snapshot = svc.session_as_of("session", cutoff_time=cut)
                    assert len(history) == snapshot["completed_sets"] == int(not expected.deleted)
                    live = svc.get_session("session")
                    assert snapshot["child_digest"] == live["child_digest"]
                    assert snapshot["child_digest"] not in digests
                    digests.add(snapshot["child_digest"])
                    assert not svc.list_conflicts()
                    for view in (snapshot, live):
                        assert view["completed_sets"] == len(history) and not view["disputed_sets"]
                        row, = view["sets"]
                        assert row["revision"] == revision and row["set_uuid"] == "cycle"
                        assert bool(row["deleted_at"]) == expected.deleted and row["reps"] == 8
                    if history:
                        assert history[0]["source_training_event_id"] == request.key
                        assert history[0]["revision"] == revision and history[0]["reps"] == 8
        assert db.one("SELECT count(*) FROM training_effect WHERE kind='set'")[0] == revision
        emit(cycles=rounds, writes=len(book.commits), retries=rounds, revision=revision,
             deleted_snapshots=rounds, restored_snapshots=rounds, child_digests=len(digests))


def main(folder, weeks=156):
    folder.mkdir()
    before = fingerprint()
    start = perf_counter()
    emit(source=before, start=now(), python=sys.version, weeks=weeks)
    with (folder / "trace.jsonl").open("x") as trace:
        path, heads = write_calendar(folder, weeks, trace)
    check_month(path, heads, "2026-11" if weeks == 156 else "2023-12")
    check_cycles(folder, 100 if weeks == 156 else 2)
    assert before == fingerprint()
    emit(source=before, end=now(), finished=True, elapsed=perf_counter() - start,
         peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


if __name__ == "__main__":
    main(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 156)
