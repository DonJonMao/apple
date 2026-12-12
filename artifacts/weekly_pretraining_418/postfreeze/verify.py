"""Read the retained production-browser receipts and check identity, pair scope and reloads."""
import hashlib
import json
from pathlib import Path

folder = Path(__file__).resolve().parent
dual = json.loads((folder / "equipment_review_browser/browser-results.json").read_text())
rerun = json.loads((folder / "reopen-after/receipt.json").read_text())
assert dual["synthetic_only"] and rerun["synthetic_only"] and not rerun["model_calls"]
assert not dual["baseline"] and not rerun["baseline"]
assert dual["chromium"] == rerun["browser"]
summaries = []
for scenario in ["a-only", "b-only", "both", "protocol"]:
    expected = {"a-only": (2, 0), "b-only": (0, 2)}.get(scenario, (2, 2))
    for width in ("390", "1440"):
        for order in ("AB", "BA"):
            record = dual["scenarios"][scenario][width][order]
            target = record["target"]
            assert record["plan_order"] == order and target["counts"] == [1, 1, 1]
            assert target["status"] == "single_exercise_only"
            assert set(t["direction"] for t in target["tracks"]) == (
                {"higher", "lower"} if sum(expected) == 4 else {"higher"})
            cards = record["cards"]
            assert cards["A"]["instance_id"] != cards["B"]["instance_id"]
            assert (cards["A"]["equipment_id"] == cards["B"]["equipment_id"]) == (scenario == "protocol")
            assert (cards["A"]["tempo"] != cards["B"]["tempo"]) == (scenario == "protocol")
            checked = {}
            for key, count in zip("AB", expected, strict=True):
                card = cards[key]
                assert card["plan_position"] == order.index(key)
                assert card["comparable_sessions"] == card["sleep_pair_count"] == len(card["pairs"]) == count
                original = {p["ref"]: p["revision"] for t in card["card_tracks"] for p in t["readings"] if p["eligible"]}
                assert len(original) == count
                assert original == {p["original_group"]: p["training_revision"] for p in card["pairs"]}
                assert all(p["expanded_drilldown"] and p["sleep_source"]["revision_sha256"] for p in card["pairs"])
                checked[key] = original
            assert not set(checked["A"]) & set(checked["B"])
            summaries.append({"scenario": scenario, "width": width, "order": order, "review_id": record["review_id"],
                "direction": target["exercise_direction"], "refs_with_revisions": checked})
assert len(summaries) == 16
saved = dual["scenarios"]["a-only"]["390"]["BA"]["subsequent_training_save"]
assert saved["same_frozen_data_after_save"] and saved["training_status"] == "completed"
delays = []
issued = []
digests = 0
for name in ("interruption", "new-pair", "with-prior", "follow"):
    case = rerun["cases"][name]
    assert all(case["checks"].values())
    assert case["issues_before"] == 1 and len(case["reloads"]) == 2
    issued.append(case["elapsed_ready_s"])
    for reload in case["reloads"]:
        assert reload["same_issue"] and reload["same_text"] and reload["issues_after"] == 1
        delays.append(reload["elapsed_reopen_s"])
    screens = [x["screen"] for x in case["reloads"]]
    if "jump_screen" in case:
        screens.append(case["jump_screen"])
    for item in screens:
        path = folder / "reopen-after" / name / item["file"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"]
        digests += 1
print(json.dumps({"synthetic_only": True, "model_calls": 0, "browser": dual["chromium"],
                  "equipment_browser_cases": len(summaries), "review_cases": len(issued),
                  "ready_s": issued, "reopen_s": delays, "png_digests": digests,
                  "equipment": summaries}, ensure_ascii=False, indent=2))
