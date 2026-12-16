"""Validate the synthetic R02 artifacts using only Python 3.11+ standard library."""

import json
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parent


def load(path):
    return json.loads((root / path).read_text())


def read(group, case):
    data = load(f"{group}/{case}/receipt.json")
    assert not data["errors"]
    return data


def same(screen, rows):
    return len(screen) == len(rows) and all(
        entry["disabled"]
        and float(entry["reps"]) == row["reps"]
        and entry["stop"] == (row["stop_reason"] or "unknown")
        and (float(entry["rir"]) if entry["rir"] else None) == row["rir"]
        for entry, row in zip(screen, rows, strict=True)
    )


def match_backup(data):
    rows = data["db"]["sets"]
    sets = data["backup"]["sets"]
    assert len(sets) == len(rows) == 2
    for s, r in zip(sets, rows, strict=True):
        assert (s["uuid"], s["revision"]) == (r["set_uuid"], r["revision"])
        for key in ("reps", "rir", "stop_reason", "completion_state"):
            assert s["actual"].get(key) == r[key]


mismatched = {"synced", "offline", "pain", "multi", "transfer"}
for name in mismatched | {"control", "clean", "equivalent"}:
    data = read("before", name)
    mismatch = not same(data["reconnect"], data["db"]["sets"])
    assert mismatch == data["mismatch"] == (name in mismatched)
    match_backup(data)
    assert not data["backup"]["pending"]

hashes = set()
for group, n in (("after", 29), ("extra", 6)):
    summary = load(f"{group}/summary.json")
    assert len(summary) == n and all(summary.values())
    for name in summary:
        data = read(group, name)
        assert data["passed"]
        hashes.add(data["source_hash"])
        file = data["backup"]
        assert not file["pending"]
        for step in data["steps"]:
            assert len(set(step["width"])) == 1
            if step["tag"] == "focus":
                assert step["focus"]["outline"] != "none" and step["focus"]["rect"][3] >= 44
        if name == "legacy":
            assert file["sets"] == read("before", "multi")["backup"]["sets"]
            assert not data["sent"] and file["received_revision"] is None
            continue
        match_backup(data)
        db = data["db"]
        rows = db["sets"]
        assert not db["conflicts"] and not any(s.get("local_draft") for s in file["sets"])
        session = db["session"]
        assert (
            file["uuid"] == session["session_uuid"]
            and file["revision"] == file["received_revision"] == session["revision"]
        )
        assert file["ended_at"] == session["ended_at"] and session["session_status"] == "completed"
        assert file["session_rpe"] == session["session_rpe"] == 5
        assert file["duration_seconds"] == session["duration_seconds"] == 2220
        assert file["feedback"] == session["feedback"]["notes"]
        pending = data["ended"]["pending"]
        assert pending[-1]["operation"] == "end_session"
        ids = [e[0] for e in db["events"]]
        assert len(ids) == len(set(ids)) and ids.count(pending[-1]["event_id"]) == 1
        if name == "upgrade":
            assert [
                s["sets"][0]["revision"]
                for s in (data["before_correction"], data["first_correction"], db)
            ] == [2, 3, 4]
            assert data["archived"]["sets"][0]["local_draft"] == {
                "reps": "8",
                "stop_reason": "pain",
            }
            assert rows[0]["stop_reason"] == "pain" and rows[0]["reps"] == 8
        else:
            assert same(data["synced"], [r for r in rows if r["completion_state"] == "completed"])
        if name.startswith("discard") or name in ("equivalent", "clean", "quota_discard"):
            assert [r["revision"] for r in rows] == [2, 2] and [r["reps"] for r in rows] == [11, 7]
        if name in ("synced", "offline", "multi", "transfer", "control"):
            assert [r["reps"] for r in rows] == [8, 7] and rows[0]["revision"] == 3
        if name in ("pain", "pain_offline", "control_pain", "multi"):
            assert rows[0]["stop_reason"] == "pain"
        if name == "lost_end":
            a, b = data["http"][-2:]
            assert a["id"] == b["id"] and b["row"]["replayed"] and data["unacknowledged"] == db
assert len(hashes) == 1
if (root / "regression").is_dir():
    sums = load("regression/integrity.json")
    assert len(sums) == 28 and all(sums.values())
    assert len(load("regression/handoff.json")) == 10
    assert load("regression/bfcache.json")["passed"]
    for name in ("custom", "catalog", "offline"):
        assert load(f"regression/{name}.json")["status"] == "passed"
print("R02 OK | 5 mismatches + 3 controls | 29 primary + 6 additional | HTML SHA-256", hashes.pop())
