"""Ordinary saved-day point and shared sleep-limit reading, using synthetic data."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
import traceback
from contextlib import closing
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests/training"), str(ROOT / "tools")]
from product_repair_report_browser import point_click, settled  # noqa: E402
from strength_workbench_browser_check import isolated_app  # noqa: E402

from healthzip.db.repository import Repository  # noqa: E402
from healthzip.training.service import TrainingService  # noqa: E402
from healthzip.workflows.period_report import load_report  # noqa: E402
from healthzip.workflows.report_objects import read_multi_period  # noqa: E402
from tests.integration.test_final_report_reading_boundaries import legacy_day  # noqa: E402
from tests.product_refresh_fixture import make_trajectory  # noqa: E402


def run_case(browser, output, temporary, *, legacy):
    folder = Path(tempfile.mkdtemp(prefix="reading-boundaries-", dir=temporary))
    database = folder / ".local/healthzip.sqlite3"
    database.parent.mkdir()
    fields = make_trajectory(database, [9, 10], extra_sets=True)
    original = None
    if legacy:
        multi, _ = legacy_day()
        payload = {"report_id": "old-day-report", "period": "week", "version": "joint-period-report-4.0.0",
            "multi_period": multi, "reading_view": {"version": "report-reading-view-3", "multi_period": multi}}
        original = "# 旧复盘\n\n## 本期主要发现\n\n日静息心率62 bpm。原下载字节保留。\n"
        with closing(Repository(database)) as repo:
            TrainingService(repo)
            repo.conn.execute("INSERT INTO joint_period_report VALUES(?,?,?,?,?)", ("old-day-report", "local",
                "2026-11-20T18:05:00+08:00", json.dumps(payload, ensure_ascii=False), original))
            repo.conn.commit()
    wrapper = folder / "wrapper"
    wrapper.mkdir()
    (wrapper / "src").symlink_to(ROOT / "src", target_is_directory=True)
    (wrapper / ".streamlit").symlink_to(ROOT / ".streamlit", target_is_directory=True)
    (wrapper / "app.py").write_text("import pandas,runpy,importlib\nimport streamlit as st\nfrom datetime import datetime\n"
        "class FixedClock(datetime):\n @classmethod\n def now(cls,tz=None):\n"
        f"  value=datetime.fromisoformat({fields['cutoff_time']!r})\n"
        "  return value.astimezone(tz) if tz else value.replace(tzinfo=None)\n"
        "for name in ('healthzip.analytics.workspaces','healthzip.analytics.workspace_summary'):\n"
        " importlib.import_module(name).datetime=FixedClock\n"
        f"runpy.run_path({str(ROOT / 'app.py')!r},run_name='__main__')\n")
    name = "legacy-day" if legacy else "common-limits"
    receipt = {"name": name, "synthetic_only": True}
    with isolated_app(wrapper, folder) as base:
        context = browser.new_context(viewport={"width": 390 if legacy else 1440, "height": 900}, accept_downloads=True)
        context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
        page = context.new_page()
        try:
            page.goto(base + "/?workspace=review")
            page.get_by_role("button", name="生成当前周期复盘", exact=True).wait_for(timeout=90000)
            if legacy:
                page.get_by_text("已保存的复盘", exact=True).click()
                page.get_by_role("button", name="打开这份复盘", exact=True).click()
            else:
                page.get_by_role("button", name="生成当前周期复盘", exact=True).click()
            page.locator("[data-hz-report-id]").wait_for(state="attached", timeout=180000)
            settled(page)
            identity = page.locator("[data-hz-report-id]").get_attribute("data-hz-report-id")
            with closing(Repository(database)) as repo:
                report = load_report(repo, identity)
                multi = read_multi_period(repo, report)
            if legacy:
                page.locator(".js-plotly-plot .scatterlayer .points path.point").wait_for()
                point_click(page, 0)
                page.locator("[data-hz-body-point-fact-id]").wait_for(state="attached")
                settled(page)
                visible = page.get_by_test_id("stMain").inner_text()
                assert "2026-11-17 · 本报告冻结日代表值" in visible
                assert "62.0 bpm" in visible and "已保存计数 n=4" in visible and "原样本未保存" in visible
                assert "4 条原观测" not in visible
                marker = page.locator("[data-hz-body-point-fact-id]")
                assert marker.get_attribute("data-hz-body-point-record-refs") == ""
                button = "下载这份复盘"
                assert report["markdown"] == original
                receipt.update(value=62, saved_count=4, original_sample_count=0,
                    point_fact_id=marker.get_attribute("data-hz-body-point-fact-id"))
            else:
                visible = page.get_by_test_id("stMain").inner_text()
                common = multi["sleep_strength"]["value"]["groups"][0]["limitations"]
                section = report["markdown"].split("## 共同观察与反例", 1)[1].split("## 下期关注", 1)[0]
                assert all(section.count(limit) == 1 and visible.count(limit) == 1 for limit in common)
                counts = {}
                for key, count in (("sleep_strength_current", 1), ("sleep_strength", 2)):
                    groups = multi[key]["value"]["groups"]
                    assert len(groups) == 3 and {group["position"] for group in groups} == {1, 2, 3}
                    assert all(group["candidate_session_count"] == count and group["paired_session_count"] == 0 for group in groups)
                    assert all(group["summary"] in visible for group in groups)
                    counts[key] = [{field: group[field] for field in ("position", "candidate_session_count", "paired_session_count")} for group in groups]
                fact = multi["sleep_strength"]["value"]["groups"][0]
                page.get_by_role("button", name=fact["summary"], exact=True).click()
                page.get_by_text("候选 2 场；实际配对 0 场", exact=False).wait_for(timeout=30000)
                settled(page)
                assert "候选 2 场；实际配对 0 场" in page.get_by_test_id("stMain").inner_text()
                button = "下载身体与力量联合报告"
                receipt.update(window_counts=counts, original_set_count=len(multi["raw_training_records"]),
                    limitation_occurrences={limit: section.count(limit) for limit in common})
                assert receipt["original_set_count"] == 6
            with page.expect_download() as download:
                page.get_by_role("button", name=button, exact=True).click()
            data = Path(download.value.path()).read_bytes()
            assert data == report["markdown"].encode()
            (output / (name + ".md")).write_bytes(data)
            page.screenshot(path=str(output / (name + ".png")), full_page=True)
            receipt.update(complete=True, report_id=identity, visible=visible,
                download_equals_frozen=True, download_sha256=hashlib.sha256(data).hexdigest())
        except BaseException:
            receipt.update(complete=False, failure=traceback.format_exc())
            page.screenshot(path=str(output / (name + "-failure.png")), full_page=True)
        finally:
            context.close()
    return receipt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--temp-root", type=Path, required=True)
    parser.add_argument("--browser-executable", required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    args.temp_root.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"], executable_path=args.browser_executable)
        try:
            cases = [run_case(browser, args.output, args.temp_root, legacy=legacy) for legacy in (True, False)]
        finally:
            browser.close()
    result = {"synthetic_only": True, "complete": all(case["complete"] for case in cases), "cases": cases}
    (args.output / "browser.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    if not result["complete"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
