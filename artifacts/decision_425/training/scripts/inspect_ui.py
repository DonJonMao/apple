"""Click the actual app with isolated storage. Export only selected synthetic readings."""

from pathlib import Path
import os, sys, json, hashlib, shutil
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright
from sample import seed, progress, read, extract, now
from training_option_browser import select

sys.path.insert(0, str(Path(os.environ["OLD"]) / "train/scripts"))
from browser import app, web, Flow, read_issues, db_state
import g

g.AFTER = True
g.instant = now


def capture(c, label, locator):
    dims = locator.bounding_box()
    return dict(
        label=label,
        rect=dims,
        text=locator.inner_text(),
        focused=locator.evaluate("n=>n===document.activeElement"),
        visible=dims
        and dims["x"] >= 0
        and dims["y"] >= 0
        and dims["y"] + dims["height"] <= 844
        and dims["x"] + dims["width"] <= c.proof["width"],
    )


def route(c):
    c.open()
    row = c.session["sets"][0]
    c.iid = row["session_exercise_id"]
    c.uid = row["set_uuid"]
    return row


def drafter(c):
    return {
        k: c.row(c.uid).locator('[data-field="' + k + '"]').input_value()
        for k in ("load_value", "reps", "rir")
    }


def side(c, out):
    row = route(c)
    other = c.other_page()
    old = Flow(other, c.database, c.output)
    old.base = c.base
    old.at = now()
    old.proof = c.proof
    old.uid = c.uid
    old.iid = c.iid
    old.session = c.session
    other.goto(c.base)
    other.get_by_role("button", name="继续本次训练").first.click()
    other.wait_for_timeout(2400)
    old.wait(
        lambda: (
            old.testid("strength-home").is_visible()
            or old.testid("training-workbench").is_visible()
        )
    )
    if old.testid("strength-home").is_visible():
        old.click("open-session")
    old.status("ready")
    assert g.show(old, "left")[0] == 1
    old.action("apply-review-option", old.uid).scroll_into_view_if_needed()
    old.mark("left-button")
    c.page.bring_to_front()
    g.gear(c, [17.5, 20, 22.5, 25], 4, side=True)
    other.bring_to_front()
    old.at = c.at
    g.apply(old, "stale", False)
    out["rejected"] = extract(c.current_row())
    other.context.close()
    c.page.bring_to_front()
    c.refresh()
    c.fill_row(c.uid, load="18", quantity="6", rir="3")
    out["draft_before"] = drafter(c)
    assert g.show(c, "right")[0] == 1
    btn = c.action("apply-review-option", c.uid)
    btn.scroll_into_view_if_needed()
    c.mark("right-button")
    out["button"] = capture(c, "button", btn)
    out["button"]["described_by"] = btn.get_attribute("aria-describedby")
    out["panel"] = capture(c, "option", c.frame.locator(".hz-option").first)
    if c.testid("option-target").count():
        out["target"] = capture(c, "target", c.testid("option-target").first)
    c.clock(now(8))
    c.click("apply-review-option", c.uid)
    c.wait(lambda: c.testid("adopted-plan").is_visible())
    c.page.wait_for_timeout(400)
    c.mark("accepted")
    out["adopted"] = capture(c, "result", c.testid("adopted-plan"))
    out["after"] = extract(c.current_row())
    assert out["after"]["planned"]["load_value"] == 22.5
    assert out["after"]["reps"] is None and out["after"]["load_value"] is None
    assert out["rejected"]["planned"] == row["planned"]
    if c.action("history-back").count():
        c.click("history-back")
    out["draft_after"] = drafter(c)
    assert out["draft_after"] == out["draft_before"]
    c.row(c.uid).scroll_into_view_if_needed()
    c.mark("retained")


def warm(c, out):
    initial = route(c)
    out["initial"] = extract(initial)
    details = c.testid("restricted-originals")
    if details.count():
        details.first.locator("summary").click()
        details.first.evaluate("n=>n.scrollIntoView({block:'center'})")
        out["details"] = capture(c, "detail", details.first)
        out["source"] = details.first.locator("[data-history-set-id]").evaluate_all(
            "els=>els.map(e=>({...e.dataset,text:e.innerText}))"
        )
        c.mark("originals")
    avail, reading = g.show(c, "review")
    out["available"] = avail
    if avail:
        c.action("apply-review-option", c.uid).scroll_into_view_if_needed()
        c.mark("offered")
    c.click("history-back")
    c.clock(now(6))
    c.fill_row(c.uid, load="42", quantity="6", rir="3")
    c.complete_row(c.uid)
    c.wait(lambda: c.current_row()["completion_state"] == "completed")
    c.row(c.uid).scroll_into_view_if_needed()
    c.mark("recorded")
    out["recorded"] = extract(c.current_row())
    assert out["recorded"]["planned"] == out["initial"]["planned"]
    assert out["recorded"]["reps"] == 6


def live(c, out):
    route(c)
    p = c.page
    c.clock(now(1))
    c.click("set-menu", c.uid)
    c.action("set-details", c.uid).click()
    p.get_by_role("button", name="失败尝试 / 中止", exact=True).wait_for()
    for label, text in [("重量 / 刻度", "24"), ("实际完成次数", "0")]:
        box = p.get_by_role("textbox", name=label, exact=True)
        box.fill(text)
        box.press("Tab")
        p.wait_for_timeout(500)
        web.settled(p)
    select(p, "实际单位", "kg")
    select(p, "停止原因", "疼痛/不适")
    select(p, "组类型", "热身组")
    c.mark("attempt")
    p.locator("summary").filter(has_text="组前休息、余力").click()
    select(p, "此组疼痛/不适", "有")
    c.clock(now(2))
    p.get_by_role("button", name="失败尝试 / 中止", exact=True).click()
    c.wait(lambda: c.current_row()["completion_state"] == "aborted")
    p.wait_for_timeout(800)
    c.mark("saved")
    original = out["aborted"] = extract(c.current_row())
    assert original["set_type"] == "warmup" and original["pain_flag"] and original["reps"] == 0
    c.back()
    c.clock(now(3))
    c.click("open-finish")
    c.click("confirm-end")
    c.wait(lambda: c.testid("training-detail").is_visible())
    c.mark("closed")
    assert original == extract(c.current_row())
    c.click("home")
    c.clock(now(4))
    c.wait(lambda: c.testid("strength-home").is_visible())
    c.click("open-plan")
    if not c.frame.get_by_label("已有计划").is_visible():
        c.frame.locator("summary").filter(has_text="使用已有计划").click()
    c.frame.get_by_label("已有计划").select_option(label="本次安排")
    c.frame.get_by_role("button", name="开始计划训练").click()
    c.status("ready")
    c.top()
    c.mark("again")
    (row,) = c.active()["sets"]
    c.uid = row["set_uuid"]
    c.iid = row["session_exercise_id"]
    out["initial"] = extract(row)
    details = c.testid("restricted-originals")
    if details.count():
        details.first.locator("summary").click()
        details.first.evaluate("n=>n.scrollIntoView({block:'center'})")
        out["details"] = capture(c, "detail", details.first)
        out["source"] = details.first.locator("[data-history-set-id]").evaluate_all(
            "els=>els.map(e=>({...e.dataset,text:e.innerText}))"
        )
        c.mark("originals")
    out["available"] = g.show(c, "review")[0]
    out["aborted_after"] = extract(read(c.database, original["set_uuid"]))
    assert out["aborted_after"] == original
    assert out["initial"]["planned"]["load_value"] == 60
    assert out["initial"]["reps"] is None


def fingerprint(c):
    db = db_state(c.database)
    return {
        name: dict(
            rows=len(rows),
            sha256=hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest(),
        )
        for name, rows in db.items()
    }


def choose_day(p, name, date):
    control = p.get_by_role("combobox", name=name, exact=True)
    control.click()
    p.get_by_role("option").filter(has_text=date).first.click()
    web.settled(p)
    p.wait_for_timeout(500)


def progress_page(c, out):
    p = c.page
    before = fingerprint(c)
    p.goto(c.base + "/?workspace=progress")
    web.settled(p)
    p.get_by_role("combobox", name="查看场次", exact=True).wait_for()

    def snap(label):
        p.get_by_role("combobox", name="查看场次", exact=True).evaluate(
            "e=>e.scrollIntoView({block:'center'})"
        )
        text = c.mark(label)
        out[label] = dict(
            selectors=p.get_by_test_id("stSelectbox").evaluate_all(
                'es=>es.map(e=>({value:e.querySelector("input")?.value,label:e.textContent}))'
            ),
            body=text,
            sources=p.locator('div[class*="st-key-progress_record_"]').evaluate_all(
                'els=>els.map(el=>el.className.split("st-key-progress_record_").pop().split(" ")[0])'
            ),
        )

    snap("start")
    choose_day(p, "查看场次", "11-25")
    snap("manual")
    btn = p.get_by_role("button", name="返回最近完成记录", exact=True)
    out["shortcut"] = bool(btn.count())
    if out["shortcut"]:
        btn.click()
        web.settled(p)
        p.wait_for_timeout(500)
        snap("back")
    if out["case"] in ("end", "earlier") and "并列" in out["start"]["body"]:
        if out["case"] == "end":
            choose_day(p, "查看场次", "14 次")
        elif p.get_by_role("combobox", name="比较场次", exact=True).count():
            choose_day(p, "查看场次", "11-28")
            choose_day(p, "比较场次", "14 次")
        snap("chosen")
    out["before"] = before
    out["after"] = fingerprint(c)
    assert before == out["after"]
    summary = p.locator("summary").filter(has_text="核对所选工作组及修订")
    if summary.count():
        summary.click()
        summary.evaluate("n=>n.scrollIntoView({block:'center'})")
        out["originals"] = c.mark("originals")
    if out["case"] == "single":
        p.get_by_role("button", name="打开本次原始训练", exact=True).click()
        c.wait(lambda: c.testid("training-detail").is_visible())
        c.mark("opened")
        out["actual_ids"] = c.frame.locator('[data-testid^="set-row-"]').evaluate_all(
            "els=>els.map(n=>n.dataset.setId)"
        )


def run(browser, dest, scenario, width):
    scratch = TemporaryDirectory()
    tmp = Path(scratch.name) / scenario
    pre = scenario in ("single", "end", "earlier")
    make = lambda s: progress(s, scenario) if pre else seed(s, scenario)
    out = dict(case=scenario, width=width, browser=browser.version)
    with app(browser, tmp, width, make, now()) as c:
        spec = json.loads((tmp / "seed.json").read_text())
        out["history"] = [extract(r) for r in spec["history"]]
        if pre:
            progress_page(c, out)
        elif scenario == "side":
            side(c, out)
        elif scenario == "live":
            live(c, out)
        else:
            warm(c, out)
        out["history_after"] = [extract(read(c.database, r["set_uuid"])) for r in spec["history"]]
        assert out["history"] == out["history_after"]
        out["steps"] = c.proof["steps"]
        out["errors"] = c.proof["errors"]
        out["remote"] = c.proof["remote"]
        out["reviews"] = [
            dict(
                id=i["review_id"],
                action=(i.get("today_reading") or {}).get("action"),
                checks=[
                    dict(
                        instance=a["instance_id"],
                        candidate=a["local_applicability"]["candidate_permitted"],
                        side=a["condition"].get("side"),
                        limits=a["local_applicability"]["limitations"],
                    )
                    for a in i["actions"]
                ],
            )
            for i in read_issues(c.database)
        ]
    dest.mkdir(exist_ok=False, parents=True)
    for shot in tmp.glob("*.png"):
        shutil.copy2(shot, dest / shot.name)
    (dest / "proof.json").write_text(json.dumps(out, indent=2, ensure_ascii=False))
    scratch.cleanup()
    print("completed", scenario, width, flush=True)


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = web.browser_launch(pw)
        run(
            browser,
            Path(sys.argv[1]).resolve(),
            sys.argv[2],
            int(sys.argv[3]) if len(sys.argv) > 3 else 390,
        )
        browser.close()
