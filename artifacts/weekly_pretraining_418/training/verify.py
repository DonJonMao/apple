"""Verify screenshot digests, measures and signed identities in this evidence directory."""
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parent


def read(file):
    return json.loads((root / file).read_text(encoding="utf-8"))


def verify_images(folder, data):
    if isinstance(data, list):
        return sum(verify_images(folder, row) for row in data)
    if not isinstance(data, dict):
        return 0
    if "sha256" in data and "file" in data:
        file = folder / data["file"]
        assert file.is_relative_to(root)
        assert hashlib.sha256(file.read_bytes()).hexdigest() == data["sha256"], file
        return 1
    return sum(verify_images(folder, child) for child in data.values())


def geometry(screen):
    keys = ["session-review", "review-headline", "review-action", "review-brief",
            "review-followup", "record-next", "recent-sets", "pre-state"]
    boxes = {}
    for key in keys:
        selector = f'[data-{"action" if key in keys[-3:] else "testid"}="{key}"]'
        item = screen["boxes"].get(selector)
        if item:
            boxes[key] = {k: item[k] for k in ("top", "bottom", "disclosure", "rendered")}
    return {"file": screen["file"], "viewport": screen["viewport"], "boxes": boxes, "sha256": screen["sha256"]}


def summarize():
    indexed = {}
    verified = 0
    for version in ("before", "after"):
        run = read(version + "/receipt.json")
        assert run["synthetic_only"] and not run["model_calls"]
        assert run["opposite_screens_differ"] == (version == "after")
        assert len(run["cases"]) == 9
        cases = {}
        for name, case in run["cases"].items():
            folder = root / version / name
            verified += verify_images(folder, case)
            snapshot = read(folder / "signed.json")
            assert case["review_id"] == snapshot["review_id"]
            assert case["issues_after_reload"] == 1 and not case["errors"]
            if version == "after":
                assert all(case["checks"].values())
                assert case["first_jump"]["instance"] == snapshot["today"]["instance_id"]
                assert case["focus_set"]["instance"] == snapshot["today"]["instance_id"]
                assert case["focus_set"]["set"] == case["recorded"]["set_uuid"]
                assert not any(x["badControls"] for x in case["review_screens"] + case["advice_screens"])
            cases[name] = {
                "version": snapshot["version"], "review_id": case["review_id"], "checks": case["checks"],
                "today": snapshot["today"], "elapsed_ready_s": case["elapsed_to_ready_s"],
                "first_jump": case.get("first_jump", {}).get("records", [])[:1],
                "focus": case.get("focus_set"), "completed": case.get("recorded"),
                "after_reload": case["issues_after_reload"],
                "geometry": [geometry(x) for x in case["review_screens"]],
            }
        indexed[version] = cases
        repeated = read("reopen-" + version + "/receipt.json")["cases"]
        assert len(repeated) == 4
        delays = []
        for name, case in repeated.items():
            verified += verify_images(root / ("reopen-" + version) / name, case)
            assert len(case["reloads"]) == 2
            for r in case["reloads"]:
                assert r["same_issue"] and r["same_text"] and r["issues_after"] == 1
                delays.append(r["elapsed_reopen_s"])
            if version == "after":
                assert all(case["checks"].values())
        indexed[version + "_reload_s"] = delays
    handoffs = read("monthly_handoff_browser/receipt.json")["results"]
    assert len(handoffs) == 8 and all(x["issues"] == 1 and x["reload_same_review"] and not x["errors"] for x in handoffs)
    options = read("options/receipt.json")["results"]
    assert len(options) == 3
    for row in options:
        verified += verify_images(root / "options" / row["mode"], row)
        assert row["draft"] == ["45", "9", "1"] and row["actual"]["completion_state"] == "completed"
        assert (row["planned_before"] != row["planned_after"]) == (row["mode"] == "applied")
        assert int(row["actual"]["load_value"]) == 45 and row["actual"]["reps"] == 9
    indexed["verified_screenshot_digests"] = verified
    indexed["png_files"] = len(list(root.rglob("*.png")))
    indexed["synthetic_only"] = True
    indexed["model_calls"] = 0
    print(json.dumps(indexed, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    summarize()
