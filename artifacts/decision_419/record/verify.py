"""Audit the frozen 4.19 recording evidence locally. No database or network."""
import gzip
import hashlib
import json
from html.parser import HTMLParser
from pathlib import Path

BASE = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.fragments, self.files = set(), set(), set()

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key == "id":
                self.ids.add(value)
            if key not in {"href", "src"}:
                continue
            if value.startswith("#"):
                self.fragments.add(value[1:])
            else:
                path = (BASE / value).resolve()
                assert path.is_relative_to(BASE) and path.is_file(), value
                self.files.add(value)


def verify():
    links = Links()
    links.feed((BASE / "index.html").read_text(encoding="utf-8"))
    assert links.fragments <= links.ids
    data = read(BASE / "comparison.json")
    assert len(data) == 25 and data.keys() <= links.ids
    counters = dict.fromkeys(("checks", "mismatches", "issued", "in_view_390", "four_layouts",
                              "record_offscreen_320", "record_offscreen_large"), 0)
    for name, value in data.items():
        docs = []
        for version in ("before", "after"):
            folder = BASE / version / name
            receipt = read(folder / "receipt.json")
            if receipt["review_id"]:
                signed = gzip.decompress((folder / "issue.json.gz").read_bytes())
                assert hashlib.sha256(signed).hexdigest() == read(folder / "issue-meta.json")["source_sha256"]
                assert json.loads(signed)["review"]["review_id"] == receipt["review_id"]
            else:
                assert receipt["status"] == "locked_without_review"
            for report in folder.glob("*.md"):
                assert hashlib.sha256(report.read_bytes()).hexdigest() == read(report.with_suffix(".json"))["sha256"]
            docs.append((read(folder / "inputs.json"), receipt))
        (original, old), (inputs, actual) = docs
        assert original["inputs"] == inputs["inputs"]
        assert all(actual["checks"].values()) and not actual["errors"]
        counters["checks"] += len(actual["checks"])
        target = inputs["expectation"]
        if target is not None:
            focus = actual["focus"]
            assert (focus["instance"], focus["set"]) == (target["instance"], target["set"])
            assert actual["before"] == actual["after"]
            baseline = original["expectation"]
            old_focus = old["focus"]
            wrong = (old_focus["instance"], old_focus["set"]) != (baseline["instance"], baseline["set"])
            assert wrong == value["baseline_focus_mismatch"]
            counters["mismatches"] += wrong
        else:
            assert name == "free" and actual["checks"]["empty-draft"]
        if actual["review_id"]:
            counters["issued"] += 1
            box = actual["review"]["boxes"]['[data-testid="review-reassessment"]']
            assert not box["disclosure"] and box["rendered"] and box["text"] in actual["summary"]
            counters["in_view_390"] += 0 <= box["top"] < box["bottom"] <= 844
        if actual.get("layouts"):
            counters["four_layouts"] += 1
            desktop, narrow, larger = actual["layouts"]
            for prefix, panel in [("320", narrow), ("large", larger)]:
                box = panel["screen"]["boxes"]['[data-action="record-next"]']
                counters["record_offscreen_" + prefix] += box["bottom"] > 844
            for panel in (desktop, narrow, larger):
                assert all(0 <= panel["focus"][field]["top"] < panel["focus"][field]["bottom"]
                           <= panel["screen"]["viewport"]["height"] for field in ("focus", "context"))
    print(json.dumps(dict(cases=len(data), linked_files=len(links.files), **counters), indent=2))


if __name__ == "__main__":
    verify()
