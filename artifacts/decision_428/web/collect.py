"""Keep complete text and source identities compressed. Retain selected indexed PNGs only."""

import gzip
import json
import sys
from collections import Counter
from pathlib import Path

from PIL import Image
from replay import BASE, EXTRA, MATRIX, W, jobs

REOPEN = ["baseline:390:week", "m01:390:month", "longtie:390:month:fallback"]
PAIRED = [
    "baseline/week-390/first",
    "baseline/month-390/first",
    "eight/week-390-menu/first",
    "eight/week-390-menu/aligned",
    "five/week-390-menu/first",
    "early/week-390-menu/first",
    "m01/month-390/body",
    "complex/month-390/first",
    "B/month-390/first",
    "middle/month-390/first",
]
AFTER = [
    "baseline/month-390/distribution",
    "complex/month-390/distribution",
    "eight/week-390-menu/action",
    "five/week-390-menu/action",
    "early/week-390-menu/action",
    "m01/month-390/first",
    "tired/month-390/body",
    "long/month-320/distribution",
    "baseline/month-1440/first",
    "baseline/week-320/first",
    "six/week-390/first",
]


def encode(data):
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    assert "/home/" not in raw and "/run/user/" not in raw
    return raw.encode()


def image(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as original:
        original.convert("RGB").quantize(256, dither=Image.Dither.NONE).save(
            destination, optimize=True
        )


def collect(stage, cases, data, months, out):
    bundle = {"records": {}, "sets": {}}
    for source, _, case, width, period, *mode in jobs(cases, data, months, out):
        name = "/".join([case, "-".join([period, width, *mode])])
        folder = out / name
        log = json.loads((folder / "result.json").read_text())
        assert not (log["errors"] or log["small_targets"] or log["overflow"])
        assert log["read_only"] and log["download"]["sha256"] == log["reopen"]["sha256"]
        assert all(log[key]["frozen_exact"] for key in ("download", "reopen"))
        if log["entry"] == "menu":
            assert log["refresh"]["sha256"] == log["download"]["sha256"]
        if (
            case == "complex"
            and stage == "new"
            and (months.parent / "recheck" / case / "raw.json").exists()
        ):
            source = months.parent / "recheck"
        if case == "six":
            source = out.parent / "controls"
            assert "记录值持平" in log["initial"] and "不更新原判断" in log["initial"]
            log["saved"] = json.loads((source / case / "saved.json").read_text())
        raw = json.loads((source / case / "raw.json").read_text())
        for event in log["dialogs"]:
            assert all(raw[k]["revision"] == rev for k, rev in event["refs"])
        log["visible"] = (folder / "first.txt").read_text()
        bundle["sets"][case] = raw
        bundle["records"][name] = log
    if stage == "new":
        for case, delta in {"eight": "记录值增加 2 次", "five": "记录值减少 1 次"}.items():
            item = bundle["records"][case + "/week-390-menu"]
            assert delta in item["initial"] and "不比较中位数" in item["aligned"]
            assert "暂无同期对照" not in item["aligned"]
        assert "405 分钟" in next(
            d["text"] for d in bundle["records"]["m01/month-390"]["dialogs"] if d["name"] == "body"
        )
        assert all(f"器械 {k}" in bundle["records"]["long/month-320"]["initial"] for k in [1, 2])
        assert "量表未确认" in bundle["records"]["tired/month-390"]["initial"]
    (W / f"{stage}.json.gz").write_bytes(gzip.compress(encode(bundle), mtime=0))
    logs = list(bundle["records"].values())
    actions = [item for log in logs for item in log["dialogs"]]
    return {
        "combinations": len(logs),
        "menu": sum(item["entry"] == "menu" for item in logs),
        "dialogs": len(actions),
        "keyboard": sum(d["keyboard"] for d in actions),
        "max_return_move_px": max(d["return_movement"] for d in actions),
        "viewport": Counter(f"{r['media']['width']}x{r['media']['height']}" for r in logs),
        "browser": sorted({r["browser"] for r in logs}),
        "reports": {name: row["id"] for name, row in bundle["records"].items()},
    }


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve()
    web = root / "web"
    summary = {}
    for stage, cases, data, month in [
        ("old", BASE, "before", "old"),
        ("new", MATRIX.read_text().splitlines() + EXTRA + ["six:390:week"], "final", "after"),
        ("reopened", REOPEN, "before", "old"),
    ]:
        out = web / ("retest" if stage == "new" else stage)
        summary[stage] = collect(stage, cases, root / data, root / "month" / month, out)
        for tag in PAIRED + AFTER if stage == "new" else PAIRED if stage == "old" else []:
            path = Path(stage, tag + ".png")
            image(out / (tag + ".png"), W / path)
    probes = {
        p.parent.name: json.loads(p.read_text())
        for p in (web / "retest-probes").glob("*/result.json")
    }
    assert len(probes) == 7
    for case, receipt in probes.items():
        key = case + ("/week-390-menu" if case in {"early", "five", "eight"} else "/month-390")
        if case == "six":
            key = "six/week-390"
        assert receipt["id"] == summary["new"]["reports"][key]
    (W / "probes.json").write_bytes(encode(probes))
    image(web / "retest-probes/eight/hz-step.png", W / "new/eight/week-320-844/action.png")
    (W / "matrix.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    for stage, values in summary.items():
        print(stage, {k: v for k, v in values.items() if k != "reports"})
    print("320x844", len(probes), sum(len(r["clicks"]) for r in probes.values()))
