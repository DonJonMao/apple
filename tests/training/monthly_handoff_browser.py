"""Offline app.py audit of the monthly → next training handoff at a simulated clock."""
from __future__ import annotations

import argparse
import json
import os
import tempfile
from contextlib import chdir, closing
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import BrowserCheck, isolated_app
from training_reader_browser import read_issues, verify_review

from healthzip.db.repository import Repository
from tests.integration.test_monthly_followup_handoff import CHECK, _ready, _ready_third, _save_state
from tests.monthly_report_v3_fixture import CUTOFF
from tests.synthetic_arrival import publication_at


def _verify(root, browser, output, name, *, strict, load, state, variant=None):
    third = variant in {"third-set", "no-plan"}
    with tempfile.TemporaryDirectory() as work, patch.dict(os.environ, HOME=work, USERPROFILE=work):
        folder = Path(work)
        database = folder / ".local/healthzip.sqlite3"
        # Standalone Playwright runs do not inherit pytest's simulated report publication clock.
        with chdir(folder), closing(Repository(database)) as repo, publication_at(CUTOFF):
            if third:
                old, session = _ready_third(repo, variant == "no-plan")
            else:
                old, session = _ready(repo, strict=strict, load=load, variant=variant)
            published = repo.one("""SELECT published_at FROM report_publication JOIN fact_publication USING(sequence)
                                     WHERE report_id=?""", (old["report_id"],))
            assert published[0] == CUTOFF
            if state:
                _save_state(repo, "2026-12-05T17:05:00+08:00", muscle="chest", **state)
        # Simulate service and publication clocks. Opening the active session triggers
        # the ordinary asynchronous worker in the unmodified production app.
        script = folder / "clocked_app.py"
        script.write_text(
            "from healthzip.training import service, session_review, semantics\n"
            "from healthzip.ui import training_bridge\n"
            "from datetime import datetime\n"
            "class Clock(datetime):\n"
            "    @classmethod\n"
            f"    def now(cls, tz=None): return datetime.fromisoformat({CHECK!r}).astimezone(tz)\n"
            "from healthzip.db import publication\n"
            "training_bridge.datetime = publication.datetime = Clock\n"
            f"service.timestamp = session_review.timestamp = lambda v=None: semantics.timestamp(v) if v is not None else {CHECK!r}\n"
            f"exec(compile(open({str(root/'app.py')!r}, encoding='utf-8').read(), 'app.py', 'exec'))\n"
        )
        with isolated_app(root, folder, script=script) as base:
            context = browser.new_context(viewport={"width": 390, "height": 844})
            context.route("http**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
            errors = []
            page = context.new_page()
            page.set_default_timeout(4000)
            page.on("pageerror", lambda err: errors.append(str(err)))
            check = BrowserCheck(page, database, output)
            try:
                page.goto(base + "/?workspace=strength")
                check.wait(lambda: check.testid("continue-training").is_visible(), "active session")
                check.click("open-session")
                check.wait(lambda: check.testid("session-review").get_attribute("data-review-status") == "ready",
                           "real asynchronous review", timeout=14000)
                review_id = check.testid("session-review").get_attribute("data-review-id")
                (signed,) = read_issues(database)
                assert signed["review_id"] == review_id and signed["session_id"] == session["id"]
                assert verify_review(check, signed)
                # The card now separates the signed reading from the monthly follow-up.
                if variant != "no-plan":
                    check.testid("review-signed").locator(":scope > summary").press("Enter")
                    assert check.testid("review-signed").evaluate("el=>el.open")
                detail = check.testid("review-detail").locator(":scope > summary")
                controls = check.testid("session-review")
                summary = controls.inner_text()
                assert controls.locator('[data-action="recent-sets"]').count() == 1
                first_item = session["exercises"][0]
                if variant == "no-plan":
                    assert "新建空白草稿" in summary and not check.action("record-next").count()
                else:
                    next_row = check.action("record-next")
                    assert next_row.get_attribute("data-set-id") == first_item["sets"][0]["set_uuid"]
                    assert first_item["exercise"]["name"] in next_row.inner_text()
                    if variant == "third-set":
                        assert "热身" in next_row.inner_text()
                followup = {"omit": "本场未安排，不加练", "repeat": "多个同名动作"}.get(variant, "待观察")
                if not third:
                    assert "8→10" in summary and followup in summary and "上斜" in summary
                detail.click()
                assert "月报跟进" in check.testid("observations-followup").inner_text()
                text = check.testid("session-review").inner_text()
                detail.click()
                if third:
                    assert "第 3 个工作组" in text
                    if variant == "no-plan":
                        assert "可沿用原计划" not in text
                    assert ("尚未选定" if variant == "no-plan" else "不为复测加组") in text
                else:
                    assert "8→10" in text and followup in text and "上斜" in text
                assert ("条件已改" in text and "65 kg" in text) if load == 65 else "65 kg" not in text
                if not strict:
                    assert "严格复测" in text and "休息" in text
                if state.get("pain") == "reported":
                    assert "已记录相关不适" in text and "不为复测" in text and "可沿用原计划" not in text
                if variant == "repeat":
                    assert "多个同名动作" in text
                if variant == "omit":
                    assert "本场不安排" in text
                widths = {}
                for width, height in ((390, 844), (1440, 900), (320, 844)):
                    page.set_viewport_size({"width": width, "height": height})
                    page.wait_for_timeout(450)
                    page.evaluate("document.querySelector('[data-testid=stMain]').scrollTo(0,0)")
                    page.wait_for_timeout(200)
                    check.screenshot(f"{name}-{width}.png")
                    check.testid("session-review").screenshot(path=str(output / f"{name}-{width}-review.png"))
                    widths[width] = check.frame.evaluate(
                        "({width: document.documentElement.clientWidth, scroll: document.documentElement.scrollWidth})")
                    assert widths[width]["width"] >= widths[width]["scroll"]
                detail.click()
                rows = check.testid("observations-followup").get_by_test_id("review-observation")
                row = rows.filter(has_text="第 3 个工作组" if third else "平板").first
                row.locator("summary").focus()
                page.keyboard.press("Enter")
                assert row.locator("[data-review-original]").first.is_visible()
                records = row.locator("[data-review-original]").evaluate_all("rows=>rows.map(r=>r.dataset.reviewOriginal)")
                page.reload()
                check.wait(lambda: check.testid("session-review").get_attribute("data-review-id") == review_id,
                           "same signed review after reload")
                with closing(Repository(database)) as repo:
                    issues = repo.rows("SELECT result_json FROM training_event WHERE action='issue_session_pretraining_review'")
                    assert len(issues) == 1
                    saved = json.loads(issues[0][0])["review"]
                    assert saved == signed and saved["session_id"] == session["id"]
                    actions = saved["muscle_judgments"][0]["observation_actions"]
                    bench = (next(a for a in actions if a["set_position"] == 3 and "平板" in a["exercise"])
                             if third else next(a for a in actions if a.get("followup")))
                    assert bench["prior_observation"]["source_id"] == old["report_id"]
                    expected = [bench["prior_observation"]["baseline"]["id"]]
                    if not third:
                        expected.append(bench["latest_actual"]["id"])
                    assert records == expected, (records, expected)
                if variant == "no-plan":
                    assert "按计划记录" not in summary and "第 3" in summary
                    check.click("new-draft")
                    check.wait(lambda: check.frame.evaluate("Boolean(document.activeElement.dataset.set)"), "new draft")
                    created = check.active()["exercises"][0]["sets"]
                    assert len(created) == 1 and created[0]["completion_state"] == "draft"
                    assert all(created[0].get(k) is None for k in ("load_value", "reps", "rir"))
                    check.screenshot("new-draft.png")
                assert not errors
                return {"case": name, "widths": widths, "report": old["report_id"], "review": review_id,
                        "reload_same_review": True, "issues": len(issues), "set_ids": records, "text": text, "summary": summary,
                        "errors": errors, "model_status": saved["muscle_judgments"][0]["status"]}
            except Exception:
                page.screenshot(path=str(output / f"{name}-failure.png"))
                (output / f"{name}-failure.txt").write_text(
                    "\n".join(f.locator("body").inner_text() for f in page.frames) + "\n" + "\n".join(errors) + "\n" +
                    (folder / "synthetic-streamlit.log").read_text())
                raise
            finally:
                context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--chromium")
    args = parser.parse_args()
    os.environ["no_proxy"] = os.environ["NO_PROXY"] = "localhost,127.0.0.1"
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parents[2]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"], executable_path=args.chromium)
        results = []
        for name, strict, load, state, variant in (
            ("changed-plan-pain", True, 65, {"pain": "reported", "fatigue": 3}, None),
            ("missing-protocol", False, 60, {}, None),
            ("fatigue", True, 60, {"pain": "denied", "fatigue": 3}, None),
            ("usual", True, 60, {"pain": "denied", "fatigue": 0}, None),
            ("omitted", True, 60, {}, "omit"),
            ("duplicate", True, 60, {}, "repeat"),
            ("no-plan", True, 60, {}, "no-plan"),
            ("third-set", True, 60, {}, "third-set"),
        ):
            results.append(_verify(root, browser, output, name, strict=strict, load=load, state=state, variant=variant))
            print(name, "passed", flush=True)
            (output / "receipt.json").write_text(json.dumps({
                "synthetic_only": True, "clock": CHECK, "browser": browser.version, "results": results,
            }, ensure_ascii=False, indent=2))
        browser.close()


if __name__ == "__main__":
    main()
