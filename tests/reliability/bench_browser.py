"""Open only an isolated copy of bench_month's signed sample in the actual application."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import isolated_app


def read(page, base, source, width, destination):
    report = json.loads((source / "checks.json").read_text())[0]["report_id"]
    original = json.loads((source / "intent.json").read_text())["records"]
    touch = width < 600
    page.route(
        "**/*",
        lambda route: (
            route.continue_() if route.request.url.startswith(base + "/") else route.abort()
        ),
    )
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(30000)
    start = time.perf_counter()
    page.goto(base + "/?workspace=review&report=" + report)
    article = page.locator(f'article[data-hz-report-id="{report}"]')
    opener = article.locator("button.hz-finding:visible").first
    opener.wait_for(timeout=90000)
    first = time.perf_counter() - start
    assert not article.get_attribute("data-hz-fallback")
    assert not page.get_by_test_id("stException").count()
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+2")
    page.screenshot(path=destination / "report.png")
    opener.evaluate("n=>n.scrollIntoView({block:'center'})")
    before = opener.evaluate("n=>n.getBoundingClientRect().top")
    start = time.perf_counter()
    opener.tap() if touch else opener.click()
    dialog = article.locator("dialog[open]")
    rows = dialog.locator(".hz-proof-row")
    rows.first.wait_for(state="attached")
    opened = time.perf_counter() - start
    ids = rows.evaluate_all("es=>es.map(e=>[e.dataset.ref,+e.dataset.revision])")
    assert ids and all(original[key]["revision"] == rev for key, rev in ids)
    row = dialog.locator(".hz-proof-row:visible").first
    key = row.get_attribute("data-ref")
    info = original[key]
    control = row.locator("summary").first
    if control.count():
        control.tap() if touch else control.click()
    text = row.inner_text()
    assert all(
        v in text for v in [key, info["date"], f"第 {info['set_number']} 组", f"{info['reps']} 次"]
    ), text
    page.screenshot(path=destination / "original.png")
    if touch:
        dialog.locator(".hz-close").tap()
    else:
        page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    expect(opener).to_be_focused()
    shift = abs(opener.evaluate("e=>e.getBoundingClientRect().top") - before)
    assert shift < 4, shift
    control = page.get_by_role("button", name=re.compile(r"^下载(这份复盘|身体与力量联合报告)$"))
    start = time.perf_counter()
    with page.expect_download() as downloaded:
        control.tap() if touch else control.click()
    path = destination / "download.md"
    downloaded.value.save_as(path)
    seconds = time.perf_counter() - start
    assert path.read_bytes() == (source / "month.md").read_bytes()
    assert not errors, errors
    return dict(
        report=report,
        width=width,
        touch=touch,
        first_s=first,
        proof_s=opened,
        ids=ids,
        expanded=key,
        focus=True,
        shift_px=shift,
        download_s=seconds,
        download_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--widths", nargs="+", type=int, default=[1440, 390, 320])
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    result = []
    with TemporaryDirectory(dir=args.output) as folder:
        work = Path(folder).resolve()
        db = work / ".local/healthzip.sqlite3"
        db.parent.mkdir()
        with closing(
            sqlite3.connect((args.source / "trial0.db").resolve().as_uri() + "?mode=ro", uri=True)
        ) as src:
            with closing(sqlite3.connect(db)) as dest:
                src.backup(dest)
        with patch.dict(os.environ, HOME=str(work / "home"), XDG_CACHE_HOME=str(work / "cache")):
            with isolated_app(Path.cwd(), work) as base, sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ["CHROME"])
                for i, width in enumerate(args.widths):
                    out = args.output / f"{i}-{width}"
                    out.mkdir()
                    page = browser.new_page(
                        viewport={"width": width, "height": 930},
                        has_touch=width < 600,
                        is_mobile=width < 600,
                        accept_downloads=True,
                        locale="zh-CN",
                    )
                    try:
                        record = read(page, base, args.source, width, out)
                    except Exception:
                        page.screenshot(path=out / "failure.png")
                        (out / "failure.txt").write_text(page.locator("body").inner_text())
                        (out / "app.log").write_bytes(
                            (work / "synthetic-streamlit.log").read_bytes()
                        )
                        raise
                    page.close()
                    result.append({**record, "chromium": browser.version})
                    (args.output / "results.json").write_text(
                        json.dumps(result, ensure_ascii=False, indent=2)
                    )
                    print(
                        width,
                        record["first_s"],
                        record["proof_s"],
                        record["download_s"],
                        flush=True,
                    )
                browser.close()


if __name__ == "__main__":
    main()
