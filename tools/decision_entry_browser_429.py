"""Check the real strength page, using only independent synthetic KIT replays.

Run from the tree being verified. Set PYTHONPATH to src:.:tools:tests/training,
and CHROME if Playwright needs a custom Chromium executable. Invoke as
python tools/decision_entry_browser_429.py OUT/strength DEST [--before].
"""

import argparse
import json
import os
import sqlite3
from contextlib import chdir, closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import BrowserCheck, isolated_app
from training_reader_browser import clocked, read_issues

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from tests import pretraining_fixture_419 as pre
from tests.muscle_judgment_fixture import BENCH, CHEST, training_clock

ROOT = Path.cwd()


def init(db, src, name):
    source = src / name / ".local" / "healthzip.sqlite3"
    with (
        closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as conn,
        closing(Repository(db)) as repo,
    ):
        conn.backup(repo.conn)
        svc = TrainingService(repo)
        prev = svc.get_session(svc.list_sessions()[0]["session_uuid"])["exercises"][0]
        with training_clock(pre.START):
            plan = svc.create_template(
                "模拟卧推计划",
                [dict(exercise_id=BENCH, condition=prev["condition"], targets=prev["planned"])],
                template_goals={"muscle_target_ids": [CHEST]},
            )
            s = svc.start_session(template_id=plan["id"])
        pre._save_state(repo, "2026-12-05T17:05:00+08:00", fatigue=0, pain="denied", muscle="chest")
        return s


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2))


def travel(browser, src, out, name, width, phase):
    path = out / phase / (name + "-" + str(width))
    path.mkdir(exist_ok=True, parents=True)
    proof = {
        "phase": phase,
        "case": name,
        "width": width,
        "chrome": browser.version,
        "errors": [],
        "remote": [],
    }
    with TemporaryDirectory() as temp, chdir(temp):
        folder = Path(temp)
        db = folder / ".local" / "healthzip.sqlite3"
        s = init(db, src, name) if name != "picker" else None
        script = clocked(ROOT, folder)
        if name == "picker":
            (folder / "instant.txt").write_text("2026-12-21T11:00:00+08:00")
        script.write_text(
            script.read_text().replace(
                "def now(): return Path('instant.txt').read_text()",
                """from datetime import timedelta
import time
def now():
    p=Path("instant.txt")
    return (datetime.fromisoformat(p.read_text())+timedelta(seconds=time.time()-p.stat().st_mtime)).isoformat()""",
            )
        )
        with isolated_app(ROOT, folder, script=script) as base:
            ctx = browser.new_context(
                viewport={"width": width, "height": 844 if width <= 390 else 900},
                timezone_id="Asia/Shanghai",
                locale="zh-CN",
                has_touch=width <= 390,
                is_mobile=width <= 390,
            )
            ctx.route(
                "http**/*",
                lambda r: (
                    r.continue_()
                    if r.request.url.startswith(base + "/")
                    else (proof["remote"].append(r.request.url.split("?")[0]), r.abort())[-1]
                ),
            )
            page = ctx.new_page()
            page.on("pageerror", lambda e: proof["errors"].append(str(e)))
            page.set_default_timeout(15000)
            c = BrowserCheck(page, db, path)

            def mark(label):
                page.wait_for_timeout(240)
                frame = c.frame
                reading = frame.locator("#app").inner_text()
                (path / (label + ".txt")).write_text(reading)
                page.screenshot(path=str(path / (label + ".png")))
                for f in (page, frame):
                    dims = f.evaluate(
                        """()=>({width:document.documentElement.scrollWidth,viewport:document.documentElement.clientWidth})"""
                    )
                    assert dims["width"] <= dims["viewport"] + 1, dims
                assert not proof["errors"], proof
                return reading

            try:
                page.goto(base + "/?workspace=strength")
                if name == "picker":
                    picker(c, proof, mark)
                else:
                    template(c, proof, mark, db, s, ctx, page, name, width, phase)
                assert not proof["remote"] and not proof["errors"]
                proof["passed"] = True
                print(phase, name, width, "PASS", flush=True)
            except Exception:
                (path / "error.txt").write_text(
                    "\n".join(
                        f.locator("body").inner_text() for f in page.frames if not f.is_detached()
                    )
                )
                page.screenshot(path=str(path / "error.png"))
                raise
            finally:
                save(path / "result.json", proof)
                ctx.close()


def template(c, proof, mark, db, s, ctx, page, name, width, phase):
    c.wait(lambda: c.testid("continue-training").is_visible())
    c.click("open-session")
    c.wait(
        lambda: c.testid("session-review").get_attribute("data-review-status") == "ready", "signed"
    )
    c.idle()
    review = read_issues(db)[-1]
    today = review["today_reading"]
    first = s["sets"][0]["set_uuid"]
    fourth = s["sets"][3]["set_uuid"]
    page.get_by_test_id("stMain").evaluate("e=>e.scrollTop=0")
    mark("first")
    screen = c.testid("today-reading").inner_text()
    proof.update(
        visible=screen,
        version=today["version"],
        signed=today["action"],
        first=first,
        fourth=fourth,
        task=today["set_position"],
    )
    record = c.action("record-next").first
    assert record.get_attribute("data-set-id") == first
    later = c.testid("review-later").first
    if phase != "before":
        assert all(v in screen for v in ("第 4 组", "6 次", "26 次", "180 秒", "2 次")), screen
        assert later.get_attribute("data-set-id") == fourth
    if later.count():
        later.focus()
        page.keyboard.press("Enter")
        detail = later.locator("..")
        assert detail.get_attribute("open") is not None
        mark("evidence")
        proof["refs"] = detail.locator("[data-source-id]").evaluate_all(
            "ns=>ns.map(n=>({...n.dataset,text:n.innerText}))"
        )
        expected = today["later_observation"]
        ids = [
            (r["id"], r["revision"])
            for r in expected["records"]
            + (expected.get("recorded_sets") or expected.get("preceding_sets") or [])
        ]
        assert [(r["sourceId"], int(r["revision"])) for r in proof["refs"]] == ids
        page.keyboard.press("Escape")
        assert detail.get_attribute("open") is None
    record.click()
    c.wait(
        lambda: c.frame.evaluate("document.activeElement.dataset.set") == first, "first position"
    )
    proof["record_landing"] = c.frame.evaluate("document.activeElement.dataset.set")
    mark("record")
    if phase != "before" and name == "plan_no_start" and width == 390:
        c.fill_row(first, load="60", quantity="11", rir="2")
        c.action("start-set", first).tap()
        c.idle()
        a = c.active()["sets"][0]
        assert a["started_at"] and a["completion_state"] == "in_progress", a
        mark("running")
        c.click("cancel-set-start", first)
        b = c.active()["sets"][0]
        assert b["started_at"] is None and b["completion_state"] == "draft"
        # Offline action with no WebSocket, followed by a full page reconnect.
        ctx.set_offline(True)
        c.action("start-set", first).tap()
        page.wait_for_timeout(350)
        pending = c.frame.evaluate(
            "JSON.parse(localStorage.getItem(Object.keys(localStorage).find(k=>k.startsWith('healthzip.strength.v1:')))).pending"
        )
        proof["offline_pending"] = pending
        assert pending and pending["command"]["action"] == "start_set"
        assert c.active()["sets"][0] == b
        ctx.set_offline(False)
        page.reload()
        c.wait(
            lambda: c.action("retry").count() or c.action("cancel-set-start", first).count(),
            "retry",
        )
        if c.action("retry").count():
            c.action("retry").first.tap()
        c.idle()
        c.wait(lambda: c.action("cancel-set-start", first).count(), "start restored")
        restored = c.active()["sets"][0]
        assert restored["revision"] == b["revision"] + 1
        assert datetime.fromisoformat(restored["started_at"]) == datetime.fromisoformat(
            pending["command"]["payload"]["started_at"].replace("Z", "+00:00")
        ), (restored["started_at"], pending)
        assert c.row(first).locator('[data-field="reps"]').input_value() == "11"
        c.complete_row(first)
        d = c.active()["sets"][0]
        assert (
            d["completion_state"] == "completed"
            and d["reps"] == 11
            and d["rir"] == 2
            and d["started_at"] == restored["started_at"]
            and d["ended_at"]
        )
        c.action("completed-noop", first).dblclick()
        assert c.active()["sets"][0] == d
        second = s["sets"][1]["set_uuid"]
        c.fill_row(second, load="60", quantity="8", rir="2")
        c.complete_row(second)
        quick = c.active()["sets"][1]
        assert (
            quick["completion_state"] == "completed"
            and not quick["started_at"]
            and quick["ended_at"]
        )
        mark("completed")
        proof["recordings"] = [
            {
                k: r.get(k)
                for k in (
                    "set_uuid",
                    "revision",
                    "completion_state",
                    "started_at",
                    "ended_at",
                    "reps",
                    "rir",
                )
            }
            for r in (a, b, restored, d, quick)
        ]


def picker(c, proof, mark):
    choices = [
        ("后蹲", "barbell_back_squat", "group.quadriceps"),
        ("罗马尼亚硬拉", "barbell_romanian_deadlift", "muscle.gluteus_maximus"),
        ("腿弯举", "lying_leg_curl", "group.hamstrings"),
        ("提踵", "standing_calf_raise", "group.triceps_surae"),
        ("平板支撑", "plank", "region.trunk"),
        ("后蹲", "barbell_back_squat", ""),
    ]
    c.wait(lambda: c.testid("start-training").is_visible())
    c.testid("start-training").tap()
    c.testid("add-exercises").tap()
    c.wait(lambda: c.testid("catalog-search").is_visible())
    records = []
    proof["choices"] = records
    for i, (query, key, target) in enumerate(choices):
        key = "psa.ex." + key
        if i:
            c.testid("add-exercises").tap()
            c.wait(lambda: c.testid("catalog-search").is_visible())
        c.idle()
        target_select = c.frame.locator('select[data-local="catalogTarget"]')
        assert target_select.input_value() == ""
        if target:
            target_select.tap()
            target_select.select_option(target)
        c.testid("catalog-search").fill(query)
        c.wait(
            lambda: (
                c.action("catalog-select", key).count() == 1
                and c.frame.locator(".catalog-list").get_attribute("data-catalog-query") == query
            )
        )
        c.idle()
        assert target_select.input_value() == target
        label = target_select.locator("option:checked").inner_text()
        if not i:
            mark("select")
        c.action("catalog-select", key).tap()
        c.wait(lambda: c.testid("training-workbench").is_visible())
        c.idle()
        current = c.active()
        assert len(current["exercises"]) == i + 1
        exercise = current["exercises"][-1]
        assert exercise["catalog_id"] == key
        assert exercise["planned"].get("muscle_target_ids", []) == ([target] if target else [])
        assert exercise["reviewed_anatomy_snapshot"] is None
        assert not exercise["condition"].get("load_basis_confirmed")
        controls = c.testid("free-record-" + exercise["id"])
        assert controls.is_visible()
        if not i:
            controls.locator('[data-control="weight"]').tap()
            form = c.testid("condition-form-" + exercise["id"])
            form.locator('[data-condition="load_basis"]').select_option("external_total_kg")
            mark("conditions")
            c.action("free-submit", exercise["id"]).tap()
            c.idle()
            saved = c.active()["exercises"][0]
            assert saved["planned"]["muscle_target_ids"] == [target]
            assert saved["condition"]["load_basis_confirmed"]
            assert not saved["condition"].get("equipment_instance_id")
            assert saved["sets"][0]["completion_state"] == "draft"
        title = c.testid("exercise-card-" + exercise["id"]).locator(".exercise-header")
        assert (
            ("动作目标 · " + label in title.inner_text())
            if target
            else ("动作目标" not in title.inner_text())
        )
        title.evaluate('node=>node.scrollIntoView({block:"center"})')
        mark("added-" + str(i))
        records.append(dict(exercise=key, selected=target, label=label, heading=title.inner_text()))
    c.page.reload()
    c.wait(lambda: c.testid("training-workbench").is_visible())
    c.idle()
    assert c.active()["exercises"] == current["exercises"]
    mark("reopened")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("strength", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--before", action="store_true")
    parser.add_argument("--picker-only", action="store_true")
    args = parser.parse_args()
    phase = "before" if args.before else "after"
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv("CHROME"))
        cases = (
            []
            if args.picker_only
            else [
                (name, w)
                for w in (390, 1440)
                for name in ("plan_no_start", "plan_full", "plan_quick")
            ]
        )
        if not args.before:
            cases.append(("picker", 390))
        for name, w in cases:
            travel(browser, args.strength.resolve(), args.out.resolve(), name, w, phase)
        browser.close()


if __name__ == "__main__":
    main()
