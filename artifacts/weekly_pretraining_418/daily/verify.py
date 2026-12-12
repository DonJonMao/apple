"""Verify the raw ledger result, review identity and UI screenshot receipts using the standard library."""
import gzip
import json
from hashlib import sha256
from pathlib import Path

base = Path(__file__).resolve().parent
versioned = {}
for surface in ("before", "after"):
    service = base / "service" / surface
    summary = versioned[surface] = json.loads((service / "summary.json").read_text(encoding="utf-8"))
    assert len(summary) == 12
    for key, item in summary.items():
        encoded = gzip.decompress((service / item["frozen_result_json"]).read_bytes())
        assert sha256(encoded).hexdigest() == item["result_sha256"], key
        signed = json.loads(encoded)["review"]
        assert signed["review_id"] == item["review_id"]
        assert signed.get("today_reading") == item["today_reading"]
        assert signed["schema_version"] == item["schema_version"]
before, after = versioned["before"], versioned["after"]
for key in ("refresh", "state", "plan"):
    ident = "psa.ex.barbell_bench_press"
    assert before[key]["observations"][ident]["status"] == "awaiting_observation"
    assert after[key]["observations"][ident]["comparison"] == after["initial"]["observations"][ident]["comparison"]
for item in json.loads((base / "service/receipt.json").read_text(encoding="utf-8"))["reopen"]:
    assert before[item["case"]]["result_sha256"] == item["same_sha256"]
receipt = json.loads((base / "browser/receipt.json").read_text(encoding="utf-8"))
assert not receipt["external_requests"]
scenarios = receipt["scenarios"]
assert scenarios["before"]["issues_before_reply"] == 0
assert scenarios["attached"]["draft_after_reply"] == {"load_value": "16", "reps": "6", "rir": "2"}
assert scenarios["locked"]["locked"] and not scenarios["locked"]["late_explanation_visible"]
for phase, case in scenarios.items():
    assert case["calls"] == ["in-memory"]
    for record in case["pending"] + case["final"]:
        path = base / "browser" / phase / record["file"]
        assert sha256(path.read_bytes()).hexdigest() == record["sha256"], path
        assert record["page_scroll"] <= record["page_width"]
        assert record["scroll"] <= record["width"]
        assert not record["badControls"]
print("24 exact ledger payloads, 2 historical reopen receipts, 3 controlled replies and 12 viewport captures verified.")
