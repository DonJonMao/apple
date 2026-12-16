"""Drive the production workbench against a disposable on-disk synthetic fixture."""

import argparse
import hashlib
import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path.cwd() / "artifacts/decision_424/train/scripts"))
from browser import app, read_issues, web, write
from record_navigation_browser import expected, landing

from artifacts.decision_425.periods.build import independently
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from tests import decision_fixture_421 as flow
from tests.integration.test_monthly_followup_handoff import CHECK


def original(db, uid):
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        return dict(
            conn.execute(
                """
           SELECT set_uuid, session_id, session_exercise_id, revision, completion_state,
                  load_value, load_unit, reps, rir, rest_recorded_s, rest_recorded_method,
                  started_at, ended_at FROM strength_set WHERE set_uuid=?""",
                (uid,),
            ).fetchone()
        )


def trial(browser, case, data, dest, width):
    dest.mkdir(parents=True)

    def setup(svc):
        with patch.object(flow, "inputs", return_value=data):
            snapshot = flow.build(svc.repo, "A", issue=False)
        for key, doc in snapshot["reports"].items():
            content = doc["markdown"].encode()
            (dest / (key + ".md")).write_bytes(content)
            write(
                dest / (key + ".json"),
                dict(
                    report=doc["report_id"],
                    cutoff=doc["cutoff_time"],
                    sha256=hashlib.sha256(content).hexdigest(),
                ),
            )
        return snapshot["session"]

    with TemporaryDirectory() as d, app(browser, Path(d) / case, width, setup, CHECK) as c:
        dest_db = dest / ".local/healthzip.sqlite3"
        p = c.page
        p.emulate_media(color_scheme="dark" if width == 1440 else "light")
        p.goto(c.base + "/?workspace=strength")
        c.wait(lambda: c.testid("continue-training").is_visible())
        c.click("open-session")
        c.status("ready")
        c.top()
        start = c.mark("start")
        (signed,) = read_issues(c.database)
        initial = c.active()
        first = expected(initial, 1, 1)
        before = independently(c.database)
        checks = {}
        focus = landing(c, "record-next", "landing", first, checks)
        assert checks["landing-target"] and checks["landing-visible"], checks
        assert independently(c.database) == before
        c.mark("focus")
        values = {"eight": [11, 8, 7, 8], "five": [11, 8, 7, 5], "early": [11]}[case]
        saved = []
        for index, n in enumerate(values):
            uid = expected(initial, 1, index + 1)["set"]
            stamp = f"2026-12-05T17:{14 + 4 * index:02d}:00+08:00"
            c.clock(stamp)
            c.fill_row(uid, load="60", quantity=str(n), rir="2")
            if index:
                c.row(uid).locator('[data-field="rest_recorded_s"]').fill("180")
            c.row(uid).evaluate("e=>e.scrollIntoView({block:'center'})")
            c.mark(f"input-{index + 1}")
            c.complete_row(uid)
            c.status("locked")
            row = original(c.database, uid)
            assert (
                row["reps"] == n
                and row["rir"] == 2
                and row["load_unit"] == "kg"
                and float(row["load_value"]) == 60
            ), row
            assert (
                row["completion_state"] == "completed"
                and not row["started_at"]
                and row["ended_at"] == stamp
            ), row
            assert row["rest_recorded_s"] == (180 if index else None) and row[
                "rest_recorded_method"
            ] == ("manual" if index else None)
            assert row["revision"] == before[uid]["revision"] + 1
            saved.append(row)
        c.clock("2026-12-05T17:35:00+08:00")
        c.click("open-finish")
        assert c.testid("finish-summary").locator("strong").all_text_contents() == [
            str(len(values)),
            "1",
            str(11 - len(values)),
        ]
        c.mark("finish")
        c.click("confirm-end")
        c.wait(
            lambda: (
                c.service_read(lambda svc: svc.get_session(initial["id"]))["session_status"]
                == "completed"
            )
        )
        end = c.mark("ended")
        assert read_issues(c.database) == [signed]
        assert [original(c.database, r["set_uuid"]) for r in saved] == saved
        raw = independently(c.database)
        assert {k for k in raw if raw[k] != before[k]} == {r["set_uuid"] for r in saved}
        for key in ("week", "month"):
            with closing(Repository(c.database)) as repo:
                rid = json.loads((dest / (key + ".json")).read_text())["report"]
                assert (
                    load_report(repo, rid)["markdown"].encode()
                    == (dest / (key + ".md")).read_bytes()
                )
        write(dest / "raw.json", raw)
        result = dict(
            case=case,
            checks=checks,
            landing=focus,
            review_id=signed["review_id"],
            steps=c.proof["steps"],
            width=width,
            browser=browser.version,
            start=start,
            rows=saved,
            end=end,
            errors=c.proof["errors"],
            remote=c.proof["remote"],
        )
        write(dest / "quick.json", result)
        write(dest / "review.json", signed["today_reading"])
        for item in c.output.glob("*.png"):
            (dest / item.name).write_bytes(item.read_bytes())
        dest_db.parent.mkdir()
        web.copy_database(c.database, dest_db)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("case", choices=("eight", "five", "early"))
    parser.add_argument("--width", type=int, default=390)
    args = parser.parse_args()
    data = json.loads(args.source.read_text())["main"]["baseline"]
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["CHROME"], args=["--no-sandbox"])
        trial(browser, args.case, data, args.out.resolve() / args.case, args.width)
        browser.close()
