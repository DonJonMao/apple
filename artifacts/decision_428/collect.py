"""Assemble a small review set from two independent offline synthetic runs."""

import gzip
import json
import shutil
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path


def read(f):
    return json.loads(f.read_text())


def dump(f, data):
    raw = (json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode()
    if f.suffix == ".gz":
        raw = gzip.compress(raw, mtime=0)
    f.write_bytes(raw)


def metrics(file, summary):
    text = file.read_text()
    brief = summary["brief"]
    assert all(line in text for line in brief.values())
    records = summary["records"]
    body = [e for e in summary["evidence"] if e["role"] == "body"]
    refs = [ref for e in summary["evidence"] for ref in e["refs"]]
    assert set(refs) <= {r["id"] for r in records}
    lines = [
        t.strip()
        for t in text.splitlines()
        if len(t.strip()) >= 20 and not t.startswith(("|", "<", "#"))
    ]
    return dict(
        characters=len(text),
        brief_characters=sum(len(t) for t in brief.values()),
        no_plan_repetitions=text.count("未选择适用的当前计划，先核对下一次安排。"),
        duplicate_long_lines=len(lines) - len(set(lines)),
        records=len(records),
        links=len(refs),
        chart_originals=len(summary["graph"]["marks"]),
        body_pairs=len(body),
        unique_body_refs=len({ref for e in body for g in e["body_refs"] for ref in g}),
        sha256=sha256(file.read_bytes()).hexdigest(),
    )


def assemble(root, dest, stage):
    out = dest / "chain" / stage
    out.mkdir(parents=True, exist_ok=True)
    folder = root / "chain"
    audit = root / "audit"
    result = read(folder / "journey.json")
    index = read(audit / "receipts.json")
    report = result["reports"]
    overview = {}
    for name in ("eight", "five", "early"):
        f = root / "pages" / name / "week-390-menu"
        menu = read(f / "result.json")
        entry = index[name]
        assert menu["id"] == entry["week"]["report_id"]
        entry["workbench"] = read(root / "quick" / name / "quick.json")
        entry["reader"] = menu
        for role, src in [("week", f / "download.md"), ("month", audit / f"{name}-month.md")]:
            key = name if role == "week" else name + "-month"
            t = out / (key + ".md")
            shutil.copyfile(src, t)
            summary = read(audit / (name + ("-week" if role == "week" else "") + ".json"))
            overview[key] = metrics(t, summary)
            assert overview[key]["sha256"] == entry[role]["sha256"]
        if name == "eight":
            assert menu["download"]["sha256"] == report["original"]["sha256"]
            for period in ("week", "month"):
                src = f / ("prior-" + period + ".md")
                assert sha256(src.read_bytes()).hexdigest() == menu["prior_" + period]["sha256"]
                shutil.copyfile(src, out / src.name)
            for label in ("first", "action"):
                if stage == "new":
                    shutil.copyfile(f / (label + ".png"), out / (label + ".png"))
    for name in ("second", "corrected", "month", "reissue"):
        t = out / (name + ".md")
        shutil.copyfile(folder / t.name, t)
        s = read(folder / (name + ".json"))
        overview[name] = metrics(t, s)
        assert overview[name]["sha256"] == report[name]["sha256"]
        tasks = [a for a in s["actions"] if (a.get("prior_observation") or {}).get("was_focus")]
        report[name]["tasks"] = [
            {
                k: a[k]
                for k in (
                    "status",
                    "exercise",
                    "set_position",
                    "condition_key",
                    "prior_observation",
                    "receipt_revisions",
                    "followup",
                )
                if k in a
            }
            for a in tasks
        ]
        if stage == "new":
            shutil.copyfile(folder / (name + ".png"), out / (name + ".png"))
    if stage == "new":
        shutil.copyfile(folder / "edit.png", out / "edit.png")
        src = root / "twofocus/distinct.json"
        shutil.copyfile(src, out / src.name)
        assert result["edit"]["untouched"] == 87
        assert (
            "8 次订正为 9 次" in report["corrected"]["text"]
            and "8 次订正为 9 次" in report["reissue"]["text"]
        )
        assert "12/08 7 次，记录值增加 1 次" in report["second"]["text"]
        assert "第 4 组缺少可比的练前身体配对" in report["second"]["text"]
        assert "12 月 5 日缺组开始时刻" in report["corrected"]["text"]
        assert "不更新原判断两次" not in report["corrected"]["text"]
    for key in ("m01", "baseline"):
        for period in ("month", "week"):
            path = root / "issued" / key
            tag = key + "-" + period
            overview[tag] = metrics(
                path / (period + ".md"), read(path / (period + "-summary.json"))
            )
            if key == "m01" and period == "month":
                shutil.copyfile(path / (period + ".md"), out / (tag + ".md"))
    dump(out / "receipts.json", index)
    dump(out / "journey.json", result)
    return overview


def main(before, after, dest):
    data = {stage: assemble(root, dest, stage) for stage, root in [("old", before), ("new", after)]}
    for key in data["old"]:
        a, b = [data[k][key] for k in ["old", "new"]]
        for field in ("records", "links", "chart_originals", "body_pairs", "unique_body_refs"):
            if b[field] < a[field]:
                raise ValueError((key, field, a[field], b[field]))
    dump(dest / "metrics.json", data)
    for key, d in data["new"].items():
        print(
            key, d["characters"], d["brief_characters"], d["records"], d["body_pairs"], d["links"]
        )
    for root, stage in ((before, "old"), (after, "new")):
        if (root / "follow.json").exists():
            audit = read(root / "follow.json")
            assert len(audit) == 20
            dump(dest / (stage + "-variants.json.gz"), audit)
        summary = read(root / "summary.json")
        assert sum(len(v) for v in summary.values()) == 85
        dump(dest / (stage + "-service.json"), summary)
    if (after / "proof.json").exists():
        shutil.copyfile(after / "proof.json", dest / "recompute.json")
        print(
            sum((Counter(x["checks"]) for x in read(dest / "recompute.json").values()), Counter())
        )


if __name__ == "__main__":
    main(*(Path(p).resolve() for p in sys.argv[1:]))
