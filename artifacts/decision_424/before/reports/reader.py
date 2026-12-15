"""Offline Chromium replay of the original graph component from signed outputs."""

import json
import os
import sys
from pathlib import Path

from healthzip.ui.report_graph import graph_html
from healthzip.ui.theme import _styles
from playwright.sync_api import sync_playwright


def capture(page, dest, period):
    summary = json.loads((dest / f"{period}.json").read_text())
    html = graph_html(summary.pop("doc"), summary)
    page.set_content(
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><style>'
        + _styles()
        + '</style><body><main data-testid="stMain">'
        + html
        + "</main></body></html>"
    )
    page.locator(".hz-graph-body").wait_for()
    screen = page.locator("main").inner_text()
    selector = ".hz-attempt"
    if dest.name == "interval":
        selector = ".hz-week-row" if period == "week" else ".hz-track"
    dialogs = []
    for i, item in enumerate(page.locator(selector).all()):
        item.click()
        modal = page.locator("dialog[open]")
        rows = modal.locator(".hz-proof-row")
        refs = [r.get_attribute("data-ref") for r in rows.all()]
        dialogs.append({"text": modal.inner_text(), "refs": refs})
        if (
            period == "month"
            and not i
            and dest.name in ("reasons", "timed", "interval")
        ):
            page.screenshot(path=dest / "dialog.png")
        page.locator(".hz-close").click()
    assert dialogs
    (dest / f"{period}_reader.json").write_text(
        json.dumps(
            {"visible": screen, "dialogs": dialogs}, ensure_ascii=False, indent=2
        )
    )
    print(dest.name, period, len(dialogs), dialogs[0]["text"].splitlines()[1:5])


root = Path(sys.argv[1]).resolve()
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(executable_path=os.getenv("CHROME"))
    print(browser.version)
    page = browser.new_page(viewport={"width": 390, "height": 844}, offline=True)
    page.set_default_timeout(5000)
    for path in sorted(root.glob("*/raw.json")):
        for kind in ("week", "month"):
            capture(page, path.parent, kind)
    browser.close()
