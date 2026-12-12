"""Baseline-only app.py capture of the monthly → next training handoff at a simulated clock."""
from __future__ import annotations

import argparse
import json
import os
import tempfile
from contextlib import chdir, closing
from pathlib import Path

from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import BrowserCheck, isolated_app

from healthzip.db.repository import Repository
from test_monthly_followup_handoff import CHECK, _ready, _ready_third, _save_state


def _verify(root, browser, output, name, *, strict, load, state, variant=None):
    third = variant in {"third-set", "no-plan"}
    with tempfile.TemporaryDirectory() as work:
        folder = Path(work)
        database = folder / ".local/healthzip.sqlite3"
        with chdir(folder), closing(Repository(database)) as repo:
            if third:
                old, session = _ready_third(repo, variant == "no-plan")
            else:
                old, session = _ready(repo, strict=strict, load=load, variant=variant)
            if state:
                _save_state(repo, "2026-12-05T17:05:00+08:00", muscle="chest", **state)
        # Only simulate the service clock. Opening the active session triggers
        # the ordinary asynchronous worker in the unmodified production app.
        script = folder / "clocked_app.py"
        script.write_text(
            "from healthzip.training import service, session_review, semantics\n"
            "from healthzip.ui import training_bridge\n"
            "from datetime import datetime\n"
            "class Clock(datetime):\n"
            "    @classmethod\n"
            f"    def now(cls, tz=None): return datetime.fromisoformat({CHECK!r}).astimezone(tz)\n"
            "training_bridge.datetime = Clock\n"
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
                text = check.testid("session-review").inner_text()
                assert '8→10' not in text and '月报跟进' not in text
                assert '已记录相关不适' not in text
                assert '条件已改' not in text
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
                page.reload()
                check.wait(lambda: check.testid("session-review").get_attribute("data-review-id") == review_id,
                           "same signed review after reload")
                with closing(Repository(database)) as repo:
                    issues = repo.rows("SELECT result_json FROM training_event WHERE action='issue_session_pretraining_review'")
                    assert len(issues) == 1
                    saved = json.loads(issues[0][0])["review"]
                    assert saved["session_id"] == session["id"]
                    actions = saved["muscle_judgments"][0]["observation_actions"]
                    bench = next(a for a in actions if a.get("followup"))
                    assert bench["plan_status"] == "selected"
                    assert bench["prior_observation"]["source_id"] == old["report_id"]
                    records = [bench["prior_observation"]["baseline"]["id"], bench["followup"]["record_ids"][0]]
                assert not errors
                return {"case": name, "widths": widths, "report": old["report_id"], "review": review_id,
                        "reload_same_review": True, "issues": len(issues), "set_ids": records, "text": text,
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
    assert str(Repository.__module__) == "healthzip.db.repository"
    os.environ["no_proxy"] = os.environ["NO_PROXY"] = "localhost,127.0.0.1"
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    root = Path(os.environ["BASE"])
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"], executable_path=args.chromium)
        results = []
        for name, strict, load, state, variant in (
            ("changed-plan-pain", True, 65, {"pain": "reported", "fatigue": 3}, None),
        ):
            results.append(_verify(root, browser, output, name, strict=strict, load=load, state=state, variant=variant))
            print(name, "passed", flush=True)
            (output / "receipt.json").write_text(json.dumps({
                "synthetic_only": True, "clock": CHECK, "browser": browser.version, "results": results,
            }, ensure_ascii=False, indent=2))
        browser.close()


if __name__ == "__main__":
    main()
