"""Exercise real overview cards and work-slot evidence in an isolated local Chromium session."""

import argparse
import json
import os
import sqlite3
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import BrowserCheck, isolated_app

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from tests.muscle_judgment_fixture import BENCH, EQUIPMENT, _condition, training_clock


def seed(path):
    sets = {}
    with closing(Repository(path)) as repo:
        service = TrainingService(repo)
        with training_clock("2026-10-01T12:00:00+08:00"):
            name, kind, *_ = EQUIPMENT[BENCH]
            service.create_equipment(name, kind, equipment_id=name)
        for label, stamp, groups in (
            ("热身场", "2026-10-19T22:55:00+08:00", [("warmup", 4)]),
            ("跨日场", "2026-10-19T16:11:00Z", [("work", 11), ("work", 6)]),
            ("当次场", "2026-10-22T14:00:00+08:00", [("warmup", 5), ("work", 12), ("work", 7)]),
        ):
            with training_clock(stamp) as now:
                session = service.start_session(label, started_at=stamp)
                exercise = service.add_exercise(session["id"], BENCH, _condition(BENCH), populate_sets=False)
                for index, (role, reps) in enumerate(groups, 1):
                    now[0] += timedelta(minutes=2)
                    saved = service.add_set(exercise["id"], actual={
                        "set_type": role, "completion_state": "completed", "load_value": 39, "load_unit": "kg",
                        "reps": reps, "ended_at": now[0].isoformat(),
                    })
                    sets[label, index] = saved["set_uuid"]
                if label != "当次场":
                    now[0] += timedelta(minutes=2)
                    service.end_session(session["id"], ended_at=now[0].isoformat())
    return sets


def sql_records(db):
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute("""
            SELECT s.name,s.session_status,s.started_at,g.set_uuid,g.set_number,g.revision,
                   g.set_type,g.completion_state,g.reps,g.ended_at
            FROM strength_session s JOIN strength_set g ON g.session_id=s.id
            WHERE s.deleted_at IS NULL AND g.deleted_at IS NULL ORDER BY s.id,g.set_number""")]


def verify(browser, base, db, originals, out, width):
    touch = width < 500
    ctx = browser.new_context(viewport={"width": width, "height": 844}, timezone_id="Asia/Shanghai",
                              locale="zh-CN", is_mobile=touch, has_touch=touch)
    proof = {"width": width, "chromium": browser.version, "errors": [], "remote": []}

    def restrict(route):
        if route.request.url.startswith(base + "/"):
            route.continue_()
        else:
            proof["remote"].append(route.request.url.split("?")[0])
            route.abort()

    ctx.route("http**/*", restrict)
    page = ctx.new_page()
    page.set_default_timeout(12000)
    page.on("pageerror", lambda exc: proof["errors"].append(str(exc)))
    frame = BrowserCheck(page, db, out)
    cdp = ctx.new_cdp_session(page)
    records = sql_records(db)
    assert {(row["name"], row["set_number"]): row["set_uuid"] for row in records} == originals
    proof["sql_records"] = records

    def zoom():
        cdp.send("Emulation.setPageScaleFactor", {"pageScaleFactor": 2})
        assert page.evaluate("visualViewport.scale") == 2

    def normal_size():
        cdp.send("Emulation.setPageScaleFactor", {"pageScaleFactor": 1})
        assert page.evaluate("visualViewport.scale") == 1

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    def activate(item):
        item.scroll_into_view_if_needed()
        if touch:
            item.tap()
        else:
            item.press("Enter")

    def capture(name):
        page.wait_for_timeout(250)
        text = page.locator("body").inner_text()
        (out / f"{width}-{name}.txt").write_text(text)
        page.screenshot(path=out / f"{width}-{name}.png")
        if name != "failure":
            zoom()
            proof[name + "_scale"] = page.evaluate("visualViewport.scale")
            page.screenshot(path=out / f"{width}-{name}-2x.png")
            normal_size()
        proof[name] = page.evaluate("""() => [...document.querySelectorAll('html,body,[data-testid=stMain]')]
            .filter(e => e.scrollWidth>e.clientWidth+2).map(e=>[e.className,e.scrollWidth,e.clientWidth])""")
        assert not proof[name] and not page.get_by_test_id("stException").count()
        return text

    try:
        page.goto(base + "/?workspace=overview")
        button("2026-10-20 · 跨日场").wait_for(timeout=40000)
        text = capture("overview")
        assert text.index("2026-10-20 · 跨日场") < text.index("2026-10-19 · 热身场")
        for label, included, excluded in (
            ("已记录工作组", ("当次场", "跨日场"), "热身场"),
            ("完成训练", ("跨日场", "热身场"), "当次场"),
        ):
            activate(button("查看" + label))
            for name in included:
                button("打开原场 · " + name).wait_for()
            assert not button("打开原场 · " + excluded).count()
            expand = page.locator("summary").filter(has_text="核对原始序号与修订")
            expect(expand).to_have_count(2)
            for summary in expand.all():
                activate(summary)
            visible = capture(label)
            for row in records:
                counted = (row["session_status"] == "completed" if label == "完成训练"
                           else row["set_type"] == "work") and row["completion_state"] == "completed"
                ref = f"原序号 {row['set_number']} · 原组 {row['set_uuid']} · 修订 {row['revision']}"
                assert (ref in visible) == counted, (label, row)
                assert (row["set_uuid"] in visible) == counted, (label, row)
            if label == "已记录工作组":
                page.reload()
                button("打开原场 · 跨日场").wait_for()
                activate(button("打开原场 · 跨日场"))
                frame.wait(lambda: frame.testid("training-detail").is_visible())
                assert "跨日场" in frame.testid("training-detail").inner_text()
                capture("session")
                page.get_by_text("训练明细", exact=True).first.click()
                button("返回总览卡片").wait_for()
            activate(button("返回总览卡片"))
            button("查看完成训练").wait_for()
        page.goto(base + "/?workspace=progress")
        page.get_by_text("核对所选工作组及修订", exact=True).wait_for()
        disclosure = page.locator("summary").filter(has_text="核对所选工作组及修订")
        disclosure.scroll_into_view_if_needed()
        zoom()
        disclosure.focus()
        disclosure.press("Enter")
        expect(page.get_by_text(originals["跨日场", 1], exact=False).first).to_be_visible()
        proof["progress_expansion_scale"] = page.evaluate("visualViewport.scale")
        assert proof["progress_expansion_scale"] == 2
        normal_size()
        text = capture("progress")
        assert "11 → 12 次" in text and "6 → 7 次" in text
        for key, identity in originals.items():
            counted = key[0] != "热身场" and key != ("当次场", 1)
            assert (identity in text) == counted, key
        activate(button("打开比较场次原始训练"))
        frame.wait(lambda: frame.testid("training-detail").is_visible())
        assert "跨日场" in frame.testid("training-detail").inner_text()
        assert sql_records(db) == records
        assert not proof["errors"] and not proof["remote"]
        proof["passed"] = True
    except Exception:
        capture("failure")
        raise
    finally:
        (out / f"{width}.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2))
        ctx.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--widths", nargs="+", type=int, default=[1440, 390, 320])
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    root = Path(__file__).resolve().parents[1]
    with TemporaryDirectory() as tmp, sync_playwright() as driver:
        folder = Path(tmp)
        db = folder / ".local/healthzip.sqlite3"
        originals = seed(db)
        script = folder / "clock.py"
        script.write_text("import runpy\nfrom datetime import datetime\n"
                          "from healthzip.analytics import workspace_summary as s\n"
                          "class Clock(datetime):\n @classmethod\n def now(cls,tz=None):\n"
                          "  at=datetime.fromisoformat('2026-10-23T16:30:00+08:00')\n"
                          "  return at.astimezone(tz) if tz else at.replace(tzinfo=None)\n"
                          "s.datetime=Clock\n"
                          f"runpy.run_path({str(root / 'app.py')!r},run_name='__main__')\n")
        browser = driver.chromium.launch(executable_path=os.getenv("CHROME"))
        with isolated_app(root, folder, script=script) as base:
            for width in args.widths:
                verify(browser, base, db, originals, args.output, width)
                print(width, "passed", flush=True)
        browser.close()


if __name__ == "__main__":
    main()
