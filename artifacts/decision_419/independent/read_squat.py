"""Out-of-sample reader exercise. Distinct dates, loads, exercises, and working set counts."""
import argparse
import os
import tempfile
from contextlib import chdir, closing
from pathlib import Path

import monthly_report_v3_browser as web
from decision_replay_419 import ROOT, history, save_report, write
from playwright.sync_api import sync_playwright
from squat_fixture import populate
from strength_workbench_browser_check import BrowserCheck
from training_reader_browser import clocked, picture, read_issues

from healthzip.db.repository import Repository
from healthzip.workflows.report_objects import read_multi_period


def prepare(repo, out):
    reports, inputs, rows, session = populate(repo)
    write(out / "inputs.json", inputs)
    write(out / "rows.json", rows)
    write(out / "session.json", session)
    for report in reports:
        dest = out / report["period"]
        dest.mkdir()
        signed = save_report(repo, report, dest)
        raw = read_multi_period(repo, report, fields=("raw_training_records",))["raw_training_records"]
        write(dest / "frozen-records.json", raw)
        if "observation_summary" not in signed:
            continue
        by_id = {r["id"]: r for r in rows}
        verified = set()
        for p in signed["observation_summary"]["records"]:
            r = by_id[p["id"]]
            assert (p["occurred_at"], p["session_exercise_id"], p["revision"], p["load"], p["load_unit"],
                    p["value"], p["set_position"]) == (r["when"], r["instance"], r["revision"], r["load"],
                                                      r["unit"], r["n"], r["position"])
            verified.add(p["id"])
        assert {r["id"] for r in rows[-2:]} <= verified
    return reports, inputs["check"], session


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--before", action="store_true")
    args = parser.parse_args()
    out = args.output.resolve()
    print(f"Reading software in {ROOT}", flush=True)
    out.mkdir(parents=True)
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "localhost,127.0.0.1"
    with tempfile.TemporaryDirectory() as d, chdir(d), sync_playwright() as pw:
        folder = Path(d)
        db = folder / ".local/healthzip.sqlite3"
        with closing(Repository(db)) as repo:
            reports, check_time, session = prepare(repo, out)
        browser = web.browser_launch(pw)
        script = web.wrapper(folder, cutoff=check_time)
        script.write_text(script.read_text().replace(str(web.ROOT / "app.py"), str(ROOT / "app.py")))
        ledger = web.ledger(db)
        with web.isolated_app(ROOT, folder, script=script) as base:
            for report in reports:
                history(browser, base, db, out / report["period"], report, before=args.before or "observation_summary" not in report["multi_period"])
        assert ledger == web.ledger(db)
        dest = out / "training"
        dest.mkdir()
        script = clocked(ROOT, folder)
        (folder / "instant.txt").write_text(check_time)
        with web.isolated_app(ROOT, folder, script=script) as base:
            ctx, page, errors = web.connect_page(browser, base, width=390)
            check = BrowserCheck(page, db, dest)
            page.goto(base + "/?workspace=strength")
            check.wait(lambda: check.testid("continue-training").is_visible(), "open training")
            check.click("open-session")
            check.wait(lambda: check.testid("session-review").get_attribute("data-review-status") == "ready", "facts")
            text = check.testid("session-review").inner_text()
            (dest / "review.txt").write_text(text)
            review, = read_issues(db)
            write(dest / "signature.json", review)
            views = [picture(check, "review", width) for width in [390, 1440, 320]]
            views.append(picture(check, "review", 390, True))
            write(dest / "geometry.json", views)
            page.reload()
            check.wait(lambda: check.testid("session-review").get_attribute("data-review-id") == review["review_id"], "reload")
            assert read_issues(db) == [review] and not errors
            assert check.testid("session-review").inner_text() == text
            check.frame.locator('[data-action="record-next"]').first.click()
            page.wait_for_timeout(600)
            check.screenshot("record.png")
            actual = check.frame.evaluate("() => document.activeElement.outerHTML")
            expected_id = session["exercises"][0]["sets"][0]["set_uuid"]
            if not args.before:
                assert expected_id in actual, actual
            final = web.ledger(db)
            assert ledger["strength_set"] == final["strength_set"] and ledger["frozen_sha256"] == final["frozen_sha256"]
            write(out / "receipt.json", dict(before=ledger, after=final, focus=actual, expected_id=expected_id, reload_equal=True,
                  synthetic=True, real_model_calls=0, benchmark=False))
            ctx.close()
        browser.close()


if __name__ == "__main__":
    main()
