"""An independent cold-start trip from overview into and back out of an active session."""

import json
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import BrowserCheck

out = Path(sys.argv[1]).resolve()
out.mkdir()
sys.path.insert(0, str(out.parent / "Cdriver"))
import calendar_app  # noqa: E402

calendar_app.SUNDAY = datetime.fromisoformat("2026-12-14T17:00:00+08:00")
db = out / ".local/healthzip.sqlite3"
results = []


def settle():
    p.wait_for_timeout(410)
    p.get_by_test_id("stStatusWidget").wait_for(state="hidden", timeout=30000)
    p.wait_for_timeout(260)


def overview(label):
    p.get_by_role("button", name="菜单 · ").first.click()
    p.get_by_test_id("stPopoverBody").get_by_role("button", name="总览", exact=True).first.click()
    settle()
    p.get_by_test_id("stMain").evaluate("el=>el.scrollTop=0")
    p.wait_for_timeout(200)
    txt = p.locator("body").inner_text()
    p.screenshot(path=out / (label + ".png"))
    (out / (label + ".txt")).write_text(txt)
    with sqlite3.connect("file:" + str(db) + "?mode=ro", uri=True) as con:
        state = con.execute(
            "SELECT session_uuid,session_status,started_at,ended_at FROM strength_session"
        ).fetchall()
        sets = con.execute(
            "SELECT set_uuid,revision,reps,load_value,rir,ended_at FROM strength_set"
        ).fetchall()
    results.append(
        dict(
            label=label,
            state=state,
            sets=sets,
            visible=p.evaluate(
                """()=>Array.from(document.querySelectorAll('p,h2,h3')).filter(e=>{let b=e.getBoundingClientRect();return b.width>0 && b.top>=0 && b.bottom<=innerHeight}).map(x=>x.innerText)"""
            ),
        )
    )
    (out / "resume.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))
    print(label, state, sets, flush=True)
    return txt


with calendar_app.isolated_app(Path.cwd(), out) as base, sync_playwright() as pw:
    browser = pw.chromium.launch(
        executable_path=os.environ["CHROME"],
        headless=True,
        args=["--no-sandbox", "--disable-dev-shm-usage"],
    )
    p = browser.new_page(
        viewport=dict(width=390, height=844), timezone_id="Asia/Shanghai", color_scheme="light"
    )
    p.route(
        "http**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort()
    )
    p.clock.install(time=calendar_app.SUNDAY)
    p.set_default_timeout(8500)
    p.goto(base + "/")
    p.locator("footer.app-footer").wait_for(timeout=30000)
    settle()
    p.get_by_role("button", name="开始训练", exact=True).click()
    c = BrowserCheck(p, db, out)
    c.wait(lambda: c.testid("start-training").is_visible())
    c.testid("start-training").click()
    c.wait(lambda: c.testid("add-exercises").first.is_visible())
    c.testid("add-exercises").first.click()
    c.testid("catalog-search").fill("杠铃卧推")
    c.wait(lambda: c.frame.locator(".catalog-card").count() == 1)
    c.frame.locator(".catalog-card").get_by_role("button", name="添加", exact=True).click()
    c.wait(lambda: c.frame.locator(".exercise-card").count() == 1)
    uid = c.active()["sets"][0]["set_uuid"]
    c.fill_row(uid, load="37.5", quantity="7", rir="0")
    c.complete_row(uid)
    c.wait(lambda: c.active()["completed_sets"] == 1)
    assert "0 次" in overview("active")
    p.get_by_role("button", name="继续本次训练", exact=True).click()
    c.wait(
        lambda: c.testid("continue-training").is_visible() or c.testid("end-training").is_visible()
    )
    if c.testid("continue-training").is_visible():
        c.testid("continue-training").click()
    c.wait(lambda: c.testid("end-training").is_visible())
    assert c.active()["sets"][0]["set_uuid"] == uid
    c.click("open-finish")
    c.click("confirm-end")
    c.wait(lambda: c.testid("training-detail").is_visible())
    assert "1 次" in overview("ended")
    assert results[0]["sets"] == results[1]["sets"]
    assert results[0]["state"][0][0] == results[1]["state"][0][0]
    browser.close()
