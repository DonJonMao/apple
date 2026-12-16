"""Continue a real 4.27-style menu recording in a disposable synthetic workspace."""

import json
import os
import sqlite3
import sys
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import monthly_report_v3_browser as web
from decision_replay_419 import open_summary
from playwright.sync_api import sync_playwright
from record_navigation_browser import expected

from artifacts.decision_425.periods.build import independently
from artifacts.decision_427.pre.next import CHECK, resume
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period
from tests.integration.test_monthly_followup_handoff import _clock

sys.path.insert(0, str(Path.cwd() / "artifacts/decision_424/train/scripts"))
from browser import app, write  # noqa: E402


def issue(db, folder, label, cutoff, week=None, monthly=False):
    with (
        closing(Repository(db)) as repo,
        patch("healthzip.workflows.period_report.datetime", _clock(cutoff)),
    ):
        doc = create_report(
            repo,
            dict(cutoff_time=cutoff, timezone="Asia/Shanghai", selection_context={}),
            period="month" if monthly else "week",
            week_start=week,
            report_month="2026-12" if monthly else None,
        )
        summary = read_multi_period(repo, doc, fields=("observation_summary",))[
            "observation_summary"
        ]
        write(folder / (label + ".json"), summary)
        assert load_report(repo, doc["report_id"])["markdown"] == doc["markdown"]
        print(label, summary["brief"]["finding"][:280], flush=True)
        return doc["report_id"]


def continue_user(browser, base, folder, checkpoint):
    src = base / "pages/eight/week-390-menu/signed.sqlite3"
    old = json.loads((base / "pages/eight/week-390-menu/result.json").read_text())
    prior = json.loads((base / "quick/eight/quick.json").read_text())["rows"][-1]
    key = prior["set_uuid"]

    def seed(svc):
        with closing(
            sqlite3.connect(
                (checkpoint if checkpoint.exists() else src).as_uri() + "?mode=ro", uri=True
            )
        ) as source:
            source.backup(svc.repo.conn)
        return None if checkpoint.exists() else resume(svc)

    with app(browser, folder, 390, seed, CHECK) as c:
        p, db = c.page, c.database
        result = {"reports": {}, "browser": browser.version}
        with closing(sqlite3.connect(db)) as conn:
            signatures = dict(conn.execute("SELECT report_id,markdown FROM joint_period_report"))
        if not checkpoint.exists():
            p.goto(c.base + "/?workspace=strength")
            c.wait(lambda: c.testid("continue-training").is_visible())
            c.click("open-session")
            c.status("ready")
            c.top()
            result["review"] = c.mark("continue")
            session = c.active()
            first = expected(session, 2, 1)
            if not c.row(first["set"]).is_visible():
                c.click("toggle-card", first["instance"])
            saved = []
            for j, reps in enumerate((10, 8, 7, 7)):
                uid = expected(session, 2, j + 1)["set"]
                c.clock(f"2026-12-08T17:{14 + 4 * j}:00+08:00")
                c.fill_row(uid, load="20", quantity=str(reps), rir="2")
                c.complete_row(uid)
                c.status("locked")
                row = independently(db)[uid]
                assert row["reps"] == reps and row["session_exercise_id"] == first["instance"]
                saved.append(row)
            c.clock("2026-12-08T17:35:00+08:00")
            c.click("open-finish")
            c.click("confirm-end")
            c.wait(
                lambda: (
                    c.service_read(lambda s: s.get_session(session["id"]))["session_status"]
                    == "completed"
                )
            )
            result["saved"] = saved
            result["ended"] = c.mark("second-end")
            write(checkpoint.with_suffix(".json"), result)
            web.copy_database(db, checkpoint)
        else:
            result = json.loads(checkpoint.with_suffix(".json").read_text())
        first_id = issue(db, folder, "second", "2026-12-13T14:00:00+08:00")
        month = issue(db, folder, "month", "2026-12-13T14:05:00+08:00", monthly=True)
        before = independently(db)
        assert before[key]["reps"] == 8
        c.clock("2026-12-13T14:10:00+08:00")
        p = c.page = c.other_page()
        p.set_viewport_size({"width": 390, "height": 844})
        p.goto(c.base + "/?workspace=strength")
        c.wait(lambda: c.testid("strength-home").is_visible())
        c.frame.locator('[data-action="select-date"][data-date="2026-12-05"]').click()
        c.action("open-session", str(prior["session_id"])).click()
        c.wait(lambda: c.testid("session-result").is_visible())
        c.action("set-details", key).first.click()
        field = p.get_by_label("实际完成次数", exact=True)
        field.wait_for()
        assert field.input_value() == "8"
        field.fill("9")
        field.press("Tab")
        p.wait_for_timeout(500)
        p.screenshot(path=folder / "edit.png")
        p.get_by_role("button", name="保存字段更正", exact=True).click()
        c.wait(lambda: independently(db)[key]["reps"] == 9, "corrected historical set")
        after = independently(db)
        assert after == {
            **before,
            key: {**before[key], "reps": 9, "revision": before[key]["revision"] + 1},
        }
        result["edit"] = {"before": before[key], "after": after[key], "untouched": len(after) - 1}
        corrected = issue(db, folder, "corrected", "2026-12-13T14:20:00+08:00", "2026-11-30")
        refreshed = issue(db, folder, "reissue", "2026-12-13T14:25:00+08:00", monthly=True)
        ledger = web.ledger(db)
        for label, uid in [
            ("reissue", refreshed),
            ("corrected", corrected),
            ("second", first_id),
            ("month", month),
            ("original", old["id"]),
        ]:
            with closing(Repository(db)) as repo:
                md = load_report(repo, uid)["markdown"]
            open_summary(p, c.base + "/?workspace=review&report=" + uid, uid)
            art = p.locator("article[data-hz-report-id]")
            p.screenshot(path=folder / (label + ".png"))
            text = art.inner_text()
            data = web.download_report(p, md, folder / (label + ".md"))
            result["reports"][label] = dict(id=uid, text=text, **data)
        with closing(sqlite3.connect(db)) as conn:
            for rid, md in signatures.items():
                assert (
                    conn.execute(
                        "select markdown from joint_period_report where report_id=?", (rid,)
                    ).fetchone()[0]
                    == md
                )
        assert ledger == web.ledger(db) and after == independently(db)
        assert result["reports"]["original"]["sha256"] == old["download"]["sha256"]
        result.update(
            ledger=ledger,
            errors=c.proof["errors"],
            originals={k: sha256(v.encode()).hexdigest() for k, v in signatures.items()},
        )
        write(folder / "journey.json", result)
        web.copy_database(db, folder / "synthetic.sqlite3")


if __name__ == "__main__":
    base, destination = (Path(n).resolve() for n in sys.argv[1:])
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["CHROME"])
        continue_user(browser, base, destination, base / "second.sqlite3")
        browser.close()
