"""Compare synthetic app.py sleep cards and their evidence drawers at 390 × 844."""
import argparse
import gzip
import json
import os
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory

from monthly_report_v3_browser import browser_launch
from playwright.sync_api import sync_playwright
from record_navigation_browser import snapshot, write
from training_reader_browser import BrowserCheck, clocked, isolated_app, picture, read_issues

import healthzip
from healthzip.db.repository import Repository
from tests.integration.test_pretraining_sleep_420 import CASES, _sleep, signed_reading

ROOT = Path(healthzip.__file__).resolve().parents[2]
SAMPLES = ("partial", "unknown", "protocol", "fatigue", "3-449", "3-225")


def inspect(browser, folder, out, case, *, before):
    out.mkdir(parents=True)
    db = folder / ".local/healthzip.sqlite3"
    with chdir(folder), closing(Repository(db)) as repo:
        session = signed_reading(repo, issue=False, **CASES[case])
    with isolated_app(ROOT, folder, script=clocked(ROOT, folder)) as base:
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, timezone_id="Asia/Shanghai")
        ctx.route("http**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
        page = ctx.new_page()
        check = BrowserCheck(page, db, out)
        page.set_default_timeout(10000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            page.goto(base + "/?workspace=strength")
            check.wait(lambda: check.testid("continue-training").is_visible(), "synthetic session")
            check.click("open-session")
            check.wait(lambda: check.testid("session-review").get_attribute("data-review-status") == "ready",
                       "signed", timeout=90000)
            review, = read_issues(db)
            assert review["session_id"] == session["id"]
            assert review["review_id"] == check.testid("session-review").get_attribute("data-review-id")
            row = _sleep(review)
            text = check.testid("review-body").inner_text()
            assert text == review["today_reading"]["body"]
            info = picture(check, "review", 390)
            assert not info["badControls"] and info["scroll"] <= info["width"] + 1
            (out / "review.json.gz").write_bytes(gzip.compress(json.dumps(review, ensure_ascii=False).encode()))
            (out / "review.txt").write_text(check.testid("session-review").inner_text())
            initial = snapshot(check)
            check.testid("review-detail").locator("summary").first.click()
            check.frame.get_by_text("训练前身体记录", exact=True).click()
            section = check.testid("review-detail").get_by_test_id("advice-body-records")
            sleep = section.get_by_text("向前 24 小时内已确认的主睡眠", exact=True).locator("..")
            sleep.get_by_text("原记录与范围", exact=True).click()
            if row["status"] == "available":
                sleep.get_by_test_id("review-body-baseline").locator("summary").click()
            sleep.evaluate("el => el.scrollIntoView({block:'center'})")
            page.wait_for_timeout(450)
            details = sleep.inner_text()
            assert all(ref in details for ref in row["current_source_ids"])
            if row["status"] == "available":
                assert "450" in details and all(ref in details for ref in row["baseline_source_ids"])
            if not before:
                assert ("不完整" in text) == (case == "partial")
                assert ("完整性未知" in details) == (case == "unknown")
                if case == "fatigue":
                    assert "疲劳" in review["today_reading"]["action"] and "自评不疲劳" not in text
            assert not errors and initial == snapshot(check) and read_issues(db) == [review]
            check.screenshot("details.png")
            (out / "details.txt").write_text(details)
            write(out / "receipt.json", dict(synthetic=True, inputs=CASES[case], first_card=text, baseline=row,
                  browser=browser.version, same_session=True, read_only=True, review_id=review["review_id"],
                  real_model_calls=0, errors=errors, screen=info))
            print(case, text, flush=True)
        except Exception:
            check.screenshot("failure.png")
            (out / "failure.txt").write_text(check.frame.locator("body").inner_text())
            raise
        finally:
            ctx.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--before", action="store_true")
    parser.add_argument("--cases", nargs="+", choices=SAMPLES, default=SAMPLES)
    args = parser.parse_args()
    for key in list(os.environ):
        if key.startswith("HEALTHZIP_"):
            del os.environ[key]
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    with sync_playwright() as pw:
        browser = browser_launch(pw)
        print(ROOT, flush=True)
        for key in args.cases:
            with TemporaryDirectory() as work:
                inspect(browser, Path(work), args.out.resolve() / key, key, before=args.before)
        browser.close()
