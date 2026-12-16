"""Verify read-only evidence, signed receipts and real workbench destinations on synthetic copies."""

import argparse
import json
import os
import sys
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import healthzip

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT / "artifacts/decision_427/pre"))
from artifacts.decision_427.pre import browser as capture  # noqa: E402

Flow = sys.modules[capture.app.__module__].Flow
from record_navigation_browser import CASES, exercise  # noqa: E402

SAMPLES = ("baseline", "different", "short", "early", "eight", "five", "reserve")


def reserve_inputs():
    spec = deepcopy(capture.SCENARIOS["baseline"])
    for entry in spec["history"]:
        if sets := entry["sets"].get("psa.ex.barbell_bench_press"):
            sets[0].update(rir=2, rir_qualifier="at_least")
    return spec


def run_case(browser, out, name, width, before):
    mark = Flow.mark

    def capture_view(c, label):
        # The legacy 320 profile covers reduced height. Also measure the full
        # 320x844 profile, at the same 150% font, in the same signed view.
        if label == "first" and width == 320:
            c.page.set_viewport_size({"width": 320, "height": 844})
            c.top()
            mark(c, "full-height")
            c.proof["steps"]["full-height"]["boxes"] = capture.boxes(c)
            c.page.set_viewport_size({"width": 320, "height": 640})
            c.top()
        mark(c, label)
        if label in {"review-later", "review-pair"} and not before:
            stamps = c.testid(label).first.locator("..").locator("th[scope=row] span")
            lines = stamps.evaluate_all(
                """ns=>ns.map(n=>({text:n.innerText, lines:n.getClientRects().length}))"""
            )
            c.proof["steps"][label]["date_time"] = lines
            assert lines and all(row["lines"] == 1 for row in lines), lines
        if label.startswith("review-"):
            c.proof["steps"][label]["focus"] = c.frame.evaluate(
                """()=>{const n=document.activeElement,s=getComputedStyle(n);
                return {id:n.dataset.testid||n.parentElement.dataset.testid,
                    visible:n.matches(':focus-visible'),outline:s.outlineStyle,width:s.outlineWidth}}"""
            )

    seed = capture.seed

    def synthetic(svc, case):
        if case == "reserve":
            with patch.dict(capture.SCENARIOS, baseline=reserve_inputs()):
                return seed(svc, "baseline")
        return seed(svc, case)

    with patch.object(Flow, "mark", capture_view), patch.object(capture, "seed", synthetic):
        capture.check(browser, name, width, out, before)
    result = json.loads((out / f"{name}-{width}/result.json").read_text())
    assert not result["remote"] and not result["errors"]
    assert all(result["clicks"].values()), result["clicks"]
    for step in result["steps"].values():
        for ctx in ("page", "frame"):
            assert step[ctx]["width"] <= step[ctx]["client"] + 1, step[ctx]
        if "focus" in step:
            assert step["focus"]["visible"] and step["focus"]["outline"] != "none", step
    for key, value in result.items():
        if key.endswith("-closed"):
            assert value, key
    assert result["boxes"]["button"]["height"] >= 44
    if width == 390:
        assert max(box["bottom"] for box in result["boxes"].values()) <= 844
    if not before and name == "reserve":
        assert "RIR ≥2" in result["visible"] and "RIR ≥2" in result["review-pair"]
        assert all("RIR ≥2" in row["text"] for row in result["review-pair-refs"])
    if before or name not in {"eight", "five", "early"}:
        return
    reading = result["visible"]
    assert all(
        phrase in reading
        for phrase in ("第 1 组", "第 4 组", "12/05", "11/26", "上斜", "夹胸", "暂无新增")
    )
    task = result["signed"]["later_observation"]
    rows = result["review-later-refs"]
    assert [(p["id"], p["revision"]) for p in task["records"]] == [
        (row["sourceId"], int(row["revision"])) for row in rows
    ]
    if name == "early":
        assert "尚无新记录" in reading and task["records"][-1]["date"] == "2026-11-26"
        return
    change = "增加 2 次" if name == "eight" else "减少 1 次"
    assert all(
        phrase in reading
        for phrase in (
            change,
            "原判断未更新",
            "缺组开始时刻",
            "再前一次实际休息未填",
            "手记 180 秒",
        )
    )
    assert task["relation"] is None and task["recent_direction"] is None
    assert [result["verified"][row["sourceId"]][1] for row in rows] == [
        6,
        8 if name == "eight" else 5,
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--before", action="store_true")
    parser.add_argument("--cases", nargs="+")
    parser.add_argument("--navigation", nargs="+", choices=[*CASES, "all"])
    args = parser.parse_args()
    assert Path(healthzip.__file__).resolve().is_relative_to(ROOT / "src")
    out = args.out.resolve()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["CHROME"])
        if args.navigation:
            for case in CASES if args.navigation == ["all"] else args.navigation:
                failures = exercise(ROOT, browser, out / case, case)
                print(case, failures or "passed", flush=True)
                assert not failures, failures
        else:
            for sample in args.cases or [*(n + ":390" for n in SAMPLES), "eight:320", "eight:1440"]:
                name, width = sample.split(":")
                run_case(browser, out, name, int(width), args.before)
        browser.close()


if __name__ == "__main__":
    main()
