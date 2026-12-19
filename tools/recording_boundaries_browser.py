"""Actual Streamlit operations checked against independent SQLite rows in disposable databases."""

import argparse
import json
import os
import sqlite3
from contextlib import chdir, closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright
from recording_reliability_browser import dimensions
from strength_workbench_browser_check import BrowserCheck, isolated_app
from training_reader_browser import clocked

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from tests.muscle_judgment_fixture import EQUIPMENT, INCLINE, _condition, training_clock

ACTUAL = "2026-12-05T15:11:00+08:00"


def seed(db):
    with closing(Repository(db)) as repo, training_clock("2026-12-05T15:00:00+08:00") as clock:
        svc = TrainingService(repo)
        label, kind, *_ = EQUIPMENT[INCLINE]
        svc.create_equipment("合成器具", kind, equipment_id=label)
        src = _condition(INCLINE)
        src["implement_count"] = 2
        previous = svc.start_session("结束场")
        original = svc.add_exercise(previous["id"], INCLINE, src)
        warmup = svc.add_set(original["id"], {
            "load_value": 20, "load_unit": "kg", "reps": 8, "set_type": "warmup",
            "completion_state": "completed", "ended_at": "2026-12-05T15:07:00+08:00",
        })
        draft = svc.add_set(original["id"])
        clock[0] = datetime.fromisoformat("2026-12-05T15:20:00+08:00")
        svc.end_session(previous["id"])
        clock[0] = datetime.fromisoformat("2026-12-05T17:00:00+08:00")
        current = svc.start_session("本次")
        item = svc.add_exercise(current["id"], INCLINE, {**src, "load_basis": "dumbbells_total_kg"})
        svc.add_set(item["id"])
        return previous["id"], warmup["set_uuid"], draft["set_uuid"], current["id"], item["id"]


def run(browser, output, width):
    root = Path.cwd()
    output.mkdir(parents=True, exist_ok=True)
    proof = {"version": browser.version, "width": width, "errors": [], "remote": []}
    with TemporaryDirectory() as tmp, chdir(tmp):
        folder = Path(tmp)
        db = folder / ".local/healthzip.sqlite3"
        old, warmup, draft, current, item = seed(db)

        def sql(query, *args):
            with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
                conn.row_factory = sqlite3.Row
                return [dict(row) for row in conn.execute(query, args)]

        with isolated_app(root, folder, script=clocked(root, folder)) as base:
            ctx = browser.new_context(viewport={"width": width, "height": 844},
                                      timezone_id="Asia/Shanghai", locale="zh-CN",
                                      is_mobile=width < 500, has_touch=width < 500)
            ctx.route("http**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/")
                      else (proof["remote"].append(r.request.url.split("?")[0]), r.abort())[-1])
            page = ctx.new_page()
            page.set_default_timeout(10000)
            page.on("pageerror", lambda error: proof["errors"].append(str(error)))
            c = BrowserCheck(page, db, output)

            def shot(key, node):
                node.evaluate("e=>e.scrollIntoView({block:'center'})")
                page.wait_for_timeout(300)
                proof[key] = dimensions(page, c.frame)
                c.screenshot(f"{key}.png")

            try:
                page.goto(base + "/?workspace=strength")
                c.wait(lambda: c.testid("training-workbench").is_visible()
                       or c.testid("continue-training").is_visible())
                if c.testid("continue-training").count():
                    c.click("open-session", str(current))
                c.click("history", item)
                c.click("copy-history", warmup)
                prompt = c.testid("confirm-copy")
                assert "40 kg" in prompt.inner_text() and "热身" in prompt.inner_text()
                shot("copy_preview", prompt)
                c.click("confirm-copy", warmup)
                copied = sql("SELECT set_uuid,set_type,completion_state,reps,load_value,load_basis "
                             "FROM strength_set WHERE session_id=? ORDER BY id", current)
                assert len(copied) == 2
                row = proof["copy"] = copied[-1]
                assert row["set_type"] == "warmup" and row["completion_state"] == "draft"
                assert float(row["load_value"]) == 40 and row["load_basis"] == "dumbbells_total_kg"
                assert row["reps"] == 8
                c.click("home")
                c.click("open-session", str(old))
                c.click("set-menu", draft)
                c.click("edit-completed", draft)
                c.row(draft).locator('[data-field="reps"]').fill("9")
                c.complete_row(draft)
                assert c.row(draft).locator(".row-error").is_visible()
                assert sql("SELECT ended_at FROM strength_set WHERE set_uuid=?", draft) == [{"ended_at": None}]
                c.row(draft).locator('[data-field="ended_at"]').fill(ACTUAL)
                shot("late_entry", c.row(draft))
                c.complete_row(draft)
                fact, = sql("SELECT ended_at,available_at,reps,completion_state FROM strength_set WHERE set_uuid=?", draft)
                proof["corrected"] = fact
                assert fact["ended_at"] == ACTUAL and fact["available_at"] > ACTUAL
                assert fact["reps"] == 9 and fact["completion_state"] == "completed"
                c.click("session-more")
                c.click("delete-session")
                with training_clock("2026-12-05T17:10:00+08:00"):
                    c.service_read(lambda svc: svc.edit_set(warmup, {"reps": 5}, base_revision=1))
                c.click("confirm-delete-session")
                assert sql("SELECT deleted_at FROM strength_session WHERE id=?", old) == [{"deleted_at": None}]
                assert "未删除" in c.testid("operation-status").inner_text()
                shot("stale_deletion", c.testid("operation-status"))
                c.click("home")
                c.click("open-session", str(current))
                c.click("open-finish")
                c.frame.locator('[data-local="finish.session_rpe"]').fill("9")
                c.frame.locator('[data-local="finish.duration_minutes"]').fill("45")
                with training_clock("2026-12-05T17:10:00+08:00"):
                    c.service_read(lambda svc: svc.end_session(current, session_rpe=6, rpe_scale="cr10",
                                                               duration_seconds=1800, duration_protocol="elapsed"))
                c.click("confirm-end")
                c.click("review-form-conflict", "finish")
                saved = c.frame.locator(".conflict-panel")
                assert "整场评分 6" in saved.inner_text() and "30 分钟" in saved.inner_text()
                assert c.frame.locator('[data-local="finish.session_rpe"]').input_value() == "9"
                assert c.frame.locator('[data-local="finish.duration_minutes"]').input_value() == "45"
                proof["saved_feedback"] = sql("SELECT session_rpe,duration_seconds FROM strength_session WHERE id=?", current)
                assert proof["saved_feedback"] == [{"session_rpe": 6, "duration_seconds": 1800}]
                shot("finish_conflict", saved)
                previous = sql("SELECT ended_at FROM strength_session WHERE id=?", current)
                c.click("rebase-form", "finish")
                c.click("confirm-end")
                proof["revised_feedback"] = sql(
                    "SELECT session_rpe,duration_seconds,ended_at FROM strength_session WHERE id=?", current)
                assert proof["revised_feedback"] == [dict(previous[0], session_rpe=9, duration_seconds=2700)]
                shot("feedback_corrected", c.testid("session-result"))
                assert not proof["errors"] and not proof["remote"]
                proof["passed"] = True
            except Exception:
                page.screenshot(path=str(output / "failure.png"))
                (output / "failure.txt").write_text("\n".join(f.locator("body").inner_text() for f in page.frames))
                raise
            finally:
                (output / "result.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2))
                ctx.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--width", type=int, action="append")
    args = parser.parse_args()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.getenv("CHROME"))
        for width in args.width or (320, 390, 1440):
            run(browser, args.output.resolve() / str(width), width)
            print(width, "PASS", flush=True)
        browser.close()
