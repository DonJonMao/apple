"""Positive assertions reused verbatim for pre-fix and candidate output."""

import json
import re
import sys
from pathlib import Path

TEXT = ("W08", "W09", "body", "zero_reps")
GRAPHS = (
    "W10",
    "W02",
    "ordinary",
    "no_rir",
    "zero_rir",
    "M06",
    "load",
    "same_day_reversal",
    "W06",
    "third_target_counterexample",
    "duplicate_compound",
    "pull_week",
    "pull_month",
    "squat",
)
EXTRA = ("dense", "seven", "equipment", "five")
SIZES = ("390-100", "1440-100", "320-100", "320-150")


def review(path):
    report = {}
    failed = []
    for case in GRAPHS + TEXT + EXTRA:
        record = path / case
        rec = json.loads((record / "receipt.json").read_text())
        detail = report[case] = {}

        def test(name, ok):
            if not ok:
                failed.append(case + "/" + name)

        test(
            "browser",
            rec["status"] == "captured" and not rec.get("errors") and rec.get("model_calls") == 0,
        )
        if rec["status"] != "captured":
            continue
        test("ledger", rec["ledger_before"] == rec["ledger_after"])
        test(
            "download", (record / "download.md").read_bytes() == (record / "report.md").read_bytes()
        )
        detail["pairs"] = sum(
            len(v.get("rows", []))
            for a in rec.get("areas", [])
            for v in a["opened"].values()
            if isinstance(v, dict)
        )
        detail["modals"] = sum(
            v.get("focus_returned", False)
            for a in rec.get("areas", [])
            for v in a["opened"].values()
            if isinstance(v, dict)
        )
        page = (record / "screen.txt").read_text()
        signed = json.loads((record / "summary.json").read_text())
        if case in TEXT:
            test(
                "text-branch",
                not signed.get("graph")
                and signed["brief"]["finding"] in page
                and signed["brief"]["action"] in page,
            )
            if case == "zero_reps":
                test("stop", "中止" in page and not signed["coverage"]["recorded_work_sets"])
        for size in SIZES:
            met = rec[size]
            test(size + "-horizontal", met["overflow"] <= 1)
            test(
                size + "-bounds",
                all(
                    e["horizontal"] <= 1
                    and e["left"] >= -1
                    and e["right"] <= met["viewport"][0] + 1
                    for e in met["elements"]
                ),
            )
            if case in TEXT:
                continue
            if size == "320-150":
                test(size + "-keyboard", met["keyboard"] == [True, True, True])
            entry = detail[size] = {}
            for cls in ("hz-step", "hz-safety"):
                b = next(x for x in met["textBounds"] if x["name"] == cls)
                node = next(x for x in met["elements"] if x["tag"] == cls)
                visible = (
                    bool(b["text"].strip())
                    and b["top"] >= 0
                    and b["scroll"] == 0
                    and node["centerHit"]
                )
                entry[cls] = dict(
                    bottom=round(b["bottom"], 2),
                    scroll=round(b["scroll"], 2),
                    visible=visible,
                    element_bottom=round(node["bottom"], 2),
                    element_visible=node["visible"],
                )
                if size.startswith(("390", "1440")):
                    test(size + "-" + cls, visible)
            if case in ("dense", "seven"):
                bars = met["bars"]
                widths = [b[1] for b in bars]
                units = [b[2] / int(b[0]) for b in bars if int(b[0])]
                entry["bar_width_range"] = [min(widths), max(widths)]
                test(size + "-width", max(widths) - min(widths) < 0.1)
                test(size + "-axis", max(units) - min(units) < 0.1)
        if case == "dense":
            detail["selection"] = rec.get("selection")
            detail["return"] = rec.get("return")
            test("resize", rec["selection"] == [True, True, True])
            test("return", rec["return"])
            test(
                "size",
                signed["coverage"]["sessions"] == 13
                and signed["coverage"]["recorded_work_sets"] == 117,
            )
        if case in ("W06", "third_target_counterexample"):
            test("theme-switch", rec["switch"]["before"] == rec["switch"]["after"])
            test("area-switch", rec["switch"]["before"] == rec["switch"]["after_scope"])
        if case == "W06":
            for area in rec["areas"]:
                test("global", bool(re.search(r"全周\s*2\s*场", area["text"])))
                test("scope", bool(re.search(r"当前.{0,7}1\s*场", area["text"])))
                if "背" in area["target"]:
                    test(
                        "back-no-sleep",
                        not any(v in area["body"] for v in ("450", "7:30", "7 小时")),
                    )
        if case in ("five", "pull_month", "pull_week"):
            headline = rec["areas"][0]["heading"]
            test(
                "title",
                bool(
                    re.search(r"(首组|第\s*1\s*组)", headline)
                    and re.search(r"第\s*[二2]\s*组", headline)
                ),
            )
        if case == "equipment":
            test(
                "equipment",
                all(re.search(r"器械\s*" + n, rec["areas"][0]["heading"]) for n in ("1", "2")),
            )
    totals = {
        size: {
            kind: [
                sum(report[case].get(size, {}).get(cls, {}).get(kind, False) for case in GRAPHS)
                for cls in ("hz-step", "hz-safety")
            ]
            for kind in ("visible", "element_visible")
        }
        for size in SIZES
    }
    data = dict(
        totals=totals,
        downloads=sum((path / c / "download.md").is_file() for c in report),
        modals=sum(c.get("modals", 0) for c in report.values()),
        raw_rows=sum(c.get("pairs", 0) for c in report.values()),
        failed=failed,
    )
    print(json.dumps(data, ensure_ascii=False, indent=1))
    (path / "measurements.json").write_text(
        json.dumps(dict(**data, cases=report), ensure_ascii=False, indent=1)
    )
    return not failed


if __name__ == "__main__":
    sys.exit(0 if review(Path(sys.argv[1])) else 1)
