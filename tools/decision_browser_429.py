"""Read only the synthetic KIT outputs, with a fresh Streamlit process per case."""

import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import monthly_report_v3_browser as web
from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import isolated_app

CASES = ("load4", "split", "split_quick", "different_actions", "month_end", "plan_no_start")


def sample(browser, tree, src, dest, name):
    work = src / ("body" if name in {"different_actions", "month_end"} else "strength") / name
    source = work / ("records.db" if work.parent.name == "body" else ".local/healthzip.sqlite3")
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        db = folder / ".local/healthzip.sqlite3"
        web.copy_database(source, db)
        expected = (work / "month.md").read_text()
        with closing(sqlite3.connect(db)) as conn:
            (identity,) = conn.execute(
                "SELECT report_id FROM joint_period_report WHERE markdown=?", (expected,)
            ).fetchone()
        before = web.ledger(db)
        with isolated_app(tree, folder) as base:
            for width in (390, 1440, 320):
                out = dest / name / str(width)
                out.mkdir(parents=True, exist_ok=True)
                touch = width != 1440
                ctx = browser.new_context(
                    viewport={"width": width, "height": 844 if touch else 900},
                    has_touch=touch,
                    is_mobile=touch,
                    locale="zh-CN",
                )
                p = ctx.new_page()
                p.set_default_timeout(15000)
                errors = []
                p.on("pageerror", lambda e: errors.append(str(e)))
                p.route(
                    "**/*",
                    lambda route: (
                        route.continue_() if route.request.url.startswith(base) else route.abort()
                    ),
                )
                entry = p.locator(f'article[data-hz-report-id="{identity}"]')
                url = base + "/?workspace=review&report=" + identity
                stats = {
                    "errors": errors,
                    "width": width,
                    "touch": touch,
                    "browser": browser.version,
                }

                def load():
                    start = perf_counter()
                    p.goto(url)
                    entry.wait_for(state="visible", timeout=45000)
                    web.settled(p)
                    return round(perf_counter() - start, 3)

                stats["open"] = load()
                if width == 320:
                    p.add_style_tag(content="html{font-size:200%!important}")
                p.wait_for_timeout(300)
                p.screenshot(path=out / "default.png")
                text = entry.inner_text()
                (out / "visible.txt").write_text(text)
                stats["visible_chars"] = len(text)
                stats["overflow"] = p.evaluate("""()=>Math.max(...[document.documentElement,
                    document.querySelector('[data-testid=stMain]'),document.querySelector('.hz-decisions')]
                    .map(e=>e.scrollWidth-e.clientWidth))""")
                assert not entry.get_attribute("data-hz-fallback")
                if name in ("split", "split_quick", "split_confirmed"):
                    assert not entry.locator(".hz-overview-body").count()
                target = entry.locator(".hz-finding").first
                if (
                    name in ("different_actions", "month_end")
                    and entry.locator(".hz-body-facts button").count()
                ):
                    target = entry.locator(".hz-body-facts button").first
                if name == "different_actions" and entry.locator(".hz-overview-body").count():
                    target = entry.locator(".hz-overview-body")
                if name in ("split", "split_quick") and entry.locator(".hz-area").count():
                    area = entry.locator(".hz-area").last
                    area.tap() if touch else area.click()
                    unassigned = entry.locator(".hz-area").filter(has_text="按动作看")
                    if unassigned.count():
                        unassigned.tap() if touch else unassigned.click()
                        assert unassigned.get_attribute("aria-pressed") == "true"
                        stats["area"] = unassigned.inner_text()
                panel = entry.locator("dialog[open]")
                if entry.locator(".hz-entry").count():
                    directory = entry.locator(".hz-entry")
                    if name in ("split", "split_quick"):
                        directory = directory.filter(has_text="罗马尼亚硬拉")
                    group = directory.first
                    label = group.locator("summary")
                    label.evaluate("e=>e.scrollIntoView({block:'center'})")
                    start = perf_counter()
                    label.tap() if touch else label.press("Enter")
                    visit = group.locator(".hz-visit").last
                    visit.wait_for(state="visible")
                    stats["directory"] = round(perf_counter() - start, 3)
                    visit.evaluate("e=>e.scrollIntoView({block:'center'})")
                    p.screenshot(path=out / "visits.png")
                    (out / "visits.txt").write_text(group.inner_text())
                    stats["visit"] = visit.inner_text()
                    before_y = visit.bounding_box()["y"]
                    visit.tap() if touch else visit.press("Enter")
                    panel.wait_for(state="visible")
                    source_row = panel.locator(".hz-proof-row:visible").first
                    source_row.locator("summary").first.click()
                    stats["visit_id"] = source_row.get_attribute("data-ref")
                    stats["visit_revision"] = source_row.get_attribute("data-revision")
                    assert stats["visit_id"] in expected
                    p.screenshot(path=out / "visit-proof.png")
                    p.keyboard.press("Escape")
                    panel.wait_for(state="hidden")
                    p.wait_for_timeout(100)
                    stats["visit_returned"] = visit.evaluate("e=>e===document.activeElement")
                    stats["scroll_delta"] = round(visit.bounding_box()["y"] - before_y, 1)
                    assert stats["visit_returned"] and group.get_attribute("open") is not None
                    label.click()
                start = perf_counter()
                expand = entry.locator(".hz-all-tracks > summary").first
                if expand.count():
                    expand.tap() if touch else expand.click()
                choice = entry.locator(".hz-session:visible,.hz-record:visible").first
                if choice.count():
                    choice.tap() if touch else choice.click()
                    stats["session"] = round(perf_counter() - start, 3)
                    if entry.locator("dialog[open]").count():
                        p.keyboard.press("Escape")
                if choice.count():
                    choice.evaluate("e=>e.scrollIntoView({block:'center'})")
                p.screenshot(path=out / "chart.png")
                target.evaluate("e=>e.scrollIntoView({block:'center'})")
                start = perf_counter()
                if touch:
                    target.tap()
                else:
                    target.focus()
                    p.keyboard.press("Enter")
                panel = entry.locator("dialog[open]")
                panel.wait_for(state="visible")
                stats["proof"] = round(perf_counter() - start, 3)
                proof = panel.locator(".hz-proof-row:visible").first
                proof.locator("summary").first.click()
                stats["ref"] = proof.get_attribute("data-ref")
                stats["revision"] = proof.get_attribute("data-revision")
                p.screenshot(path=out / "proof.png")
                (out / "proof.txt").write_text(panel.inner_text())
                p.keyboard.press("Escape")
                panel.wait_for(state="hidden")
                stats["returned"] = target.evaluate("e=>e===document.activeElement")
                assert stats["ref"] in expected and stats["revision"]
                stats["download"] = web.download_report(p, expected, out / "download.md")
                stats["refresh"] = load()
                stats["again"] = web.download_report(p, expected, out / "again.md")
                assert not errors and stats["returned"] and not stats["overflow"]
                ctx.close()
                (out / "result.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2))
                print(name, width, stats["overflow"], stats["returned"], stats["open"], flush=True)
        assert before == web.ledger(db)


if __name__ == "__main__":
    with sync_playwright() as driver:
        chromium = driver.chromium.launch(executable_path=os.getenv("CHROME"))
        for scenario in sys.argv[4:] or CASES:
            sample(chromium, *(Path(p).resolve() for p in sys.argv[1:4]), scenario)
        chromium.close()
