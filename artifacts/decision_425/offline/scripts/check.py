"""Offline audit, standard library only. Never writes into the delivery."""

import json
import sys
from hashlib import sha256
from pathlib import Path

root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
if not __debug__:
    raise RuntimeError("Do not run checks with python -O")


def read(file):
    return json.loads(file.read_bytes())


def reps(data):
    return [row["reps"] for row in data["rows"]]


def item(case, version="after"):
    return read(root / version / case / "receipt.json")


labels = ["before", "candidate", "after"]
digests = {}
for phase, expected_rc in zip(labels, [1, 1, 0], strict=True):
    folder = root / phase
    assert int((root / (phase + ".exit")).read_text()) == expected_rc
    scores = read(folder / "summary.json")
    assert scores.get("single") and len(scores) == (11 if phase == "before" else 28)
    hashes = set()
    shots = 0
    for name, flag in scores.items():
        result = item(name, phase)
        hashes.add(result["source_hash"])
        assert result["passed"] == flag
        if phase == "after":
            assert flag and not result["errors"], name
        for s in result["steps"]:
            for suffix in (".txt", ".png"):
                assert (folder / name / (s["tag"] + suffix)).stat().st_size > 0
            shots += 1
            if phase == "after":
                assert s["width"][1] <= s["width"][0] + 1, (name, s["tag"], s["width"])
    assert len(hashes) == 1
    digests[phase] = hashes.pop()
    assert reps(item("single", phase)["readback"]) == [11, 7]
    for name, last in [("note", None), ("second", 7), ("lan", 7)]:
        case = item(name, phase)
        expected = [None if phase == "before" else 11, last]
        assert reps(case["readback"]) == reps(case["backup"]) == expected
        assert len(case["sent"]) == len(set(packet[1] for packet in case["sent"]))
        assert [r["id"] for r in case["backup"]["rows"]] == [
            r["id"] for r in case["readback"]["rows"]
        ]
        if name == "lan":
            first = case["steps"][0]
            assert not first["secure"] and not first["locks"] and first["db"]
    bootstrap = item("bootstrap", phase)
    assert reps(bootstrap["readback"]) == [8, None]
    assert reps(bootstrap["steps"][-1]["saved"]) == [8 if phase == "after" else 11, None]
    partial = item("atomic", phase)["steps"][-1]["saved"]
    assert partial["queue"][-1]["change"]["reps"] == 11
    assert reps(partial) == [11 if phase == "after" else None, None]
    print(
        phase,
        sum(scores.values()),
        len(scores),
        "screens with text",
        shots,
        "failed",
        [x for x in scores if not scores[x]],
    )
assert len(set(digests.values())) == 3
assert reps(item("quota")["rescue"]) == [11, None]
for name in ("inflight", "interrupted"):
    r = item(name)
    assert reps(r["readback"]) == [11, 7] and not r["readback"]["conflicts"]
    sent = [packet[1] for packet in r["sent"]]
    assert len(sent) == 7 + int(name == "interrupted") and len(set(sent)) == 7
    ids = [e[0] for e in r["readback"]["events"]]
    assert all(ids.count(i) == 1 for i in sent)
r = item("conflict")
assert r["after_loss"]["conflicts"] == 0 and r["sent"][-2] == r["sent"][-3]
assert reps(r["readback"]) == [13, None] and r["readback"]["rows"][0]["rir"] == 0
assert item("older_file")["steps"][1]["saved"]["feedback"][0]["feedback"] == "旧文件的未同步备注"
assert reps(item("restore_damage")["steps"][-1]["saved"]) == [11, None]
assert (
    item("restore_race")["steps"][-1]["saved"]["feedback"][0]["feedback"] == "读取文件后新写的备注"
)
assert not item("no_gates")["steps"][0]["editing"]
original = read(root / "handoff/handoff.json")
assert len(original) == 10 and not original["unavailable"]["editing"]
for name, row in original.items():
    if name not in ("chromium", "unavailable"):
        assert (
            row["backup_and_server_reps"] == [11, None if name == "note" else 7]
            and not row["conflicts"]
        )
print("original", 9, 9, "Chromium", original["chromium"])
print("source hashes", digests)
print(
    "driver",
    sha256(Path(__file__).with_name("offline_integrity_browser_check.py").read_bytes()).hexdigest(),
)
cache = root / "bfcache/receipt.json"
if cache.exists():
    r = read(cache)
    assert r["passed"] and not r["errors"] and r["source_hash"] == digests["after"]
    assert ["pagehide", True] in r["history_events"] and ["pageshow", True] in r["history_events"]
    assert not r["steps"][2]["editing"] and reps(r["readback"]) == [11, 7]
    assert len(r["steps"]) == 5
    print("native browser cache return passed")
else:
    print("native browser cache return not run")
