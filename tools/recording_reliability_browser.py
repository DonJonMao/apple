"""Real isolated Streamlit and Chromium. Run with PYTHONPATH=src:.:tools:tests/training."""

import argparse
import json
import os
import sqlite3
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import TRANSPORT_CONTROL, BrowserCheck, isolated_app
from training_reader_browser import clocked

from healthzip.db.repository import Repository
from tests.integration.test_recording_reliability import recording_fixture


def raw(db):
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        return {
            r["set_uuid"]: dict(r)
            for r in conn.execute(
                "SELECT set_uuid,revision,completion_state,reps,load_value,started_at,ended_at,"
                "planned_json FROM strength_set"
            )
        }


def dimensions(page, frame):
    widths = [
        item.evaluate(
            "()=>[document.documentElement.clientWidth,document.documentElement.scrollWidth]"
        )
        for item in (page, frame)
    ]
    assert all(scroll <= viewport + 1 for viewport, scroll in widths), widths
    return widths


def inspect_scale(c, proof, first, shot):
    page, frame = c.page, c.frame
    proof["small_targets"] = frame.evaluate("""()=>[...document.querySelectorAll(
      'button,select,input,textarea,summary,a[href]')].flatMap(e=>{
        const {width:w,height:h}=e.getBoundingClientRect();
        return w&&h&&!e.disabled&&(w<24||h<24)?[[e.tagName,e.dataset.action,w,h]]:[];
      })""")
    assert not proof["small_targets"], proof["small_targets"]
    prior = [f.evaluate("()=>document.documentElement.style.fontSize") for f in (page, frame)]
    for f in (page, frame):
        f.evaluate("()=>document.documentElement.style.fontSize='150%'")
    page.wait_for_timeout(350)
    c.row(first).evaluate("e=>e.scrollIntoView({block:'center'})")
    shot("font150")
    proof["font"] = frame.evaluate("()=>getComputedStyle(document.documentElement).fontSize")
    assert proof["font"] == "24px"
    for f, value in zip((page, frame), prior, strict=True):
        f.evaluate("v=>document.documentElement.style.fontSize=v", value)
    page.wait_for_timeout(350)
    if proof["width"] <= 390:
        # A real Chromium visual viewport change, distinct from desktop
        # browser UI zoom and from an increased root font size.
        session = page.context.new_cdp_session(page)
        for scale in (2, 1):
            session.send("Emulation.setPageScaleFactor", {"pageScaleFactor": scale})
            page.wait_for_timeout(200)
            current = page.evaluate("()=>[visualViewport.scale,visualViewport.width,innerWidth]")
            assert current[0] == scale and abs(current[1] * scale - current[2]) <= 1
            if scale == 2:
                proof["viewport"] = current
                shot("pinch200")
        session.detach()


def scenario(browser, root, output, width, repeated, before):
    out = output / (str(width) + ("-repeat" if repeated else "-changed"))
    out.mkdir(exist_ok=True, parents=True)
    proof = {
        "version": browser.version,
        "width": width,
        "repeated": repeated,
        "errors": [],
        "remote": [],
    }
    with TemporaryDirectory() as temp, chdir(temp):
        folder = Path(temp)
        db = folder / ".local" / "healthzip.sqlite3"
        with closing(Repository(db)) as repo:
            session, (one, two, other) = recording_fixture(repo, repeated=repeated)
        original = raw(db)
        title = session["exercises"][0]["id"]
        first, second = [r["set_uuid"] for r in session["exercises"][0]["sets"]]
        script = clocked(root, folder)
        script.write_text(
            script.read_text().replace(
                "def now(): return Path('instant.txt').read_text()",
                """from datetime import timedelta
import time
def now():
    path = Path('instant.txt')
    instant = datetime.fromisoformat(path.read_text())
    return (instant + timedelta(seconds=time.time() - path.stat().st_mtime)).isoformat()""",
            )
        )
        with isolated_app(root, folder, script=script) as base:
            mobile = width <= 390
            ctx = browser.new_context(
                viewport={"width": width, "height": 844 if mobile else 900},
                timezone_id="Asia/Shanghai",
                locale="zh-CN",
                is_mobile=mobile,
                has_touch=mobile,
            )
            ctx.add_init_script(TRANSPORT_CONTROL)
            ctx.route(
                "http**/*",
                lambda r: (
                    r.continue_()
                    if r.request.url.startswith(base + "/")
                    else (proof["remote"].append(r.request.url.split("?")[0]), r.abort())[-1]
                ),
            )
            url = base + "/?workspace=strength"

            def open_page():
                page = ctx.new_page()
                page.on("pageerror", lambda e: proof["errors"].append(str(e)))
                page.set_default_timeout(12000)
                page.goto(url)
                check = BrowserCheck(page, db, out)
                check.wait(
                    lambda: (
                        check.testid("training-workbench").is_visible()
                        or check.testid("continue-training").is_visible()
                    )
                )
                if check.testid("continue-training").count():
                    check.click("open-session")
                check.wait(
                    lambda: (
                        check.testid("session-review").get_attribute("data-review-status")
                        == "ready"
                    )
                )
                check.idle()
                return check

            try:
                c = open_page()
                page = c.page

                def shot(label):
                    page.wait_for_timeout(220)
                    proof[label] = dimensions(page, c.frame)
                    page.screenshot(path=str(out / (label + ".png")))

                def press(node):
                    if mobile:
                        node.tap()
                    else:
                        node.focus()
                        page.keyboard.press("Enter")
                    c.idle()

                def input_for(uid):
                    return c.row(uid).locator('[data-field="reps"]')

                press(c.action("record-next").first)
                c.wait(lambda: c.frame.evaluate("document.activeElement.dataset.set") == first)
                shot("record")
                text = proof["reference"] = c.row(first).locator(".record-context").inner_text()
                if not before:
                    assert all(
                        v in text
                        for v in ("甲杠铃", "60 kg", "10 次", "11/20", "上次实记", "最近可比")
                    ), text
                    actual = one if repeated else other
                    assert (
                        c.row(first).locator(".record-last").first.get_attribute("data-source-set")
                        == actual["set_uuid"]
                    )
                    if repeated:
                        assert "7 次" not in text and text.count("10 次") == 1
                    else:
                        assert all(v in text for v in ("乙杠铃", "7 次", "11/26", "仅供查看")), text
                    assert "9 次" in c.row(second).locator(".record-context").inner_text()
                assert input_for(first).input_value() == ""
                c.fill_row(first, load="60", quantity="12", rir="0")
                if repeated:
                    extra = session["exercises"][1]["sets"][0]["set_uuid"]
                    assert input_for(extra).input_value() == ""
                    c.fill_row(extra, load="65", quantity="8", rir="1")
                    proof["other"] = c.row(extra).locator(".record-context").inner_text()
                    if not before:
                        assert "7 次" in proof["other"] and "10 次" not in proof["other"]
                    shot("other")
                jump = c.action("history", title)
                jump.evaluate("e=>e.scrollIntoView({block:'center'})")
                page.wait_for_timeout(300)
                jump.scroll_into_view_if_needed()
                page.wait_for_timeout(220)
                start = jump.bounding_box()["y"]
                proof["start_scroll"] = page.get_by_test_id("stMain").evaluate("e=>e.scrollTop")
                jump.evaluate("""e=>e.addEventListener('click',()=>{
                  window.__entryScroll=window.parent.document.querySelector('[data-testid="stMain"]').scrollTop
                },{once:true})""")
                press(jump)
                c.wait(lambda: c.frame.locator(".history-card").is_visible())
                shot("history")
                if before or mobile:
                    press(c.action("history-back").first)
                else:
                    page.keyboard.press("Escape")
                c.wait(lambda: c.testid("training-workbench").is_visible())
                shot("return")
                after = jump.bounding_box()["y"]
                focus = jump.evaluate("e=>document.activeElement===e")
                proof["click_scroll"] = c.frame.evaluate("window.__entryScroll")
                proof["end_scroll"] = page.get_by_test_id("stMain").evaluate("e=>e.scrollTop")
                proof["restored"] = [start, after, focus]
                if not before:
                    assert focus and abs(start - after) <= 2, proof["restored"]
                assert input_for(first).input_value() == "12"
                page.reload()
                c.wait(lambda: c.testid("training-workbench").is_visible())
                c.idle()
                assert input_for(first).input_value() == "12"
                if repeated:
                    assert input_for(extra).input_value() == "8"
                assert raw(db) == original
                proof["unchanged"] = True
                proof["buttons"] = buttons = [
                    c.action(key, first).bounding_box() for key in ("start-set", "complete-set")
                ]
                assert all(min(b["width"], b["height"]) >= 44 for b in buttons)
                if repeated and not before:
                    inspect_scale(c, proof, first, shot)
                    press(c.action("start-set", first))
                    assert raw(db)[first]["started_at"] and raw(db)[first]["reps"] is None
                    press(c.action("cancel-set-start", first))
                    assert raw(db)[first]["started_at"] is None
                    assert (
                        input_for(first).input_value() == "12"
                        and input_for(extra).input_value() == "8"
                    )
                    proof["start_and_cancel"] = True
                if not repeated and not before:
                    verify_edits(c, open_page, first, second, db, original, proof, press, shot)
                assert not proof["remote"] and not proof["errors"]
                print(width, repeated, "PASS", text, proof["restored"], flush=True)
                proof["passed"] = True
            except Exception:
                if ctx.pages:
                    ctx.pages[0].screenshot(path=str(out / "error.png"))
                    (out / "error.txt").write_text(
                        "\n".join(
                            frame.locator("body").inner_text()
                            for frame in ctx.pages[0].frames
                            if not frame.is_detached()
                        )
                    )
                raise
            finally:
                (out / "result.json").write_text(json.dumps(proof, indent=2, ensure_ascii=False))
                ctx.close()


def verify_edits(c, open_page, first, second, db, original, proof, press, shot):
    # Two tabs, a rolled-back save, and a lost acknowledgement are checked separately.
    other = open_page()
    other.row(first).locator('[data-field="reps"]').fill("5")
    other.click("set-menu", first)
    other.click("save-draft", first)
    other.page.close()
    assert raw(db)[first]["reps"] == 5
    third = open_page() if proof["width"] == 390 else None
    press(c.action("complete-set", first))
    assert c.row(first).locator(".row-error").is_visible()
    press(c.action("review-conflict", first))
    panel = c.row(first).locator(".conflict-panel")
    panel.evaluate("e=>e.scrollIntoView({block:'center'})")
    shot("conflict")
    assert "5 次" in panel.inner_text() and "12 次" in panel.inner_text()
    merge = proof["local"] = proof["width"] != 320
    press(c.action("rebase-draft" if merge else "keep-current", first))
    if third:
        # The local choice was made against a draft. A third editor completes
        # that draft with the same values before this tab confirms its choice.
        third.fill_row(first, load="60", quantity="12", rir="0")
        third.click("complete-set", first)
        third.page.close()
        finished = raw(db)[first]
        assert finished["completion_state"] == "completed" and finished["reps"] == 12
        press(c.action("complete-set", first))
        assert raw(db)[first] == finished and c.row(first).locator(".row-error").is_visible()
        press(c.action("review-conflict", first))
        assert "已完成" in panel.inner_text()
        shot("third-tab")
        press(c.action("keep-current", first))
        assert raw(db)[first] == finished
        proof["third_tab"] = True
    elif merge:
        press(c.action("complete-set", first))
    current = raw(db)[first]
    assert current["revision"] == original[first]["revision"] + 1 + int(merge)
    assert current["reps"] == (12 if merge else 5)
    assert current["planned_json"] == original[first]["planned_json"]
    assert not c.service_read(lambda svc: svc.list_conflicts())
    c.fill_row(second, load="60", quantity="9.5", rir="1")
    press(c.action("complete-set", second))
    assert c.row(second).locator(".row-error").is_visible() and raw(db)[second] == original[second]
    assert c.row(second).locator('[data-field="reps"]').input_value() == "9.5"
    shot("error-preserved")
    c.row(second).locator('[data-field="reps"]').fill("9")
    c.delay_next_save_receipt(None)
    c.action("complete-set", second).click()
    c.wait(lambda: c.frame.evaluate("window.__transportTestDroppedId"))
    uid = proof["lost_reply"] = c.frame.evaluate("window.__transportTestDroppedId")
    stored = raw(db)[second]
    assert stored["started_at"] is None and stored["ended_at"] and stored["reps"] == 9
    c.wait(lambda: c.action("retry").count(), timeout=20000)
    c.action(
        "retry"
    ).evaluate("""e=>e.addEventListener('click',()=>{window.__transportTestGate=null},
                               {capture:true,once:true})""")
    press(c.action("retry"))
    assert c.frame.locator("#app").get_attribute("data-last-receipt-id") == uid
    c.action("completed-noop", second).dblclick()
    assert raw(db)[second] == stored and stored["revision"] == original[second]["revision"] + 1
    proof["one_write"] = True
    shot("saved")
    press(c.action("open-finish"))
    press(c.action("confirm-end"))
    c.wait(lambda: c.testid("session-result").is_visible())
    cue = proof["followup"] = c.testid("session-result").locator(".result-next").inner_text()
    assert "杠铃平板卧推" in cue and f"第 {1 if merge else 2} 组" in cue, cue
    assert ("组前休息" in cue) != merge
    assert raw(db)[second] == stored
    shot("result")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--before", action="store_true")
    parser.add_argument("--width", type=int, action="append")
    args = parser.parse_args()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv("CHROME"))
        for width in args.width or [320, 390, 1440]:
            for repeat in [False, True]:
                scenario(browser, Path.cwd(), args.output.resolve(), width, repeat, args.before)
        browser.close()


if __name__ == "__main__":
    main()
