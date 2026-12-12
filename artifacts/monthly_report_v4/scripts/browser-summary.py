from pathlib import Path
import json, hashlib, sys

root = Path(sys.argv[1])
sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
result = {
    "synthetic_only": True,
    "real_users": False,
    "real_model": False,
    "legacy_origin": "4.15 and 4.16 are carried forward byte-for-byte from after-final. The updated initial action and body choices apply only to newly issued summaries.",
    "browser": "Chromium, Playwright, synthetic SQLite, local Streamlit",
    "timing": "history_seconds is a functional direct link observation. Separate large-sample timings use 1 cold and 30 warm history button clicks.",
    "batches": {},
}
for run in ("before", "after-verified"):
    batch = {"views": [], "screenshots": len(list((root / run).rglob("*.png")))}
    for path in sorted((root / run).rglob("receipt.json")):
        receipt = json.loads(path.read_text())
        assert receipt["synthetic_only"] and {v["width"] for v in receipt["views"]} == {390, 1440}
        for view in receipt["views"]:
            case = path.parent.relative_to(root / run).as_posix()
            width = view["width"]
            receipt_hash = view["history"]["download"]["sha256"]
            assert (
                not view["errors"] and view["read_only_ledger"] and not view.get("model_attempts")
            )
            row = {
                "case": case,
                "width": width,
                "version": view["history"]["version"],
                "sha256": receipt_hash,
                "downloads": 1,
                "history_seconds": view["history_seconds"],
                "read_only": True,
                "records": len(view.get("drill", {}).get("originals", [])),
                "body_refs": len(view.get("drill", {}).get("body", [])),
                "default_body_rows": len(view.get("drill", {}).get("default_body", [])),
                "default_action": view.get("drill", {}).get("action"),
                "action_links": int("action" in view.get("drill", {})),
                "followup_rows": len(view.get("drill", {}).get("followup", [])),
                "reflow": len(view.get("reflow", {})),
                "errors": [],
            }
            if row["default_action"]:
                assert row["default_action"]["latest_signed_record"]
            assert receipt_hash == sha(path.parent / f"{width}-download.md")
            if case == "4.15/legacy":
                assert (
                    receipt_hash
                    == "aa39b7da51815e0c5c3f097fb90fd05743a53f63f616e28ab0457d3247d14275"
                )
            if case == "4.16/legacy":
                assert receipt_hash == sha(root / "before/M01/390-download.md")
            if "generated" in view:
                row["downloads"] += 1
                assert (
                    receipt_hash
                    == view["generated"]["download"]["sha256"]
                    == sha(path.parent / f"{width}-generated-download.md")
                )
            if "failure" in view:
                row["downloads"] += 2
                for step in ("pending", "failed"):
                    assert (
                        receipt_hash
                        == view["failure"][step]["sha256"]
                        == sha(path.parent / f"{width}-{step}.md")
                    )
            for route in ("history", "generated"):
                if route not in view:
                    continue
                card = view[route]
                boxes = card["geometry"]["boxes"]
                assert card["download"]["frozen_exact"]
                row[route] = {
                    key: {
                        "top": round(box["y"], 1),
                        "bottom": round(box["bottom"], 1),
                        "visible": box["visible"],
                    }
                    for key, box in boxes.items()
                }
                if row["version"] == "observation-reading-3":
                    assert card["geometry"]["overflow"] <= 1
                    assert all(
                        box["visible"] and box["font_px"] >= 16
                        for box in boxes.values()
                        if box["text"]
                    )
            for reading in view.get("reflow", {}).values():
                assert reading["overflow"] <= 1
            batch["views"].append(row)
    batch["count"] = len(batch["views"])
    assert batch["count"] == (22 if run == "before" else 28)
    batch["totals"] = {
        key: sum(row[key] for row in batch["views"])
        for key in (
            "downloads",
            "records",
            "body_refs",
            "default_body_rows",
            "action_links",
            "followup_rows",
            "reflow",
        )
    }
    assert batch["totals"]["downloads"] == len(list((root / run).rglob("*.md")))
    print(run, batch["count"], batch["totals"], "screenshots", batch["screenshots"])
    for row in batch["views"]:
        if row["width"] == 390 and row["case"] in (
            "M01",
            "F05",
            "B05",
            "third_target_counterexample",
        ):
            print(
                row["case"],
                {
                    route: [
                        row[route][part]
                        for part in ("finding", "下一步", "action", "safety", "update")
                        if part in row[route]
                    ]
                    for route in ("generated", "history")
                },
            )
    result["batches"][run] = batch
(root / "summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
