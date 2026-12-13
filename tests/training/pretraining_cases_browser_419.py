"""Read the real pretraining card and follow its two distinct links using isolated data."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import os
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright
from record_navigation_browser import expected, landing, snapshot, verify_card, write
from training_reader_browser import BrowserCheck, clocked, isolated_app, picture, read_issues

import healthzip
from healthzip.db.repository import Repository
from tests.pretraining_fixture_419 import CASES, ordinary_scenario, scenario

ORDINARY = ("ordinary", "warmup", "no_protocol", "new_load")
SAMPLES = (*ORDINARY, "diverge", "swapped", "only_first", "diverge-unmarked", "bounce",
           "backfill", "revised", "ineligible", "late_report", "both")


def persist(out, db, report_ids, review_id):
    originals = {}
    with closing(Repository(db)) as repo:
        for period, report_id in report_ids.items():
            originals[period] = repo.one("SELECT payload_json FROM joint_period_report "
                "WHERE user_id='local' AND report_id=?", (report_id,))[0]
        originals["review"] = repo.one("SELECT result_json FROM training_event "
            "WHERE action='issue_session_pretraining_review' AND user_id='local' AND event_id=?", (review_id,))[0]
    for name, data in originals.items():
        (out / f"{name}.json.gz").write_bytes(gzip.compress(data.encode(), mtime=0))
    return {name: hashlib.sha256(data.encode()).hexdigest() for name, data in originals.items()}


def capture(root, browser, folder, out, name):
    out.mkdir(parents=True, exist_ok=False)
    db = folder / ".local/healthzip.sqlite3"
    seed = ordinary_scenario if name in ORDINARY else scenario
    with chdir(folder), closing(Repository(db)) as repo:
        data = seed(repo, name, issue=False)
        write(out / "inputs.json", data["inputs"])
        session = data["session"]
        first = expected(session, 1, 1)
        report_ids = {}
        for report in data["reports"]:
            report_ids[report["period"]] = report["report_id"]
            (out / (report["period"] + ".md")).write_text(report["markdown"])
    checks, errors = {}, []
    details = {"checks": checks, "errors": errors, "reports": report_ids, "first": first}
    with isolated_app(root, folder, script=clocked(root, folder)) as base:
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, timezone_id="Asia/Shanghai")
        ctx.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
        page = ctx.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_default_timeout(5000)
        check = BrowserCheck(page, db, out)

        def review():
            return check.testid("session-review")

        try:
            page.goto(base + "/?workspace=strength")
            check.wait(lambda: check.testid("continue-training").is_visible(), "active synthetic session")
            check.click("open-session")
            check.wait(lambda: review().get_attribute("data-review-status") == "ready", "local facts", timeout=90000)
            saved, = read_issues(db)
            review_id = review().get_attribute("data-review-id")
            assert saved["review_id"] == review_id and saved["session_id"] == session["id"]
            details["review_id"] = review_id
            details["raw_sha256"] = persist(out, db, report_ids, review_id)
            initial = details["initial"] = snapshot(check)
            text = review().inner_text()
            (out / "reading.txt").write_text(text)
            pic = details["screen"] = picture(check, "review", 390)
            checks["first-screen"] = verify_card(check, pic, saved)
            checks["width"] = pic["width"] >= pic["scroll"] and not pic["badControls"]
            if name in ORDINARY:
                checks["facts"] = all(s in text for s in ("12、10、8 次", "60 kg", "休息")) and "胸大肌" not in text
                checks["protocol"] = ("本场条件待核对" in text and
                    ("未记录执行约定" if name == "no_protocol" else "未记录休息约定") in text)
                if name == "new_load":
                    checks["plan"] = "65 kg" in text
            if name in {"diverge", "diverge-unmarked"}:
                checks["positions"] = all(s in text for s in ("10→12", "7→6", "7→5", "休息"))
            if name == "backfill":
                checks["original-anchors"] = ("不计作跟进" in text and
                    all(f"第 {i} 组 {v} 次" in text for i, v in enumerate((8, 7, 6), 1)))
            if name == "only_first":
                checks["partial"] = all(s in text for s in ("8→10", "9→7", "8→6"))
            if name == "swapped":
                later = check.testid("review-later")
                if later.count():
                    assert later.get_attribute("data-instance-id") == session["exercises"][2]["id"]
                    checks["incline"] = all(v in later.inner_text() for v in ("上斜", "12→10→8 次", "回升"))
                else:
                    checks["incline"] = "上斜" in text and "回落" in text
            why = check.frame.locator(".today-reading .review-reasons")
            checks["why"] = bool(why.count())
            if checks["why"]:
                reading = saved["today_reading"]
                answer = check.testid("review-reassessment")
                checks["reassessment"] = (answer.is_visible() and answer.inner_text() == reading["reassess"]
                                           and reading["reassess"] in text and why.get_attribute("open") is None)
                if name in {"diverge", "diverge-unmarked", "swapped"}:
                    order = check.testid("record-order")
                    checks["order"] = (order.is_visible() and order.inner_text() in text
                                       and first["name"] in order.inner_text() and
                                       ("上斜" if name == "swapped" else "第 2 个工作组") in order.inner_text())
                why.locator("summary").first.click()
                (out / "why.txt").write_text(why.inner_text())
                checks["why"] = (reading["reason"] in why.inner_text() and reading["reassess"] not in why.inner_text())
                why.locator("summary").first.click()
            if check.action("recent-sets").count():
                check.click("recent-sets")
                info = check.testid("recent-originals")
                (out / "history.txt").write_text(info.inner_text())
                latest = info.locator("[data-source-id]").first
                details["history"] = {"instance": info.get_attribute("data-instance-id"),
                                      "first": latest.get_attribute("data-source-id"), "text": latest.inner_text()}
                if name in ORDINARY:
                    checks["actual"] = details["history"]["first"] == data["records"][-1]["id"]
                if name == "swapped":
                    checks["actual"] = details["history"]["instance"] == session["exercises"][2]["id"]
                if name in {"diverge", "diverge-unmarked"}:
                    checks["actual"] = "原第 2 个工作组" in latest.inner_text()
                check.screenshot("history.png")
                check.click("history-back")
            details["focus"] = landing(check, "record-next", "record", first, checks)
            checks["read-only"] = initial == snapshot(check) and [saved] == read_issues(db)
            checks["no-browser-error"] = not errors
        except Exception:
            check.screenshot("failure.png")
            raise
        finally:
            write(out / "receipt.json", details)
            ctx.close()
    return [key for key, ok in checks.items() if not ok]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, default=Path.cwd())
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--chromium")
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--cases", nargs="+", choices=[*ORDINARY, *CASES], default=SAMPLES)
    args = parser.parse_args()
    for key in list(os.environ):
        if key.startswith("HEALTHZIP_AI_"):
            del os.environ[key]
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    root, out = args.checkout.resolve(), args.output.resolve()
    assert Path(healthzip.__file__).resolve().is_relative_to(root / "src")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=args.chromium, args=["--no-sandbox"])
        failures = {}
        for name in args.cases:
            with TemporaryDirectory() as work:
                failures[name] = capture(root, browser, Path(work), out / name, name)
                print(name, failures[name] or "passed", flush=True)
                write(out / "summary.json", {"browser": browser.version, "synthetic": True,
                    "real_model_calls": 0, "baseline": args.baseline, "failures": failures})
        browser.close()
        if not args.baseline:
            assert not any(failures.values()), failures


if __name__ == "__main__":
    main()
