"""Normal async reports: each category's seventeenth frozen trajectory."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from playwright.sync_api import Error, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests/training"), str(ROOT / "tools")]
from product_repair_report_browser import settled  # noqa: E402
from strength_workbench_browser_check import isolated_app  # noqa: E402

from healthzip.db.repository import Repository  # noqa: E402
from healthzip.training.service import TrainingService  # noqa: E402
from healthzip.workflows.period_report import load_report  # noqa: E402
from healthzip.workflows.report_objects import read_series_directory  # noqa: E402
from tests.report_catalog_fixture import make_catalog  # noqa: E402


def choose(page, name, text):
    # Let locator.click retry through Streamlit's asynchronous DOM replacement.
    widget = page.get_by_test_id("stSelectbox").filter(has=page.get_by_text(name, exact=True))
    for attempt in range(4):
        try:
            widget.get_by_role("combobox").click(timeout=10000)
            page.get_by_role("option").filter(has_text=text).first.click(timeout=5000)
            settled(page)
            return
        except Error:
            if attempt == 3:
                raise
            page.keyboard.press("Escape")
            settled(page)


def point_click(page, index):
    # Plotly intentionally handles point clicks through its transparent drag
    # layer. This sends a real pointer at the marker's position through it.
    page.locator(".js-plotly-plot .scatterlayer .points path.point").nth(index).click(force=True, timeout=30000)


def run_case(browser, period, width, output, temporary):
    folder = Path(tempfile.mkdtemp(prefix=f"catalog-{period}-", dir=temporary))
    database = folder / ".local/healthzip.sqlite3"
    database.parent.mkdir()
    fixture = make_catalog(database)
    wrapper = folder / "wrapper"
    wrapper.mkdir()
    (wrapper / "src").symlink_to(ROOT / "src", target_is_directory=True)
    (wrapper / ".streamlit").symlink_to(ROOT / ".streamlit", target_is_directory=True)
    reads_file = folder / "object-reads.jsonl"
    (wrapper / "app.py").write_text("import runpy,importlib,json\nimport streamlit as st\n"
        "from datetime import datetime\nfrom pathlib import Path\n"
        "class FixedClock(datetime):\n @classmethod\n def now(cls,tz=None):\n"
        f"  value=datetime.fromisoformat({fixture['cutoff_time']!r})\n"
        "  return value.astimezone(tz) if tz else value.replace(tzinfo=None)\n"
        "for module in ('healthzip.analytics.workspaces','healthzip.analytics.workspace_summary'):\n"
        " importlib.import_module(module).datetime=FixedClock\n"
        "import healthzip.workflows.report_objects as objects\n"
        "if not getattr(objects,'catalog_read_spy',False):\n"
        " original=objects.read_object\n"
        " def counted(repo,reference,**kwargs):\n"
        "  row=repo.one('SELECT kind,length(payload_json) FROM report_content_object WHERE object_id=?',(reference['$frozen_object'],))\n"
        f"  with Path({str(reads_file)!r}).open('a') as stream: stream.write(json.dumps(list(row))+'\\n')\n"
        "  return original(repo,reference,**kwargs)\n"
        " objects.read_object=counted\n objects.catalog_read_spy=True\n"
        f"st.session_state.setdefault('review_period',{'本周' if period == 'week' else '本月'!r})\n"
        "st.session_state.setdefault('report_display_count:week',3)\n"
        f"runpy.run_path({str(ROOT / 'app.py')!r},run_name='__main__')\n")
    receipt = {"period": period, "width": width, "synthetic_only": True, "selected": [], "errors": []}
    with isolated_app(wrapper, folder) as base:
        context = browser.new_context(viewport={"width": width, "height": 900}, accept_downloads=True)
        context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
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
                report = load_report(repo, identity)
                directory = read_series_directory(repo, report)
            initial_reads = [json.loads(line) for line in reads_file.read_text().splitlines()]
            assert not any(kind == "report-multi-period" for kind, size in initial_reads), initial_reads
            receipt["default_object_reads"] = initial_reads
            page.get_by_text("全部轨迹", exact=True).click()
            page.get_by_text("轨迹类别", exact=True).wait_for(timeout=30000)
            settled(page)
            for kind, label, category in (("strength", "轨迹动作17", "力量"), ("body", "合成身体17", "身体")):
                if category != "力量":
                    choose(page, "轨迹类别", category)
                entries = sorted([entry for entry in directory["entries"] if entry["kind"] == kind],
                    key=lambda entry: (entry["label"], entry["series_id"]))
                assert len(entries) == 17 and label in entries[16]["label"]
                choose(page, "查看实际训练与身体趋势", entries[16]["label"])
                page.wait_for_function("expected=>document.querySelector('[data-hz-selected-series-id]')?.dataset.hzSelectedSeriesId===expected",
                    arg=entries[16]["series_id"], timeout=30000)
                marker = page.locator("[data-hz-selected-series-id]")
                assert marker.get_attribute("data-hz-selected-series-id") == entries[16]["series_id"]
                traces = page.locator(".js-plotly-plot").first.evaluate("e=>e.data.map(t=>({x:Array.from(t.x),y:Array.from(t.y),mode:t.mode}))")
                assert traces[0]["x"] == ["2026-11-03", "2026-11-17"]
                if kind == "strength" and period == "week":
                    assert traces[1]["y"] == [10, None, 10], traces
                assert page.locator(".js-plotly-plot .scatterlayer .points path.point").count() == 2
                point_click(page, 1)
                if kind == "strength":
                    expected = fixture["expected"][kind][label][-1]
                    page.locator("[data-hz-selected-session-id]").wait_for(state="attached", timeout=30000)
                    settled(page)
                    selected = page.locator("[data-hz-selected-session-id]")
                    assert selected.get_attribute("data-hz-selected-session-id") == str(expected["session_id"])
                    assert expected["set_uuid"] in selected.get_attribute("data-hz-selected-set-ids").split(",")
                    assert "30 kg × 10 次" in page.get_by_test_id("stMain").inner_text()
                else:
                    expected = fixture["expected"][kind][label][-1]
                    page.locator("[data-hz-body-point-record-refs]").wait_for(state="attached", timeout=30000)
                    settled(page)
                    assert expected["record_ref"] in page.locator("[data-hz-body-point-record-refs]").get_attribute("data-hz-body-point-record-refs").split(",")
                    assert "67.0 bpm" in page.get_by_test_id("stMain").inner_text()
                    assert expected["record_ref"] in page.get_by_test_id("stMain").inner_text()
                assert expected["date"] in page.get_by_test_id("stMain").inner_text()
                receipt["selected"].append({"kind": kind, "ordinal": 17, "series_id": entries[16]["series_id"],
                    "label": entries[16]["label"], "expected_original": expected, "plotted": traces})
                page.screenshot(path=str(output / f"{period}-{width}-{kind}-17.png"))
            with page.expect_download() as download:
                page.get_by_role("button", name="下载身体与力量联合报告", exact=True).click()
            downloaded = Path(download.value.path()).read_bytes()
            assert downloaded == report["markdown"].encode()
            (output / f"{period}-{width}.md").write_bytes(downloaded)
            receipt["download_sha256"] = hashlib.sha256(downloaded).hexdigest()
            # Corrections change today's records; reopening must still resolve
            # the seventeenth trajectory's original frozen value and identity.
            with closing(Repository(database)) as repo:
                service = TrainingService(repo)
                expected = fixture["expected"]["strength"]["轨迹动作17"][-1]
                row = service.get_set(expected["set_uuid"])
                service.edit_set(row["set_uuid"], {"reps": 999}, base_revision=row["revision"])
                body = repo.one("SELECT payload_json FROM source_revision WHERE table_name='health_sample' AND record_id=1717")
                corrected = {**json.loads(body[0]), "normalized_value": 999, "raw_value": "999"}
                repo.conn.execute("UPDATE source_revision SET payload_json=? WHERE table_name='health_sample' AND record_id=1717",
                    (json.dumps(corrected),))
                repo.conn.commit()
            page.get_by_text("已保存的复盘", exact=True).click()
            page.get_by_role("button", name="打开这份复盘", exact=True).click()
            page.get_by_role("button", name="下载这份复盘", exact=True).wait_for(timeout=30000)
            settled(page)
            before = len(reads_file.read_text().splitlines())
            page.reload()
            page.get_by_text("已保存的复盘", exact=True).wait_for(timeout=30000)
            page.get_by_text("已保存的复盘", exact=True).click()
            page.get_by_role("button", name="打开这份复盘", exact=True).click()
            page.get_by_role("button", name="下载这份复盘", exact=True).wait_for(timeout=30000)
            settled(page)
            refreshed = [json.loads(line) for line in reads_file.read_text().splitlines()[before:]]
            assert not any(kind == "report-multi-period" for kind, size in refreshed), refreshed
            receipt["default_refresh_reads"] = refreshed
            page.get_by_text("全部轨迹", exact=True).click()
            settled(page)
            choose(page, "查看实际训练与身体趋势", "轨迹动作17")
            page.wait_for_function("expected=>document.querySelector('[data-hz-selected-series-id]')?.dataset.hzSelectedSeriesId===expected",
                arg=receipt["selected"][0]["series_id"], timeout=30000)
            point_click(page, 1)
            page.locator("[data-hz-selected-session-id]").wait_for(state="attached", timeout=30000)
            settled(page)
            visible = page.get_by_test_id("stMain").inner_text()
            assert "30 kg × 10 次" in visible and "30 kg × 999 次" not in visible
            choose(page, "轨迹类别", "身体")
            choose(page, "查看实际训练与身体趋势", "合成身体17")
            page.wait_for_function("expected=>document.querySelector('[data-hz-selected-series-id]')?.dataset.hzSelectedSeriesId===expected",
                arg=receipt["selected"][1]["series_id"], timeout=30000)
            point_click(page, 1)
            page.locator("[data-hz-body-point-record-refs]").wait_for(state="attached", timeout=30000)
            settled(page)
            visible = page.get_by_test_id("stMain").inner_text()
            assert "67.0 bpm" in visible and "999.0 bpm" not in visible
            with page.expect_download() as old_download:
                page.get_by_role("button", name="下载这份复盘", exact=True).click()
            assert Path(old_download.value.path()).read_bytes() == downloaded
            assert not receipt["errors"]
            receipt.update(report_id=identity, completed=True, correction_keeps_frozen_value=True)
        except Exception as error:
            receipt.update(completed=False, failure=str(error))
            page.screenshot(path=str(output / f"{period}-{width}-failure.png"), full_page=True)
            raise
        finally:
            (output / f"{period}-{width}-browser.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
            context.close()
    return receipt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--temp-root", type=Path, required=True)
    parser.add_argument("--browser-executable", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    args.temp_root.mkdir(parents=True, exist_ok=True)
    paths = [ROOT / "app.py", *sorted((ROOT / "src/healthzip").rglob("*.py")),
        ROOT / "src/healthzip/ui/strength_component/workbench.js"]
    before = {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"],
            **({"executable_path": str(args.browser_executable)} if args.browser_executable else {}))
        try:
            results = [run_case(browser, period, width, args.output.resolve(), args.temp_root.resolve())
                for period, width in (("week", 1440), ("month", 390))]
            (args.output / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))
        finally:
            browser.close()
    after = {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
    (args.output / "source-identity.json").write_text(json.dumps({"before": before, "after": after,
        "source_unchanged": before == after}, indent=2))
    assert before == after, "product code changed during browser acceptance"


if __name__ == "__main__":
    main()
