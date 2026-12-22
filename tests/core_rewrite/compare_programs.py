"""Compare the S0 installation and candidate from one synthetic database.

Run python tests/core_rewrite/compare_programs.py --old-root ../old from the candidate.
Use the same clock and export nonce on each side. Verify new publication and legacy
identities before mapping them. Verify S2 legacy receipts and S5 review counts separately.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

CANDIDATE = Path(__file__).resolve().parents[2]


def run_isolated(root, home, script, *args):
    """Import product code from the requested checkout and fixtures from this one."""
    home = Path(home).resolve()
    home.mkdir(parents=True, exist_ok=True)
    source = Path(root).resolve() / "src"
    if not (source / "healthzip" / "__init__.py").is_file():
        raise ValueError(f"Missing HealthZIP checkout at {source}")
    env = dict(PATH=os.environ["PATH"], LANG="C.UTF-8", TZ="Asia/Shanghai", USER="synthetic",
               HOME=str(home), TMPDIR=str(home), USERPROFILE=str(home),
               XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"),
               XDG_DATA_HOME=str(home / "data"), PYTHONHASHSEED="0", OPENBLAS_NUM_THREADS="1",
               HEALTHZIP_CHECKOUT=str(source), PYTHONPATH=os.pathsep.join((str(source), str(CANDIDATE))))
    subprocess.run([sys.executable, "-B", str(Path(script).resolve()), *map(str, args)],
                   cwd=home, env=env, check=True)


def build_start(old_root, home):
    run_isolated(old_root, home, __file__, "--seed")


def _seed():
    from healthzip.db.repository import Repository
    from healthzip.training import TrainingService
    from tests.core_rewrite.test_baseline import build_baseline, check_baseline

    path, _, report = build_baseline(Path.home())
    check_baseline(path, report)
    with closing(Repository(Path("empty.db"))) as repo:
        TrainingService(repo)
    Path("report.json").write_text(json.dumps(report, ensure_ascii=False))
    with _read(path) as db:
        original_ids = db.execute("SELECT sequence,publication_id FROM fact_publication ORDER BY sequence").fetchall()
    Path("published.json").write_text(json.dumps(original_ids))


ISSUED = ("joint_period_report", "month_archive", "month_request")


class Clock(datetime):
    point = datetime(2030, 1, 2, tzinfo=timezone.utc)

    @classmethod
    def now(cls, tz=None):
        return cls.point.astimezone(tz) if tz else cls.point.replace(tzinfo=None)

    @classmethod
    def sqlite(cls, fmt, value):
        assert (fmt, value) == ("%Y-%m-%dT%H:%M:%fZ", "now")
        return cls.point.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     allow_nan=False).encode()).hexdigest()


def _read(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))


def _tables(db):
    """Retain complete SQL values, keys and order, including serialized evidence bytes."""
    assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    assert not db.execute("PRAGMA foreign_key_check").fetchall()
    tables = {}
    for table, in db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        columns = db.execute(f'PRAGMA table_info("{table}")').fetchall()
        keys = [f'"{c[1]}"' for c in sorted(columns, key=lambda c: c[5]) if c[5]]
        tables[table] = db.execute(f'SELECT * FROM "{table}" ORDER BY ' + (",".join(keys) or "rowid")).fetchall()
    return tables


def _publications(tables, seen):
    # Retain the original ID from the shared seed. For each new random ID,
    # bind it to a unique sequence and require the same binding after reopen.
    normalized = []
    for seq, change, sealed, stamp, us, observed, uid in tables["fact_publication"]:
        assert sealed and us is not None and stamp and len(bytes.fromhex(uid)) == 16
        original, mapped = seen.setdefault(seq, (uid, seq))
        assert uid == original
        normalized.append((seq, change, sealed, stamp, us, observed, mapped))
    assert len(normalized) == len(seen) == len({uid for uid, _ in seen.values()})
    tables["fact_publication"] = normalized


def _audit(path, issued, publications, check=None):
    with _read(path) as db:
        tables = _tables(db)
        if check:
            check(db)
        _publications(tables, publications)
        for table in ISSUED:
            assert len(tables[table]) == 1 and issued.setdefault(table, tables[table]) == tables[table]
        return {name: digest(rows) for name, rows in tables.items()}


def _exercise(candidate):
    from healthzip.db import publication, repository
    from healthzip.db.repository import Repository
    from healthzip.importers import incremental
    from healthzip.training import TrainingService, exchange, exchange_codec, semantics
    from healthzip.training.offline import apply_event_batch
    from healthzip.workflows.period_report import load_report
    from tests.core_rewrite.test_baseline import CONDITION

    for module in (semantics, publication, repository, incremental):
        module.datetime = Clock
    path = Path("synthetic.db")
    packet = json.loads(Path("phone.json").read_text())
    original = json.loads(Path("report.json").read_text())
    trace, issued = {}, {}
    publications = {seq: (uid, uid) for seq, uid in json.loads(Path("published.json").read_text())}
    trace["initial"] = _audit(path, issued, publications)
    with closing(Repository(path, read_only=True)) as repo:
        assert load_report(repo, original["report_id"], include_details=True) == original
    with _read(path) as db:
        legacy, = db.execute("SELECT id FROM strength_set WHERE set_uuid IS NULL").fetchone()

    def step(name, action, check=None):
        Clock.point += timedelta(minutes=1)
        with closing(Repository(path)) as repo:
            repo.conn.create_function("strftime", 2, Clock.sqlite)
            result = action(repo, TrainingService(repo))
        snapshot = _audit(path, issued, publications, check)
        if name in {"phone", "retry", "retry-accept"}:
            previous = trace[next(reversed(trace))]
            assert snapshot == {k: v for k, v in previous.items() if k != "reply"}, name
        trace[name] = dict(snapshot, reply=digest(result))
        return result

    replay = step("phone", lambda db, svc: apply_event_batch(db, **packet)["results"][0])
    assert replay["result"]["event_id"] == "E" and replay["result"]["replayed"]
    assert (replay["result"]["revision"], replay["current"]["revision"]) == (1, 4)
    step("legacy", lambda db, svc: svc.edit_legacy_set(legacy, {"reps": 10}, base_revision=1,
                                                       event_id="s7-legacy"))
    step("start", lambda db, svc: svc.start_session("临时训练", session_id="C", event_id="s7-start",
                                                  started_at="2026-12-20T23:55:00+08:00"))
    step("exercise", lambda db, svc: svc.add_exercise("C", "psa.ex.barbell_bench_press", CONDITION,
                                                      session_exercise_id="press-C", event_id="s7-exercise"))
    actual = dict(load_value="62.375", load_unit="kg", reps=8, rir=0, completion_state="completed",
                  started_at="2026-12-20T23:59:00.123456+08:00", ended_at="2026-12-21T00:00:01.654321+08:00",
                  notes='合成, "第一组"\n保留换行')

    def expected(revision, reps, deleted=False):
        def verify(db):
            assert db.execute("""SELECT s.session_uuid,g.session_exercise_id,g.set_uuid,g.revision,
                g.reps,g.load_value,g.load_unit,g.rir,g.notes,g.started_at,g.ended_at,g.deleted_at IS NOT NULL
                FROM strength_set g JOIN strength_session s ON g.session_id=s.id
                JOIN training_session_exercise e ON g.session_exercise_id=e.id AND e.session_id=s.id
                WHERE g.set_uuid='C1'""").fetchall() == [
                    ("C", "press-C", "C1", revision, reps, "62.375", "kg", 0, actual["notes"],
                     actual["started_at"], actual["ended_at"], int(deleted))]
            effects = db.execute("""SELECT f.revision,e.event_id,e.result_json,t.sequence,p.published_at
                FROM training_effect f JOIN training_event e USING(event_id)
                JOIN training_publication t USING(event_id) JOIN fact_publication p USING(sequence)
                JOIN training_condition c ON c.version_id=f.condition_version_id
                  AND c.instance_id=f.instance_id AND c.user_id=f.user_id
                WHERE f.kind='set' AND f.identity='C1' AND f.instance_id='press-C' ORDER BY f.revision""").fetchall()
            assert [r[0] for r in effects] == list(range(1, revision + 1))
            for rev, event, receipt, _, stamp in effects:
                row = json.loads(receipt)
                assert stamp and (row["event_id"], row["set_uuid"], row["revision"]) == (event, "C1", rev)
        return verify

    def add(db, svc):
        return svc.add_set("press-C", actual, set_id="C1", event_id="s7-add")

    added = step("add", add, expected(1, 8))
    step("edit", lambda db, svc: svc.edit_set("C1", {"reps": 9}, base_revision=1,
                                              event_id="s7-edit"), expected(2, 9))
    assert step("retry", add, expected(2, 9)) == dict(added, replayed=True)
    conflict = step("stale", lambda db, svc: svc.edit_set("C1", {"reps": 11}, base_revision=1,
                                                          event_id="s7-stale"), expected(2, 9))
    assert conflict["status"] == "conflicted" and conflict["proposed"]["reps"] == 11

    def accept(db, svc):
        return svc.resolve_conflict(conflict["conflict_id"], choice="apply_proposed",
                                    expected_revision=2, event_id="s7-accept")

    decision = step("accept", accept, expected(3, 11))
    assert decision["undo_target"] != decision["request_event_id"] == "s7-accept"
    assert step("retry-accept", accept, expected(3, 11)) == dict(decision, replayed=True)
    step("delete", lambda db, svc: svc.delete_set("C1", base_revision=3,
                                                  event_id="s7-delete"), expected(4, 11, True))
    step("undo", lambda db, svc: svc.undo_event("s7-delete", base_revision=4,
                                                event_id="s7-undo"), expected(5, 11))
    step("end", lambda db, svc: svc.end_session("C", ended_at="2026-12-21T00:05:00+08:00",
                                                event_id="s7-end"), expected(5, 11))

    for version, value, outcome in [(1, 70.125, "new"), (1, 70.125, "duplicate"),
                                    (2, 71.375, "updated"), (3, None, "deleted")]:
        key = dict(id="体重:C", sync_version=version)
        payload = {"deleted": [key]} if value is None else {"samples": [
            dict(key, type="weight_body_mass", value=value, unit="kg", source="合成秤",
                 date="2026-12-20T22:01:02.123456+08:00")]}

        def ingest(repo, svc):
            result = incremental.import_json_payload(payload, repo, source_name="s7:phone").as_dict()
            assert result[outcome] == 1 and result["status"] == "completed"
            if candidate:
                assert result.pop("review") == 0  # S5 exposes the blocked subset separately.
            return result

        step(outcome, ingest)

    with closing(Repository(path, read_only=True)) as repo:
        assert load_report(repo, original["report_id"], include_details=True) == original
        trace["visibility"] = _visibility(repo, decision["undo_target"])
    for i, fmt in enumerate(("json", "csv"), 1):
        file = Path("exchange." + fmt)
        exchange_codec.uuid4 = lambda: UUID(int=i)  # Non-business wire integrity nonce.
        summary = {}

        def export(repo, svc):
            exchange.export_training(repo, file, summary=summary)
            return summary

        step("export-" + fmt, export)
        assert set(summary["exported"]) == {"A", "C"}
        assert [r["session_uuid"] for r in summary["blocked"]] == ["B"]
        _round_trip(file, fmt, candidate, trace, actual)
    Path("trace.json").write_text(json.dumps(trace, ensure_ascii=False, indent=2))


def _visibility(repo, child):
    from healthzip.db.temporal_schema import samples_as_of
    from healthzip.training import TrainingService

    with _read(repo.path) as db:
        events = dict(db.execute("""SELECT event_id,published_at FROM training_publication
            JOIN fact_publication USING(sequence)"""))
        assert events["s7-accept"] == events[child]
        assert db.execute("""SELECT entity_id,resolved_by_event_id FROM training_conflict
            WHERE event_id='s7-stale'""").fetchall() == [("C1", "s7-accept")]
        weights = db.execute("""SELECT r.record_id,json_extract(r.payload_json,'$.record_status'),
            p.published_at FROM source_revision r JOIN source_publication USING(revision_id)
            JOIN fact_publication p USING(sequence) WHERE r.table_name='health_sample'
            AND json_extract(r.payload_json,'$.source_record_id')='s7:phone:体重:C' ORDER BY r.revision_id""").fetchall()
        assert [(r, status) for r, status, _ in weights] == [
            (3, "active"), (3, "superseded"), (4, "active"), (4, "deleted")]
        assert weights[1][2] == weights[2][2]
    svc = TrainingService(repo, initialize=False)
    series = {key: [(row["revision"], row["reps"], row["conflicted"])
                    for row in svc.history_as_of(cutoff_time=events[key]) if row["set_uuid"] == "C1"]
              for key in ("s7-add", "s7-edit", "s7-stale", child, "s7-delete", "s7-undo")}
    assert list(series.values()) == [[(1, 8, False)], [(2, 9, False)], [(2, 9, True)],
                                     [(3, 11, False)], [], [(5, 11, False)]]
    history = [[(r["id"], r["normalized_value"], r["raw_unit"]) for r in samples_as_of(repo, at)]
               for at in dict.fromkeys(r[2] for r in weights)]
    assert history == [[(3, 70.125, "kg")], [(4, 71.375, "kg")], []], history
    return dict(strength=series, weights=history)


def _legacy_receipt(db, tables, candidate, file):
    """Verify S2's additional legacy receipt before comparing the shared receiver rows."""
    db.row_factory = sqlite3.Row
    session = dict(db.execute("SELECT * FROM strength_session WHERE session_uuid IS NULL").fetchone())
    child = dict(db.execute("SELECT * FROM strength_set WHERE set_uuid IS NULL").fetchone())
    ids = {kind: (key, uid) for kind, key, uid in tables["legacy_identity"]}
    assert len(tables["legacy_identity"]) == len(ids)
    assert len(ids) == len({UUID(uid) for _, uid in ids.values()}) == 1 + int(candidate)
    assert json.loads(ids["session"][0]) == ["fingerprint", session["fingerprint"]]
    # The only shared new legacy ID belongs to this exact session fingerprint.
    tables["legacy_identity"] = [("session", ids["session"][0])]
    imported = [r for r in tables["training_event"] if r[5] == "import_legacy"]
    if not candidate:
        assert not imported
        return
    assert json.loads(ids["set"][0]) == ["fingerprint", child["fingerprint"]]
    event, = imported
    uid, owner, device, kind, entity, action, base, sha, raw, occurred, recorded, status, before, after, receipt = event
    assert UUID(uid) and owner == device == "local" and kind == "legacy_import" and entity == uid
    assert action == "import_legacy" and status == "applied" and base is before is None and occurred == recorded
    assert hashlib.sha256(("[" + raw + "]").encode()).hexdigest() == sha
    assert json.loads(raw)["sha256"] == hashlib.sha256(file.read_bytes()).hexdigest()
    assert json.loads(after) == dict(session, sets=[child]) and child["session_id"] == session["id"]
    result = json.loads(receipt)
    meta = dict(tables["schema_meta"])
    assert all(result[key] == meta[key] for key in ("workspace_uuid", "activation_id"))
    assert result["undo_target"] is None and result["session_inserted"] is True
    assert result["request_event_id"] == uid and result["applied_event_ids"] == [uid]
    assert result["session_id"] == session["id"] and result["set_ids"] == [child["id"]]
    assert len(result["effects"]) == 2
    assert all(e["old_revision"] == 0 and e["deleted"] is False for e in result["effects"])
    assert [e["set_uuid"] for e in result["effects"] if e["kind"] == "set"] == [ids["set"][1]]
    effects = {(e["kind"], e["identity"], e["new_revision"], e["event_id"]) for e in result["effects"]}
    assert effects == {("session", ids["session"][1], 1, uid), ("set", ids["set"][1], 2, uid)}
    tables["training_event"].remove(event)
    for effect in effects:
        tables["training_effect"].remove((*effect, "local", None, None, None))
    seq, change, sealed, stamp, us, observed, _ = tables["fact_publication"].pop()
    assert change == sealed == 1 and seq == 3 and stamp == (datetime.fromisoformat(recorded)
        + timedelta(microseconds=2)).isoformat()
    assert observed == datetime.fromisoformat(recorded).isoformat(timespec="microseconds")
    assert us == tables["fact_publication"][-1][4] + 1
    tables["training_publication"].remove((uid, seq))
    last = tables["training_invalidation"].pop()
    assert last == (12, uid, "local", kind, uid, recorded, recorded, "pending", None)
    # The additional publication and invalidation each advance exactly one counter.
    for table, key, version in (("schema_meta", "training_data_version", "12"), ("sqlite_sequence", "fact_publication", 3)):
        rows = tables[table]
        rows[rows.index((key, version))] = (key, type(version)(int(version) - 1))


def _round_trip(file, fmt, candidate, trace, actual):
    from healthzip.db.repository import Repository
    from healthzip.training.exchange import import_training

    target = Path(fmt + ".db")
    shutil.copyfile("empty.db", target)
    publications = {}
    for turn in ("first", "retry"):
        Clock.point += timedelta(minutes=1)
        with closing(Repository(target)) as repo:
            result = import_training(repo, file)
        assert result["invalid"] == result["conflicted"] == 0, result
        with _read(target) as db:
            tables = _tables(db)
            if turn == "first":
                written = digest(tables)
            else:
                assert digest(tables) == written, "retry changed the receiver"
            rows = db.execute("""SELECT s.session_uuid,g.set_uuid,g.session_exercise_id,
                g.started_at,g.ended_at,g.reps,g.rir,g.load_value,g.load_unit,g.notes
                FROM strength_set g JOIN strength_session s ON g.session_id=s.id ORDER BY g.set_uuid""").fetchall()
            assert [r[1] for r in rows] == [None, "C1", "F1", "P1", "P2"], rows
            assert rows[1] == ("C", "C1", "press-C", actual["started_at"], actual["ended_at"],
                               11, 0, "62.375", "kg", actual["notes"])
            assert rows[0][5] == 10 and rows[3][6] == 0 and rows[4][6] is None
            _publications(tables, publications)
            _legacy_receipt(db, tables, candidate, file)
            trace[fmt + "-" + turn] = {key: digest(rows) for key, rows in tables.items()}
            trace[fmt + "-" + turn]["response"] = digest(result)
        if turn == "retry":
            assert result["duplicate"] == 5 and not result["new"], result
        else:
            assert result["new"] == 5, result


def compare(old_root):
    with TemporaryDirectory(prefix="healthzip-audit-") as folder:
        root = Path(folder)
        seed = root / "seed"
        build_start(old_root, seed)
        traces = []
        for name, source in (("old", old_root), ("candidate", CANDIDATE)):
            home = root / name
            home.mkdir()
            for file in ("synthetic.db", "empty.db", "phone.json", "report.json", "published.json"):
                shutil.copyfile(seed / file, home / file)
            run_isolated(source, home, __file__, "--worker", name)
            traces.append(json.loads((home / "trace.json").read_text()))
        before, after = traces
        assert list(before) == list(after)
        mismatches = {k: [t for t in before[k].keys() | after[k].keys() if before[k].get(t) != after[k].get(t)]
                      for k in before if before[k] != after[k]}
        assert not mismatches, mismatches
        for name in ("exchange.json", "exchange.csv", "exchange.csv.legacy.json"):
            assert (root / "old" / name).read_bytes() == (root / "candidate" / name).read_bytes(), name
        print(json.dumps(dict(steps=list(after), tables=len(after["initial"]), trace=digest(after),
                              visibility=after["visibility"], verified_deltas=["incremental.review", "import_legacy"],
                              unexplained_differences=0)))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("This audit requires assertions. Run without -O.")
    if len(sys.argv) > 1 and sys.argv[1] in {"--seed", "--worker"}:
        import healthzip

        assert Path(healthzip.__file__).resolve().parents[1] == Path(os.environ["HEALTHZIP_CHECKOUT"])
        if sys.argv[1] == "--seed":
            _seed()
        else:
            _exercise(sys.argv[2] == "candidate")
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--old-root", type=Path, required=True)
        compare(parser.parse_args().old_root)
