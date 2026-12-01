"""Generate, read and download ordinary reports through the isolated real app."""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import tempfile
import traceback
from contextlib import closing
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests/training"), str(ROOT / "tools")]
from product_repair_report_browser import hashes, settled  # noqa: E402
from strength_workbench_browser_check import isolated_app  # noqa: E402

from healthzip.db.repository import Repository  # noqa: E402
from healthzip.workflows.period_report import load_report  # noqa: E402
from healthzip.workflows.report_objects import audit_bundle  # noqa: E402
from tests.integration.test_report_prose_20261201 import original_sets  # noqa: E402


def run_case(browser, period, output, *, knowledge=None, temp_root=None):
    folder = Path(tempfile.mkdtemp(prefix="report-prose-" + period + "-", dir=temp_root))
    database = folder / ".local/healthzip.sqlite3"
    database.parent.mkdir()
    originals = original_sets(database, period=period)
    if knowledge:
        destination = folder / ".local/knowledge"
        destination.mkdir()
        for name in ("sources.sqlite3", "theories.sqlite3"):
            with sqlite3.connect(f"file:{knowledge / name}?mode=ro", uri=True) as source:
                with sqlite3.connect(destination / name) as target:
                    source.backup(target)
    wrapper = folder / "wrapper"
    wrapper.mkdir()
    (wrapper / "src").symlink_to(ROOT / "src", target_is_directory=True)
    (wrapper / ".streamlit").symlink_to(ROOT / ".streamlit", target_is_directory=True)
    (wrapper / "app.py").write_text("import runpy,importlib\nimport streamlit as st\nfrom datetime import datetime\n"
        "class FixedClock(datetime):\n @classmethod\n def now(cls,tz=None):\n"
        "  value=datetime.fromisoformat('2026-11-29T23:00:00+08:00')\n"
        "  return value.astimezone(tz) if tz else value.replace(tzinfo=None)\n"
        "for module in ('healthzip.analytics.workspaces','healthzip.analytics.workspace_summary'):\n"
        " importlib.import_module(module).datetime=FixedClock\n"
        f"st.session_state.setdefault('review_period',{'本周' if period == 'week' else '本月'!r})\n"
        f"runpy.run_path({str(ROOT / 'app.py')!r},run_name='__main__')\n")
    width = 390 if period == "week" else 1440
    receipt = {"period": period, "viewport": {"width": width, "height": 900}, "workspace": str(folder),
        "synthetic_only": True, "service8501": "untouched", "remote_models": 0, "errors": [], "checks": []}
    with isolated_app(wrapper, folder) as base:
        context = browser.new_context(viewport=receipt["viewport"], accept_downloads=True)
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
                report = load_report(repo, identity, include_details=True)
                signed_body = repo.one("SELECT markdown FROM joint_period_report WHERE report_id=?", (identity,))[0]
                audit = audit_bundle(repo, identity)
            internal = [report["version"], report["report_id"], report["content_signature"], report["freeze_request_id"],
                report["analysis_run_id"], report["current"]["algorithm_version"], report["multi_period"]["version"],
                report["multi_period"]["fact_id"], report["multi_period"]["focus_fact"]["fact_id"],
                *[item["series_id"] for item in report["multi_period"]["strength"]]]
            audit_text = json.dumps(audit, ensure_ascii=False)
            assert all(value in audit_text and value not in signed_body for value in internal)
            section = signed_body.split("## 力量训练怎样变化", 1)[1].split("## 身体状态怎样变化", 1)[0]
            assert len([line for line in section.splitlines() if line.startswith("### ")]) == 1
            assert section.count("| 原组位 |") == 1
            assert "只有第 1 组多了 1 次" in section
            expander = page.get_by_test_id("stExpander").filter(has=page.get_by_text("展开各原组位、实际 RIR、日期与比较依据", exact=True))
            expander.locator("summary").click()
            settled(page)
            rows = expander.get_by_role("row").all_text_contents()
            actual_rows = [row for row in rows if "原第 " in row]
            assert len(actual_rows) == 6
            assert expander.get_by_role("table").count() == 1
            assert "只有第 1 组多了 1 次" in expander.inner_text()
            for original in originals:
                row = next(row for row in actual_rows if f"原第 {original['position']} 组" in row and original["date"] in row)
                assert str(original["reps"]) in row
                assert (str(original["rir"]) if original["rir"] is not None else "未填") in row
                assert original["set_uuid"] in audit_text
            visible = page.get_by_test_id("stMain").inner_text()
            assert all(value not in visible for value in internal)
            assert not any(label in visible for label in ("冻结格式", "事实快照", "多期算法", "测试信息"))
            assert "30 kg" in visible and "未填" in visible and "RIR" in visible
            if knowledge:
                # A normal DOI contains long numbers. It remains a usable
                # citation when internal report identities leave ordinary prose.
                assert "https://doi.org/10.7717/peerj.14142" in signed_body
                assert "https://doi.org/10.1007/s40279-023-01937-7" in signed_body
                assert page.get_by_role("link", name="Progressive overload without progressing load?", exact=False).count() >= 1
                receipt["checks"].append("normal_doi_links_and_source_limitations_preserved")
            with page.expect_download() as downloaded:
                page.get_by_role("button", name="下载身体与力量联合报告", exact=True).click()
            data = Path(downloaded.value.path()).read_bytes()
            assert data == signed_body.encode() == report["markdown"].encode()
            assert all(value.encode() not in data for value in internal)
            (output / (period + "-ordinary.md")).write_bytes(data)
            (output / (period + "-visible.txt")).write_text(visible)
            page.screenshot(path=str(output / (period + "-original-groups.png")), full_page=True)
            receipt["checks"].extend(["normal_async_report_generation", "one_action_one_table_six_actual_original_sets",
                "only_first_position_plus_one_second_third_unchanged", "all_dates_rir_and_frozen_original_refs_retained",
                "visible_body_and_signed_body_and_actual_download_omit_internal_values", "audit_keeps_all_internal_values"])
            page.get_by_text("已保存的复盘", exact=True).click()
            page.get_by_role("button", name="打开这份复盘", exact=True).click()
            page.get_by_role("button", name="下载这份复盘", exact=True).wait_for(timeout=30000)
            with page.expect_download() as reopened:
                page.get_by_role("button", name="下载这份复盘", exact=True).click()
            assert Path(reopened.value.path()).read_bytes() == data
            receipt["checks"].append("history_reopen_keeps_download_bytes")
            receipt.update(report_id=identity, original_rows=originals, download_sha256=hashlib.sha256(data).hexdigest(),
                actual_table_rows=actual_rows, internal_values_checked=internal, complete=True)
            assert not receipt["errors"]
        except Exception:
            receipt.update(complete=False, failure=traceback.format_exc())
            page.screenshot(path=str(output / (period + "-failure.png")), full_page=True)
        finally:
            context.close()
            (output / (period + "-receipt.json")).write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    return receipt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--knowledge", type=Path)
    parser.add_argument("--temp-root", type=Path)
    parser.add_argument("--chromium")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    if args.temp_root:
        args.temp_root.mkdir(parents=True, exist_ok=True)
    source_before = hashes()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"], executable_path=args.chromium)
        cases = [run_case(browser, period, args.output, knowledge=args.knowledge, temp_root=args.temp_root) for period in ("week", "month")]
        browser.close()
    source_after = hashes()
    result = {"synthetic_only": True, "complete": all(case["complete"] for case in cases), "cases": cases,
        "source_before": source_before, "source_after": source_after, "source_unchanged": source_before == source_after}
    (args.output / "browser.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"complete": result["complete"], "cases": len(cases)}))
    if not result["complete"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
