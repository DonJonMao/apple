"""Normal signed same-name instance advice and ordinary bodyweight reports."""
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
from pytest import MonkeyPatch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests/training"), str(ROOT / "tools")]
from product_redesign_training_browser import RedesignCheck  # noqa: E402
from product_repair_report_browser import settled  # noqa: E402
from strength_workbench_browser_check import isolated_app  # noqa: E402

from healthzip.db.repository import Repository  # noqa: E402
from healthzip.workflows.period_report import load_report  # noqa: E402
from tests.integration.test_current_training_flow import fixture  # noqa: E402
from tests.integration.test_final_bodyweight_report import bodyweight_records  # noqa: E402


def source_identity():
    files = [ROOT / "app.py", *sorted((ROOT / "src/healthzip").rglob("*.py")),
        ROOT / "src/healthzip/ui/strength_component/workbench.js"]
    manifest = {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
    return hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()


def app_wrapper(folder, *, period=None):
    wrapper = folder / "wrapper"
    wrapper.mkdir()
    (wrapper / "src").symlink_to(ROOT / "src", target_is_directory=True)
    (wrapper / ".streamlit").symlink_to(ROOT / ".streamlit", target_is_directory=True)
    source = "import runpy,importlib\nimport streamlit as st\nfrom datetime import datetime\n"
    if period:
        source += ("class FixedClock(datetime):\n @classmethod\n def now(cls,tz=None):\n"
            "  value=datetime.fromisoformat('2026-11-29T23:00:00+08:00')\n"
            "  return value.astimezone(tz) if tz else value.replace(tzinfo=None)\n"
            "for name in ('healthzip.analytics.workspaces','healthzip.analytics.workspace_summary'):\n"
            " importlib.import_module(name).datetime=FixedClock\n")
        source += f"st.session_state.setdefault('review_period',{'本周' if period == 'week' else '本月'!r})\n"
    source += f"runpy.run_path({str(ROOT / 'app.py')!r},run_name='__main__')\n"
    (wrapper / "app.py").write_text(source)
    return wrapper


def signed_advice(database, instance_id):
    with closing(Repository(database)) as repo:
        return json.loads(repo.one("SELECT payload_json FROM current_training_advice WHERE session_exercise_id=? ORDER BY created_at DESC LIMIT 1", (instance_id,))[0])


def instance_case(browser, output, temporary):
    folder = Path(tempfile.mkdtemp(prefix="same-name-instances-", dir=temporary))
    database = folder / "synthetic.sqlite3"
    with MonkeyPatch.context() as patch:
        repo, _, a, first, _ = fixture(folder, patch)
        original_database = Path(repo.path)
        repo.close()
    # The default normal app path is the same synthetic workspace database.
    target = folder / ".local/healthzip.sqlite3"
    target.parent.mkdir(exist_ok=True)
    if target != original_database:
        target.symlink_to(original_database)
    database = target
    receipt = {"synthetic_only": True, "selected_instance": None}
    with isolated_app(app_wrapper(folder), folder) as base:
        context = browser.new_context(viewport={"width": 390, "height": 844})
        context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
        page = context.new_page()
        check = RedesignCheck(page, database, output)
        try:
            page.goto(base + "/?workspace=strength")
            check.wait(lambda: check.testid("strength-home").is_visible(), timeout=90000)
            check.click("open-session", str(a["session_id"]))
            check.wait(lambda: check.testid("training-workbench").is_visible())
            check.fill_row(first["set_uuid"], load="30", quantity="11", rir="2")
            check.complete_row(first["set_uuid"])
            check.choose("上斜", a["catalog_id"])
            b = check.active()["exercises"][-1]
            assert b["id"] != a["id"] and b["catalog_id"] == a["catalog_id"]
            assert b["condition"]["equipment_instance_id"] == a["condition"]["equipment_instance_id"]
            target_set = b["sets"][0]["set_uuid"]
            check.click("advice", b["id"])
            check.wait(lambda: check.testid("advice-instance-scope").is_visible(), timeout=90000)
            selected = signed_advice(database, b["id"])
            marker = check.testid("advice-instance-scope")
            assert marker.get_attribute("data-selected-instance-id") == b["id"]
            assert marker.get_attribute("data-selected-record-ids") == ""
            assert marker.get_attribute("data-session-record-ids") == first["set_uuid"]
            assert marker.get_attribute("data-restriction-record-ids") == first["set_uuid"]
            assert selected["issuance_started_record_ids"] == []
            assert selected["observation_scope"]["selected_instance_id"] == b["id"]
            assert selected["observation_scope"]["same_action_restriction_record_ids"] == [first["set_uuid"]]
            before_visible = check.frame.locator("#app").inner_text()
            assert "当前这次" in before_visible and "首组尚未开始" in before_visible
            page.screenshot(path=str(output / "same-name-b-before.png"))
            check.click("history-back")
            check.fill_row(target_set, load="30", quantity="10", rir="2")
            check.complete_row(target_set)
            check.click("add-set", b["id"])
            check.click("advice", b["id"])
            check.wait(lambda: check.testid("advice-instance-scope").get_attribute("data-selected-record-ids") == target_set, timeout=90000)
            updated = signed_advice(database, b["id"])
            assert updated["issuance_started_record_ids"] == [target_set]
            assert {r["set_uuid"] for r in updated["selected_instance_observations"]} == {target_set}
            assert set(updated["issuance_session_started_record_ids"]) == {first["set_uuid"], target_set}
            after_visible = check.frame.locator("#app").inner_text()
            assert "当前这次动作已开始 1 组；本场训练已开始 2 组" in after_visible
            with closing(Repository(database)) as repo:
                frozen = json.loads(repo.one("SELECT payload_json FROM current_training_advice WHERE advice_id=?", (selected["advice_id"],))[0])
            assert frozen == selected
            page.screenshot(path=str(output / "same-name-b-after.png"))
            receipt.update(complete=True, selected_instance=b["id"], first_instance=a["id"],
                first_set=first["set_uuid"], selected_set=target_set, before_signed=selected, after_signed=updated,
                before_visible=before_visible, after_visible=after_visible, old_signed_unchanged=True,
                actual_ui_identity={"selected_instance": b["id"], "before_selected_refs": [], "before_session_refs": [first["set_uuid"]],
                    "after_selected_refs": [target_set], "after_session_refs": updated["issuance_session_started_record_ids"]})
        except BaseException:
            receipt.update(complete=False, failure=traceback.format_exc())
            page.screenshot(path=str(output / "same-name-failure.png"), full_page=True)
        finally:
            context.close()
    (output / "instance-receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    return receipt


def bodyweight_case(browser, period, output, temporary):
    folder = Path(tempfile.mkdtemp(prefix="bodyweight-" + period + "-", dir=temporary))
    database = folder / ".local/healthzip.sqlite3"
    database.parent.mkdir()
    originals = bodyweight_records(database, period=period)
    receipt = {"period": period, "synthetic_only": True}
    with isolated_app(app_wrapper(folder, period=period), folder) as base:
        context = browser.new_context(viewport={"width": 390 if period == "week" else 1440, "height": 900}, accept_downloads=True)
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
            section = report["markdown"].split("## 力量训练怎样变化", 1)[1].split("## 身体状态怎样变化", 1)[0]
            assert section.count("| 原组位 |") == 1 and "只有第 1 组多了 1 次" in section
            assert "徒手／无外加负荷" in section and "0 kg" not in section and "负荷口径未确认" not in section
            expander = page.get_by_test_id("stExpander").filter(has=page.get_by_text("展开各原组位、实际 RIR、日期与比较依据", exact=True))
            expander.locator("summary").click()
            settled(page)
            rows = [r for r in expander.get_by_role("row").all_text_contents() if "原第 " in r]
            assert len(rows) == 6 and expander.get_by_role("table").count() == 1
            assert all("徒手／无外加负荷" in row for row in rows)
            assert "只有第 1 组多了 1 次" in expander.inner_text()
            for original in originals:
                row, = [r for r in rows if f"原第 {original['position']} 组" in r and original["date"] in r]
                assert str(original["reps"]) in row
                assert str(original["rir"]) in row if original["rir"] is not None else "未填" in row
            page.locator(".js-plotly-plot .scatterlayer .points path.point").nth(1).click(force=True)
            page.locator("[data-hz-selected-session-id]").wait_for(state="attached", timeout=30000)
            settled(page)
            original_refs = page.locator("[data-hz-selected-session-id]").get_attribute("data-hz-selected-set-ids").split(",")
            assert set(original_refs) == {row["set_uuid"] for row in originals[3:]}
            assert "徒手／无外加负荷 × 10 次" in page.get_by_test_id("stMain").inner_text()
            with page.expect_download() as download:
                page.get_by_role("button", name="下载身体与力量联合报告", exact=True).click()
            data = Path(download.value.path()).read_bytes()
            assert data == report["markdown"].encode()
            (output / (period + "-bodyweight.md")).write_bytes(data)
            page.screenshot(path=str(output / (period + "-bodyweight.png")), full_page=True)
            receipt.update(complete=True, report_id=identity, originals=originals, actual_rows=rows,
                selected_frozen_set_refs=original_refs, download_sha256=hashlib.sha256(data).hexdigest(), download_equals_frozen=True)
        except BaseException:
            receipt.update(complete=False, failure=traceback.format_exc())
            page.screenshot(path=str(output / (period + "-bodyweight-failure.png")), full_page=True)
        finally:
            context.close()
    (output / (period + "-bodyweight-receipt.json")).write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    return receipt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--temp-root", type=Path, required=True)
    parser.add_argument("--browser-executable", required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    args.temp_root.mkdir(parents=True, exist_ok=True)
    source_before = source_identity()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"], executable_path=args.browser_executable)
        try:
            cases = [instance_case(browser, args.output, args.temp_root),
                *[bodyweight_case(browser, period, args.output, args.temp_root) for period in ("week", "month")]]
        finally:
            browser.close()
    source_after = source_identity()
    result = {"synthetic_only": True, "complete": all(case["complete"] for case in cases) and source_before == source_after,
        "cases": cases, "source_before": source_before, "source_after": source_after, "source_unchanged": source_before == source_after}
    (args.output / "browser.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    if not result["complete"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
