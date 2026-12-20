"""Real ordinary report and training entrances for R2/R3, synthetic data only."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests/training"), str(ROOT / "tools")]
from product_redesign_training_browser import RedesignCheck  # noqa: E402
from product_repair_report_browser import choose, settled  # noqa: E402
from strength_workbench_browser_check import isolated_app  # noqa: E402

from healthzip.db.repository import Repository  # noqa: E402
from healthzip.importers.incremental import import_json_payload  # noqa: E402
from healthzip.workflows.period_report import load_report  # noqa: E402
from tests.repair_sleep_strength_fixture import make_goal_fixture  # noqa: E402
from tests.synthetic_arrival import fixture_sql  # noqa: E402


def wrapper(folder, clock, *, period="week", training=False):
    root = folder / "wrapper"
    root.mkdir()
    (root / "src").symlink_to(ROOT / "src", target_is_directory=True)
    (root / ".streamlit").symlink_to(ROOT / ".streamlit", target_is_directory=True)
    modules = ["healthzip.analytics.workspaces", "healthzip.analytics.workspace_summary", "healthzip.training.current",
        "healthzip.ui.training_bridge"]
    source = "import runpy,importlib\nimport streamlit as st\nfrom pathlib import Path\nfrom datetime import datetime\n"
    source += ("class FixedClock(datetime):\n @classmethod\n def now(cls,tz=None):\n"
        f"  value=datetime.fromisoformat(Path({str(clock)!r}).read_text())\n"
        "  return value.astimezone(tz) if tz else value.replace(tzinfo=None)\n")
    source += f"for name in {modules!r}:\n importlib.import_module(name).datetime=FixedClock\n"
    if training:
        source += ("from healthzip.training.semantics import timestamp as real_timestamp\n"
            "import healthzip.training.service as service\n"
            f"service.timestamp=lambda value=None: real_timestamp(value) if value else Path({str(clock)!r}).read_text()\n")
    source += f"st.session_state.setdefault('review_period',{'本周' if period == 'week' else '本月'!r})\n"
    source += f"import sys\nsys.path.insert(0, {str(ROOT)!r})\nfrom tests.synthetic_arrival import publication_at\n"
    source += f"with publication_at(Path({str(clock)!r}).read_text()):\n runpy.run_path({str(ROOT / 'app.py')!r},run_name='__main__')\n"
    (root / "app.py").write_text(source)
    return root


def reports(browser, output, temp_root):
    receipts = []
    for period, width in (("week", 1440), ("month", 390)):
        folder = Path(tempfile.mkdtemp(prefix="r2-report-" + period + "-", dir=temp_root))
        database = folder / ".local/healthzip.sqlite3"
        database.parent.mkdir()
        fields = make_goal_fixture(database, complete=False)
        clock = folder / "clock.txt"
        clock.write_text(fields["cutoff_time"])
        with isolated_app(wrapper(folder, clock, period=period), folder) as base:
            context = browser.new_context(viewport={"width": width, "height": 900 if width > 600 else 844}, accept_downloads=True)
            context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
            page = context.new_page()
            try:
                page.goto(base + "/?workspace=review")
                page.get_by_role("button", name="生成当前周期复盘", exact=True).wait_for(timeout=90000)
                page.get_by_role("button", name="生成当前周期复盘", exact=True).click()
                page.locator("[data-hz-report-id]").wait_for(state="attached", timeout=180000)
                settled(page)
                identity = page.locator("[data-hz-report-id]").get_attribute("data-hz-report-id")
                with closing(Repository(database)) as repo:
                    report = load_report(repo, identity, include_details=True)
                groups = report["multi_period"]["sleep_strength"]["value"]["groups"]
                group = next(g for g in groups if any(r["date"] == "2026-11-17" for r in g["rows"]))
                assert group["distinct_sleep_nights"] == group["complete_main_sleep_count"] == 0
                assert not group["counterexamples"] and "整夜时长未知" in group["summary"]
                page.get_by_role("button", name=group["summary"], exact=True).click()
                settled(page)
                page.wait_for_function("expected=>document.querySelector('[data-hz-selected-session-id]')?.dataset.hzSelectedSessionId===expected",
                    arg=str(fields["sessions"][4]))
                visible = page.get_by_test_id("stMain").inner_text()
                assert "该次主睡眠记录到 355 分钟，整夜时长未知" in visible
                assert "30 kg × 10 次" in visible
                with page.expect_download() as download:
                    page.get_by_role("button", name="下载身体与力量联合报告", exact=True).click()
                downloaded = Path(download.value.path()).read_bytes()
                assert downloaded == report["markdown"].encode()
                assert "该次主睡眠记录到 355 分钟，整夜时长未知".encode() in downloaded
                (output / (period + "-partial.md")).write_bytes(downloaded)
                page.screenshot(path=str(output / (period + "-partial.png")))
                choose(page, "查看实际训练与身体趋势", "睡眠事件、时长与分期")
                page.wait_for_function("() => document.querySelector('[data-hz-selected-series-kind]')?.dataset.hzSelectedSeriesKind==='body' && [...(document.querySelector('.js-plotly-plot')?.data?.[0]?.customdata || [])].some(value=>String(value).includes('整夜时长未知'))", timeout=30000)
                plot = page.locator(".js-plotly-plot").first
                trace = plot.evaluate("e=>({dates:Array.from(e.data[0].x),labels:Array.from(e.data[0].customdata)})")
                index = trace["dates"].index("2026-11-17")
                assert "355" in trace["labels"][index] and "整夜时长未知" in trace["labels"][index]
                page.locator(".js-plotly-plot .scatterlayer .points path.point").nth(index).hover(force=True)
                hover = page.locator(".js-plotly-plot .hoverlayer").text_content()
                assert "整夜时长未知" in hover and "355" in hover
                page.screenshot(path=str(output / (period + "-partial-hover.png")))
                receipts.append({"period": period, "width": width, "report_id": identity,
                    "selected_session_id": str(fields["sessions"][4]), "selected_set_id": fields["sets"][4],
                    "observed_minutes": 355, "actual_reps": 10, "complete_nights": 5,
                    "fragment_complete_nights": 0, "fragment_summary": group["summary"],
                    "visible_text": visible, "download_sha256": hashlib.sha256(downloaded).hexdigest(),
                    "actual_sleep_hover_text": hover, "sleep_point_text": trace["labels"][index],
                    "download_equals_frozen_markdown": True, "completed": True})
            finally:
                context.close()
    return receipts


def training(browser, output, temp_root):
    folder = Path(tempfile.mkdtemp(prefix="r3-training-", dir=temp_root))
    database = folder / ".local/healthzip.sqlite3"
    database.parent.mkdir()
    fields = make_goal_fixture(database)
    clock = folder / "clock.txt"
    clock.write_text("2026-11-22T17:55:00+08:00")
    with closing(Repository(database)) as repo:
        previous = repo.one("SELECT COALESCE(MAX(revision_id),0) FROM source_revision")[0]
        imported = import_json_payload({"samples": [{"id": "synthetic-late-rhr", "type": "HKQuantityTypeIdentifierRestingHeartRate",
            "value": 61, "unit": "count/min", "start": "2026-11-22T17:54:00+08:00", "end": "2026-11-22T17:54:00+08:00",
            "sourceName": "合成签发手表", "device": "synthetic-watch"}]}, repo,
            source_name="synthetic-browser-clock", source_kind="canonical")
        assert imported.status == "completed" and imported.invalid == 0
        fixture_sql(repo.conn, "UPDATE source_revision SET available_at='2026-11-22T17:58:00+08:00' "
                    "WHERE table_name='health_sample' AND revision_id>?", (previous,))
        repo.conn.commit()
    with isolated_app(wrapper(folder, clock, training=True), folder) as base:
        context = browser.new_context(viewport={"width": 390, "height": 844})
        context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
        page = context.new_page()
        check = RedesignCheck(page, database, output)
        try:
            page.goto(base + "/?workspace=strength")
            check.wait(lambda: check.testid("strength-home").is_visible(), timeout=90000)
            check.click("open-start")
            check.choose("上斜", "psa.ex.smith_incline_press")
            a = check.active()["exercises"][0]
            first = a["sets"][0]["set_uuid"]
            check.click("history", a["id"])
            assert "30 kg × 10 次" in check.frame.locator(".history-card").inner_text()
            assert check.frame.locator(".previous-history-card").first.get_attribute("data-session-id") == str(fields["sessions"][4])
            history_visible = check.frame.locator("#app").inner_text()
            check.click("history-back")
            check.click("advice", a["id"])
            check.wait(lambda: check.testid("advice-body-records").is_visible(), timeout=90000)
            before_visible = check.frame.locator("#app").inner_text()
            assert "61 beats/min" not in before_visible
            assert "首组开始前建议" in before_visible
            with closing(Repository(database)) as repo:
                before_json = repo.one("SELECT payload_json FROM current_training_advice ORDER BY created_at DESC LIMIT 1")[0]
                before = json.loads(before_json)
            assert datetime.fromisoformat(before["issued_at"]).hour == 9
            check.click("history-back")
            clock.write_text("2026-11-22T18:00:00+08:00")
            check.fill_row(first, load="30", quantity="10", rir="2")
            check.complete_row(first)
            clock.write_text("2026-11-22T18:01:00+08:00")
            check.choose("深蹲", "psa.ex.smith_squat")
            b = check.active()["exercises"][1]
            check.click("advice", b["id"])
            check.wait(lambda: check.testid("advice-session-phase").is_visible(), timeout=90000)
            after_visible = check.frame.locator("#app").inner_text()
            assert "本场训练已开始" in after_visible and "首组尚未开始" in after_visible
            assert "61 beats/min" in after_visible
            assert "训练中更新" in check.testid("advice-issuance").inner_text()
            with closing(Repository(database)) as repo:
                assert repo.one("SELECT payload_json FROM current_training_advice WHERE advice_id=?", (before["advice_id"],))[0] == before_json
                after = json.loads(repo.one("SELECT payload_json FROM current_training_advice WHERE session_exercise_id=? ORDER BY created_at DESC LIMIT 1", (b["id"],))[0])
                assert after["daily_history"]["records"] == []
                assert after["issuance_started_record_ids"] == []
                assert after["issuance_session_started_record_ids"] == [first]
            page.screenshot(path=str(output / "training-a-then-b.png"))
            return {"completed": True, "before_advice_id": before["advice_id"], "before_issued_at": before["issued_at"],
                "after_advice_id": after["advice_id"], "after_issued_at": after["issued_at"], "first_set_id": first,
                "selected_b_id": b["id"], "history_visible_text": history_visible, "before_visible_text": before_visible,
                "after_visible_text": after_visible, "old_advice_unchanged": True,
                "b_history_excludes_a": True, "b_phase": after["selected_exercise_phase"]}
        except BaseException:
            page.screenshot(path=str(output / "training-failure.png"), full_page=True)
            (output / "training-failure.txt").write_text(check.frame.locator("#app").inner_text())
            raise
        finally:
            context.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--temp-root", type=Path, required=True)
    parser.add_argument("--browser-executable", type=Path)
    parser.add_argument("--section", choices=("all", "reports", "training"), default="all")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    args.temp_root.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"],
            **({"executable_path": str(args.browser_executable)} if args.browser_executable else {}))
        try:
            result = {"synthetic_only": True}
            if args.section in {"all", "reports"}:
                result["reports"] = reports(browser, args.output.resolve(), args.temp_root.resolve())
                (args.output / "receipt.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
            if args.section in {"all", "training"}:
                result["training"] = training(browser, args.output.resolve(), args.temp_root.resolve())
            (args.output / "receipt.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
