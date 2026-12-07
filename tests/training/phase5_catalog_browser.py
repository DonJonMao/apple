"""Verify the frozen 50/50/1 original-group pages in desktop and mobile Chromium."""
from __future__ import annotations

import argparse
import json
import re
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urljoin

from phase4_audit_browser import choose, clock, record_card
from phase4_reaudit_browser import open_report
from phase5_report_browser import BODY_LINK, WIDTHS, acquire, state
from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import isolated_app

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService

DAY = "2026-11-15"
CUTOFF = "2026-11-16T20:00:00+08:00"


def seed(folder, database):
    start, end = f"{DAY}T10:00:00+08:00", f"{DAY}T11:00:00+08:00"
    with closing(Repository(database)) as repo, clock(end):
        service = TrainingService(repo)
        session = service.start_session("合成分页场次", started_at=start)
        action = service.add_exercise(session["id"], "psa.ex.barbell_bench_press", {})
        refs = []
        for _ in range(101):
            row = service.add_set(action["id"], {"completion_state": "completed", "reps": 8,
                "load_value": 45, "load_unit": "kg", "started_at": start, "ended_at": end})
            refs.append(row["set_uuid"])
        service.end_session(session["id"], ended_at=end)
        report = acquire(repo, folder / ".local/knowledge", day=DAY, cutoff=CUTOFF)
        return {"id": report["report_id"], "session": session["id"], "groups": refs, "state": state(repo)}


def check(page, base, data):
    open_report(page, base, data)
    choose(page, "完整轨迹", name="报告阅读")
    track = page.get_by_role("button", name=re.compile("卧推.*合成分页场次.*工作组"))
    track.click()

    def rows(number, expected):
        expect(page.get_by_text(f"原记录页 {number} / 3", exact=True)).to_be_visible()
        last = page.locator(f'[data-hz-report-record-ref="{expected[-1]}"]')
        expect(last).to_have_count(1)
        expect(record_card(last).get_by_role("link", name=BODY_LINK, exact=True)).to_be_visible()
        items = page.locator("[data-hz-report-record-ref]")
        expect(items).to_have_count(len(expected))
        identities = items.evaluate_all("nodes => nodes.map(row => row.dataset.hzReportRecordRef)")
        assert identities == expected
        return identities

    expected = [data["groups"][index:index + 50] for index in (0, 50, 100)]
    pages = [rows(1, expected[0])]
    for index in (1, 2):
        page.get_by_role("button", name="下一原记录页", exact=True).click()
        pages.append(rows(index + 1, expected[index]))
    with page.context.new_page() as replay:
        url = page.get_by_role("link", name=BODY_LINK, exact=True).get_attribute("href")
        replay.goto(urljoin(page.url, url))
        marker = replay.locator(f'[data-hz-report-record-ref="{data["groups"][-1]}"]')
        expect(replay.locator("[data-hz-report-record-ref]")).to_have_count(1)
        expect(record_card(marker).get_by_text("第 101 组 · 实际 45 kg × 8 次 · RIR 未填",
                                               exact=True)).to_be_visible()
    page.get_by_role("button", name="上一原记录页", exact=True).click()
    assert rows(2, expected[1]) == pages[1]
    assert len({row for chunk in pages for row in chunk}) == 101
    return {"report": data["id"], "session": data["session"], "date": DAY, "cutoff": CUTOFF,
            "counts": [len(page_rows) for page_rows in pages], "ordered_pages": pages,
            "previous_page_order_identical": True, "last_record_deep_link": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parents[2]
    with TemporaryDirectory(prefix="synthetic-phase5-catalog-") as directory:
        folder = Path(directory)
        database = folder / ".local/healthzip.sqlite3"
        data = seed(folder, database)
        with isolated_app(root, folder) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            results = {}
            for width in WIDTHS:
                with browser.new_context(viewport={"width": width, "height": 844}) as context:
                    context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
                    page = context.new_page()
                    results[str(width)] = check(page, base, data)
            proof = {"browser": browser.version, "synthetic_only": True, "read_created_runs": 0, "results": results}
            browser.close()
        with closing(Repository(database)) as repo:
            assert state(repo) == data["state"]
    (output / "browser-results.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
