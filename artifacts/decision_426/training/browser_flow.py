"""Exercise the isolated application via loopback and reload through a second connection."""

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tests/integration"))
sys.path.insert(0, str(Path.cwd() / "artifacts/decision_425/training/scripts"))
sys.path.insert(0, str(Path.cwd() / "artifacts/decision_424/train/scripts"))
from browser import app, db_state, read_issues, web
from sample import ROW, attempt, extract, now, read, seed
from test_progress_slots_426 import seed_progress
from test_workbench_restrictions_426 import dual_template
from training_option_browser import select


def seed_case(svc, case):
    if case == "skip":
        return seed(svc, "normal")
    if case in ("left", "right"):
        dual = dual_template(svc, ["left", "right"])
        # Keep both sides inside the same recent range for the test clock.
        for day, side in ((25, "right"), (27, "left")):
            original = next(r for r in dual["history"] if r["condition"]["side"] == side)
            spec = dict(
                history=dual["history"],
                condition=original["condition"],
                plan={"load_value": 20},
                exercise_id=ROW,
            )
            attempt(svc, spec, day, side=side)
        return dual
    return dict(history=seed_progress(svc, case))


def fingerprint(c):
    return {
        k: hashlib.sha256(json.dumps(v, sort_keys=True).encode()).hexdigest()
        for k, v in db_state(c.database).items()
    }


def check_focus(locator):
    locator.evaluate("n=>n.scrollIntoView({block:'center'})")
    locator.focus()
    return locator.evaluate("""n=>{
        const box=n.getBoundingClientRect(), x=box.x+box.width/2, y=box.y+box.height/2;
        return {x:box.x,y:box.y,width:box.width,height:box.height,
        focused:document.activeElement===n,
        exposed:n.contains(document.elementFromPoint(x,y))};
    }""")


def progress(c, result, baseline):
    p = c.page
    before = fingerprint(c)
    p.goto(c.base + "/?workspace=progress")
    web.settled(p)
    p.get_by_role("combobox", name="查看场次", exact=True).wait_for()
    anchor = p.get_by_text("动作进展", exact=True).last
    anchor.evaluate("n=>n.scrollIntoView({block:'start'})")
    result["text"] = text = c.mark("progress")
    case = result["case"]
    if case == "cross":
        assert ("12 → 6" if baseline else "6 → 12") in text
        if not baseline:
            assert "17:06" in text and "17:09" in text
    elif case == "stopped":
        assert ("中止" in text) != baseline
        if not baseline:
            summary = p.locator("summary").filter(has_text="第 2 组原组").first
            result["focus"] = check_focus(summary)
            summary.press("Enter")
            p.get_by_text("打开这场训练", exact=True).last.wait_for()
            summary.evaluate("n=>n.scrollIntoView({block:'center'})")
            result["details"] = c.mark("original")
            stop = next(r for r in result["history"] if r["completion_state"] == "aborted")
            assert stop["set_uuid"] in result["details"]
            p.get_by_role("button", name="打开这场训练", exact=True).last.click()
            c.wait(lambda: c.testid("training-detail").is_visible())
            assert c.row(stop["set_uuid"]).is_visible()
            c.row(stop["set_uuid"]).evaluate("n=>n.scrollIntoView({block:'center'})")
            c.mark("linked")
    result["before"] = before
    result["after"] = fingerprint(c)
    assert before == result["after"]


def edit(c, result, baseline):
    case = result["case"]
    target_index = 1 if case == "right" else 0
    c.open()
    p = c.page
    inst = c.session["exercises"][target_index]
    iid = inst["id"]
    initial = inst["sets"][0]
    result["initial"] = extract(initial)
    c.clock(now(1))
    c.click("add-set", iid)

    def sets():
        return c.service_read(lambda svc: svc.get_session_exercise(iid)["sets"])

    c.wait(lambda: len(sets()) == 2)
    c.uid = sets()[-1]["set_uuid"]
    c.click("set-menu", c.uid)
    c.action("set-details", c.uid).click()
    p.get_by_role("button", name="跳过", exact=True).wait_for()
    if case != "skip":
        for label, value in [("重量 / 刻度", "8"), ("实际完成次数", "0")]:
            box = p.get_by_role("textbox", name=label, exact=True)
            box.fill(value)
            box.press("Tab")
            p.wait_for_timeout(550)
            web.settled(p)
        select(p, "实际单位", "kg")
    select(p, "组类型", "热身组")
    select(p, "停止原因", "疼痛/不适")
    p.locator("summary").filter(has_text="组前休息、余力").click()
    select(p, "此组疼痛/不适", "有")
    c.clock(now(2))
    key = p.get_by_role("button", name="跳过" if case == "skip" else "失败尝试 / 中止", exact=True)
    result["focus"] = check_focus(key)
    c.mark("edited")
    key.press("Enter")
    target = "skipped" if case == "skip" else "aborted"
    c.wait(lambda: c.current_row()["completion_state"] == target)
    p.wait_for_timeout(600)
    result["stop"] = stop = extract(c.current_row())
    assert stop["pain_flag"] and stop["stop_reason"] == "pain"
    if case == "skip":
        assert stop["started_at"] is stop["ended_at"] is None
    c.back()
    c.clock(now(3))
    c.wait(
        lambda: c.testid("session-review").get_attribute("data-review-status") in ("ready", "stale")
    )
    result["before_refresh"] = c.testid("session-review").get_attribute("data-review-status")
    c.click("refresh-advice")
    c.status("ready")
    if result["width"] == 320:
        c.frame.evaluate(
            "document.documentElement.style.setProperty('font-size','150%','important')"
        )
        p.wait_for_timeout(400)
        result["frame_font"] = c.frame.evaluate(
            "getComputedStyle(document.documentElement).fontSize"
        )
        assert result["frame_font"] == "24px"
    c.top()
    c.mark("reading")
    review = read_issues(c.database)[-1]
    today = review["today_reading"]
    result["plan"] = today["current_plan"]
    result["alert"] = today["alert"]
    result["instance"] = today["instance_id"]
    result["applicable"] = [
        a["local_applicability"]["candidate_permitted"] for a in review["actions"]
    ]
    result["visible"] = c.testid("today-reading").inner_text()
    if not baseline:
        assert not any(result["applicable"])
        assert today["instance_id"] == iid
        assert ("跳过" if case == "skip" else "左侧" if case == "left" else "右侧") in result[
            "visible"
        ]
        details = c.testid("today-reading").get_by_test_id("restricted-originals")
        summary = details.locator("summary")
        result["detail_focus"] = check_focus(summary)
        summary.press("Enter")
        details.evaluate("n=>n.scrollIntoView({block:'center'})")
        c.mark("original")
        result["original"] = details.inner_text()
        result["refs"] = details.locator("[data-history-set-id]").evaluate_all(
            "els=>els.map(n=>({...n.dataset,text:n.innerText}))"
        )
        assert result["refs"][0]["historySetId"] == stop["set_uuid"]
        assert result["refs"][0]["sourceInstance"] == iid
        assert int(result["refs"][0]["revision"]) == stop["revision"]
    result["plan_after"] = extract(read(c.database, initial["set_uuid"]))
    assert result["plan_after"] == result["initial"]
    if case == "skip" and not baseline:
        c.clock(now(4))
        c.uid = initial["set_uuid"]
        c.fill_row(c.uid, load="40", quantity="6", rir="3")
        c.complete_row(c.uid)
        c.wait(lambda: c.current_row()["completion_state"] == "completed")
        c.row(c.uid).evaluate("n=>n.scrollIntoView({block:'center'})")
        c.mark("manual")
        result["manual"] = extract(c.current_row())
        assert result["manual"]["planned"] == initial["planned"] and result["manual"]["reps"] == 6


def run(browser, dest, case, width, baseline, scratch):
    result = dict(case=case, width=width, browser=browser.version, baseline=baseline)
    with app(browser, scratch, width, lambda s: seed_case(s, case), now()) as c:
        result["history"] = [
            extract(r) for r in json.loads((scratch / "seed.json").read_text())["history"]
        ]
        c.page.emulate_media(color_scheme="light" if width == 390 else "dark")
        if width == 320:
            c.page.add_init_script("""document.addEventListener("DOMContentLoaded",()=>{
                const style=document.createElement('style');
                style.textContent='html{font-size:150%!important}';
                document.head.appendChild(style);
            })""")
        if case in ("skip", "left", "right"):
            edit(c, result, baseline)
        else:
            progress(c, result, baseline)
        result["steps"] = c.proof["steps"]
        for name in ("focus", "detail_focus"):
            if name in result:
                assert result[name]["focused"] and result[name]["exposed"]
        for step in result["steps"].values():
            for which in ("page", "frame"):
                dim = step[which]
                if dim:
                    assert dim["client"] == dim["width"], dim
        result["remote"] = c.proof["remote"]
        result["errors"] = c.proof["errors"]
        assert not result["remote"] and not result["errors"]
        result["root_fonts"] = [
            f.evaluate("getComputedStyle(document.documentElement).fontSize") for f in c.page.frames
        ]
        result["scheme"] = c.page.evaluate("matchMedia('(prefers-color-scheme: dark)').matches")
        assert result["history"] == [
            extract(read(c.database, r["set_uuid"])) for r in result["history"]
        ]
    dest.mkdir(exist_ok=False, parents=True)
    (dest / "proof.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    for shot in scratch.glob("*.png"):
        if shot.stem in ("reading", "original", "progress", "manual", "linked"):
            shutil.copy2(shot, dest / shot.name)


if __name__ == "__main__":
    dest, case, width, baseline = sys.argv[1:]
    with sync_playwright() as pw, TemporaryDirectory() as temp:
        browser = pw.chromium.launch(
            executable_path=os.environ["CHROME"], headless=True, args=["--no-sandbox"]
        )
        run(
            browser, Path(dest).resolve(), case, int(width), baseline == "before", Path(temp) / case
        )
        browser.close()
