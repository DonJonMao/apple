"""Real app report reading, frozen point drilldown and download acceptance."""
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
from strength_workbench_browser_check import isolated_app  # noqa: E402

from healthzip.db.repository import Repository  # noqa: E402
from healthzip.training.service import TrainingService  # noqa: E402
from healthzip.ui.review_page import multi_series_label  # noqa: E402
from healthzip.workflows.period_report import REPORT_SECTIONS, REPORT_VERSION, load_report  # noqa: E402
from tests.product_refresh_fixture import make_trajectory, training_session  # noqa: E402
from tests.product_repair_body_fixture import condition_records  # noqa: E402
from tests.science.test_product_period_context import write_pairs  # noqa: E402
from tests.synthetic_arrival import fixture_sql  # noqa: E402
from tools.product_repair_report import make_clue  # noqa: E402


def hashes():
    paths = [ROOT / "app.py", *sorted((ROOT / "src/healthzip").rglob("*.py"))]
    return {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


def settled(page):
    page.get_by_test_id("stStatusWidget").wait_for(state="hidden", timeout=30000)


def choose(page, name, text):
    widget = page.get_by_test_id("stSelectbox").filter(has=page.get_by_text(name, exact=True)).get_by_role("combobox")
    widget.scroll_into_view_if_needed()
    widget.click()
    page.get_by_role("option").filter(has_text=text).first.click()
    settled(page)


def point_click(page, index):
    point = page.locator(".js-plotly-plot .scatterlayer .points path.point").nth(index)
    point.scroll_into_view_if_needed()
    page.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
    box = point.bounding_box()
    assert box
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


def run_case(browser, name, period, knowledge, output):
    folder = Path(tempfile.mkdtemp(prefix="healthzip-repair-reading-" + name + "-"))
    database = folder / ".local/healthzip.sqlite3"
    database.parent.mkdir()
    if name == "sleep-pairs":
        from datetime import datetime
        with closing(Repository(database)) as repo:
            write_pairs(repo)
            service = TrainingService(repo)
            service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
            for day in (10, 17):
                training_session(service, datetime.fromisoformat(f"2024-04-{day}T17:00:00+08:00"), 10)
        fields = {"cutoff_time": "2024-04-18T00:00:00+08:00", "timezone": "Asia/Shanghai"}
    elif name == "clue":
        fields = make_clue(database)
    else:
        fields = make_trajectory(database, [13, 13, 13, 13, 13, 12] if name == "plateau" else None, period=period)
    if name == "body":
        with closing(Repository(database)) as repo:
            condition_records(repo, record_id_start=20000)
    if name != "empty-knowledge":
        (folder / ".local/knowledge").symlink_to(knowledge, target_is_directory=True)
    wrapper = folder / "wrapper"
    wrapper.mkdir()
    (wrapper / "src").symlink_to(ROOT / "src", target_is_directory=True)
    (wrapper / ".streamlit").symlink_to(ROOT / ".streamlit", target_is_directory=True)
    (wrapper / "app.py").write_text("import runpy,importlib\nimport streamlit as st\nfrom datetime import datetime\n"
        "class FixedClock(datetime):\n @classmethod\n def now(cls,tz=None):\n"
        f"  value=datetime.fromisoformat({fields['cutoff_time']!r})\n"
        "  return value.astimezone(tz) if tz else value.replace(tzinfo=None)\n"
        "for module in ('healthzip.analytics.workspaces','healthzip.analytics.workspace_summary'):\n"
        " importlib.import_module(module).datetime=FixedClock\n"
        f"st.session_state.setdefault('review_period',{'本周' if period == 'week' else '本月'!r})\n"
        f"runpy.run_path({str(ROOT / 'app.py')!r},run_name='__main__')\n")
    receipt = {"name": name, "period": period, "workspace": str(folder), "checks": [], "errors": []}
    with isolated_app(wrapper, folder) as base:
        context = browser.new_context(viewport={"width": 390, "height": 844}, accept_downloads=True)
        blocked = []
        context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else (blocked.append(route.request.url), route.abort())[-1])
        page = context.new_page()
        page.on("pageerror", lambda error: receipt["errors"].append(str(error)))
        try:
            page.goto(base + "/?workspace=review")
            page.get_by_role("button", name="生成当前周期复盘", exact=True).wait_for(timeout=90000)
            page.get_by_role("button", name="生成当前周期复盘", exact=True).click()
            page.locator("[data-hz-report-id]").wait_for(state="attached", timeout=180000)
            settled(page)
            identity = page.locator("[data-hz-report-id]").get_attribute("data-hz-report-id")
            with closing(Repository(database)) as repo:
                report = load_report(repo, identity, include_details=True)
            receipt["report_id"] = identity
            assert report["version"] == REPORT_VERSION
            assert [line[3:] for line in report["markdown"].splitlines() if line.startswith("## ")] == list(REPORT_SECTIONS)
            assert all(finding in page.get_by_test_id("stMain").inner_text() for finding in report["multi_period"]["findings"])
            if name == "plateau":
                first = report["multi_period"]["strength"][0]
                assert first["trajectory"]["code"] == "single_fall"
                assert "逐次回落" not in first["summary"]
                assert "13" in first["summary"] and "12" in first["summary"]
                receipt["plateau_summary"] = first["summary"]
            if name == "sleep-pairs":
                question = next(q for q in report["questions"] if q["id"] == "W6")
                assert question["association"]["groups"][0]["identity"]["paired_dates"] > 0
                assert "实际配对" in report["markdown"]
                receipt["comparable_sleep_dates"] = question["association"]["groups"][0]["identity"]["paired_dates"]
                receipt["checks"].append("sleep_sdnn_actual_pair_count_and_applicable_methods_remain_readable")
            page.get_by_test_id("stMain").evaluate("e=>e.scrollTop=0")
            page.screenshot(path=str(output / (name + "-first-screen.png")))
            with page.expect_download() as downloaded:
                page.get_by_role("button", name="下载身体与力量联合报告", exact=True).click()
            downloaded_bytes = Path(downloaded.value.path()).read_bytes()
            assert downloaded_bytes == report["markdown"].encode()
            (output / (name + ".md")).write_bytes(downloaded_bytes)
            receipt["checks"].append("normal_generate_and_exact_frozen_markdown_download")
            if name == "clue":
                fact = report["multi_period"]["focus_fact"]
                assert "夹胸" in report["multi_period"]["focus"]
                assert page.locator("[data-hz-focus-fact-id]").get_attribute("data-hz-focus-fact-id") == fact["fact_id"]
                page.get_by_role("button", name="核对这条发现的原场次", exact=True).click()
                page.locator("[data-hz-selected-session-id]").wait_for(state="attached", timeout=30000)
                assert page.locator("[data-hz-selected-session-id]").get_attribute("data-hz-selected-session-id") == str(fact["session_ids"][0])
                page.screenshot(path=str(output / "clue-focus-original.png"))
                receipt["focus_fact"] = fact
                receipt["checks"].append("same_joint_fact_opens_original_sessions")
            if name == "body":
                respiratory = [item for item in report["multi_period"]["body"] if item["metric"] == "respiratory_rate_bpm"]
                assert len(respiratory) == 2
                matched = next(item for item in respiratory if item["measurement_condition"]["sleep_overlap"])
                assert all(point["value"] == 12 for point in matched["points"])
                assert [p["value"] for p in matched["periods"] if p["value"] is not None] == [12, 12, 12]
                with closing(Repository(database)) as repo:
                    reading = load_report(repo, identity)["reading_view"]
                daily = reading.get("version") == "report-reading-view-4"
                if daily:
                    # Independent expected values come from already-frozen
                    # period statistics, never the compact projection function.
                    expected_points = sorted([point for period in matched["periods"]
                        for field in ("daily_points", "partial_daily_points") for point in period.get(field, [])], key=lambda p: p["date"])
                    assert [(p["date"], p["value"], p["n"]) for p in expected_points] == [
                        ("2026-11-09", 12, 1), ("2026-11-16", 12, 2), ("2026-11-23", 12, 1)]
                    selected_index = 1
                    originals = [point for point in matched["points"] if point["date"] == "2026-11-16"]
                    assert len(originals) == 2
                else:
                    expected_points, selected_index = matched["points"], 0
                    originals = matched["points"][:1]
                expected_refs = list(dict.fromkeys(ref for point in originals for ref in point["record_refs"]))
                expected_observations = [obs for point in originals for obs in point["observations"]]
                expected_sleep = {ref for obs in expected_observations for ref in obs["sleep_episode_ids"]}
                choose(page, "查看实际训练与身体趋势", multi_series_label(matched))
                expected = {"x": [point["date"] for point in expected_points], "y": [point["value"] for point in expected_points]}
                page.wait_for_function("v=>{const e=document.querySelector('.js-plotly-plot');return e&&JSON.stringify({x:Array.from(e.data[0].x),y:Array.from(e.data[0].y)})===JSON.stringify(v)}", arg=expected, timeout=30000)
                settled(page)
                point_click(page, selected_index)
                page.locator("[data-hz-body-point-fact-id]").wait_for(state="attached", timeout=30000)
                assert page.locator("[data-hz-body-point-fact-id]").get_attribute("data-hz-body-point-record-refs").split(",") == expected_refs
                for observation in expected_observations:
                    page.get_by_text("原记录 " + observation["id"], exact=True).wait_for(timeout=30000)
                    assert observation["event_start"] in page.get_by_test_id("stMain").inner_text()
                page.get_by_text("本点原记录、实际睡眠区间与来源冲突", exact=True).click()
                for sleep in expected_sleep:
                    page.get_by_text(sleep, exact=False).first.wait_for(timeout=30000)
                settled(page)
                page.screenshot(path=str(output / "body-original-sleep-interval.png"))
                receipt["body_point"] = {"projection": "daily" if daily else "legacy_raw", "selected_index": selected_index,
                    "expected_refs": expected_refs, "expected_original_observations": expected_observations}
                assert "2 个完整记录日用于比较，另有 1 个部分日已有记录" in report["markdown"]
                receipt["checks"].append("body_native_point_opens_frozen_sleep_identity_and_partial_day_denominator")
                if daily:
                    # A genuinely later correction cannot replace an old day's
                    # frozen values. The existing report remains the UI target.
                    with closing(Repository(database)) as repo:
                        record_id = int(expected_refs[0].rsplit(":", 1)[1])
                        raw = json.loads(repo.one("SELECT payload_json FROM source_revision WHERE table_name='health_sample' AND record_id=?", (record_id,))[0])
                        raw.update(normalized_value=999, raw_value="999")
                        fixture_sql(repo.conn, "INSERT INTO source_revision(table_name,record_id,available_at,payload_json,temporal_provenance) VALUES('health_sample',?,?,?,'synthetic_later_reading_probe')",
                            (record_id, "2026-11-30T00:00:00+08:00", json.dumps(raw)))
                        repo.conn.commit()
            # Opening history is a distinct UI path and reuses the exact frozen body.
            page.get_by_text("已保存的复盘", exact=True).click()
            page.get_by_role("button", name="打开这份复盘", exact=True).click()
            page.get_by_role("button", name="下载这份复盘", exact=True).wait_for(timeout=30000)
            assert page.locator("[data-hz-report-id]").get_attribute("data-hz-report-id") == identity
            with page.expect_download() as reopened:
                page.get_by_role("button", name="下载这份复盘", exact=True).click()
            assert Path(reopened.value.path()).read_bytes() == downloaded_bytes
            if name == "body" and daily:
                choose(page, "查看实际训练与身体趋势", multi_series_label(matched))
                page.wait_for_function("v=>{const e=document.querySelector('.js-plotly-plot');return e&&JSON.stringify({x:Array.from(e.data[0].x),y:Array.from(e.data[0].y)})===JSON.stringify(v)}", arg=expected, timeout=30000)
                point_click(page, selected_index)
                page.wait_for_function("refs=>document.querySelector('[data-hz-body-point-fact-id]')?.dataset.hzBodyPointRecordRefs===refs", arg=",".join(expected_refs), timeout=30000)
                for observation in expected_observations:
                    card = page.get_by_text("原记录 " + observation["id"], exact=True).locator("xpath=ancestor::*[@data-testid='stVerticalBlock'][1]")
                    assert "12.0 次/分" in card.inner_text() and "999" not in card.inner_text()
                receipt["checks"].append("daily_middle_point_all_two_originals_stay12_after_later999_revision_and_history_reopen")
            receipt["checks"].append("normal_history_reopen_and_download_exact")
            receipt["download_sha256"] = hashlib.sha256(downloaded_bytes).hexdigest()
            assert not receipt["errors"]
            receipt["complete"] = True
        except Exception:
            receipt["failure"] = traceback.format_exc()
            page.screenshot(path=str(output / (name + "-failure.png")))
            receipt["complete"] = False
        finally:
            receipt["blocked_external_requests"] = blocked
            context.close()
    return receipt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--knowledge", type=Path, required=True)
    parser.add_argument("--chromium")
    parser.add_argument("--cases", nargs="+", default=["week", "month", "clue", "plateau", "body", "empty-knowledge"])
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    receipt = {"synthetic_only": True, "source_before": hashes(), "cases": [], "remote_models": 0,
        "physical_phone": "not_tested", "service8501": "untouched"}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"], executable_path=args.chromium)
        for name in args.cases:
            receipt["cases"].append(run_case(browser, name, "month" if name == "month" else "week", args.knowledge, args.output))
            (args.output / "browser.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        browser.close()
    receipt["source_after"] = hashes()
    receipt["source_unchanged"] = receipt["source_before"] == receipt["source_after"]
    receipt["complete"] = all(case["complete"] for case in receipt["cases"])
    (args.output / "browser.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"complete": receipt["complete"], "cases": len(receipt["cases"]), "source_unchanged": receipt["source_unchanged"]}))
    if not receipt["complete"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
