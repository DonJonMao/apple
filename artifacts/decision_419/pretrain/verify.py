"""Offline cross-check of the emitted service receipts and the selected browser focus."""
import gzip
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def raw(path):
    data = path.read_bytes()
    return gzip.decompress(data) if path.suffix == ".gz" else data


def signed(path, digest):
    data = raw(path)
    assert hashlib.sha256(data).hexdigest() == digest, path
    return data


def read(name):
    return json.loads(raw(ROOT / name))


def service():
    before, after = [read(f"{name}/summary.json") for name in ("before", "after")]
    assert not before["model_calls"] and not after["model_calls"]
    assert before["runs"].keys() == after["runs"].keys() and len(after["runs"]) == 48
    receipts = []
    for name in before["runs"]:
        assert raw(ROOT / "before" / f"{name}.input.json") == raw(ROOT / "after" / f"{name}.input.json")
        for folder, group in (("before", before), ("after", after)):
            row = group["runs"][name]
            base = ROOT / folder
            for key in ("input", "visible", "ledger"):
                ref = row[key]
                data = signed(base / ref["file"], ref["raw_sha256"])
                if key == "ledger":
                    result = json.loads(data)
                    assert result["review"]["today_reading"] == row["today_reading"]
                    assert result["review"]["review_id"] == row["review_id"]
                    assert result["review"]["schema_version"] == group["version"]
            for issued in row["reports"]:
                for key in ("report", "receipt"):
                    ref = issued[key]
                    data = signed(base / ref["file"], ref["raw_sha256"])
                    if key == "receipt":
                        record = json.loads(data)
                        assert all(record[k] == issued[k] for k in ("report_id", "content_signature", "version"))
                        receipts.append(issued["report_id"])
    print("48 matched inputs, 96 signed workout readings,", len(receipts), "report receipts and source documents verified")


def browser():
    names = read("browser-before/summary.json")["failures"].keys()
    assert names == read("browser-after/summary.json")["failures"].keys() and len(names) == 14
    errors = dict(before=[], after=[])
    for name in names:
        assert raw(ROOT / "browser-before" / name / "inputs.json") == raw(ROOT / "browser-after" / name / "inputs.json")
        for phase in ("before", "after"):
            folder = ROOT / ("browser-" + phase) / name
            data = read(folder / "receipt.json")
            assert not data["errors"] and data["checks"]["read-only"]
            for label, digest in data["raw_sha256"].items():
                payload = json.loads(signed(folder / (label + ".json.gz"), digest))
                if label == "review":
                    assert payload["review_id"] == data["review_id"]
                else:
                    assert payload["report_id"] == data["reports"][label]
            target, actual = data["first"], data["focus"]
            if any(target[field] != actual[field] for field in ("instance", "set")):
                errors[phase].append(name)
            if phase == "after":
                assert all(data["checks"].values())
                answer = data["screen"]["boxes"]['[data-testid="review-reassessment"]']
                assert answer["rendered"] and not answer["disclosure"] and 0 < answer["bottom"] <= 844
                assert answer["text"] in (folder / "reading.txt").read_text()
                assert answer["text"] not in (folder / "why.txt").read_text()
    print("14 matched browser inputs, read-only navigation, wrong instance or UUID", errors)
    assert not errors["after"]


def control():
    old = read("controlled/receipt-before418.json")["scenarios"]["before418"]
    results = read("controlled/receipt.json")
    current, late = [results["scenarios"][key] for key in ("attached", "locked")]
    assert not results["external_requests"]
    assert old["refresh_calls"] == ["in-memory", "in-memory"] and not old["same_signed_facts"]
    assert current["refresh_calls"] == ["in-memory"] and current["same_signed_facts"]
    assert current["draft_after_reply"] == {"load_value": "16", "reps": "6", "rir": "2"}
    assert late["locked"] and not late["late_explanation_visible"] and late["actual_before_reply"]["reps"] == 6
    views = read("readers/receipt.json")
    assert not views["model_calls"] and len(views["cases"]) == 9
    assert all(all(item["checks"].values()) and not item["errors"] for item in views["cases"].values())
    print("Controlled refresh and late explanation verified, 9 browser regression cases verified")


if __name__ == "__main__":
    service()
    browser()
    control()
