"""Check measured text and chart geometry and verify archive member types."""

import json
from itertools import combinations
from pathlib import Path

from check import EXTRA, GRAPHS, SIZES, TEXT

root = Path(__file__).resolve().parent
for file in root.rglob("*"):
    if not file.is_file() or "__pycache__" in file.parts:
        continue
    assert not file.is_symlink()
    assert file.suffix in {".html", ".json", ".log", ".md", ".png", ".py", ".sh", ".txt"}, file
    with file.open("rb") as stream:
        assert not stream.read(32).startswith(b"SQLite format 3")
tags = {
    "hz-step",
    "hz-safety",
    "hz-track",
    "hz-week-row",
    "hz-headline",
    "hz-cell-value",
    "hz-column-number",
    "hz-area",
}
findings = {}
for phase in ["before", "after"]:
    inspected = 0
    overlays = []
    for case in GRAPHS + EXTRA + TEXT:
        path = root / phase / case
        data = json.loads((path / "receipt.json").read_text())
        assert data["status"] == "captured" and not data["errors"]
        assert data["ledger_before"] == data["ledger_after"] and data["model_calls"] == 0
        assert (path / "report.md").read_bytes() == (path / "download.md").read_bytes()
        for size in SIZES:
            rects = [e for e in data[size]["elements"] if e["tag"] in tags and e["text"].strip()]
            inspected += len(rects)
            for a, b in combinations(rects, 2):
                width = min(a["right"], b["right"]) - max(a["left"], b["left"])
                height = min(a["bottom"], b["bottom"]) - max(a["top"], b["top"])
                if width > 1 and height > 1:
                    overlays.append((case, size, a, b))
    findings[phase] = dict(nonempty_elements=inspected, overlays=overlays)
(root / "audit.json").write_text(json.dumps(findings, ensure_ascii=False, indent=1))
assert not any(m["overlays"] for m in findings.values())
