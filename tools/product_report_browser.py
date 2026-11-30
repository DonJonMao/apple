"""Synthetic full-app week/month generation, actual trend and frozen download checks."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from time import perf_counter

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests/training"))
from followup_report_browser_benchmark import history_input  # noqa: E402
from strength_workbench_browser_check import isolated_app  # noqa: E402

from healthzip.db.repository import Repository  # noqa: E402
from healthzip.ui.review_page import report_history_labels  # noqa: E402
from healthzip.workflows.period_report import REPORT_SECTIONS, load_report  # noqa: E402
from tests.product_refresh_fixture import TRAJECTORIES, make_trajectory  # noqa: E402


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def source_identity():
    names = ["app.py", "tools/product_report_browser.py", "tests/product_refresh_fixture.py"]
    names += [str(p.relative_to(ROOT)) for p in (ROOT / "src/healthzip").rglob("*.py")]
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in sorted(names)}


def check_period(period, knowledge, output):
    folder = Path(tempfile.mkdtemp(prefix="healthzip-product-report-" + period + "-"))
    database = folder / ".local/healthzip.sqlite3"
    database.parent.mkdir()
    fixture = make_trajectory(database, TRAJECTORIES["progressing"], period=period)
    (folder / ".local/knowledge").symlink_to(knowledge, target_is_directory=True)
    bootstrap = folder / "bootstrap"
    bootstrap.mkdir()
    (bootstrap / "src").symlink_to(ROOT / "src", target_is_directory=True)
    (bootstrap / ".streamlit").symlink_to(ROOT / ".streamlit", target_is_directory=True)
    (bootstrap / "app.py").write_text(
        "import runpy,importlib\nimport streamlit as st\nfrom datetime import datetime\n"
        "class RequestClock(datetime):\n @classmethod\n def now(cls,tz=None):\n"
        f"  value=datetime.fromisoformat({fixture['cutoff_time']!r})\n"
        "  return value.astimezone(tz) if tz else value.replace(tzinfo=None)\n"
        "for module in ('healthzip.analytics.workspaces','healthzip.analytics.workspace_summary'):\n"
        " importlib.import_module(module).datetime=RequestClock\n"
        f"st.session_state.setdefault('review_period',{'本周' if period == 'week' else '本月'!r})\n"
        f"runpy.run_path({str(ROOT / 'app.py')!r},run_name='__main__')\n")
    receipt = {"period": period, "synthetic_fixture": fixture, "workspace": str(folder), "checks": [], "reports": []}
    with isolated_app(bootstrap, folder) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        context = browser.new_context(viewport={"width": 390, "height": 844}, accept_downloads=True)
        blocked = []
        def route_request(route):
            if route.request.url.startswith(base + "/"):
                route.continue_()
            else:
                blocked.append(route.request.url)
                route.abort()
        context.route("http**/*", route_request)
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        native_states = []
        def frame_sent(payload):
            if not isinstance(payload, bytes):
                return
            try:
                from streamlit.proto.BackMsg_pb2 import BackMsg
                message = BackMsg.FromString(payload)
                for widget in message.rerun_script.widget_states.widgets:
                    value = widget.string_value or widget.json_value
                    if value and '"selection"' in value:
                        native_states.append({"widget_id": widget.id, "selection": json.loads(value)})
            except Exception:
                pass
        page.on("websocket", lambda socket: socket.on("framesent", frame_sent))
        try:
            page.goto(base + "/?workspace=review")
            generate = page.get_by_role("button", name="生成当前周期复盘", exact=True)
            generate.wait_for(timeout=90000)
            assert "行动复评" not in page.get_by_role("radiogroup", name="复盘内容", exact=True).inner_text()
            page.get_by_role("button", name="比较范围", exact=True).click()
            assert page.get_by_role("spinbutton", name="显示日历周数" if period == "week" else "显示日历月数").input_value() == ("8" if period == "week" else "6")
            page.get_by_role("heading", name="复盘", exact=True).click()
            receipt["checks"].append("default_period_range_and_removed_action_tab")
            def settle(expected_count, prior=None):
                started = perf_counter()
                generate.click()
                page.wait_for_function("old=>{const e=document.querySelector('[data-hz-report-id]');return e&&e.dataset.hzReportId!==old}", arg=prior, timeout=180000)
                page.get_by_role("heading", name="本期主要发现", exact=True).wait_for(timeout=30000)
                page.get_by_test_id("stStatusWidget").wait_for(state="hidden", timeout=30000)
                identity = page.locator("[data-hz-report-id]").get_attribute("data-hz-report-id")
                with closing(Repository(database)) as repo:
                    report = load_report(repo, identity)
                    full = load_report(repo, identity, include_details=True)
                assert report["multi_period"]["window"]["display_count"] == expected_count
                assert report["period"] == period
                assert report["reading_view"]["version"] == "report-reading-view-3"
                body = page.get_by_test_id("stMain").inner_text()
                assert all(text in body for text in report["multi_period"]["findings"])
                assert "上次行动观察" not in body and "保存这项行动" not in body
                assert [line[3:] for line in report["markdown"].splitlines() if line.startswith("## ")] == list(REPORT_SECTIONS)
                points = report["reading_view"]["multi_period"]["strength"][0]["points"]
                expected = {"x": [p["date"] for p in points], "y": [p["value"] for p in points]}
                page.wait_for_function("expected=>{const e=document.querySelector('.js-plotly-plot');return e&&JSON.stringify({x:Array.from(e.data[0].x),y:Array.from(e.data[0].y)})===JSON.stringify(expected)}", arg=expected, timeout=30000)
                actual = page.locator(".js-plotly-plot").first.evaluate("e=>({x:Array.from(e.data[0].x),y:Array.from(e.data[0].y)})")
                assert actual == expected
                # These assertions are independent of the report's narrative.
                assert points[-1]["value"] == 10
                assert (points[-2]["value"] == 11 if period == "week" else len(points) == expected_count * 3)
                assert len(full["multi_period"]["raw_training_records"]) >= len(points) * 3
                assert "实际完成组的训练日期" in body and "相同已过长度" in body
                from healthzip.knowledge.topics import answer_evidence
                selected_claims = [item for question in full["questions"] for item in answer_evidence(question)]
                claim_ids = sorted({item["claim_id"] for item in selected_claims})
                assert {"V15-CLAIM-RIR-PREPRINT-DEFINITION", "V15-CLAIM-RIR-PREPRINT-METHOD-LIMITS"} <= set(claim_ids)
                assert all(item["statement"] in report["markdown"] for item in selected_claims)
                assert all(citation["url"] in report["markdown"] for item in selected_claims for citation in item.get("citations", []))
                elapsed = perf_counter() - started
                with page.expect_download() as download:
                    page.get_by_role("button", name="下载身体与力量联合报告", exact=True).click()
                downloaded = Path(download.value.path()).read_bytes()
                assert downloaded == report["markdown"].encode()
                artifact = output / f"{period}-{expected_count}-report.md"
                artifact.write_bytes(downloaded)
                receipt["reports"].append({"report_id": identity, "display_count": expected_count,
                    "version": report["version"], "template_sections": list(REPORT_SECTIONS),
                    "selected_public_claim_ids": claim_ids, "all_selected_claims_and_citations_in_frozen_body": True,
                    "findings": report["multi_period"]["findings"], "actual_chart": actual,
                    "download_bytes": len(downloaded), "download_sha256": hashlib.sha256(downloaded).hexdigest(),
                    "download_matches_frozen_markdown": True, "first_generation_complete_seconds": elapsed,
                    "readable_path": str(artifact.relative_to(ROOT))})
                receipt["checks"].append(f"generated_{period}_{expected_count}_actual_records_chart_download")
                return identity, report
            default_count = 8 if period == "week" else 6
            first_id, first = settle(default_count)
            page.get_by_test_id("stMain").evaluate("e=>e.scrollTop=0")
            page.screenshot(path=str(output / f"{period}-first-findings-390.png"))
            with closing(Repository(database)) as repo:
                full_first = load_report(repo, first_id, include_details=True)
            first_series = first["reading_view"]["multi_period"]["strength"][0]
            selected_point = first_series["points"][0]
            expected_rows = [row for row in full_first["multi_period"]["raw_training_records"]
                if str(row["session_id"]) == str(selected_point["session_id"])]
            assert len(expected_rows) == 3
            def click_point(index):
                point = page.locator(".js-plotly-plot .scatterlayer .points path.point").nth(index)
                point.scroll_into_view_if_needed()
                page.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
                box = point.bounding_box()
                assert box and box["width"] > 0 and box["height"] > 0
                page.locator(".js-plotly-plot").evaluate("e=>{window.__hzNativePlotEvents=[];for(const kind of ['plotly_click','plotly_selected','plotly_deselect'])e.on(kind,value=>window.__hzNativePlotEvents.push({kind,points:(value?.points??[]).map(p=>({curve_number:p.curveNumber,point_index:p.pointIndex,point_number:p.pointNumber,x:p.x,y:p.y}))}));}")
                page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                receipt["native_selection_geometry"] = {"box": box, "index": index}
            def assert_selected_original():
                page.wait_for_function("s=>{const e=document.querySelector('[data-hz-selected-session-id]');return e&&e.dataset.hzSelectedSessionId===s.session&&e.dataset.hzSelectedReportId===s.report}",
                    arg={"session": str(selected_point["session_id"]), "report": first_id}, timeout=30000)
                marker = page.locator("[data-hz-selected-session-id]")
                assert marker.get_attribute("data-hz-selected-set-ids").split(",") == [row["set_uuid"] for row in expected_rows]
                from healthzip.analytics.display_format import local_timestamp
                def number(value):
                    return f"{value:g}" if type(value) in (int, float) else str(value)
                expected_cards = [{"reference": row["set_uuid"], "texts": [
                    row["exercise_name"] + " · 第 " + str(row["set_number"]) + " 组",
                    str(row["load_value"]) + " " + row["load_unit"] + " × " + str(row["reps"]) + " 次 · RIR " + number(row["rir"]),
                    "已完成 · " + local_timestamp(row["ended_at"], fixture["timezone"]) + " · " + fixture["timezone"]]}
                    for row in expected_rows]
                observed = page.wait_for_function("expected=>{const actual=expected.map(row=>{const marker=[...document.querySelectorAll('[data-hz-selected-set-id]')].find(e=>e.dataset.hzSelectedSetId===row.reference);const card=marker?.closest('[data-testid=stVerticalBlock]');return card?{reference:row.reference,text:card.innerText}:null});return actual.every((row,i)=>row&&expected[i].texts.every(text=>row.text.includes(text)))?actual:false}",
                    arg=expected_cards, timeout=30000).json_value()
                for expected in expected_cards:
                    card = page.locator('[data-hz-selected-set-id="' + expected["reference"] + '"]').locator("xpath=ancestor::*[@data-testid='stVerticalBlock'][1]")
                    card.scroll_into_view_if_needed()
                    assert card.is_visible()
                    assert all(text in card.inner_text() for text in expected["texts"])
                receipt["observed_selected_group_cards"] = observed
                assert page.locator("[data-hz-report-id]").get_attribute("data-hz-report-id") == first_id
            click_point(0)
            assert_selected_original()
            # Real scroll and resize can make Plotly clear its transient selection;
            # the already opened frozen session must stay readable.
            page.set_viewport_size({"width": 430, "height": 844})
            page.get_by_test_id("stMain").evaluate("e=>e.scrollTop+=240")
            page.set_viewport_size({"width": 390, "height": 844})
            assert_selected_original()
            point = page.locator(".js-plotly-plot .scatterlayer .points path.point").nth(0)
            point.scroll_into_view_if_needed()
            box = point.bounding_box()
            page.mouse.dblclick(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, delay=100)
            page.wait_for_timeout(300)
            assert_selected_original()
            receipt["opened_groups_survive_actual_scroll_resize_and_native_deselection"] = True
            page.get_by_text(selected_point["date"] + " · 这场训练的全部 3 组（报告生成时的记录）", exact=True).evaluate("e=>e.scrollIntoView({block:'start',behavior:'instant'})")
            page.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
            page.screenshot(path=str(output / f"{period}-clicked-point-all-sets-390.png"))
            # A real later revision in the live synthetic workspace cannot replace
            # the selected old report's values or its original set identities.
            from healthzip.training.service import TrainingService
            with closing(Repository(database)) as repo:
                TrainingService(repo).edit_set(expected_rows[0]["set_uuid"], {"reps": 999},
                    base_revision=expected_rows[0]["revision"], event_id="browser-later-revision-" + period)
                assert repo.one("SELECT reps FROM strength_set WHERE set_uuid=?", (expected_rows[0]["set_uuid"],))[0] == 999
            click_point(1)
            page.wait_for_function("session=>document.querySelector('[data-hz-selected-session-id]')?.dataset.hzSelectedSessionId===session",
                arg=str(first_series["points"][1]["session_id"]), timeout=30000)
            click_point(0)
            assert_selected_original()
            receipt["checks"].append("native_plot_point_opens_all_frozen_groups_after_later_live_correction")
            receipt["native_point_selection_backmsg_seen"] = any(state.get("selection", {}).get("selection", {}).get("points") for state in native_states)
            saw_point, saw_empty_after_point = False, False
            for state in native_states:
                selected_points = state.get("selection", {}).get("selection", {}).get("points")
                if selected_points:
                    saw_point = True
                elif saw_point:
                    saw_empty_after_point = True
            assert saw_point and saw_empty_after_point
            receipt["empty_native_event_after_real_selection_observed"] = saw_empty_after_point
            receipt["point_selection"] = {"date": selected_point["date"], "session_id": selected_point["session_id"],
                "original_set_ids": [row["set_uuid"] for row in expected_rows],
                "original_reps": [row["reps"] for row in expected_rows], "later_live_first_reps": 999,
                "frozen_all_groups_unchanged": True, "input": "actual mouse click at SVG plot marker"}
            # Explicit detail reads do not create actions or lose the frozen raw rows.
            page.get_by_text("多期比较的原始记录与覆盖", exact=True).click()
            page.get_by_role("button", name="读取多期比较明细", exact=True).click()
            page.get_by_role("combobox", name="动作或身体指标", exact=True).wait_for()
            page.get_by_test_id("stDataFrame").nth(1).wait_for(timeout=30000)
            receipt["checks"].append("explicit_original_series_and_calendar_coverage_loaded")
            page.get_by_test_id("stMain").evaluate("e=>e.scrollTop=0")
            changed_count = 6 if period == "week" else 4
            page.get_by_role("button", name="比较范围", exact=True).click()
            number = page.get_by_role("spinbutton", name="显示日历周数" if period == "week" else "显示日历月数")
            number.fill(str(changed_count))
            number.press("Enter")
            page.get_by_role("heading", name="复盘", exact=True).click()
            page.locator("[data-hz-report-id]").wait_for(state="detached", timeout=30000)
            second_id, _ = settle(changed_count, prior=first_id)
            assert first_id != second_id
            page.get_by_text("已保存的复盘", exact=True).click()
            with closing(Repository(database)) as repo:
                rows = repo.rows("SELECT report_id,created_at,json_extract(payload_json,'$.period') AS period FROM joint_period_report ORDER BY created_at DESC")
                labels = report_history_labels(rows, "Asia/Shanghai")
            label = labels[first_id]
            chooser = page.get_by_role("combobox", name="历史复盘", exact=True)
            history_input(page, chooser, label.rsplit(" ", 1)[-1], expected_label=label)
            page.get_by_role("button", name="打开这份复盘", exact=True).click()
            page.wait_for_function("identity=>document.querySelector('[data-hz-report-id]')?.dataset.hzReportId===identity", arg=first_id, timeout=30000)
            page.get_by_role("button", name="下载这份复盘", exact=True).wait_for()
            with page.expect_download() as old_download:
                page.get_by_role("button", name="下载这份复盘", exact=True).click()
            assert Path(old_download.value.path()).read_bytes() == first["markdown"].encode()
            receipt["checks"].append("selected_original_frozen_version_reopened_and_downloaded_exactly")
            for width in (320, 375, 390, 430, 768, 1440):
                page.set_viewport_size({"width": width, "height": 844 if width < 768 else 1000})
                page.get_by_test_id("stMain").evaluate("e=>e.scrollTop=0")
                page.screenshot(path=str(output / f"{period}-reopened-{width}.png"))
                overflow = page.evaluate("()=>document.documentElement.scrollWidth>window.innerWidth")
                assert not overflow
            receipt["checks"].append("six_widths_without_document_horizontal_overflow")
            with closing(Repository(database)) as repo:
                assert repo.one("SELECT COUNT(*) FROM review_action")[0] == 0
                assert repo.one("SELECT COUNT(*) FROM review_action_event")[0] == 0
            assert not page.get_by_test_id("stException").count()
            assert not errors
            receipt["checks"].append("no_actions_or_feedback_created_no_browser_errors")
            receipt.update(status="passed", blocked_external_requests=len(blocked), page_errors=errors)
        except BaseException as exc:
            receipt.update(status="failed", failure=repr(exc), native_widget_states=native_states,
                native_plot_debug=page.locator(".js-plotly-plot").first.evaluate("e=>({clickmode:e._fullLayout.clickmode,dragmode:e._fullLayout.dragmode,selectedpoints:e.data[0].selectedpoints,events:window.__hzNativePlotEvents??[]})") if page.locator(".js-plotly-plot").count() else {})
            page.screenshot(path=str(output / f"{period}-failure.png"))
            (output / f"{period}-failure-dom.txt").write_text(page.get_by_test_id("stMain").inner_text())
            raise
        finally:
            write(output / f"{period}-browser.json", receipt)
            browser.close()
    shutil.copyfile(folder / "synthetic-streamlit.log", output / f"{period}-streamlit.log")
    return receipt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--knowledge-root", type=Path, required=True)
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=False)
    source_before = source_identity()
    write(args.output / "source-before.json", source_before)
    # A separate writable backup of public materials; no personal records.
    knowledge = Path(tempfile.mkdtemp(prefix="healthzip-product-public-knowledge-"))
    for name in ("sources.sqlite3", "theories.sqlite3"):
        with closing(sqlite3.connect((args.knowledge_root / name).resolve().as_uri() + "?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(knowledge / name)) as destination:
                source.backup(destination)
    results = [check_period(period, knowledge, args.output) for period in ("week", "month")]
    source_after = source_identity()
    write(args.output / "source-after.json", source_after)
    write(args.output / "browser.json", {"status": "passed", "synthetic_only": True,
        "public_knowledge_backup": str(knowledge), "source_changed_during_run": source_before != source_after,
        "source_changed_files": [name for name in source_before if source_before[name] != source_after.get(name)],
        "results": results, "boundaries": "Chromium software verification; no physical iPhone/Safari, no external model, live 8501 unchanged; functional times are not cold performance measurements"})


if __name__ == "__main__":
    main()
