"""Real full-app body detail, recorded-sleep split and native point selection."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from playwright.sync_api import sync_playwright

ARTIFACT_ROOT = Path(__file__).resolve().parents[3]
ROOT = Path(os.environ["HEALTHZIP_BODY_BROWSER_SOURCE_ROOT"]).resolve()
EXPECTED_PATH = ARTIFACT_ROOT / "artifacts/product_repair_20261130/validation/reading4/source-manifest.json"
EXPECTED = json.loads(EXPECTED_PATH.read_text())

def source_manifest():
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in EXPECTED}

assert source_manifest() == EXPECTED
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests/training"))
from strength_workbench_browser_check import isolated_app  # noqa: E402

from healthzip.analytics.body_metrics import analyze_body_metric  # noqa: E402
from healthzip.db.repository import Repository  # noqa: E402
from tests.product_repair_body_fixture import CUTOFF  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", default="reading4-final")
    parser.add_argument("--browser-executable", default="/home/sn_maozhifang/.cache/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-linux-arm64/chrome-headless-shell")
    args = parser.parse_args()
    out = Path(__file__).parent / ("detail-browser-" + args.run_id)
    out.mkdir()
    workspace = Path("/home/sn_maozhifang/.cache/healthzip-product-repair-20261130/body-detail-browser-" + args.run_id)
    (workspace / ".local").mkdir(parents=True)
    before = Path("/home/sn_maozhifang/.cache/healthzip-product-repair-20261130/body-conditions/before.sqlite3")
    database = workspace / ".local/healthzip.sqlite3"
    with closing(sqlite3.connect(before.as_uri() + "?mode=ro", uri=True)) as source, closing(sqlite3.connect(database)) as target:
        source.backup(target)
    knowledge = workspace / ".local/knowledge"
    knowledge.mkdir()
    for original in sorted((workspace.parent / "public-knowledge").glob("*.sqlite3")):
        with closing(sqlite3.connect(original.as_uri() + "?mode=ro", uri=True)) as source, closing(sqlite3.connect(knowledge / original.name)) as target:
            source.backup(target)
    bootstrap = workspace / "bootstrap"
    bootstrap.mkdir()
    (bootstrap / "src").symlink_to(ROOT / "src", target_is_directory=True)
    (bootstrap / ".streamlit").symlink_to(ROOT / ".streamlit", target_is_directory=True)
    (bootstrap / "app.py").write_text(
        "import runpy,importlib\nfrom datetime import datetime\n"
        "class RequestClock(datetime):\n @classmethod\n def now(cls,tz=None):\n"
        f"  value=datetime.fromisoformat({CUTOFF!r})\n"
        "  return value.astimezone(tz) if tz else value.replace(tzinfo=None)\n"
        "for module in ('healthzip.analytics.workspaces','healthzip.analytics.workspace_summary'):\n"
        " importlib.import_module(module).datetime=RequestClock\n"
        f"runpy.run_path({str(ROOT / 'app.py')!r},run_name='__main__')\n")
    names = ["src/healthzip/analytics/body_metrics.py", "src/healthzip/ui/body_workspace.py", "tests/product_repair_body_fixture.py"]
    identity = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in names}
    receipt = {"data": "synthetic_only", "workspace": str(workspace), "cutoff": CUTOFF,
        "driver_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), "browser_executable": args.browser_executable,
        "browser_runtime_library_path": os.environ.get("LD_LIBRARY_PATH"),
        "source_scope": "full frozen C official expected manifest before/after, plus explicit body module imports",
        "source_root": str(ROOT), "expected_commit": "095e23ef54f9457190ec5ca9310b556171b7ba88",
        "expected_source_manifest": str(EXPECTED_PATH), "source_manifest_files": len(EXPECTED),
        "expected_source_manifest_sha256": hashlib.sha256(EXPECTED_PATH.read_bytes()).hexdigest(),
        "full_expected_source_verified_before": True,
        "source_before": identity, "completed": False, "checks": []}
    import inspect
    import healthzip.analytics.body_metrics as body_module
    import healthzip.ui.body_workspace as body_ui_module
    import tests.product_repair_body_fixture as fixture_module
    imports = {"body_metrics": str(Path(body_module.__file__).resolve()), "body_workspace": str(Path(body_ui_module.__file__).resolve()),
               "fixture": str(Path(fixture_module.__file__).resolve()), "Repository": str(Path(inspect.getfile(Repository)).resolve())}
    assert all(Path(value).is_relative_to(ROOT) for value in imports.values()), imports
    receipt["actual_driver_imports"] = imports
    with closing(Repository(database)) as repo:
        fact = analyze_body_metric(repo, "respiratory_rate_bpm", window_start="2026-10-31T23:00:00+08:00",
            window_end=CUTOFF, cutoff_time=CUTOFF)
        streams = fact["value"]["streams"]
        assert sorted([p["value"] for p in s["points"]] for s in streams) == [[12] * 4, [20] * 4]
        selected_ref = streams[0]["points"][0]["source_record_ids"]
        assert streams[0]["points"][0]["observations"][0]["sleep_episode_ids"]
        sleep = analyze_body_metric(repo, "sleep_stage", window_start="2026-10-31T23:00:00+08:00",
            window_end=CUTOFF, cutoff_time=CUTOFF)
        sleep_points = sleep["value"]["streams"][0]["points"]
        sleep_observation = sleep_points[0]["observations"][0]
        assert "id" not in sleep_observation and sleep_observation["episode_id"] and sleep_observation["source_record_ids"]
        sleep_refs = sleep_observation["source_record_ids"]
        receipt["expected_sleep_episode"] = {"episode_id": sleep_observation["episode_id"], "source_record_ids": sleep_refs,
            "observed_at": sleep_points[0]["observed_at"], "value": sleep_points[0]["value"]}
    (out / "source-manifest.json").write_text(json.dumps(EXPECTED, ensure_ascii=False, indent=2) + "\n")
    with isolated_app(bootstrap, workspace) as base, sync_playwright() as engine:
        browser = engine.chromium.launch(headless=True, args=["--no-sandbox"], executable_path=args.browser_executable)
        context = browser.new_context(viewport={"width": 390, "height": 844})
        blocked = []
        context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else (blocked.append(route.request.url), route.abort()))
        page = context.new_page()
        errors, states = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        def sent(payload):
            if isinstance(payload, bytes):
                from streamlit.proto.BackMsg_pb2 import BackMsg
                for widget in BackMsg.FromString(payload).rerun_script.widget_states.widgets:
                    value = widget.string_value or widget.json_value
                    if value and '"selection"' in value:
                        states.append({"widget_id": widget.id, "selection": json.loads(value)})
        page.on("websocket", lambda socket: socket.on("framesent", sent))
        try:
            page.goto(base + "/?workspace=night")
            page.get_by_text("没有匹配到记录的睡眠区间，不能据此断定清醒。", exact=True).wait_for(timeout=90000)
            page.wait_for_function("()=>document.querySelectorAll('.js-plotly-plot').length===2")
            plots = page.locator(".js-plotly-plot").evaluate_all("els=>els.map(e=>({x:Array.from(e.data[0].x),y:Array.from(e.data[0].y)}))")
            assert sorted(p["y"] for p in plots) == [[12] * 4, [20] * 4], plots
            receipt["actual_plotly_data"] = plots
            receipt["checks"].append("normal_night_route_two_actual_source_condition_series_12_and_20")
            point = page.locator(".js-plotly-plot").first.locator(".scatterlayer .points path.point").first
            point.scroll_into_view_if_needed()
            page.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
            box = point.bounding_box()
            assert box and box["width"] > 0
            page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            marker = page.locator("[data-hz-body-selected-record-ids]")
            marker.wait_for(state="attached", timeout=30000)
            assert marker.get_attribute("data-hz-body-selected-record-ids").split(",") == selected_ref
            assert page.get_by_text("所选点的实际来源记录", exact=True).is_visible()
            assert any(s["selection"].get("selection", {}).get("points") for s in states)
            receipt["native_point_selection"] = states
            receipt["selected_source_record_ids"] = selected_ref
            receipt["checks"].append("native_svg_point_click_opens_same_repository_observation_and_actual_sleep_event_refs")
            page.set_viewport_size({"width": 430, "height": 844})
            page.get_by_test_id("stMain").evaluate("e=>e.scrollTop+=120")
            page.set_viewport_size({"width": 390, "height": 844})
            assert marker.get_attribute("data-hz-body-selected-record-ids").split(",") == selected_ref
            receipt["checks"].append("selected_observation_persists_after_native_resize_and_scroll")
            page.get_by_text("所选点的实际来源记录", exact=True).evaluate("e=>e.scrollIntoView({block:'start',behavior:'instant'})")
            page.screenshot(path=str(out / "selected-sleep-interval-record-390.png"))
            page.goto(base + "/?workspace=sleep")
            page.get_by_role("button", name="切换主题或指标", exact=True).click()
            page.get_by_label("查看指标", exact=True).click()
            page.get_by_role("option", name="睡眠事件、时长与分期", exact=True).click()
            page.keyboard.press("Escape")
            page.wait_for_function("()=>document.querySelectorAll('.js-plotly-plot').length===1")
            sleep_plot = page.locator(".js-plotly-plot").first
            sleep_data = sleep_plot.evaluate("e=>({x:Array.from(e.data[0].x),y:Array.from(e.data[0].y)})")
            assert sleep_data["y"] == [p["value"] / 60 for p in sleep_points], (sleep_data, sleep_points)
            receipt["actual_sleep_plotly_data"] = sleep_data
            sleep_point = sleep_plot.locator(".scatterlayer .points path.point").first
            sleep_point.scroll_into_view_if_needed()
            page.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
            box = sleep_point.bounding_box()
            assert box and box["width"] > 0
            page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            sleep_marker = page.locator("[data-hz-body-selected-record-ids]")
            sleep_marker.wait_for(state="attached", timeout=30000)
            assert sleep_marker.get_attribute("data-hz-body-selected-record-ids").split(",") == sleep_refs
            assert page.get_by_text("所选点的实际来源记录", exact=True).is_visible()
            receipt["selected_sleep_source_record_ids"] = sleep_refs
            receipt["native_sleep_point_selection"] = states[-1]
            receipt["checks"].append("normal_sleep_metric_native_click_resolves_source_record_ids_without_sample_id_and_retains_episode")
            page.set_viewport_size({"width": 430, "height": 844})
            page.get_by_test_id("stMain").evaluate("e=>e.scrollTop+=120")
            page.set_viewport_size({"width": 390, "height": 844})
            assert sleep_marker.get_attribute("data-hz-body-selected-record-ids").split(",") == sleep_refs
            page.get_by_text("所选点的实际来源记录", exact=True).evaluate("e=>e.scrollIntoView({block:'start',behavior:'instant'})")
            page.screenshot(path=str(out / "selected-sleep-episode-record-390.png"))
            receipt["checks"].append("selected_sleep_episode_persists_after_native_resize_and_scroll")
            assert not errors and not page.get_by_test_id("stException").count(), errors
            receipt["page_errors"] = errors
            receipt["external_requests_blocked"] = blocked
            receipt["source_after"] = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in names}
            assert receipt["source_after"] == identity
            assert source_manifest() == EXPECTED
            receipt["full_expected_source_verified_after"] = True
            receipt["completed"] = True
        finally:
            if not receipt["completed"]:
                receipt["page_errors"] = errors
                page.screenshot(path=str(out / "failure.png"))
            (out / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
            context.close()
            browser.close()
    print(json.dumps({"completed": receipt["completed"], "checks": receipt["checks"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
