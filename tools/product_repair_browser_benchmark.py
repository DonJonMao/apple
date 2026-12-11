"""Product repair: real explicit generation and historical reopening in Chromium.

The report ID, frozen findings, plotted values and download bytes are checked.
Generation and reopening use separate app processes and the same synthetic copy.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import re
import shutil
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DRIVER_SOURCE_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
RENDER_TIMEOUT_MS = 300_000
sys.path.insert(0, str(ROOT / "tests/training"))
from followup_history_interaction import PAINTED, prepare  # noqa: E402
from followup_page_benchmark import summarize  # noqa: E402
from followup_report_benchmark import manifest, shared_knowledge, validate_synthetic  # noqa: E402
from repair_preview_benchmark import fixture_copy  # noqa: E402
from strength_workbench_browser_check import isolated_app  # noqa: E402


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def frozen(database, report_id):
    with closing(sqlite3.connect(database)) as connection:
        row = connection.execute("SELECT payload_json,markdown FROM joint_period_report WHERE report_id=?", (report_id,)).fetchone()
        assert row is not None
        stored = json.loads(row[0])
        preview = json.loads(connection.execute("SELECT payload_json FROM report_content_object WHERE object_id=?", (stored["reading_ref"],)).fetchone()[0])
        return stored, preview, row[1]


def frozen_plot_traces(reading):
    from healthzip.analytics.display_format import display_value
    from healthzip.ui.review_page import report_line_points

    multi = reading["multi_period"]
    series = next(series for kind in ("strength", "body") for series in multi.get(kind, []) if series.get("points"))
    points = [point for point in series["points"] if point.get("value") is not None]

    def trace(items):
        return {"name": None, "x": [point["date"] for point in items],
                "y": [display_value(point["value"], series.get("unit"), series.get("metric")) for point in items]}

    expected = [trace(points)]
    if line := report_line_points(series, calendar_periods=multi.get("periods", [])):
        expected.append(trace(line))
    return expected


def report_identity(database):
    """Hash stored report identities, immutable manifests and Markdown, once."""
    with closing(sqlite3.connect(database)) as connection:
        if not connection.execute("SELECT 1 FROM sqlite_master WHERE name='joint_period_report'").fetchone():
            return {}
        return {row[0]: hashlib.sha256((row[1] + "\n" + row[2]).encode()).hexdigest()
                for row in connection.execute("SELECT report_id,payload_json,markdown FROM joint_period_report")}


def check_native_point(page, database, report_id):
    """Actual SVG marker click and frozen original-set identity outside timing."""
    from healthzip.db.repository import Repository
    from healthzip.workflows.period_report import load_report
    from healthzip.workflows.report_objects import read_multi_period

    stored, preview, _ = frozen(database, report_id)
    reading = preview["reading_view"]
    # The last SVG marker is topmost when stress-fixture sessions share the
    # same timestamp and value; selecting it avoids guessing an occluded row.
    marker = page.locator(".js-plotly-plot .scatterlayer .points path.point").last
    marker.scroll_into_view_if_needed()
    page.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
    # Secondary reading interactions can change a selector whose labels share
    # the same exercise and load. Resolve the actual visible plotted identity
    # against frozen values rather than assuming its index remains zero.
    plotted = page.locator(".js-plotly-plot").evaluate("e=>({x:Array.from(e.data[0].x),y:Array.from(e.data[0].y)})")
    widget = page.locator(".js-plotly-plot").evaluate("""e=>{for(let node=e;node;node=node.parentElement){
        const key=[...node.classList].find(value=>value.startsWith('st-key-multi_period_plot-'));
        if(key){const match=key.match(/-([a-f0-9]{64})$/);if(match)return {key,series_id:match[1]};}}
        throw new Error('No frozen Plotly series identity on current chart');}""")
    assert report_id in widget["key"], "chart widget must belong to the current frozen report"
    series = next((series for series in reading.get("multi_period", {}).get("strength", [])
                   if series["series_id"] == widget["series_id"]), None)
    assert series is not None, "visible widget series must exist in this frozen report"
    expected_plot = {"x": [p["date"] for p in series["points"] if p.get("value") is not None],
                     "y": [p["value"] for p in series["points"] if p.get("value") is not None]}
    assert plotted == expected_plot, "all actual plotted values must match this exact frozen series"
    if series is None:
        raise AssertionError("acceptance fixture must retain a selectable actual training series")
    expected_point = [p for p in series["points"] if p.get("value") is not None][-1]
    with closing(Repository(database)) as repo:
        full = read_multi_period(repo, load_report(repo, report_id))
        original = [row for row in full["raw_training_records"]
                    if str(row["session_id"]) == str(expected_point["session_id"])]
    assert original
    box = marker.bounding_box()
    assert box and box["width"] > 0 and box["height"] > 0
    page.locator(".js-plotly-plot").evaluate("""e=>{window.__nativePointEvents=[];
        for(const kind of ['plotly_click','plotly_selected'])e.on(kind,value=>window.__nativePointEvents.push({
            kind,points:(value?.points??[]).map(p=>({point_index:p.pointIndex,x:p.x,y:p.y}))}));}""")
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.wait_for_function("s=>{const e=document.querySelector('[data-hz-selected-session-id]');return e&&e.dataset.hzSelectedSessionId===s.session&&e.dataset.hzSelectedReportId===s.report}",
        arg={"session": str(expected_point["session_id"]), "report": report_id}, timeout=60000)
    shown = page.locator("[data-hz-selected-session-id]").get_attribute("data-hz-selected-set-ids").split(",")
    assert shown == [row["set_uuid"] for row in original]
    page.get_by_test_id("stStatusWidget").wait_for(state="hidden", timeout=30000)
    return {"report_id": report_id, "session_id": str(expected_point["session_id"]),
            "selected_series_id": series["series_id"], "actual_plotted_values": plotted,
            "visible_plotly_widget_key": widget["key"],
            "expected_last_point_index": len(expected_plot["x"]) - 1,
            "actual_native_point_events": page.evaluate("window.__nativePointEvents"),
            "selected_set_count": len(shown), "selected_set_ids": shown,
            "input": "actual mouse click at SVG plot marker", "content_ref": stored["content_ref"]}


def history_input(page, selector, query, *, expected_label=None):
    """One real selection after ancestor motion settles; Open is timed separately."""
    started = time.perf_counter()
    page.evaluate("""e=>{window.__historyEvents=[];let previous='';
      window.__historyTrack=event=>{
        const main=document.querySelector('[data-testid=stMain]');const b=e.getBoundingClientRect();
        const state={type:event?.type??'mutation',at:performance.now(),expanded:e.getAttribute('aria-expanded'),
          connected:e.isConnected,value:e.value,options:document.querySelectorAll('[role=option]').length,scrollTop:main?.scrollTop,
          box:{x:b.x,y:b.y,width:b.width,height:b.height},focus:document.activeElement?.getAttribute('role'),
          target:event?.target?.getAttribute?.('data-testid'),render:document.querySelector('[data-hz-render]')?.dataset.hzRender};
        const key=JSON.stringify({...state,at:0});if(key!==previous){window.__historyEvents.push(state);previous=key;}};
      for(const type of ['scroll','focusin','focusout','click','input'])document.addEventListener(type,window.__historyTrack,true);
      window.__historyObserver=new MutationObserver(()=>window.__historyTrack());
      window.__historyObserver.observe(document.body,{subtree:true,attributes:true,childList:true});window.__historyTrack();}""",
      selector.element_handle())
    readiness = []
    try:
        # scrollIntoView during Streamlit's height animation can scroll its
        # overflow:hidden <details>; React Aria then closes on ancestor scroll.
        readiness = prepare(selector, synchronized=True)
        selector.click()
        selector.press("Control+a")
        selector.press_sequentially(query)
        page.wait_for_function(PAINTED, arg=selector.element_handle(), timeout=2000)
        if expected_label is not None:
            page.get_by_role("option", name=expected_label, exact=True).click(timeout=2000)
        return {"attempts": [{"attempt": 1, "complete": True}],
                "preparation_ms": (time.perf_counter() - started) * 1000,
                "readiness": readiness, "painted_menu_verified": True,
                "events": page.evaluate("window.__historyEvents")}
    except Exception as exc:
        raise RuntimeError({"history_input_attempts": [{"attempt": 1, "complete": False, "failure": str(exc)}],
            "preparation_ms": (time.perf_counter() - started) * 1000, "readiness": readiness,
            "events": page.evaluate("window.__historyEvents")}) from exc
    finally:
        page.evaluate("""()=>{window.__historyObserver.disconnect();for(const type of ['scroll','focusin','focusout','click','input'])
          document.removeEventListener(type,window.__historyTrack,true);}""")


def phase(args, folder, database, phase_name):
    source_root = args.source_root.resolve()
    app_root = folder / "bootstrap"
    app_root.mkdir(exist_ok=True)
    if not (app_root / "src").exists():
        (app_root / "src").symlink_to(source_root / "src", target_is_directory=True)
        (app_root / ".streamlit").symlink_to(source_root / ".streamlit", target_is_directory=True)
    (app_root / "app.py").write_text(
        "import runpy,importlib\nimport streamlit as st\nfrom datetime import datetime\n"
        "class RequestClock(datetime):\n @classmethod\n def now(cls,tz=None):\n"
        f"  value=datetime.fromisoformat({args.cutoff!r})\n"
        "  return value.astimezone(tz) if tz else value.replace(tzinfo=None)\n"
        "for module in ('healthzip.analytics.workspaces','healthzip.analytics.workspace_summary'):\n"
        " importlib.import_module(module).datetime=RequestClock\n"
        f"st.session_state.setdefault('review_period',{'本周' if args.period == 'week' else '本月'!r})\n"
        f"runpy.run_path({str(source_root / 'app.py')!r},run_name='__main__')\n")
    result = {"phase": phase_name, "samples": [], "service_clock": args.cutoff}
    reports_before = report_identity(database)
    output = args.output / f"{phase_name}.json"
    write(output, result)
    started_service = time.perf_counter()
    with isolated_app(app_root, folder) as base, sync_playwright() as playwright:
        result["service_ready_ms"] = (time.perf_counter() - started_service) * 1000
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"],
            **({"executable_path": str(args.chromium_executable)} if args.chromium_executable else {}))
        context = browser.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
        context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
        context.add_init_script("document.addEventListener('click',()=>{if(window.__reportArmed&&window.__reportClick==null)window.__reportClick=performance.now()},true)")
        page = context.new_page()
        page.set_default_timeout(RENDER_TIMEOUT_MS)
        generate = page.locator(".st-key-generate_period_report[data-stale=false]").get_by_role(
            "button", name=re.compile(r"^生成(当前周期复盘| \d{4}-\d{2} 月报)$"))
        return_to_current = page.locator(".st-key-close_saved_report[data-stale=false]").get_by_role(
            "button", name="返回当前周期复盘", exact=True)
        history_label = page.get_by_text("已保存的复盘", exact=True)
        history_panel = history_label.locator("xpath=ancestor::details[1]")
        generated = []

        def arm():
            page.evaluate("""()=>{window.__reportArmed=true;window.__reportClick=null;
                window.__oldReportPlots=new Set(document.querySelectorAll('.js-plotly-plot'));
                window.__oldReportRender=document.querySelector('[data-hz-render]')?.dataset.hzRender;}""")

        def elapsed():
            return page.evaluate("()=>performance.now()-window.__reportClick")

        def settle(previous=None, requested=None):
            page.wait_for_function("previous=>{const es=[...document.querySelectorAll('[data-hz-report-id]')];return es.length===1&&es[0].dataset.hzReportId!==previous}",
                arg=previous, timeout=600000 if phase_name == "generation" else 90000)
            report_received_ms = elapsed()
            report_id = page.locator("[data-hz-report-id]").get_attribute("data-hz-report-id")
            assert requested is None or report_id == requested, {"requested_report": requested, "opened_report": report_id}
            reading_version = page.locator("[data-hz-report-id]").get_attribute("data-reading-view")
            modern = reading_version in {"report-reading-view-3", "report-reading-view-4"}
            heading = page.get_by_role("heading", name="本月判断" if args.observation_summary else "本期主要发现", exact=True)
            first_finding = (page.locator("[data-hz-monthly-first-finding]") if args.observation_summary else
                heading.locator("xpath=ancestor::*[@data-testid='stMarkdownContainer'][1]").locator("li").first)
            first_finding.wait_for()
            painted_finding = first_finding.inner_text()
            first = elapsed()
            result["active_observation"] = {"report_id": report_id, "first_fact_ms": first}
            # Capture browser milestones before reading frozen data in the
            # Python driver. Validate the actual painted data against it below.
            if args.observation_summary:
                page.get_by_text("关键记录与实际 RIR", exact=True).wait_for()
            else:
                page.wait_for_function("({id,modern})=>{const es=[...document.querySelectorAll('.js-plotly-plot')]"
                ".filter(e=>!e.closest('[data-stale=true]')&&(modern?"
                "[...(e.closest('[data-testid=stElementContainer]')?.classList??[])].some(key=>key.startsWith('st-key-multi_period_plot-')&&key.includes(id)):"
                "!window.__oldReportPlots.has(e)));"
                "return es.length===1&&Array.isArray(es[0].data)&&es[0].getBoundingClientRect().height>0}",
                    arg={"id": report_id, "modern": modern}, timeout=RENDER_TIMEOUT_MS)
            trend = elapsed()
            result["active_observation"]["facts_and_trend_ms"] = trend
            page.wait_for_function("()=>{const main=document.querySelector('[data-testid=stMain]');"
                "const e=main?.querySelector('[data-hz-render]');"
                "const status=document.querySelector('[data-testid=stStatusWidget]');"
                "return e&&e.dataset.workspace==='review'&&e.dataset.hzRender!==window.__oldReportRender&&"
                "(!status||!status.getClientRects().length)&&!main.querySelector('[data-stale=true]')}",
                timeout=RENDER_TIMEOUT_MS)
            interactive = elapsed()
            render = page.locator("[data-hz-render]")
            started_frozen_read = time.perf_counter()
            stored, preview, markdown = frozen(database, report_id)
            driver_frozen_read_ms = (time.perf_counter() - started_frozen_read) * 1000
            reading = preview["reading_view"]
            findings = reading.get("findings", [])
            assert findings and painted_finding == findings[0].replace("**", "")
            if modern:
                expected = [] if args.observation_summary else frozen_plot_traces(reading)
                assert all(finding in markdown for finding in reading["findings"])
                assert "上次行动观察" not in markdown
            else:
                chart = reading["charts"][0]
                stream = chart["comparison"]["streams"][0]
                expected = []
                for section, field, name in (("previous", "daily_points", "前期"), ("current", "daily_points", "本期"),
                                             ("current", "partial_daily_points", "本期未完整日期")):
                    points = [p for p in stream.get(section, {}).get(field, []) if p.get("value") is not None]
                    if points:
                        expected.append({"name": name, "x": [p["date"] for p in points],
                                         "y": [p["value"] / chart["scale"] for p in points]})
            assert reading_version == reading["version"]
            assert not page.get_by_test_id("stException").count()
            assert heading.count() == 1
            assert not page.get_by_text("生成复盘后，这份阅读内容会补充", exact=False).count()
            plots = page.locator(".js-plotly-plot").evaluate_all("es=>es.map(e=>e.data.map(t=>({name:t.name??null,x:Array.from(t.x??[]),y:Array.from(t.y??[])})))")
            if args.observation_summary:
                assert not plots, "v3 summary uses an expandable key-record table; plots remain in full trajectories"
            else:
                assert len(plots) == 1, "generated/history reader must show one selected frozen chart"
                assert plots[0] == expected, (plots, expected)
            sample = {"report_id": report_id, "first_fact_ms": first, "facts_and_trend_ms": trend,
                      "interactive_ms": interactive, "final_cleanup_ms": interactive - trend,
                      "report_received_ms": report_received_ms,
                      "driver_frozen_read_ms": driver_frozen_read_ms,
                      "app_final_render_server_ms": float(render.get_attribute("data-server-ms")),
                      "first_finding": findings[0], "actual_plots": plots,
                      "reading_view_version": reading["version"], "content_ref": stored["content_ref"],
                      "report_version": stored.get("version"),
                      "reading_ref": stored["reading_ref"], "markdown_sha256": hashlib.sha256(markdown.encode()).hexdigest(),
                      "render_identity": render.get_attribute("data-hz-render"),
                      "new_plot_dom_verified": not args.observation_summary,
                      "key_record_access_verified": args.observation_summary,
                      "final_rerun_stale_nodes_removed": True,
                      "one_reading_path": True, "selected_period": stored["period"]}
            if phase_name == "generation":
                receipt = re.compile(r"^完整本地复盘已保存，用时 (\d+\.\d+) 秒。$")
                note = page.get_by_text(receipt)
                note.wait_for()
                sample["report_worker_ms"] = float(receipt.fullmatch(note.inner_text().strip())[1]) * 1000
            result["samples"].append(sample)
            result.pop("active_observation", None)
            write(output, result)
            return report_id

        try:
            page.goto(base + "/?workspace=review" + ("&report_month=" + args.report_month if args.report_month else ""))
            generate.wait_for(timeout=90000)
            page.wait_for_function("()=>document.querySelector('[data-hz-render]')?.dataset.workspace==='review'", timeout=90000)
            page.get_by_test_id("stStatusWidget").wait_for(state="hidden", timeout=30000)
            for index in range(args.warm + 1):
                if phase_name == "generation":
                    previous = generated[-1] if generated else None
                    arm()
                    generate.click()
                    identity = settle(previous=previous)
                    assert identity not in generated
                    generated.append(identity)
                else:
                    if index:
                        previous_render = page.locator("[data-hz-render]").get_attribute("data-hz-render")
                        return_to_current.click()
                        generate.wait_for()
                        page.locator("[data-hz-report-id]").wait_for(state="detached")
                        page.wait_for_function("old=>{const e=document.querySelector('[data-hz-render]');return e&&e.dataset.workspace==='review'&&e.dataset.hzRender!==old}", arg=previous_render)
                        page.get_by_test_id("stStatusWidget").wait_for(state="hidden")
                    open_history = history_panel.get_by_role("button", name="打开这份复盘", exact=True)
                    if not open_history.is_visible():
                        history_label.click()
                    chooser = history_panel.get_by_role("combobox", name="历史复盘", exact=True)
                    from healthzip.db.repository import Repository
                    from healthzip.ui.review_page import report_history_labels
                    from healthzip.workflows.report_catalog import report_history_page

                    with closing(Repository(database)) as repo:
                        rows = report_history_page(repo)["items"]
                    requested = rows[index % 2]["report_id"]
                    labels = report_history_labels(rows, "Asia/Shanghai")
                    chosen_label = labels[requested]
                    query = chosen_label.rsplit(" ", 1)[-1]
                    selected_before = chooser.input_value()
                    selection_render = page.locator("[data-hz-render]").get_attribute("data-hz-render")
                    preparation = history_input(page, chooser, query, expected_label=chosen_label)
                    preparation["observed_event_count"] = len(preparation.pop("events", []))
                    if selected_before != chosen_label:
                        page.wait_for_function("old=>{const e=document.querySelector('[data-hz-render]');return e&&e.dataset.hzRender!==old}", arg=selection_render, timeout=30000)
                    page.get_by_test_id("stStatusWidget").wait_for(state="hidden", timeout=30000)
                    assert chooser.input_value() == chosen_label
                    result.setdefault("history_selections", []).append({"index": index % 2, "requested_report_id": requested,
                        "shown_label": chooser.input_value(), "selected_before": selected_before, "typed_query": query, "preparation": preparation, "render_before_open": page.locator("[data-hz-render]").get_attribute("data-hz-render")})
                    write(output, result)
                    arm()
                    open_history.click()
                    identity = settle(requested=requested)
                if index in (0, args.warm):
                    page.screenshot(path=str(args.output / f"{phase_name}-{index:02}-1440.png"))
            if phase_name == "generation":
                with closing(sqlite3.connect(database)) as connection:
                    found = {r[0] for r in connection.execute("SELECT report_id FROM joint_period_report")}
                assert set(generated) <= found and len(generated) == args.warm + 1
                result["distinct_new_report_ids"] = generated
            download_name = "下载身体与力量联合报告" if phase_name == "generation" else "下载这份复盘"
            report_id = result["samples"][-1]["report_id"]
            _, _, expected_markdown = frozen(database, report_id)
            expected_bytes = expected_markdown.encode()
            expected_sha = hashlib.sha256(expected_bytes).hexdigest()
            assert expected_sha == result["samples"][-1]["markdown_sha256"]
            download_path = folder / f"{phase_name}-current-report-download.md"
            result["download"] = {"cold_sample_count": 1, "warm_sample_count": 30,
                "report_id": report_id, "samples": [], "bytes": len(expected_bytes), "sha256": expected_sha,
                "timing": "actual download click through save_as completion; byte/SHA verification outside download timer; independent of report latency",
                "body_artifact": f"{phase_name}-report.md", "budget": "none specified"}
            result["download"].update(operation_interval_ms=args.download_interval_ms, interval_outside_timing=True)
            for download_index in range(31):
                preparation_started = time.perf_counter()
                if download_index:
                    page.wait_for_timeout(args.download_interval_ms)
                preparation_seconds = time.perf_counter() - preparation_started
                assert page.locator("[data-hz-report-id]").get_attribute("data-hz-report-id") == report_id
                download_started = time.perf_counter()
                with page.expect_download() as download:
                    page.get_by_role("button", name=download_name, exact=True).click()
                download.value.save_as(str(download_path))
                download_seconds = time.perf_counter() - download_started
                text = download_path.read_bytes()
                assert text == expected_bytes and hashlib.sha256(text).hexdigest() == expected_sha
                assert page.locator("[data-hz-report-id]").get_attribute("data-hz-report-id") == report_id
                result["download"]["samples"].append({"label": "cold" if download_index == 0 else f"warm-{download_index:02}",
                    "seconds": download_seconds, "bytes": len(text), "sha256": expected_sha,
                    "report_id": report_id, "frozen_markdown_bytes_exact": True,
                    "inter_click_preparation_seconds": preparation_seconds})
                if download_index == 0:
                    (args.output / f"{phase_name}-report.md").write_bytes(text)
                write(output, result)
                page.get_by_test_id("stStatusWidget").wait_for(state="hidden", timeout=30000)
            download_warm = sorted(sample["seconds"] for sample in result["download"]["samples"][1:])
            result["download"].update(sample_count=31, cold_seconds=result["download"]["samples"][0]["seconds"],
                warm={"n": 30, "p50_seconds": download_warm[math.ceil(30 * .5) - 1],
                      "p95_seconds": download_warm[math.ceil(30 * .95) - 1], "quantile_method": "nearest-rank"})
            result["download_frozen_markdown_exact"] = True
            result["layout_checks"] = []
            for width in (320, 375, 390, 430, 768, 1440):
                page.set_viewport_size({"width": width, "height": 844 if width < 768 else 1000})
                page.get_by_test_id("stMain").evaluate("e=>e.scrollTo(0,0)")
                # Wait two actual paint frames after responsive layout changes.
                page.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
                finding = page.get_by_text(result["samples"][-1]["first_finding"].replace("**", ""), exact=True).first
                box = finding.bounding_box()
                dimensions = page.evaluate("()=>({width:innerWidth,height:innerHeight,document:document.documentElement.scrollWidth,body:document.body.scrollWidth,main:document.querySelector('[data-testid=stMain]').scrollWidth})")
                check = {"width": width, "dimensions": dimensions, "first_finding_box": box,
                         "no_page_horizontal_overflow": max(dimensions[k] for k in ("document", "body", "main")) <= width + 2,
                         "complete_first_finding_in_viewport": bool(box and box["y"] >= 0 and box["y"] + box["height"] <= dimensions["height"])}
                result["layout_checks"].append(check)
                page.screenshot(path=str(args.output / f"{phase_name}-{width}.png"))
                write(output, result)
            result["layout_pass"] = all(row["no_page_horizontal_overflow"] for row in result["layout_checks"]) and next(
                row["complete_first_finding_in_viewport"] for row in result["layout_checks"] if row["width"] == 390)
            # Reading evidence is outside every latency sample. Preserve the
            # real next steps, current restriction and selectable frozen version
            # instead of relying only on screenshots of the page opening.
            result["reading_captures"] = []
            for width in (390, 1440):
                page.set_viewport_size({"width": width, "height": 844 if width == 390 else 1000})

                def capture(section, locator):
                    if section != "history-versions":
                        locator.evaluate("e=>e.scrollIntoView({block:'start',behavior:'instant'})")
                    page.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
                    filename = f"{phase_name}-{width}-{section}.png"
                    page.screenshot(path=str(args.output / filename))
                    identity = page.locator("[data-hz-report-id]").get_attribute("data-hz-report-id")
                    assert identity == result["samples"][-1]["report_id"]
                    content = locator.locator("xpath=ancestor::*[@data-testid='stMarkdownContainer'][1]") if section == "next-steps" else locator
                    result["reading_captures"].append({"section": section, "width": width, "screenshot": filename,
                        "report_id": identity, "visible_section_text": content.inner_text(), "box": locator.bounding_box()})

                capture("next-steps", page.get_by_role("heading", name="下一步" if args.observation_summary else "下期关注", exact=True).first)
                restrictions = page.get_by_test_id("stAlert").filter(has_text="这份历史报告")
                if restrictions.count():
                    capture("current-sources", restrictions.first)
                else:
                    result["reading_captures"].append({"section": "current-sources", "width": width,
                        "visible_restriction_alerts": 0, "report_id": result["samples"][-1]["report_id"]})
                selector = page.get_by_role("combobox", name="历史复盘", exact=True)
                if not selector.is_visible():
                    page.get_by_text("已保存的复盘", exact=True).click()
                try:
                    selected_label = selector.input_value()
                    preparation = history_input(page, selector, "周复盘" if args.period == "week" else "月复盘")
                    page.get_by_role("option").first.wait_for()
                    labels = page.get_by_role("option").all_text_contents()
                    assert len(labels) == len(set(labels)), "visible frozen-version labels must be distinct"
                    capture("history-versions", page.get_by_role("listbox"))
                    assert selector.evaluate(PAINTED), "history popup not painted/hit-testable during screenshot"
                    result["reading_captures"][-1].update(selected_label=selected_label, query_text=selector.input_value(), option_labels=labels, preparation=preparation)
                    selector.press("Escape")
                except Exception as exc:
                    filename = f"{phase_name}-{width}-history-capture-failure"
                    result["reading_captures"].append({"section": "history-versions", "width": width,
                        "report_id": result["samples"][-1]["report_id"], "failure": str(exc),
                        "screenshot": filename + ".png", "selected_label": selector.input_value()})
                    page.screenshot(path=str(args.output / (filename + ".png")), full_page=True)
                    (args.output / (filename + ".html")).write_text(page.content())
                    selector.press("Escape")
                write(output, result)
            result["reading_captures_pass"] = not any(row.get("failure") for row in result["reading_captures"])
            if args.observation_summary:
                page.get_by_role("button", name="核对关注动作的冻结原组", exact=True).click()
                page.locator("[data-hz-selected-set-id]").wait_for(state="attached")
                selected = page.locator("[data-hz-selected-set-id]").first.get_attribute("data-hz-selected-set-id")
                from healthzip.db.repository import Repository
                from healthzip.workflows.period_report import load_report
                from healthzip.workflows.report_objects import read_multi_period

                with closing(Repository(database)) as repo:
                    exact = read_multi_period(repo, load_report(repo, result["samples"][-1]["report_id"]),
                                              fields=("observation_summary", "raw_training_records"))
                baseline = exact["observation_summary"]["actions"][0]["baseline"]
                originals = [row for row in exact["raw_training_records"] if row.get("set_uuid") == selected
                             and row.get("revision") == baseline["revision"]]
                assert selected == baseline["id"] and len(originals) == 1
                result["frozen_observation_original"] = {"id": selected, "revision": baseline["revision"],
                    "date": baseline["date"], "matches_selected_action_baseline": True}
            else:
                result["native_point_selection"] = check_native_point(page, database, result["samples"][-1]["report_id"])
            reports_after = report_identity(database)
            result["existing_frozen_reports_unchanged"] = all(reports_after.get(identity) == digest
                for identity, digest in reports_before.items())
            assert result["existing_frozen_reports_unchanged"]
            result["warm"] = summarize(result["samples"][1:])
            result["warm"].pop("samples", None)  # One canonical light sample list.
            limit = 3000 if phase_name == "generation" else 1000
            result["budgets"] = {
                "cold_interactive_within_budget": result["samples"][0]["interactive_ms"] <= (15000 if phase_name == "generation" else 3000),
                "warm_30_p95_within_budget": args.warm >= 30 and result["warm"]["interactive_ms"]["p95"] <= limit,
                "cold_limit_ms": 15000 if phase_name == "generation" else 3000,
                "warm_limit_ms": limit,
            }
            result["complete"] = True
            write(output, result)
        except Exception as exc:
            result["failure"] = str(exc)
            write(output, result)
            page.screenshot(path=str(args.output / f"{phase_name}-failure.png"), full_page=True)
            (args.output / f"{phase_name}-failure.html").write_text(page.content())
            raise
        finally:
            browser.close()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--knowledge-root", type=Path)
    parser.add_argument("--shared-knowledge-root", type=Path)
    parser.add_argument("--source-root", type=Path, default=ROOT)
    parser.add_argument("--chromium-executable", type=Path,
        help="Reuse an existing Chromium executable without downloading or changing shared services")
    parser.add_argument("--observation-summary", action="store_true",
        help="Separate v3 declared-target scale input: measure key-record access in place of the old overview chart")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cutoff", default="2026-11-22T00:00:00+08:00")
    parser.add_argument("--period", choices=["week", "month"], default="week")
    parser.add_argument("--report-month", help="Explicit historical month for the separate v3 target-scale input")
    parser.add_argument("--warm", type=int, default=30)
    parser.add_argument("--download-interval-ms", type=int, default=1100,
        help="Disclosed user-operation interval outside click-to-file timing; no retry of canceled downloads")
    parser.add_argument("--history-only", action="store_true", help="Reopen existing frozen reports without generating new versions")
    parser.add_argument("--concurrent-load", required=True)
    parser.add_argument("--smoke", action="store_true", help="Tiny marked synthetic driver trial; never an official performance gate")
    args = parser.parse_args()
    if not (args.knowledge_root or args.shared_knowledge_root):
        parser.error("provide --knowledge-root or --shared-knowledge-root")
    if args.warm < 1:
        parser.error("warm must be at least 1 so history tests can alternate two distinct reports")
    if args.download_interval_ms < 0:
        parser.error("download interval must be nonnegative")
    if args.smoke:
        with closing(sqlite3.connect(args.database)) as connection:
            assert connection.execute("SELECT file_sha256 FROM import_batch").fetchall() == [("synthetic-product-repair-smoke",)]
    else:
        validate_synthetic(args.database)
    original_reports = report_identity(args.database.resolve())
    if args.history_only and len(original_reports) < 2:
        parser.error("history-only requires at least two saved synthetic reports")
    args.output.mkdir(parents=True, exist_ok=False)
    source = manifest()
    write(args.output / "source-manifest.json", source)
    implementation = [p for p in (args.source_root / "src").rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    implementation += [args.source_root / "app.py", args.source_root / ".streamlit/config.toml"]
    measured = {str(p.relative_to(args.source_root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in implementation}
    write(args.output / "measured-source-manifest.json", measured)
    from healthzip.workflows.period_report import REPORT_VERSION

    result = {"synthetic_only": True, "platform": platform.platform(), "logical_cpu": os.cpu_count(),
              "effective_cpu_affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
              "driver_source_sha256_before": DRIVER_SOURCE_SHA256,
              "concurrent_load": args.concurrent_load, "source_root": str(args.source_root),
              "initial_host_load": os.getloadavg(), "period": args.period, "physical_safari": "not tested", "report_product": REPORT_VERSION, "os_cache_cleared": False,
              "download_operation_interval_ms": args.download_interval_ms, "render_observation_timeout_ms": RENDER_TIMEOUT_MS,
              "smoke_driver_trial_only": args.smoke,
              "clock": "actual DOM generate/open click to new frozen report identity, main finding, real chart and interactive UI",
              "phases": []}
    if args.observation_summary:
        result["clock"] = "actual DOM generate/open click to new frozen report identity, main finding, key-record access and interactive UI"
        result["old_chart_clock_difference"] = "Separate v3 declared-target load input; overview table replaces chart, full trajectory interaction is verified separately"
    temporary = tempfile.mkdtemp(prefix="followup-report-browser-")
    result["retained_synthetic_workspace"] = temporary
    write(args.output / "summary.json", result)
    try:
        folder = Path(temporary)
        database, counts = fixture_copy(args.database, folder)
        result["counts"] = counts
        knowledge = folder / ".local/knowledge"
        if args.shared_knowledge_root:
            result["shared_knowledge_root"] = str(args.shared_knowledge_root.resolve())
            result["shared_knowledge_authority_before"] = shared_knowledge(args.shared_knowledge_root, prepare=True)
            knowledge.symlink_to(args.shared_knowledge_root.resolve(), target_is_directory=True)
        else:
            knowledge.mkdir()
            for name in ("sources.sqlite3", "theories.sqlite3"):
                with closing(sqlite3.connect((args.knowledge_root / name).resolve().as_uri() + "?mode=ro", uri=True)) as original:
                    with closing(sqlite3.connect(knowledge / name)) as copied:
                        original.backup(copied)
        write(args.output / "summary.json", result)
        for phase_name in (("reopen",) if args.history_only else ("generation", "reopen")):
            try:
                checked = phase(args, folder, database, phase_name)
                result["phases"].append({key: checked.get(key) for key in
                    ("phase", "complete", "warm", "budgets", "download", "layout_pass",
                     "reading_captures_pass", "existing_frozen_reports_unchanged")})
                result["phases"][-1]["download"] = {key: value for key, value in checked["download"].items() if key != "samples"}
            finally:
                log = folder / "synthetic-streamlit.log"
                if log.exists():
                    shutil.copyfile(log, args.output / f"{phase_name}-streamlit.txt")
            write(args.output / "summary.json", result)
    except Exception as exc:
        result["failure"] = repr(exc)
        write(args.output / "summary.json", result)
        raise
    finally:
        if args.shared_knowledge_root and result.get("shared_knowledge_authority_before"):
            result["shared_knowledge_authority_after"] = shared_knowledge(args.shared_knowledge_root)
            result["shared_knowledge_authority_unchanged"] = result["shared_knowledge_authority_before"] == result["shared_knowledge_authority_after"]
            write(args.output / "summary.json", result)
    if args.shared_knowledge_root:
        assert result["shared_knowledge_authority_unchanged"], "shared public authority changed during measurement"
    result["original_reports_unchanged"] = report_identity(args.database.resolve()) == original_reports
    assert result["original_reports_unchanged"]
    if args.history_only:
        result["copied_reports_unchanged"] = report_identity(database) == original_reports
        assert result["copied_reports_unchanged"]
    result["source_changed"] = source != manifest()
    result["driver_source_sha256_after"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    result["driver_source_stable"] = result["driver_source_sha256_before"] == result["driver_source_sha256_after"]
    result["measured_source_changed"] = any(hashlib.sha256((args.source_root / name).read_bytes()).hexdigest() != digest
                                           for name, digest in measured.items())
    result["measured_source_differences"] = [name for name, digest in measured.items()
        if hashlib.sha256((args.source_root / name).read_bytes()).hexdigest() != digest]
    write(args.output / "summary.json", result)
    assert args.smoke or not result["measured_source_changed"]
    assert result["driver_source_stable"], "validation driver changed during measurement"
    result["validation_tools_or_tests_changed"] = result["source_changed"]
    result["product_source_stable"] = not result["measured_source_changed"]
    result["complete"] = True
    result["final_host_load"] = os.getloadavg()
    write(args.output / "summary.json", result)


if __name__ == "__main__":
    main()
