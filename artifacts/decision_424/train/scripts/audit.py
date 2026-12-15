"""Read-only cross-check of F, G, local state, receipts and frozen reports. Standard library only."""

from pathlib import Path
import sys, gzip, json, hashlib
from collections import Counter

root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]


def load(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix == ".gz" else p.read_bytes())


def check(p):
    data = load(p / "receipt.json")
    assert (
        data["completed"] and not data["errors"] and not data["remote"] and not data["console"]
    ), p
    if p.name == "B":
        assert all(data["checks"].values())
        return
    for label, step in data["steps"].items():
        for dim in [step["frame"], step["page"]]:
            assert dim.get("width", 0) <= dim.get("client", 0) + 1, (label, p)
        assert (p / (label + ".png")).is_file() and (p / (label + ".txt")).is_file(), (p, label)
        stats["screens"] += 1
    if "reports" in data:
        for kind, meta in data["reports"].items():
            report = (p / kind / "report.md").read_bytes()
            assert report == (p / kind / "download.md").read_bytes()
            assert hashlib.sha256(report).hexdigest() == meta["download"]["sha256"]
            assert meta["id"] == load(p / kind / "signature.json")["report_id"]
            stats["report_originals_and_downloads"] += 1
        assert data["preview"]["before"] == data["preview"]["after"]
        saved = load(p / "saved.json")
        bench = saved["exercises"][0]["sets"]
        keys = {(r["set_uuid"], r["revision"], r["reps"]) for r in bench}
        for kind in ("week", "month"):
            records = load(p / kind / "records.json.gz")["observation_summary"]["records"]
            current = [r for r in records if r["date"] == "2026-12-14"]
            assert keys == {(r["id"], r["revision"], r["value"]) for r in current}
            assert sorted([r.get("prior_completed_work_sets") for r in current], key=str) == (
                [0, 1] if p.name == "timed" else [None, None]
            )
            assert not any("2026-12-07" <= r["date"] < "2026-12-14" for r in records)
        assert data["steps"]["e1-p1-receipt"]["frame"]["focus"] == (
            "BODY" if ver == "before" else bench[1]["set_uuid"]
        )
        assert [s["completion_state"] for s in saved["exercises"][1]["sets"]] == [
            "skipped",
            "draft",
        ]
        assert saved["exercises"][2]["sets"][0]["completion_state"] == "aborted"
        assert float(bench[1]["rest_recorded_s"]) == 185 and bench[0]["rest_recorded_s"] is None
    if "final_row" in data:
        row = data["final_row"]
        assert row["completion_state"] == "draft" and all(
            row[k] is None for k in ("reps", "load_value", "rir")
        )
        expected = int(ver == "before" and p.name in ("side", "gear", "warm"))
        assert data["steps"]["changed-option"]["available"] == expected
        assert (
            row["planned"]["load_value"]
            == {
                "side": 22.5,
                "gear": 60,
                "warm": 65 if ver == "before" else 60,
                "none": 60,
                "race": 20,
            }[p.name]
        )
        records = load(p / "readback.json.gz")
        if p.parent.name == "bridge":
            for key, step in data["steps"].items():
                if not key.endswith("-receipt"):
                    continue
                msg = step["requests"][-1]
                assert (
                    msg["id"] == step["receipt"]["id"]
                    and msg["action"] == "apply_session_review_option"
                )
                act = (
                    "apply" if step["receipt"]["status"] == "saved" else "reject"
                ) + "_session_review_option"
                (event,) = [r for r in records["events"] if r["action"] == act]
                selector = json.loads(event["payload_json"])
                selector = selector.get("selector", selector)
                assert all(msg["payload"][k] == v for k, v in selector.items())
                assert step["storage"]["local"] == step["storage"]["session"]
                if p.name == "gear":
                    (draft,) = step["storage"]["local"][0]["drafts"].values()
                    assert draft["values"] == {
                        "load_value": "55",
                        "reps": "8",
                        "rir": "2",
                        "load_unit": "kg",
                    }
                stats["matched_commands"] += 1
    stats["browser_paths"] += 1


summary = {}
for ver in ("before", "after"):
    stats = Counter()
    for p in sorted((root / ver).rglob("receipt.json")):
        if p.parent.name == "next":
            continue
        check(p.parent)
    assert stats["browser_paths"] == (20 if ver == "before" else 25)
    summary[ver] = stats
compat = load(root / "compat/checks.json")
assert compat["before_hash"] == compat["after_hash"] and compat["old_status"] == "stale"
assert all(
    compat[k]["status"] == "error" for k in ["original_rejected", "old_confirmation_rejected"]
)
assert compat["accepted"]["status"] == "saved"
direct = load(root / "direct/checks.json")
assert len(direct) == 12 and all(item["result"] == "pass" for item in direct)
print(
    json.dumps(
        dict(summary=summary, extra_service=len(direct), compatibility=True, b_separate=2),
        ensure_ascii=False,
        indent=2,
    )
)
