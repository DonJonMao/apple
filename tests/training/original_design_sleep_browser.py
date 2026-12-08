"""Browse fixed historical observation dates after a later synthetic import."""
from __future__ import annotations

import argparse
import csv
import json
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from phase4_audit_browser import choose, settled
from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import isolated_app

from healthzip.db.repository import Repository
from healthzip.importers.apple_xml import import_apple_zip
from tests.integration.test_import_and_analysis import NOW, pin_import

EMPTY = "所选范围内没有有效睡眠时长。缺少记录不代表没有睡眠或未佩戴设备。"
RECENT_EMPTY = "这段范围内没有可用的睡眠时长记录；缺测不表示没有睡眠。"
DETAILS = "每晚区间、来源与分期覆盖"


def select_date(page, widget, when, *, direction):
    dialog = page.get_by_role("dialog")
    if not dialog.is_visible():
        widget.get_by_test_id("stDateInputCalendarButton").click()
    expect(dialog).to_be_visible()
    option = dialog.get_by_role("button", name=f"{when:%A, %B} {when.day}, {when:%Y}", exact=True)
    for _ in range(3):
        if option.is_visible() and option.is_enabled():
            option.click()
            return
        dialog.get_by_role("button", name=direction + " month", exact=True).click()
    raise AssertionError(f"Calendar date was not reachable: {when}")


def verify(page, base, *, baseline):
    page.goto(base + "/?workspace=sleep")
    empty = page.get_by_role("status").filter(has_text=EMPTY)
    expect(empty).to_be_visible(timeout=20000)
    assert not page.get_by_text(DETAILS, exact=True).count()
    choose(page, "自定义", name="查看范围")
    label = page.get_by_text("自定义范围 · 最近 30 天", exact=True)
    if not page.get_by_text("自定义日期范围", exact=True).is_visible():
        label.click()
    widget = page.get_by_test_id("stDateInput").filter(has_text="自定义日期范围")
    select_date(page, widget, date(2026, 11, 1), direction="Previous")
    select_date(page, widget, date(2026, 11, 3), direction="Previous")
    inputs = widget.locator('input[type="date"]')
    dates = ["2026-11-01", "2026-11-03"]
    for index, selected in enumerate(dates):
        expect(inputs.nth(index)).to_have_value(selected)
    page.get_by_text("使用上述日期范围", exact=True).click()
    detail = page.get_by_text(DETAILS, exact=True)
    if baseline:
        expect(empty).to_be_visible()
        settled(page)
        assert not detail.count()
        return {"current_window_empty": True, "historical_date_picker": dates,
                "historical_window_empty": True}
    expect(detail).to_be_visible(timeout=20000)
    detail.click()
    panel = page.get_by_test_id("stExpander").filter(has=detail)
    table = panel.get_by_test_id("stDataFrame").first
    expect(table).to_be_visible()
    table.hover()
    button = table.get_by_role("button", name="Download as CSV", exact=True)
    expect(button).to_be_visible()
    button.focus()
    with page.expect_download() as received:
        button.press("Enter")
    with received.value.path().open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    latest = max(rows, key=lambda row: row["观测终点"])
    assert latest["归属日期"] == "2026-11-03" and "Apple Watch" in latest["来源"], latest
    assert latest["分类"] == "未分类" and latest["整夜完整性"] == "尚未确认"
    expect(empty).to_have_count(0)
    page.get_by_role("button", name="睡眠口径 · 所选时期逐日总量", exact=True).click()
    choose(page, "截止前24小时", name="睡眠口径")
    expect(page.get_by_text(RECENT_EMPTY, exact=True)).to_be_visible(timeout=20000)
    return {"current_window_empty": True, "historical_date_picker": dates,
            "history_event_rows": len(rows), "latest_event": latest, "recent_24h_missing": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = args.app_root.resolve()
    with TemporaryDirectory(prefix="synthetic-r7-sleep-") as run, sync_playwright() as playwright:
        folder = Path(run)
        database = folder / ".local/healthzip.sqlite3"
        with closing(Repository(database)) as repo:
            imported = import_apple_zip(root / "fixtures/synthetic_apple_health_export.zip", repo, include_cycle=True)
            assert imported.status == "completed"
            pin_import(repo)
        script = folder / "browser_clock.py"
        script.write_text("import runpy\nfrom datetime import datetime\nfrom healthzip.analytics import workspaces\n"
            "class RequestClock(datetime):\n @classmethod\n def now(cls, tz=None):\n"
            f"  current = datetime.fromisoformat({NOW!r})\n"
            "  return current.astimezone(tz) if tz else current.replace(tzinfo=None)\n"
            "workspaces.datetime=RequestClock\n"
            f"runpy.run_path({str(root / 'app.py')!r}, run_name='__main__')\n")
        with isolated_app(root, folder, script=script) as base:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            results = {}
            for width in (1440, 390):
                with browser.new_context(viewport={"width": width, "height": 844}, accept_downloads=True) as context:
                    page = context.new_page()
                    try:
                        results[str(width)] = verify(page, base, baseline=args.baseline)
                    except Exception:
                        args.output.parent.mkdir(parents=True, exist_ok=True)
                        (args.output.parent / f"r7-debug-{width}.txt").write_text(page.get_by_test_id("stMain").inner_text())
                        raise
            version = browser.version
            browser.close()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"baseline": args.baseline, "chromium": version, "now": NOW,
        "results": results}, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
