"""Run the same synthetic histories against either checkout and capture actual signings."""

import argparse
import gzip
import json
import os
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from decision_replay_419 import history, save_report, write
from monthly_report_v3_browser import wrapper
from playwright.sync_api import sync_playwright
from pretraining_cases_browser_419 import persist
from record_navigation_browser import expected, landing, snapshot
from training_reader_browser import BrowserCheck, clocked, isolated_app, picture, read_issues

import healthzip
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report
from tests.decision_fixture_421 import EXTRA, MATRIX, build, sign, training_clock
from tests.integration.test_monthly_followup_handoff import _clock, _save_state

ROOT = Path(healthzip.__file__).resolve().parents[2]


def advance(repo, out, data):
    session = data["session"]
    old = repo.one(
        "SELECT result_json FROM training_event WHERE action='issue_session_pretraining_review'"
    )[0]
    service = TrainingService(repo)
    row = session["exercises"][0]["sets"][0]
    actual = dict(
        completion_state="completed",
        load_value=60,
        load_unit="kg",
        reps=10,
        rir=2,
        quality_status="acceptable",
        pain_flag=False,
        started_at="2026-12-05T17:14:00+08:00",
        ended_at="2026-12-05T17:14:40+08:00",
    )
    with training_clock(actual["ended_at"]):
        saved = service.edit_set(row["set_uuid"], actual, base_revision=row["revision"])
    assert saved["set_uuid"] == row["set_uuid"] and saved["rest_recorded_s"] is None
    with training_clock("2026-12-05T17:25:00+08:00"):
        service.end_session(session["id"])
    done = service.get_session(session["id"])
    assert all(
        a["sets"] == b["sets"]
        for a, b in zip(session["exercises"][1:], done["exercises"][1:], strict=True)
    )
    write(out / "saved.json", done)
    cutoff = "2026-12-06T23:59:59+08:00"
    with patch("healthzip.workflows.period_report.datetime", _clock(cutoff)):
        report = create_report(
            repo,
            dict(cutoff_time=cutoff, timezone="Asia/Shanghai", selection_context={}),
            period="week",
            knowledge_root=".local/knowledge",
        )
    (out / "next").mkdir()
    save_report(repo, report, out / "next")
    with training_clock("2026-12-08T17:00:00+08:00"):
        new = service.start_session(template_id=session["template_id"])
    _save_state(repo, "2026-12-08T17:05:00+08:00", **data["inputs"]["state"])
    review = sign(repo, new, "2026-12-08T17:10:00+08:00", "new-opening")
    raw = [
        r[0]
        for r in repo.rows(
            "SELECT result_json FROM training_event WHERE action='issue_session_pretraining_review' ORDER BY rowid"
        )
    ]
    assert len(raw) == 2 and raw[0] == old and json.loads(raw[1])["review"] == review
    for rep in data["reports"].values():
        assert load_report(repo, rep["report_id"])["markdown"] == rep["markdown"]
    (out / "next" / "review.json.gz").write_bytes(gzip.compress(raw[1].encode(), mtime=0))
    write(out / "next" / "reading.json", review["today_reading"])
    write(
        out / "next" / "receipt.json",
        dict(
            first_locked_unchanged=True,
            earlier_markdown_unchanged=True,
            only_this_set_changed=saved,
            new_session_id=new["id"],
        ),
    )


def capture(browser, work, folder, name):
    db = work / ".local/healthzip.sqlite3"
    out = folder / name
    out.mkdir(parents=True)
    with chdir(work), closing(Repository(db)) as repo:
        data = build(repo, name, issue=False)
        for k in ["inputs", "session", "records"]:
            write(out / (k + ".json"), data[k])
        for period, report in data["reports"].items():
            (out / period).mkdir()
            save_report(repo, report, out / period)
    receipt = {"checks": {}, "errors": []}
    script = clocked(ROOT, work)
    guarded = wrapper(work, cutoff="2026-12-05T17:10:00+08:00").read_text()
    script.write_text(
        guarded.split("runpy.run_path(")[0]
        + script.read_text()
        + "st.markdown("
        + guarded.rsplit("st.markdown(", 1)[1]
    )
    with isolated_app(ROOT, work, script=script) as base:
        ctx = browser.new_context(
            viewport={"width": 390, "height": 844}, timezone_id="Asia/Shanghai"
        )
        ctx.route(
            "http**/*",
            lambda route: (
                route.continue_() if route.request.url.startswith(base + "/") else route.abort()
            ),
        )
        page = ctx.new_page()
        page.on("pageerror", lambda e: receipt["errors"].append(str(e)))
        check = BrowserCheck(page, db, out)
        try:
            page.goto(base + "/?workspace=strength")
            check.wait(lambda: check.testid("continue-training").is_visible(), "synthetic training")
            check.click("open-session")
            check.wait(
                lambda: (
                    check.testid("session-review").get_attribute("data-review-status") == "ready"
                ),
                "signed",
                timeout=90000,
            )
            (review,) = read_issues(db)
            assert review["session_id"] == data["session"]["id"]
            receipt["raw"] = persist(
                out,
                db,
                {k: r["report_id"] for k, r in data["reports"].items()},
                review["review_id"],
            )
            write(out / "reading.json", review["today_reading"])
            (out / "reading.txt").write_text(check.testid("session-review").inner_text())
            initial = receipt["before"] = snapshot(check)
            if name in ("A", "third-week", "opposed", "third_pain-week"):
                for width, zoom in ((1440, False), (320, False), (320, True)):
                    receipt[str(width) + ("-150" if zoom else "")] = picture(
                        check, "review", width, zoom
                    )
            pic = receipt["390"] = picture(check, "review", 390)
            checks = receipt["checks"]
            checks["width"] = pic["width"] >= pic["scroll"] and not pic["badControls"]
            why = check.frame.locator(".today-reading .review-reasons")
            if why.count():
                why.locator("summary").first.click()
                (out / "details.txt").write_text(why.inner_text())
                check.screenshot("details.png")
                why.locator("summary").first.click()
            receipt["focus"] = landing(
                check, "record-next", "record", expected(data["session"], 1, 1), checks
            )
            receipt["after"] = snapshot(check)
            checks["no_write"] = initial == receipt["after"] and read_issues(db) == [review]
            checks["no_error"] = not receipt["errors"]
        finally:
            write(out / "receipt.json", receipt)
            ctx.close()
        if name in (
            "A",
            "A-mid",
            "A-month",
            "A-wed",
            "B",
            "C",
            "back",
            "back-reversed",
            "back-extra",
            "opposed",
        ):
            for period, report in data["reports"].items():
                measures = history(
                    browser, base, db, out / period, report, before=True, drill=name == "A"
                )
                write(out / period / "browser.json", measures)
    if name == "A":
        with chdir(work), closing(Repository(db)) as repo:
            advance(repo, out, data)
    return [k for k, v in checks.items() if not v]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cases", nargs="+", default=[*MATRIX, *EXTRA])
    a = parser.parse_args()
    out = a.output.resolve()
    results = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=True, executable_path=os.environ["CHROME"], args=["--no-sandbox"]
        )
        for name in a.cases:
            with TemporaryDirectory() as tmp:
                results[name] = capture(browser, Path(tmp), out, name)
            print(name, results[name] or "ok", flush=True)
            write(
                out / "summary.json",
                dict(synthetic=True, browser=browser.version, failures=results),
            )
        browser.close()


if __name__ == "__main__":
    main()
