"""Isolated Chromium checks for v3 month reading, originals and frozen exports.

Model configuration is removed before launching a randomly assigned loopback
Streamlit port. Only synthetic fixture databases are opened in these workspaces.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from contextlib import closing
from html import unescape
from pathlib import Path
from time import perf_counter
from urllib.parse import urlencode

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/training"))
from monthly_report_v3_acceptance import generate_case, source_tree_digest, write_json  # noqa: E402
from strength_workbench_browser_check import isolated_app  # noqa: E402

from healthzip.db.repository import Repository  # noqa: E402
from healthzip.workflows.period_report import load_report  # noqa: E402
from healthzip.workflows.report_objects import read_multi_period, read_muscle_judgment  # noqa: E402
from tests.monthly_report_v3_fixture import CUTOFF  # noqa: E402
from tests.muscle_judgment_fixture import CHEST  # noqa: E402

CHROMIUM = Path("/home/sn_maozhifang/.cache/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-linux-arm64/chrome-headless-shell")


def settled(page):
    page.wait_for_function("""()=>{
      const app=document.querySelector('[data-testid=stApp]');
      const main=document.querySelector('[data-testid=stMain]');
      return app?.dataset.testScriptState==='notRunning' && main && !main.querySelector('[data-stale=true]');
    }""", timeout=90000)
    assert page.get_by_test_id("stException").count() == 0


def copy_database(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as src:
        with closing(sqlite3.connect(target)) as dst:
            src.backup(dst)


def ledger(database):
    with closing(sqlite3.connect(database)) as db:
        counts = {}
        for table in ("joint_period_report", "analysis_run", "workflow_run", "report_content_object",
                      "strength_set", "training_event", "source_revision"):
            exists = db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone()
            counts[table] = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] if exists else 0
        counts["frozen_sha256"] = hashlib.sha256(repr(db.execute(
            "SELECT report_id,payload_json,markdown FROM joint_period_report ORDER BY report_id").fetchall()).encode()).hexdigest()
    return counts


def wrapper(folder, *, cutoff, period="month", allow_model=False):
    script = folder / "clock_app.py"
    guard = ("def deny_model_request(*args,**kwargs):\n"
             " model._monthly_v3_read_calls+=1\n"
             " raise RuntimeError('frozen_report_read_attempted_model_request')\n"
             "model._send=deny_model_request\n") if not allow_model else ""
    script.write_text("import runpy,importlib\nimport streamlit as st\nfrom datetime import datetime\n"
        "class FixedRequestClock(datetime):\n @classmethod\n def now(cls,tz=None):\n"
        f"  value=datetime.fromisoformat({cutoff!r})\n"
        "  return value.astimezone(tz) if tz else value.replace(tzinfo=None)\n"
        "for name in ('healthzip.analytics.workspace_summary','healthzip.analytics.workspaces'):\n"
        " importlib.import_module(name).datetime=FixedRequestClock\n"
        "model=importlib.import_module('healthzip.ai.muscle_judgment')\n"
        "model._monthly_v3_read_calls=getattr(model,'_monthly_v3_read_calls',0)\n"
        + guard +
        f"st.session_state.setdefault('review_period',{'本月' if period == 'month' else '本周'!r})\n"
        f"runpy.run_path({str(ROOT / 'app.py')!r},run_name='__main__')\n"
        "st.markdown(f'<span hidden data-hz-review-model-calls=\"{model._monthly_v3_read_calls}\"></span>',unsafe_allow_html=True)\n",
        encoding="utf-8")
    return script


def browser_launch(playwright):
    options = {"headless": True, "args": ["--no-sandbox"]}
    if CHROMIUM.exists():
        options["executable_path"] = str(CHROMIUM)
    return playwright.chromium.launch(**options)


def connect_page(browser, base, *, width=1440):
    context = browser.new_context(viewport={"width": width, "height": 844 if width == 390 else 1000},
                                  accept_downloads=True)
    context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
    page = context.new_page()
    page.set_default_timeout(30000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    return context, page, errors


def saved_summary(database, identity):
    with closing(Repository(database)) as repo:
        report = load_report(repo, identity)
        multi = read_multi_period(repo, report, fields=("observation_summary", "raw_training_records"))
    return report, multi["observation_summary"], multi.get("raw_training_records", [])


def check_reading(page, database, identity):
    expect(page.locator(f'[data-hz-report-id="{identity}"]')).to_have_count(1, timeout=90000)
    page.locator("[data-hz-monthly-first-finding]").wait_for()
    settled(page)
    report, summary, raw = saved_summary(database, identity)
    first = page.locator("[data-hz-monthly-first-finding]").inner_text()
    assert first == summary["targets"][0]["findings"][0]
    assert first in report["markdown"]
    text = page.get_by_test_id("stMain").inner_text()
    assert all(line in text for target in summary["targets"] for line in target["findings"])
    assert all(line in text for line in summary["body"])
    assert page.get_by_role("heading", name="下一步", exact=True).count() == 1
    assert page.locator("[data-hz-review-model-calls]").get_attribute("data-hz-review-model-calls") == "0"
    return report, summary, raw


def _plain_markdown(value):
    value = re.sub(r"!?\[([^\]]+)\]\([^)]*\)", r"\1", value)
    value = re.sub(r"<[^>]+>", "", value)
    return re.sub(r"\s+", "", unescape(value).replace("**", "").replace("`", "").replace(r"\|", "|"))


def check_full_evidence(page, database, report, target):
    """Read the entire existing appendix explicitly, including every table row."""
    panel = page.get_by_text("完整证据与计算口径", exact=True).locator("xpath=ancestor::details[1]")
    assert panel.locator("h1,h2,h3,h4,h5,h6,table,pre").count() == 0
    before = ledger(database)
    model_calls = page.locator("[data-hz-review-model-calls]").get_attribute("data-hz-review-model-calls")
    panel.locator("summary").click()
    assert panel.locator("h1,h2,h3,h4,h5,h6,table,pre").count() == 0
    started = perf_counter()
    panel.get_by_role("button", name="查看完整证据与计算口径", exact=True).click()
    content = report["markdown"].partition("<summary>完整证据、逐组记录与计算口径</summary>")[2]
    expected = content.removesuffix("</details>") if content else report["markdown"]
    headings, tables, prose = [], [], []
    in_code = False
    table_columns = 0
    for line in expected.splitlines():
        if line.startswith("```"):
            in_code = not in_code
            table_columns = 0
            continue
        if in_code or not line.strip() or line.lstrip().startswith("<"):
            table_columns = 0
            continue
        if heading := re.match(r"^#{1,6}\s+(.+)$", line):
            table_columns = 0
            headings.append(_plain_markdown(heading[1]))
        elif line.startswith("|"):
            if not re.fullmatch(r"[|:\s-]+", line):
                cells = [_plain_markdown(cell) for cell in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
                table_columns = table_columns or len(cells)
                tables.append((cells + [""] * table_columns)[:table_columns])
        else:
            # GFM treats a non-block line directly after a table as its next
            # row, padding absent cells, until a blank line ends the table.
            if table_columns and not re.match(r"^\s*(?:[-*+]\s|>|\d+[.)]\s)", line):
                cells = [_plain_markdown(cell) for cell in re.split(r"(?<!\\)\|", line)]
                tables.append((cells + [""] * table_columns)[:table_columns])
            else:
                table_columns = 0
            prose.append(_plain_markdown(re.sub(r"^\s*[-*+]\s+", "", line)))
    expect(panel.locator("h1,h2,h3,h4,h5,h6")).to_have_count(len(headings), timeout=90000)
    settled(page)
    actual_headings = panel.locator("h1,h2,h3,h4,h5,h6").all_text_contents()
    assert list(map(_plain_markdown, actual_headings)) == headings, {"actual_headings": actual_headings, "expected": headings}
    actual_tables = panel.locator("tr").evaluate_all("es=>es.map(e=>[...e.querySelectorAll('th,td')].map(c=>c.textContent))")
    rendered_tables = [[_plain_markdown(cell) for cell in row] for row in actual_tables]
    if rendered_tables != tables:
        target.with_suffix(".table-diff.json").write_text(json.dumps({"actual": rendered_tables, "expected": tables},
            ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        raise AssertionError(f"Frozen appendix table mismatch: {len(rendered_tables)} rendered versus {len(tables)} expected rows")
    actual_text = _plain_markdown(panel.inner_text())
    assert all(line in actual_text for line in prose), [line for line in prose if line not in actual_text]
    elapsed = perf_counter() - started
    assert ledger(database) == before
    assert page.locator("[data-hz-review-model-calls]").get_attribute("data-hz-review-model-calls") == model_calls == "0"
    downloaded = download_report(page, report["markdown"], target)
    return {"explicit_read_seconds": elapsed, "default_appendix_not_rendered": True,
            "headings_checked": len(headings), "table_rows_checked": len(tables), "prose_lines_checked": len(prose),
            "read_only_ledger_unchanged": True, "new_model_calls": 0, "download_after_read": downloaded}


def first_screen(page):
    page.get_by_test_id("stMain").evaluate("e=>e.scrollTo(0,0)")
    page.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
    finding = page.locator("[data-hz-monthly-first-finding]")
    box = finding.bounding_box()
    size = page.evaluate("()=>({width:innerWidth,height:innerHeight,document:document.documentElement.scrollWidth,body:document.body.scrollWidth,main:document.querySelector('[data-testid=stMain]').scrollWidth})")
    return {"dimensions": size, "first_finding_box": box,
            "no_horizontal_overflow": max(size[key] for key in ("document", "body", "main")) <= size["width"] + 2,
            "complete_first_finding_in_viewport": bool(box and box["y"] >= 0 and box["y"] + box["height"] <= size["height"])}


def download_report(page, expected, target):
    button = page.get_by_role("button", name=re.compile(r"^下载(这份复盘|身体与力量联合报告)$"))
    started = perf_counter()
    with page.expect_download() as event:
        button.click()
    event.value.save_as(target)
    elapsed = perf_counter() - started
    raw = target.read_bytes()
    assert raw == expected.encode()
    return {"seconds": elapsed, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), "frozen_exact": True}


def check_originals(page, summary, raw):
    page.get_by_role("button", name="核对关注动作的冻结原组", exact=True).click()
    settled(page)
    results = []
    for index, action in enumerate(summary["actions"]):
        baseline = action["baseline"]
        if index:
            chooser = page.get_by_role("combobox", name="关注动作原组", exact=True)
            chooser.click()
            page.get_by_role("option", name=action["exercise"] + " · " + baseline["date"], exact=True).click()
            settled(page)
        expect(page.locator(f'[data-hz-selected-set-id="{baseline["id"]}"]')).to_have_count(1)
        expect(page.get_by_text(f"原组修订 {baseline['revision']} · {baseline['id']}", exact=True)).to_be_visible()
        frozen = [row for row in raw if row.get("set_uuid") == baseline["id"] and row.get("revision") == baseline["revision"]]
        assert len(frozen) == 1
        results.append({"exercise_id": action["exercise_id"], "original_id": baseline["id"],
                        "revision": baseline["revision"], "date": baseline["date"], "frozen_match": True})
    return results


def check_trajectory(page, database, identity):
    from healthzip.analytics.display_format import display_value
    from healthzip.workflows.report_catalog import trajectory_detail, trajectory_page

    with closing(Repository(database)) as repo:
        tracks = trajectory_page(repo, identity, kind="strength")["items"]
        assert tracks
        selected = tracks[0]
        detail = trajectory_detail(repo, identity, selected["series_id"])
    page.get_by_role("radio", name="完整轨迹", exact=True).locator("xpath=ancestor::label[1]").click()
    page.get_by_role("button", name=selected["label"], exact=True).click()
    expect(page.locator(f'[data-hz-report-series-id="{selected["series_id"]}"]')).to_have_count(1)
    settled(page)
    points = [point for point in detail["points"] if point.get("date") and point.get("value") is not None]
    expected = {"x": [point["date"] for point in points],
                "y": [display_value(point["value"], detail["series"].get("unit"), detail["series"].get("metric")) for point in points]}
    page.locator(".js-plotly-plot").wait_for()
    actual = page.locator(".js-plotly-plot").evaluate("e=>({x:Array.from(e.data[0].x),y:Array.from(e.data[0].y)})")
    assert actual == expected
    references = page.locator("[data-hz-report-record-ref]")
    assert references.count() == len(detail["items"])
    expected_refs = {item["record_ref"] for item in detail["items"]}
    actual_refs = set(references.evaluate_all("es=>es.map(e=>e.dataset.hzReportRecordRef)"))
    assert actual_refs == expected_refs
    return {"series_id": selected["series_id"], "plot_matches_frozen": True,
            "original_refs": sorted(actual_refs), "record_count": references.count()}


def check_model_reading(page, database, identity):
    from healthzip.ui.muscle_judgment import _visible_record
    from healthzip.workflows.muscle_judgment_reading import step_reading

    with closing(Repository(database)) as repo:
        report = load_report(repo, identity)
        judgment = read_muscle_judgment(repo, report, CHEST)
    assert judgment["status"] == "completed", "Only a released real-model result can satisfy model-page verification"
    page.get_by_text("综合解释与依据", exact=True).click()
    expect(page.get_by_role("heading", name="部位表现研判", exact=True)).to_be_visible()
    settled(page)
    text = page.get_by_test_id("stMain").inner_text()
    assert judgment["summary"]["text"] in text
    body = judgment.get("body_explanation")
    assert body and body["text"] in text
    step = step_reading(judgment["next_step"])
    assert step["exercise"] in text and step["condition"] in text
    page.get_by_role("button", name="读取研判依据", exact=True).click()
    settled(page)
    baseline = step.get("baseline_record_ref")
    baseline_result = None
    if baseline is not None:
        original = judgment["personal_refs"][baseline]
        label = _visible_record(original)
        expect(page.get_by_text(label, exact=True).first).to_be_visible()
        baseline_result = {"ref": baseline, "id": original["id"], "date": original["date"],
                           "revision": original.get("revision"), "visible_label": label}
    return {"status": judgment["status"], "body_text": body["text"], "summary_text": judgment["summary"]["text"],
            "action_exercise": step["exercise"], "action_condition": step["condition"],
            "baseline": baseline_result, "read_only_frozen_model": True}


def functional(args):
    result = {"synthetic_only": True, "model_calls": 0, "source_tree_sha256": source_tree_digest(), "views": []}
    if args.existing_root:
        source_manifest = json.loads((args.existing_root / "manifest.json").read_text())
        assert source_manifest["synthetic_only"]
        result["source_run_mode"] = source_manifest["mode"]
    with sync_playwright() as playwright:
        browser = browser_launch(playwright)
        result["chromium_version"] = browser.version
        for case in args.cases:
            case_folder = args.output / case
            if args.existing_root:
                source = args.existing_root / f"{case}-1"
                receipt = json.loads((source / "receipt.json").read_text())
                assert receipt["synthetic_only"] and receipt["model_released"]
                case_folder.mkdir()
                write_json(case_folder / "source-receipt.json", receipt)
            else:
                receipt = generate_case(case_folder, case, 1, None, None)
                source = case_folder
            work = case_folder / "workspace"
            work.mkdir()
            database = work / ".local/healthzip.sqlite3"
            copy_database(source / "synthetic.sqlite3", database)
            if args.existing_root and (source / "knowledge").is_dir():
                knowledge = work / ".local/knowledge"
                knowledge.mkdir()
                for filename in ("sources.sqlite3", "theories.sqlite3"):
                    copy_database(source / "knowledge" / filename, knowledge / filename)
                if (source / "knowledge/blobs").exists():
                    shutil.copytree(source / "knowledge/blobs", knowledge / "blobs")
            script = wrapper(work, cutoff=CUTOFF)
            with isolated_app(ROOT, work, script=script) as base:
                for width in (1440, 390):
                    context, page, errors = connect_page(browser, base, width=width)
                    identity = receipt["report_id"]
                    before = ledger(database)
                    page.goto(base + "/?" + urlencode({"workspace": "review", "report": identity}))
                    report, summary, raw = check_reading(page, database, identity)
                    view = {"case": case, "report_id": identity, "width": width, "first_screen": first_screen(page)}
                    prefix = case_folder / str(width)
                    page.screenshot(path=str(prefix) + "-first-screen.png")
                    (case_folder / f"{width}-page.txt").write_text(page.get_by_test_id("stMain").inner_text(), encoding="utf-8")
                    view["download"] = download_report(page, report["markdown"], case_folder / f"{width}-download.md")
                    view["originals"] = check_originals(page, summary, raw)
                    page.screenshot(path=str(prefix) + "-original.png")
                    table = page.get_by_text("关键记录与实际 RIR", exact=True)
                    table.click()
                    read_table = page.get_by_role("button", name="读取关键记录", exact=True)
                    if read_table.count():
                        read_table.click()
                    expect(page.get_by_test_id("stDataFrame")).to_have_count(1)
                    view["key_table_rows_expected"] = len(summary["records"])
                    page.screenshot(path=str(prefix) + "-key-records.png")
                    if args.existing_root:
                        view["model_reading"] = check_model_reading(page, database, identity)
                        page.get_by_role("heading", name="部位表现研判", exact=True).scroll_into_view_if_needed()
                        page.screenshot(path=str(prefix) + "-model-explanation.png")
                    view["full_evidence"] = check_full_evidence(
                        page, database, report, case_folder / f"{width}-evidence-download.md")
                    view["full_trajectory"] = check_trajectory(page, database, identity)
                    page.screenshot(path=str(prefix) + "-trajectory.png")
                    view["read_only_ledger_before"] = before
                    view["read_only_ledger_after"] = ledger(database)
                    assert view["read_only_ledger_before"] == view["read_only_ledger_after"]
                    view["console_errors"] = errors
                    result["views"].append(view)
                    write_json(args.output / "browser.json", result)
                    context.close()
                if case == "M01" and not args.existing_root:
                    context, page, errors = connect_page(browser, base)
                    page.goto(base + "/?workspace=review&report_mode=month&report_month=2026-11")
                    generate = page.get_by_role("button", name="生成 2026-11 月报", exact=True)
                    generate.wait_for(timeout=90000)
                    settled(page)
                    chooser = page.get_by_role("combobox", name="本次建议参考的计划会话", exact=True)
                    chooser.click()
                    page.get_by_role("option", name="v3 已选择的下一次计划 · 2026-11-30", exact=True).click()
                    settled(page)
                    started = perf_counter()
                    generate.click()
                    try:
                        page.locator("[data-hz-report-id]").wait_for(state="attached", timeout=30000)
                    except Exception:
                        page.screenshot(path=str(case_folder / "ui-generation-failure.png"))
                        (case_folder / "ui-generation-failure.txt").write_text(page.get_by_test_id("stMain").inner_text(), encoding="utf-8")
                        raise
                    identity = page.locator("[data-hz-report-id]").get_attribute("data-hz-report-id")
                    report, summary, _ = check_reading(page, database, identity)
                    assert report["report_month"] == "2026-11"
                    assert summary["actions"] and all(action.get("plan") for action in summary["actions"])
                    result["ui_generation"] = {"case": case, "report_id": identity,
                        "seconds": perf_counter() - started, "report_month": report["report_month"],
                        "selected_plan_used": True, "console_errors": errors,
                        "download": download_report(page, report["markdown"], case_folder / "ui-generated-download.md")}
                    page.get_by_test_id("stMain").evaluate("e=>e.scrollTo(0,0)")
                    page.screenshot(path=str(case_folder / "ui-generated-first-screen.png"))
                    write_json(args.output / "browser.json", result)
                    context.close()
            shutil.copyfile(work / "synthetic-streamlit.log", case_folder / "streamlit.log")
        browser.close()
    result["all_layout_pass"] = all(row["first_screen"]["no_horizontal_overflow"] and row["first_screen"]["complete_first_finding_in_viewport"]
                                    for row in result["views"])
    result["all_views_pass"] = result["all_layout_pass"] and not any(row["console_errors"] for row in result["views"])
    write_json(args.output / "browser.json", result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cases", nargs="+", default=["M01", "M04", "M06", "M07", "M08"])
    parser.add_argument("--existing-root", type=Path,
                        help="Read released synthetic model reports from an existing run; never generate another model result")
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=False)
    task_tmp = args.output / "temporary-browser-files"
    task_tmp.mkdir()
    os.environ["TMPDIR"] = os.environ["SQLITE_TMPDIR"] = str(task_tmp)
    tempfile.tempdir = str(task_tmp)
    for name in tuple(os.environ):
        if name.startswith("HEALTHZIP_AI_"):
            os.environ.pop(name)
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    libraries = "/tmp/healthzip-browser-libs/extracted/usr/lib/aarch64-linux-gnu"
    if Path(libraries).exists():
        os.environ["LD_LIBRARY_PATH"] = libraries
    functional(args)


if __name__ == "__main__":
    main()
