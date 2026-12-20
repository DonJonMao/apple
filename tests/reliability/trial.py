"""python -m tests.reliability.trial NEW_DIRECTORY [seeds ...]"""
import hashlib
import json
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.offline_basis import decision_state

from .ledger import generate

FIXED = (7, 53, 131, 235, 389, 599, 787, 1021, 1223, 1638, 2099, 2447, 2999, 3557,
         4292, 5417, 6997, 10301, 30133, 68113)
EX = "psa.ex.smith_incline_press"


def condition(basis):
    return {"load_basis": basis, "load_basis_confirmed": True}


class Adapter:
    def __init__(self, path):
        self.path, self.events, self.moves = path, {}, {}
        self.revisions, self.conflict, self.receipts = {}, {}, {}
        self.open()

    def open(self):
        self.repo = Repository(self.path)
        self.svc = TrainingService(self.repo)

    def send(self, a):
        op, t, v, k = a.action, a.target, a.value, a.key
        options = dict(event_id=k, base_revision=a.base)
        svc = self.svc
        if op == "start":
            return svc.start_session(started_at=v, session_id=t, event_id=k)
        if op == "end":
            return svc.end_session(t, ended_at=v, **options)
        if op in ("move", "replace"):
            s, basis, old = v
            if old:
                result = svc.replace_exercise(self.moves[old], EX, condition(basis), reason="调整条件", **options)
            else:
                result = svc.add_exercise(s, EX, condition(basis), event_id=k)
            self.moves[t] = result["id"]
            return result
        if op == "reorder":
            return svc.reorder_exercises(t, [self.moves[m] for m in v], **options)
        if op == "condition":
            return svc.update_condition(self.moves[t], condition(v), **options)
        if op == "create":
            owner = self.moves[v.owner]
            self.revisions.setdefault(k, svc.get_session_exercise(owner)["revision"])
            return svc.add_set(owner, set_id=t, event_id=k, expected_exercise_revision=self.revisions[k],
                actual={"completion_state": v.state, "reps": v.reps, "load_value": float(v.weight),
                        "load_unit": v.unit, "ended_at": v.actual.isoformat()})
        if op == "edit":
            return svc.edit_set(t, {"reps": v}, **options)
        if op == "delete":
            return svc.delete_set(t, **options)
        if op == "undo":
            return svc.undo_event(self.events.get(v, v), **options)
        if op in ("apply", "keep"):
            cid = self.conflict[v]
            result = svc.resolve_conflict(cid, choice="keep_current" if op == "keep" else "apply_proposed",
                                          event_id=k, decision_basis=decision_state(svc, cid)["decision_basis"])
            if op == "apply":
                child, = result["applied_event_ids"]
                assert child and child != k
                self.events[k+"/accepted"] = child
            return result
        raise AssertionError(op)

    def check(self, book, full):
        conn = self.repo.conn
        pending = {r[0] for r in conn.execute(
            "SELECT entity_id FROM training_conflict WHERE resolved_by_event_id IS NULL")}
        inverse = {v: k for k, v in self.moves.items()}
        actual = {r["set_uuid"]: (r["revision"], inverse[r["session_exercise_id"]], r["load_basis"],
                  datetime.fromisoformat(r["ended_at"]), r["reps"], Decimal(str(r["load_value"])),
                  r["load_unit"], r["rir"], r["pain_flag"], r["deleted_at"] is not None,
                  r["set_uuid"] in pending)
                  for r in conn.execute("SELECT * FROM strength_set")}
        expected = book.expected()
        assert actual == expected, (expected, actual)
        assert pending == {p.target for p in book.pending.values()}
        parents = {r["id"]: r["session_uuid"] for r in conn.execute("SELECT * FROM strength_session")}
        movements = {inverse[r["id"]]: [parents[r["session_id"]], json.loads(r["condition_json"])["load_basis"],
                                        r["revision"]] for r in conn.execute("SELECT * FROM training_session_exercise")}
        assert movements == book.moves, (movements, book.moves)
        edges = {inverse[k]: inverse[v] for k, v in conn.execute(
            "SELECT id,replaced_by_instance_id FROM training_session_exercise WHERE replaced_by_instance_id IS NOT NULL")}
        assert edges == book.successors
        assert {k: [rev, state] for k, rev, state in conn.execute(
            "SELECT session_uuid,revision,session_status FROM strength_session")} == book.sessions
        assert not conn.execute("SELECT 1 FROM fact_publication WHERE published_us IS NULL").fetchone()
        if full:
            now = datetime.now(timezone.utc).isoformat()
            assert not list(conn.execute("PRAGMA foreign_key_check"))
            assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert {k: (r, bool(c)) for k, r, c in [(row["set_uuid"], row["revision"], row["conflicted"])
                for row in self.svc.history_as_of(cutoff_time=now)]} == {
                k: (r[0], r[-1]) for k, r in expected.items() if not r[-2]}
            for sid in parents.values():
                current = self.svc.get_session(sid)
                previous = self.svc.session_as_of(sid, cutoff_time=now)
                active = [r for r in expected.values() if book.moves[r[1]][0] == sid and not r[-2]]
                for scope in [current, previous]:
                    assert scope["completed_sets"] == len(active)
                    assert scope["disputed_sets"] == sum(r[-1] for r in active)
                assert current["child_digest"] == previous["child_digest"]
            ids = {r[0] for r in conn.execute("SELECT event_id FROM training_event")}
            assert all(self.events.get(k, k) in ids for k in book.commits)
            assert conn.execute("SELECT count(*) FROM training_effect WHERE kind='set'").fetchone()[0] == sum(
                map(len, book.sets.values()))
        return hashlib.sha256(repr(sorted(actual.items())).encode()).hexdigest()


def trial(params):
    root, seed, count = params
    folder = root / str(seed)
    folder.mkdir()
    adapter = Adapter(folder / "trial.db")
    attempts = Counter()
    try:
        with (folder / "intents.jsonl").open("w") as trace:
            for i, (op, a, outcome, model) in enumerate(generate(seed, count), start=1):
                print(json.dumps({"step": i, "intent": asdict(a), "expected": outcome, "kind": op},
                                 default=str), file=trace, flush=True)
                try:
                    receipt = adapter.send(a)
                except TrainingError as exc:
                    if outcome != "rejected":
                        raise
                    receipt = {"status": "rejected", "error": str(exc)}
                assert outcome == receipt["status"], receipt
                if outcome == "conflicted":
                    adapter.conflict[a.key] = receipt["conflict_id"]
                if op == "replay":
                    assert receipt.pop("replayed") and receipt == adapter.receipts[a.key]
                if outcome != "rejected":
                    effect = model.effects.get(model.children.get(a.key, a.key))
                    if effect:
                        expected = model.children.get(a.key, a.key)
                        target = adapter.events.get(expected, expected) if effect[0] != effect[1] else None
                        assert receipt["undo_target"] == target
                    adapter.receipts[a.key] = receipt
                    assert receipt["request_event_id"] == a.key
                if i % 50 == 0:
                    adapter.repo.close()
                    adapter.open()
                digest = adapter.check(model, i % 25 == 0 or i == count or op == "undo")
                with (folder/"results.jsonl").open("a") as out:
                    print(json.dumps({"step": i, "status": receipt["status"], "digest": digest,
                                      "effects": receipt.get("effects"), "target": receipt.get("undo_target"),
                                      "error": receipt.get("error")}, default=str), file=out)
                attempts[op+"/"+outcome] += 1
    finally:
        adapter.repo.close()
    return dict(attempts)


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    directory.mkdir(parents=True)
    seeds = list(map(int, sys.argv[2:])) or list(FIXED)
    (directory/"seeds.json").write_text(json.dumps(seeds))
    with ProcessPoolExecutor(max_workers=min(16, len(seeds))) as pool:
        results = list(pool.map(trial, [(directory, seed, 250) for seed in seeds]))
    print(json.dumps(dict(zip(seeds, results, strict=True))))
