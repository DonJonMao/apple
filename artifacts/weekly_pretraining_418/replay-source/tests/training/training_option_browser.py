"""Optional training advice with isolated synthetic rule authority and real writes."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import BrowserCheck, isolated_app
from training_reader_browser import picture, read_issues

from healthzip.advice import save_profile
from healthzip.db.repository import Repository
from healthzip.state_log import save_state
from tests.integration.test_daily_training_page import ordinary_setup


def seed(folder, database):
    with pytest.MonkeyPatch.context() as monkeypatch:
        repo, service, action, *_ = ordinary_setup(folder, monkeypatch)
        with closing(repo), closing(sqlite3.connect(database)) as target:
            save_profile(repo, {"training_goal": "strength"})
            repo.conn.backup(target)
            return action["id"], service.get_set(action["sets"][0]["set_uuid"])


def select(page, label, text):
    control = page.get_by_role("combobox", name=label, exact=True)
    control.evaluate("(n)=>n.scrollIntoView({block:'center'})")
    page.wait_for_timeout(320)
    option = page.get_by_role("option", name=text, exact=True)
    for _ in range(3):
        control.click()
        page.wait_for_timeout(320)
        if option.is_visible():
            break
    option.click()
    page.wait_for_timeout(550)


def verify(browser, output, mode):
    result = {"mode": mode}
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        db = root / ".local/healthzip.sqlite3"
        instance, original = seed(root, db)
        uid = original["set_uuid"]
        with isolated_app(Path.cwd(), root) as base:
            context = browser.new_context(viewport={"width": 390, "height": 844})
            context.route("http**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.set_default_timeout(7000)
            check = BrowserCheck(page, db, output)

            def state(status):
                check.wait(lambda: check.testid("session-review").get_attribute("data-review-status") == status, status)

            try:
                page.goto(base + "/?workspace=strength")
                check.wait(lambda: check.testid("continue-training").is_visible(), "active session")
                check.click("open-session")
                state("ready")
                signed, = read_issues(db)
                result["issue"] = signed["review_id"]
                result["before"] = picture(check, "review", 390)
                check.fill_row(uid, load="45", quantity="9", rir="1")
                if mode == "state":
                    check.action("pre-state").first.click()
                    page.get_by_text("训练前状态（可选）", exact=True).wait_for()
                    select(page, "当前总体疲劳", "明显")
                    select(page, "当前酸痛", "中等")
                    select(page, "酸痛部位", "背")
                    select(page, "酸痛侧别", "右侧")
                    select(page, "疼痛或不适", "有")
                    select(page, "不适部位", "胸")
                    select(page, "不适侧别", "左侧")
                    page.get_by_role("button", name="保存当前状态").click()
                    page.get_by_text("已保存。", exact=True).wait_for()
                    check.screenshot("state.png")
                    page.get_by_role("button", name="← 返回训练工作台").click()
                    state("stale")
                    result["stale"] = picture(check, "stale", 390)
                    check.click("refresh-advice")
                    state("ready")
                    current = check.testid("session-review").inner_text()
                    assert "疲劳" in current and "不适" in current and "左" in current
                    result["new"] = picture(check, "updated", 390)
                    result["answers"] = check.service_read(lambda svc: [dict(row) for row in svc.repo.rows(
                        "SELECT fatigue, soreness, pain, muscle, side, observed_at, scale_version FROM subjective_log")])
                    assert len(result["answers"]) == 3
                check.click("advice", instance)
                result["advice"] = [picture(check, "advice", w) for w in (390, 1440)]
                page.set_viewport_size({"width": 390, "height": 844})
                options = check.action("apply-review-option")
                if mode == "state":
                    assert not options.count()
                    check.click("history-back")
                else:
                    assert options.count()
                    if mode == "changed":
                        with closing(Repository(db)) as repo:
                            save_state(repo, pain="reported", muscle="左胸", fatigue=3)
                    check.click("apply-review-option", uid)
                    if mode == "changed":
                        assert check.frame.locator("#app").get_attribute("data-last-receipt-status") == "error"
                        assert not options.count()
                        result["declined"] = picture(check, "declined", 390)
                        check.click("history-back")
                    state("stale")
                row = check.service_read(lambda svc: svc.get_set(uid))
                result["planned_before"] = original["planned"]
                result["planned_after"] = row["planned"]
                assert row["load_value"] is None and row["reps"] is None
                assert (row["planned"] != original["planned"]) == (mode == "applied")
                assert read_issues(db)[0] == signed
                response = check.row(uid)
                result["draft"] = [response.locator(f'[data-field="{field}"]').input_value()
                                   for field in ("load_value", "reps", "rir")]
                assert result["draft"] == ["45", "9", "1"]
                response.scroll_into_view_if_needed()
                check.screenshot("draft.png")
                check.click("complete-set", uid)
                saved = check.service_read(lambda svc: svc.get_set(uid))
                result["actual"] = {field: saved[field] for field in (
                    "set_uuid", "load_value", "reps", "rir", "revision", "completion_state")}
                assert saved["completion_state"] == "completed" and float(saved["load_value"]) == 45 and saved["reps"] == 9
                state("locked" if mode == "state" else "locked_without_review")
                assert not check.action("refresh-advice").count()
                assert read_issues(db)[0] == signed and not errors
                result["locked"] = picture(check, "locked", 390)
                result["errors"] = errors
                return result
            except Exception:
                page.screenshot(path=str(output / "failure.png"))
                (output / "failure.txt").write_text(str(errors) + "\n".join(f.locator("body").inner_text()
                    for f in page.frames) + (root / "synthetic-streamlit.log").read_text())
                raise
            finally:
                context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--chromium")
    parser.add_argument("--modes", nargs="+", default=["changed", "applied", "state"])
    args = parser.parse_args()
    os.environ["no_proxy"] = os.environ["NO_PROXY"] = "localhost,127.0.0.1"
    output = args.output.resolve()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chromium, headless=True, args=["--no-sandbox"])
        receipt = {"synthetic_only": True, "model_calls": 0, "browser": browser.version, "results": []}
        for mode in args.modes:
            result = verify(browser, output / mode, mode)
            receipt["results"].append(result)
            print(mode, result["actual"], flush=True)
            (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
        browser.close()


if __name__ == "__main__":
    main()
