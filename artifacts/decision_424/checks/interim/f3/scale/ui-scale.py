"""Reopen synthetic copies prepared by week_scale.py or monthly_reader_scale.py, using the history popup in a fresh app."""

import json
import os
import sys
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

from monthly_report_v3_browser import (
    browser_launch,
    connect_page,
    copy_database,
    download_report,
    isolated_app,
    ledger,
    settled,
    wrapper,
)
from playwright.sync_api import expect, sync_playwright

from healthzip.db.repository import Repository
from healthzip.ui.review_page import report_history_labels
from healthzip.workflows.report_catalog import report_history_page

root = Path.cwd().resolve()


def probe(browser, work, source, out, period):
    work = Path(work)
    database = work / ".local/healthzip.sqlite3"
    copy_database(source, database)
    with closing(Repository(database)) as repo:
        page_info = report_history_page(repo)
        assert all(item["period"] == period for item in page_info["items"])
        labels = report_history_labels(page_info["items"], "Asia/Shanghai")
        markdown = dict(
            repo.rows("SELECT report_id,markdown FROM joint_period_report WHERE user_id='local'")
        )
    requests = list(labels)[:2]
    assert len(requests) == 2
    expected = json.loads(source.with_suffix(".json").read_text())
    assert expected["synthetic_only"] and len(markdown) == 31
    assert len(set(markdown.values())) == 1
    from hashlib import sha256

    assert sha256(markdown[requests[0]].encode()).hexdigest() == expected["sha"]
    script = wrapper(
        work,
        period=period,
        cutoff="2026-12-01T00:00:00+08:00"
        if source.stem == "targets"
        else "2026-11-22T00:00:00+08:00",
    )
    receipt = {
        "scenario": source.stem,
        "period": period,
        "started": datetime.now(timezone.utc).isoformat(),
        "synthetic_only": True,
        "chromium": browser.version,
        "labels": [labels[r] for r in requests],
        "before": ledger(database),
        "scope": "history open button click through Streamlit idle and signed report identity in DOM. Downloads outside timing. No external knowledge. OS cache not reset.",
        "reads": [],
    }
    with isolated_app(root, work, script=script) as base:
        context, page, errors = connect_page(browser, base, width=1440)
        page.set_viewport_size({"width": 1440, "height": 900})
        try:
            route = "month&report_month=2026-11" if period == "month" else "week"
            page.goto(base + "/?workspace=review&report_mode=" + route)
            button = "生成 2026-11 月报" if period == "month" else "生成当前周期复盘"
            page.get_by_role("button", name=button, exact=True).wait_for()
            settled(page)
            page.get_by_text("已保存的复盘", exact=True).first.click()
            settled(page)
            for index in range(31):
                identity = requests[index % 2]
                if index and not page.get_by_role("combobox", name="历史复盘", exact=True).count():
                    page.get_by_text("历史", exact=True).first.click()
                chooser = page.get_by_role("combobox", name="历史复盘", exact=True)
                if index:
                    chooser.scroll_into_view_if_needed()
                    chooser.click()
                    if not page.get_by_role("option").first.count():
                        page.wait_for_timeout(200)
                    if not page.get_by_role("option").first.count():
                        chooser.press("ArrowDown")
                    page.get_by_role("option").nth(index % 2).click()
                expect(page.get_by_text(labels[identity], exact=True).last).to_be_visible()
                settled(page)
                go = page.get_by_role("button", name="打开这份复盘", exact=True)
                go.scroll_into_view_if_needed()
                if index == 1:
                    page.screenshot(path=out / (source.stem + "-history.png"))
                start = perf_counter()
                go.click()
                expect(page.locator(f'[data-hz-report-id="{identity}"]').first).to_be_attached()
                settled(page)
                seconds = perf_counter() - start
                if index == 0:
                    page.get_by_test_id("stMain").evaluate("e=>e.scrollTo(0,0)")
                    page.screenshot(path=out / (source.stem + "-cold.png"))
                page.keyboard.press("Escape")
                assert (
                    page.locator("[data-hz-review-model-calls]").get_attribute(
                        "data-hz-review-model-calls"
                    )
                    == "0"
                )
                download = download_report(page, markdown[identity], work / "frozen.md")
                receipt["reads"].append(
                    {
                        "index": index,
                        "id": identity,
                        "seconds": seconds,
                        "download": download,
                        "model_attempts": 0,
                    }
                )
                (out / (source.stem + ".json")).write_text(
                    json.dumps(receipt, indent=2, ensure_ascii=False)
                )
            receipt["after"] = ledger(database)
            assert receipt["after"] == receipt["before"] and not errors
            receipt["errors"] = errors
            receipt["cold"] = receipt["reads"][0]["seconds"]
            receipt["hot_p95"] = sorted(r["seconds"] for r in receipt["reads"][1:])[28]
            receipt["criteria"] = {
                "cold_max_seconds": 3,
                "hot_p95_max_seconds": 1,
                "hot_samples": 30,
                "nearest_rank": 29,
            }
            receipt["passed"] = receipt["cold"] <= 3 and receipt["hot_p95"] <= 1
            receipt["finished"] = datetime.now(timezone.utc).isoformat()
            print(source.stem, receipt["cold"], receipt["hot_p95"], flush=True)
            (out / (source.stem + ".json")).write_text(
                json.dumps(receipt, indent=2, ensure_ascii=False)
            )
        except Exception:
            page.screenshot(path=out / (source.stem + "-failed.png"))
            (out / (source.stem + "-failed.txt")).write_text(
                page.get_by_test_id("stMain").inner_text()
            )
            raise
        finally:
            context.close()


if __name__ == "__main__":
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    for key in list(os.environ):
        if key.startswith(("HEALTHZIP_AI_", "HEALTHZIP_DB")):
            del os.environ[key]
    period = sys.argv[3]
    assert period in ("month", "week")
    out = Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=False)
    with sync_playwright() as p:
        browser = browser_launch(p)
        for name in ("targets", "personal"):
            with tempfile.TemporaryDirectory() as temp:
                probe(browser, temp, Path(sys.argv[1]) / (name + ".db"), out, period)
        browser.close()
