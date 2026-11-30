"""Normal report/training entrances with synthetic sleep and work-set records."""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests/training"), str(ROOT / "tools")]
from product_redesign_training_browser import RedesignCheck  # noqa: E402
from product_repair_report_browser import choose, settled  # noqa: E402
from strength_workbench_browser_check import isolated_app  # noqa: E402

from healthzip.db.repository import Repository  # noqa: E402
from healthzip.training.service import TrainingService  # noqa: E402
from healthzip.workflows.period_report import load_report  # noqa: E402
from tests.integration.test_current_training_acceptance import body  # noqa: E402
from tests.sleep_strength_fixture import make_sleep_strength  # noqa: E402


def hashes():
    paths = [ROOT / "app.py", *sorted((ROOT / "src/healthzip").rglob("*.py")),
             ROOT / "src/healthzip/ui/strength_component/workbench.js"]
    return {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


def run_case(browser, period, output, knowledge_root=None, temp_root=None):
    folder = Path(tempfile.mkdtemp(prefix="sleep-strength-product-" + period + "-", dir=temp_root))
    database = folder / ".local/healthzip.sqlite3"
    database.parent.mkdir()
    fields = make_sleep_strength(database)
    if knowledge_root:
        destination = folder / ".local/knowledge"
        destination.mkdir()
        for name in ("sources.sqlite3", "theories.sqlite3"):
            with sqlite3.connect(f"file:{knowledge_root / name}?mode=ro", uri=True) as source:
                with sqlite3.connect(destination / name) as target:
                    source.backup(target)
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
    receipt = {"period": period, "synthetic_only": True, "checks": [], "errors": [], "source_before": hashes()}
    with isolated_app(wrapper, folder) as base:
        context = browser.new_context(viewport={"width": 390, "height": 844}, accept_downloads=True)
        context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
        page = context.new_page()
        page.on("pageerror", lambda error: receipt["errors"].append(str(error)))
        try:
            page.goto(base + "/?workspace=review")
            page.get_by_role("button", name="生成当前周期复盘", exact=True).wait_for(timeout=90000)
            page.get_by_role("button", name="生成当前周期复盘", exact=True).click()
            page.locator("[data-hz-report-id]").wait_for(state="attached", timeout=180000)
            settled(page)
            report_id = page.locator("[data-hz-report-id]").get_attribute("data-hz-report-id")
            with closing(Repository(database)) as repo:
                report = load_report(repo, report_id, include_details=True)
            group = report["multi_period"]["sleep_strength"]["value"]["groups"][0]
            assert (group["paired_session_count"], group["distinct_sleep_nights"], group["median_difference"]) == (6, 6, -1)
            sentence = page.get_by_role("button", name=group["summary"], exact=True)
            sentence.scroll_into_view_if_needed()
            sentence.click()
            settled(page)
            choose(page, "这条观察中的实际训练与睡眠", "2026-11-17")
            page.wait_for_function("expected=>document.querySelector('[data-hz-selected-session-id]')?.dataset.hzSelectedSessionId===expected",
                                   arg=str(fields["sessions"][4]))
            selected = page.locator("[data-hz-selected-session-id]")
            assert selected.get_attribute("data-hz-selected-session-id") == str(fields["sessions"][4])
            assert "355 min" in page.get_by_test_id("stMain").inner_text()
            page.get_by_text("2026-11-17 · 这场训练的全部 1 组（报告生成时的记录）", exact=True).scroll_into_view_if_needed()
            page.screenshot(path=str(output / (period + "-selected-training-and-sleep.png")))
            evidence = report.get("sleep_strength_evidence", {}).get("sleep_strength", {})
            if knowledge_root:
                assert evidence.get("source_claim_refs"), evidence
                page.get_by_text("配对、排除、反例和科学依据核对", exact=True).click()
                settled(page)
                receipt["science_source_claim_refs"] = evidence["source_claim_refs"]
                receipt["checks"].append("normal_sentence_evidence_expansion_has_reviewed_sources")
            page.screenshot(path=str(output / (period + "-sentence-originals.png")))
            with page.expect_download() as download:
                page.get_by_role("button", name="下载身体与力量联合报告", exact=True).click()
            downloaded = Path(download.value.path()).read_bytes()
            assert downloaded == report["markdown"].encode()
            (output / (period + ".md")).write_bytes(downloaded)
            with closing(Repository(database)) as repo:
                svc = TrainingService(repo)
                row = svc.get_set(fields["sets"][4])
                svc.edit_set(row["set_uuid"], {"reps": 999}, base_revision=row["revision"])
            page.get_by_text("已保存的复盘", exact=True).click()
            page.get_by_role("button", name="打开这份复盘", exact=True).click()
            page.get_by_role("button", name="下载这份复盘", exact=True).wait_for(timeout=30000)
            with page.expect_download() as reopened:
                page.get_by_role("button", name="下载这份复盘", exact=True).click()
            assert Path(reopened.value.path()).read_bytes() == downloaded
            page.get_by_role("button", name=group["summary"], exact=True).click()
            settled(page)
            choose(page, "这条观察中的实际训练与睡眠", "2026-11-17")
            page.wait_for_function("expected=>document.querySelector('[data-hz-selected-session-id]')?.dataset.hzSelectedSessionId===expected",
                                   arg=str(fields["sessions"][4]))
            assert "30 kg × 10 次" in page.get_by_test_id("stMain").inner_text()
            assert "30 kg × 999 次" not in page.get_by_test_id("stMain").inner_text()
            receipt.update(report_id=report_id, paired_sessions=6, distinct_nights=6, median_difference=-1,
                download_sha256=hashlib.sha256(downloaded).hexdigest())
            receipt["checks"].extend(["ordinary_async_generation", "sentence_opens_original_sets_and_sleep",
                "same_frozen_download", "later_correction_keeps_original_reading_and_download"])
            if period == "month":
                with closing(Repository(database)) as repo:
                    body(repo)
                    svc = TrainingService(repo)
                    row = svc.get_set(fields["sets"][4])
                    svc.edit_set(row["set_uuid"], {"reps": 10}, base_revision=row["revision"])
                page.goto(base + "/?workspace=strength")
                check = RedesignCheck(page, database, output)
                check.wait(lambda: check.testid("strength-home").is_visible(), timeout=60000)
                check.click("open-start")
                check.choose("上斜", "psa.ex.smith_incline_press")
                instance = check.active()["exercises"][0]
                check.click("history", instance["id"])
                assert "30 kg × 10 次" in check.frame.locator(".history-card").inner_text()
                assert check.frame.locator(".previous-history-card").first.get_attribute("data-session-id") == str(fields["sessions"][4])
                check.page.screenshot(path=str(output / "training-two-histories.png"))
                check.click("history-back")
                check.click("advice", instance["id"])
                check.wait(lambda: check.testid("advice-body-records").is_visible(), timeout=90000)
                assert "420 min" in check.testid("advice-body-records").inner_text()
                assert "首组开始前建议" in check.testid("advice-issuance").inner_text()
                assert "记录或依据已更新" not in check.frame.locator("#app").inner_text()
                check.page.screenshot(path=str(output / "training-issued-body.png"))
                receipt["checks"].extend(["ordinary_action_latest_and_previous_conditions", "issued_body_facts_in_component",
                    "own_retrieval_audit_does_not_mark_fresh_advice_stale"])
            assert not receipt["errors"], receipt["errors"]
            receipt["completed"] = True
        except Exception as exc:
            receipt.update(completed=False, failure=str(exc))
            page.screenshot(path=str(output / (period + "-failure.png")), full_page=True)
            raise
        finally:
            receipt["source_after"] = hashes()
            (output / (period + "-browser.json")).write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
            (output / (period + "-streamlit.log")).write_bytes((folder / "synthetic-streamlit.log").read_bytes())
            context.close()
    return receipt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--browser-executable", type=Path)
    parser.add_argument("--knowledge-root", type=Path)
    parser.add_argument("--temp-root", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    if args.temp_root:
        args.temp_root.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"],
            **({"executable_path": str(args.browser_executable)} if args.browser_executable else {}))
        try:
            results = [run_case(browser, period, args.output.resolve(), args.knowledge_root.resolve() if args.knowledge_root else None,
                                args.temp_root.resolve() if args.temp_root else None)
                       for period in ("week", "month")]
            (args.output / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))
        finally:
            browser.close()


if __name__ == "__main__":
    main()
