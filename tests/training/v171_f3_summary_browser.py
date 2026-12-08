"""Open signed current-period findings and download their actual frozen Markdown."""

import argparse
import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urljoin, urlsplit

from original_design_history_browser import ledger
from phase4_reaudit_browser import download, open_report, settled
from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import isolated_app
from test_v171_f3_report_summary import NAME, seed_report

from healthzip.db.repository import Repository
from healthzip.workflows.report_catalog import report_finding_links, trajectory_page


def wording(report):
    return [line for line in report["reading_view"]["multi_period"]["training_report_summary"]["training"]
            if line.startswith(NAME + " ·")]


def expect_original(page, original):
    marker = page.locator(f'[data-hz-report-record-ref="{original["record_ref"]}"]')
    expect(marker).to_have_count(1)
    expect(marker).to_have_attribute("data-hz-report-record-revision", str(original["revision"]))
    expect(page.get_by_text(f"第 1 组 · 实际 {original['load']} kg × {original['value']} 次 · RIR 2", exact=True)).to_be_visible()


def verify(page, base, database, reports, originals, baseline):
    result = {}
    for period, report in reports.items():
        open_report(page, base, {"id": report["report_id"]})
        main = page.get_by_test_id("stMain")
        lines = wording(report)
        assert lines
        for line in lines:
            expect(main.get_by_text(line, exact=True).first).to_be_visible()
        markdown, fingerprint = download(page, database, report["report_id"])
        assert all(line in markdown for line in lines)
        result[period] = {"summary_lines": lines, "markdown_sha256": fingerprint}
        if baseline:
            assert any("观察值上升" in line for line in lines)
            if period == "week":
                assert not any("60 kg" in line or "2026-11-20" in line for line in lines)
            continue
        expected = [20] if period == "week" else [6, 20]
        for day in expected:
            original = originals[day]
            fragment = f"2026-11-{day:02d}"
            find = [line for line in lines if fragment in line and f"{original['load']} kg" in line]
            assert len(find) == 1
            line = find[0]
            assert ("10→8 次" if day == 20 else "8→12 次") in line
            with closing(Repository(database)) as repo:
                links = report_finding_links(repo, report)
                index, link = next((i, item) for i, item in enumerate(links) if item["statement"] == line)
            assert link["record_ref"] == original["record_ref"]
            if index >= 3:
                button = main.get_by_role("button", name="查看其余发现", exact=True)
                if button.is_visible():
                    button.click()
            main.get_by_role("button", name="查看本条发现的轨迹", exact=True).nth(index).click()
            expect_original(page, original)
            href = page.get_by_role("link", name="打开这条轨迹的冻结链接", exact=True).get_attribute("href")
            query = parse_qs(urlsplit(href).query)
            assert query["record"] == [original["record_ref"]]
            page.get_by_role("button", name="查看该轨迹的全部日期", exact=True).click()
            pair = (17, 20) if day == 20 else (3, 6)
            for selected in pair:
                expect_original(page, originals[selected])
            page.goto(urljoin(base, href))
            expect_original(page, original)
            anchor_checks = result[period].setdefault("anchors", [])
            anchor_checks.append({"day": day, "record_ref": original["record_ref"], "value": original["value"],
                                  "revision": original["revision"], "series_id": query["series"][0],
                                  "comparison_originals": [originals[selected] for selected in pair]})
            open_report(page, base, {"id": report["report_id"]})
        if period == "week":
            main.get_by_text("完整轨迹", exact=True).click()
            settled(page)
            search = main.get_by_role("textbox", name="搜索动作或身体指标", exact=True)
            search.fill(NAME)
            search.press("Enter")
            with closing(Repository(database)) as repo:
                historical, = [row for row in trajectory_page(repo, report["report_id"], query=NAME)["items"]
                               if "40 kg" in row["label"]]
            main.get_by_role("button", name=historical["label"], exact=True).click()
            for day in (3, 6):
                expect_original(page, originals[day])
            result[period]["historical_trajectory"] = historical["label"]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--baseline", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="synthetic-f3-summary-") as tmp, sync_playwright() as playwright:
        workspace = Path(tmp)
        database, reports, originals = seed_report(workspace)
        before = ledger(database)
        views = {}
        with isolated_app(args.app_root.resolve(), workspace) as base:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            for width in (1440, 390):
                with browser.new_context(viewport={"width": width, "height": 844}, accept_downloads=True) as context:
                    views[str(width)] = verify(context.new_page(), base, database, reports, originals, args.baseline)
            chromium = browser.version
            browser.close()
        after = ledger(database)
    assert before == after
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"synthetic_only": True, "chromium": chromium, "baseline": args.baseline,
        "ledger_before": before, "ledger_after": after, "viewports": views}, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
