"""Validate signed service captures and actual Chromium interactions. No live database access."""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from shutil import copyfile


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify(root):
    summary = {}
    for version in ("before", "after"):
        folder = root / version
        docs = sorted(folder.glob("*/*.md"))
        assert len(docs) == 36, len(docs)
        for md in docs:
            record = read(md.with_suffix(".json"))
            assert record["sha256"] == sha256(md.read_bytes()).hexdigest()
            assert record["brief"]["finding"] in md.read_text()
            assert record["brief"]["action"] in md.read_text()
            if md.stem == "week":
                continue
            directory = md.parent
            case = directory.name
            fresh = version == "after"
            inputs = read(root / "inputs" / (case + ".json"))
            raw = read(directory / "raw.json")
            assert len(raw) == sum(len(r) for s in inputs["rows"] for _, r in s["entries"])
            (scope,) = record["fields"]
            title = scope["titles"]["month"]
            if case in ("both_up", "both_down", "opposite", "unequal"):
                assert ("组位分化" in record["brief"]["finding"]) == (
                    not fresh or case == "opposite"
                )
                if fresh and case in ("both_up", "both_down"):
                    assert ("各多做 1 次" if case == "both_up" else "各少做 1 次") in title
                    assert "第 2 组只记录了 2 场" in title
                if fresh and case == "unequal":
                    assert "回升" in title and "仍低于" in record["brief"]["finding"]
            if case in (
                "peak",
                "valley",
                "pause",
                "rebound",
                "order",
                "order_prior",
                "again",
                "again_prior",
            ):
                move = scope["order"]
                assert move["title"] in md.read_text()
                if fresh and case in ("peak", "valley"):
                    values, line, action = (
                        ([12, 9, 12, 11, 10, 9], "从 12 次连续 3 次降至 9 次", "下降是否持续")
                        if case == "peak"
                        else ([12, 9, 7, 6, 8, 9], "从 6 次连续 2 次回升至 9 次", "回升能否保持")
                    )
                    assert [raw[i]["reps"] for i in move["refs"]] == values
                    assert (
                        line in title and "11/07" in title and action in record["brief"]["action"]
                    )
                if case.startswith("again"):
                    assert "多次换序" in title and "10→7 次" in title
            if case in ("incline", "incline_prior", "dense", "dense_prior"):
                expected = fresh or "_prior" not in case
                assert ("highlight" in scope) == expected
                if expected:
                    primary = scope["highlight"]
                    assert [raw[i]["reps"] for i in primary["refs"]] == [15, 12, 10, 9, 8]
                    subject = (
                        "上斜哑铃卧推第 2 组"
                        if case.startswith("incline")
                        else "杠铃平板卧推第 1 组"
                    )
                    assert subject + "连续 4 次回落，15→8 次" in title
                    assert subject in record["brief"]["action"]
                    if case.endswith("prior"):
                        assert "周报" in record["brief"]["finding"]
            if case.split("_")[0] in {"two", "moved", "split", "effort"}:
                assert "highlight" not in scope
        summary[version] = {"originals": len(docs)}
    for name, count in [("web-old", 8), ("web-final", 24), ("web-history", 6)]:
        results = sorted((root / name).glob("*/*/result.json"))
        assert len(results) == count
        dialogs = 0
        for path in results:
            r = read(path)
            assert r["read_only"] and not r["errors"] and r["overflow"] == 0
            saved = root / ("after" if name == "web-final" else "before") / r["case"]
            record = read(saved / (r["period"] + ".json"))
            assert r["download"]["sha256"] == r["reopen"]["sha256"]
            assert r["download"]["frozen_exact"] and r["reopen"]["frozen_exact"]
            if r["entry"] == "saved":
                assert r["id"] == record["report"] and r["download"]["sha256"] == record["sha256"]
            else:
                assert (
                    r["download"]["sha256"]
                    == sha256((path.parent / "download.md").read_bytes()).hexdigest()
                )
            raw = read(saved / "raw.json")
            dialogs += len(r["dialogs"])
            for dialog in r["dialogs"]:
                assert all(raw[uid]["revision"] == rev for uid, rev in dialog["refs"])
            if r["period"] == "month":
                field = record["fields"][0]
                if "order" in field:
                    order = next(d for d in r["dialogs"] if d["name"] == "order")
                    assert [i for i, _ in order["refs"]] == field["order"]["refs"]
                if "highlight" in field:
                    assert len(r["bars"]) == 5 and all(b["lines"] < 1.1 for b in r["bars"])
                    assert (
                        max(b["bottom"] for b in r["bars"]) - min(b["bottom"] for b in r["bars"])
                        < 1
                    )
                    points = [
                        d["refs"][0][0] for d in r["dialogs"] if d["name"].startswith("point")
                    ]
                    assert points == field["highlight"]["refs"]
                    if r["width"] == 390:
                        assert r["safety"]["y"] + r["safety"]["height"] < 844
        summary[name] = {"visits": len(results), "dialogs": dialogs, "downloads": 2 * len(results)}
    return summary


def collect(work, root):
    def keep(src, dst):
        dst.parent.mkdir(parents=True, exist_ok=True)
        copyfile(src, dst)

    for ver, src in (("before", "old"), ("after", "final")):
        for path in (work / src).glob("*/*"):
            if path.name == "input.json":
                assert read(work / "old" / path.parent.name / path.name) == read(
                    work / "final" / path.parent.name / path.name
                )
                keep(path, root / "inputs" / (path.parent.name + ".json"))
            elif path.suffix in {".md", ".json"}:
                keep(path, root / ver / path.parent.name / path.name)
    for section in ("web-old", "web-final", "web-history"):
        for path in (work / section).glob("*/*/*"):
            if (
                path.name in {"result.json", "first.png", "point5.png", "order.png", "aligned.png"}
                or path.name == "download.md"
                and path.parent.name.endswith("-menu")
            ):
                keep(path, root / path.relative_to(work))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", type=Path)
    parser.add_argument("--root", type=Path, default=Path(__file__).parent)
    args = parser.parse_args()
    if args.collect:
        collect(args.collect, args.root)
    print(json.dumps(verify(args.root), ensure_ascii=False, indent=2))
