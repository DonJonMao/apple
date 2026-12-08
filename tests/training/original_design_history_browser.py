"""Exercise both historical report switches with issued, distinct daily reports."""
from __future__ import annotations

import argparse
import json
import re
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

from phase4_audit_browser import choose, settled, value_card
from phase4_reaudit_browser import download, workout
from playwright.sync_api import expect, sync_playwright
from product_repair_browser_benchmark import prepare
from strength_workbench_browser_check import isolated_app

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report

CUTOFF = "2026-11-08T00:00:00+08:00"
ZONE = "Asia/Shanghai"
POSITIONS = {"day", "series", "series_day", "session", "record"}
MISSING = "这份报告未保存所请求的轨迹或原记录。"
ORIGINAL = "打开这条原记录的冻结链接"
TABLES = ("joint_period_report", "analysis_run", "workflow_run", "report_content_object")


def ledger(database):
    with closing(Repository(database)) as repo:
        return {name: repo.one(f"SELECT count(*) FROM {name}")[0] for name in TABLES}


def seed(folder):
    database = folder / ".local/healthzip.sqlite3"
    with closing(Repository(database)) as repo:
        batch = repo.create_batch(file_sha256="synthetic-original-r6", file_name="synthetic.xml",
                                  file_size=0, xml_member_path="export.xml")
        receipts = {}
        for name, activity, date, title, distance in (
            ("a", "Cycling", "2026-11-05", "骑行", 12), ("b", "Walking", "2026-11-06", "步行", 3)
        ):
            first = date + "T09:00:00+08:00"
            end = date + "T09:30:00+08:00"
            identity = workout(repo, batch, activity, first, end, end, distance * 1000, f"合成{title}来源")
            repo.conn.commit()
            report = create_report(repo, {"cutoff_time": CUTOFF, "timezone": ZONE}, period="day",
                                   report_date=date, knowledge_root=folder / ".local/knowledge")
            receipts[name] = {"report": report["report_id"], "record": identity, "date": date, "title": title,
                              "reading": f"距离 {distance * 1000:,.2f} m · 时长 1,800.0 s"}
    return database, receipts


def opening(base, **query):
    return f"{base}/?{urlencode({'workspace': 'review', **query})}"


def mark(page, report, layer):
    tag = page.locator(f'[data-hz-report-id="{report}"][data-hz-report-panel="{layer}"]')
    expect(tag).to_have_count(1, timeout=30000)
    settled(page)


def original(page, base, report):
    page.goto(opening(base, report=report["report"]))
    mark(page, report["report"], "概览")
    choose(page, "完整轨迹", name="报告阅读")
    page.get_by_role("button", name=f"{report['title']} · 原始运动记录", exact=True).click()
    card = value_card(page, report["reading"], exact=False)
    expect(card.locator("[data-hz-report-record-ref]")).to_have_attribute("data-hz-report-record-ref", report["record"])
    return urljoin(page.url, card.get_by_role("link", name=ORIGINAL, exact=True).get_attribute("href"))


def reach_bookmark(page, bookmark, report):
    page.goto(bookmark)
    mark(page, report["report"], "完整轨迹")
    card = value_card(page, report["reading"], exact=False)
    expect(card.locator("[data-hz-report-record-ref]")).to_have_attribute("data-hz-report-record-ref", report["record"])
    return card.inner_text()


def choose_saved(page, report):
    panel = page.get_by_test_id("stExpander").filter(has=page.get_by_text("已保存的复盘", exact=True))
    chooser = panel.get_by_role("combobox", name="历史复盘", exact=True)
    if not chooser.is_visible():
        panel.get_by_text("已保存的复盘", exact=True).click()
    prepare(chooser, synchronized=True)
    label = re.compile(rf"日复盘 · {report['date']} · 版本 {report['report'][:8]}")
    if not label.search(chooser.input_value()):
        chooser.click()
        chooser.press("Control+a")
        chooser.press_sequentially(report["date"])
        page.get_by_role("option", name=label).click()
    expect(chooser).to_have_value(label)
    settled(page)
    panel.get_by_role("button", name="打开这份复盘", exact=True).click()
    expect(page.locator(f'[data-hz-report-id="{report["report"]}"]')).to_have_count(1, timeout=30000)
    settled(page)


def verify(page, base, database, a, b, baseline):
    bookmark = original(page, base, a)
    location = {key: value[0] for key, value in parse_qs(urlparse(bookmark).query).items() if key in POSITIONS}
    assert set(location) >= {"series", "series_day", "record"}
    observed = {}
    for route in ("direct_history", "return_then_history"):
        a_card = reach_bookmark(page, bookmark, a)
        a_text, a_sha = download(page, database, a["report"])
        if route == "return_then_history":
            page.get_by_role("button", name="返回当前周期复盘", exact=True).click()
            expect(page.locator("[data-hz-report-id]")).to_have_count(0, timeout=30000)
            settled(page)
            if not baseline:
                assert not (POSITIONS & parse_qs(urlparse(page.url).query).keys())
        choose_saved(page, b)
        params = parse_qs(urlparse(page.url).query)
        b_text, b_sha = download(page, database, b["report"])
        assert a_sha != b_sha and a["title"] in a_text and b["title"] in b_text
        found = {"a_sha256": a_sha, "b_sha256": b_sha, "a_card": a_card,
                 "b_report_id": b["report"], "b_location": {k: params[k] for k in POSITIONS & params.keys()}}
        if baseline:
            expect(page.get_by_text(MISSING, exact=True)).to_be_visible()
            assert found["b_location"]
            found["missing_position"] = MISSING
        else:
            mark(page, b["report"], "概览")
            expect(page.get_by_text("步行 · 30 分钟 · 3 公里", exact=True)).to_be_visible()
            assert not found["b_location"]
            choose(page, "完整轨迹", name="报告阅读")
            page.get_by_role("button", name="步行 · 原始运动记录", exact=True).click()
            card = value_card(page, b["reading"], exact=False)
            expect(card.locator("[data-hz-report-record-ref]")).to_have_attribute("data-hz-report-record-ref", b["record"])
            found["b_card"] = card.inner_text()
            found["original_a_reopens"] = reach_bookmark(page, bookmark, a) == a_card
            assert found["original_a_reopens"]
        observed[route] = found
    page.goto(opening(base, report=b["report"], **location))
    mark(page, b["report"], "完整轨迹")
    expect(page.get_by_text(MISSING, exact=True)).to_be_visible()
    return {"paths": observed, "mismatched_direct_link": MISSING, "a_link_fields": sorted(location)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    with TemporaryDirectory(prefix="synthetic-r6-history-") as run, sync_playwright() as playwright:
        workspace = Path(run)
        database, reports = seed(workspace)
        before = ledger(database)
        results = {}
        with isolated_app(args.app_root.resolve(), workspace) as base:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            for width in (1440, 390):
                with browser.new_context(viewport={"width": width, "height": 844}, accept_downloads=True) as context:
                    results[str(width)] = verify(context.new_page(), base, database, reports["a"], reports["b"], args.baseline)
            version = browser.version
            browser.close()
        after = ledger(database)
    assert after == before
    (args.output / "browser-results.json").write_text(json.dumps({"baseline": args.baseline, "browser": version,
        "reports": reports, "ledger_before": before, "ledger_after": after, "results": results}, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
