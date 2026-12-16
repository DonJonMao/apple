"""Replay actual Streamlit controls from 4.27 against synthetic 4.28 inputs."""

import argparse
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from artifacts.decision_427.web.browser import run, sync_playwright

W = Path(__file__).resolve().parent
MATRIX = W.parents[1] / "decision_427/web/matrix.txt"
EXTRA = [
    "B:390:month",
    "complex:390:month",
    "middle:390:month",
    "long:390:month",
    "long:320:month",
    "G:390:month",
    "tired:390:month",
    "shorter:390:month",
    "contrary:390:month",
    "offset:390:month",
]
BASE = [
    "baseline:390:month",
    "baseline:390:week",
    "baseline:320:week",
    "baseline:1440:month",
    "eight:390:week:menu",
    "early:390:week:menu",
    "five:390:week:menu",
    "m01:390:month",
    "one_higher:390:week",
    "break:390:week",
    "plateau_easier:390:month",
    "plateau_harder_stable:390:month",
    "step_rebound:390:month",
    *EXTRA[:4],
]


def run_item(item):
    src, dst, case, width, period, *modes = item
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["CHROME"])
        try:
            run(browser, src, dst, case, int(width), period, "fallback" in modes, "menu" in modes)
        finally:
            browser.close()


def jobs(tokens, data, months, out):
    for token in tokens:
        case, *args = token.split(":")
        if case in {"eight", "five", "early"}:
            source = data / "quick"
        elif token in EXTRA:
            source = months
        else:
            source = data / "issued"
        yield source, out, case, *args


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("months", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--before", action="store_true")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--only", nargs="+")
    args = parser.parse_args()
    tokens = args.only or (BASE if args.before else MATRIX.read_text().splitlines() + EXTRA)
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        list(
            pool.map(
                run_item,
                jobs(tokens, args.data.resolve(), args.months.resolve(), args.out.resolve()),
            )
        )
