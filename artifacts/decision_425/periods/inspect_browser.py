"""Real history reader, immutable download and reopen. All databases must be synthetic outputs of build.py."""

import json
import os
import sys
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory

import monthly_report_v3_browser as web
from decision_replay_419 import open_summary
from flow_420_browser import clock_app
from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import isolated_app

from build import MONTH_CUTOFF, WEEK_CUTOFF, Repository, independently, save
from healthzip.workflows.period_report import load_report

ROOT = Path.cwd()


def run(browser, src, dst, case, width, period, block=False, menu=False):
    work = src / case
    data = json.loads((work / (period + ".json")).read_text())
    rid = data["report"]
    expected = (work / (period + ".md")).read_text()
    out = (
        dst
        / case
        / (period + "-" + str(width) + ("-fallback" if block else "") + ("-menu" if menu else ""))
    )
    out.mkdir(parents=True)
    with TemporaryDirectory() as temp:
        tmp = Path(temp)
        db = tmp / ".local/healthzip.sqlite3"
        db.parent.mkdir()
        web.copy_database(work / ".local/healthzip.sqlite3", db)
        cutoff = MONTH_CUTOFF if period == "month" else WEEK_CUTOFF
        with chdir(tmp), closing(Repository(db)) as repo:
            assert load_report(repo, rid)["markdown"] == expected
        raw = independently(db)
        assert raw == json.loads((work / "raw.json").read_text())
        ledger = web.ledger(db)
        script = clock_app(ROOT, tmp)
        (tmp / "instant.txt").write_text(cutoff)
        with isolated_app(ROOT, tmp, script=script) as base:
            ctx, p, errors = web.connect_page(browser, base, width=width)
            p.set_viewport_size({"width": width, "height": 900 if width == 1440 else 844})
            p.emulate_media(color_scheme="dark" if width == 1440 else "light")
            p.set_default_timeout(14000)
            if block:
                ctx.add_init_script(
                    'Object.defineProperty(globalThis,"DecompressionStream",{value:undefined})'
                )
            log = dict(
                case=case,
                width=width,
                period=period,
                errors=errors,
                dialogs=[],
                browser=browser.version,
                entry="menu" if menu else "saved",
                records=len(raw),
            )
            key = "data-hz-report-id-pending" if block else "data-hz-report-id"
            art = p.locator(
                ".hz-decisions[data-hz-fallback=text]"
                if block
                else ".hz-decisions[data-hz-report-id]"
            )

            def snap(tag):
                p.screenshot(path=out / (tag + ".png"))
                (out / (tag + ".txt")).write_text(p.locator("body").inner_text())

            def expand(b, tag, keyboard=False, capture=True):
                if keyboard:
                    b.focus()
                    p.keyboard.press("Enter")
                else:
                    b.click()
                dlg = art.locator("dialog[open]")
                dlg.wait_for()
                ids = dlg.locator("[data-ref]").evaluate_all(
                    "els=>els.map(e=>[e.dataset.ref,+e.dataset.revision])"
                )
                assert ids and all(raw[k]["revision"] == v for k, v in ids)
                log["dialogs"].append(dict(name=tag, refs=ids, text=dlg.inner_text()))
                if capture:
                    snap(tag)
                p.keyboard.press("Escape")
                dlg.wait_for(state="hidden")
                assert b.evaluate("n=>document.activeElement===n")

            try:
                if menu:
                    p.goto(base)
                    p.locator("footer.app-footer").wait_for()
                    p.get_by_role("button", name="菜单 · 总览").first.click()
                    p.get_by_role("button", name="复盘", exact=True).first.click()
                    p.get_by_text("复盘范围", exact=True).wait_for()
                    if period == "month":
                        p.locator("[data-testid=stRadio]").get_by_text("本月", exact=True).click()
                    p.get_by_role(
                        "button",
                        name="生成 2026-11 月报" if period == "month" else "生成当前周期复盘",
                        exact=True,
                    ).click()
                    art.wait_for(timeout=85000)
                    web.settled(p)
                    rid = art.get_attribute("data-hz-report-id")
                    with chdir(tmp), closing(Repository(db)) as repo:
                        expected = load_report(repo, rid)["markdown"]
                    ledger = web.ledger(db)
                elif block:
                    p.goto(base + "/?workspace=review&report=" + rid)
                    art.wait_for(timeout=55000)
                    web.settled(p)
                else:
                    open_summary(p, base + "/?workspace=review&report=" + rid, rid)
                log["id"] = rid
                if width == 320:
                    p.add_style_tag(content="html{font-size:150%!important}")
                if not block:
                    art.locator(".hz-headline").wait_for()
                p.wait_for_timeout(400)
                snap("first")
                log["initial"] = art.inner_text()
                log["overflow"] = p.evaluate("document.documentElement.scrollWidth-innerWidth")
                log["active"] = art.locator(".hz-session[aria-pressed=true]").evaluate_all(
                    "els=>els.map(n=>n.dataset.session)"
                )
                log["safety"] = (
                    art.locator(".hz-safety").first.bounding_box()
                    if art.locator(".hz-safety").count()
                    else None
                )
                log["bars"] = art.locator(".hz-mini-point").evaluate_all("""els=>els.map(el=>{
                 const d=el.querySelector('.hz-note'), b=el.querySelector('.hz-mini-base').getBoundingClientRect();
                 return {text:el.innerText,label:el.getAttribute('aria-label'),bottom:b.bottom,width:el.offsetWidth,date:d.innerText,lines:d.offsetHeight/parseFloat(getComputedStyle(d).lineHeight)}
                })""")
                if block:
                    assert "未能展开大型图表" in log["initial"]
                elif period == "week":
                    buttons = art.locator(".hz-week-row,.hz-question").filter(visible=True)
                    if buttons.count():
                        expand(buttons.first, "last")
                    art.locator(".hz-toggle button").nth(1).click()
                    log["aligned"] = art.inner_text()
                    snap("aligned")
                    b = art.locator(".hz-week-row").first
                    if b.count():
                        expand(b, "aligned-facts", True)
                else:
                    for i, b in enumerate(art.locator(".hz-mini-point").all()):
                        expand(b, "point" + str(i + 1), i % 2 == 0, i in (0, 4))
                    b = art.locator(".hz-order-link")
                    if b.count():
                        expand(b.first, "order", True)
                    b = art.locator(".hz-selection button").first
                    if b.count():
                        expand(b, "selected")
                    if case in (
                        "confirm",
                        "missing",
                        "repeat",
                        "again",
                        "order",
                        "forward",
                        "later",
                    ):
                        for i, b in enumerate(art.locator(".hz-question").all()[:4]):
                            expand(b, "boundary" + str(i), i % 2 == 1)
                    if case in ("tie", "sleeptie", "tieload") and dst.name != "base-zh":
                        log["sessions"] = []
                        for tab in art.locator(".hz-session").all()[-2:]:
                            tab.click()
                            expand(
                                art.locator(".hz-selection button").first,
                                "session" + str(len(log["sessions"])),
                                True,
                                False,
                            )
                            log["sessions"].append(tab.get_attribute("data-session"))
                        art.locator(".hz-back-month").first.click()
                        log["reset"] = {
                            "active": art.locator(".hz-session[aria-pressed=true]").count(),
                            "stale": art.locator(".hz-month-summary").count(),
                        }
                log["download"] = web.download_report(p, expected, out / "download.md")
                if menu:
                    p.get_by_text("已保存的复盘", exact=True).first.click()
                    p.get_by_role(
                        "button", name="打开这份复盘", exact=True
                    ).first.scroll_into_view_if_needed()
                    p.wait_for_timeout(600)
                    combo = p.get_by_role("combobox", name="历史复盘", exact=True)
                    combo.click()
                    p.wait_for_timeout(400)
                    p.keyboard.type(rid[:8])
                    p.keyboard.press("ArrowDown")
                    p.wait_for_timeout(300)
                    snap("choices")
                    p.keyboard.press("Enter")
                    p.wait_for_timeout(600)
                    web.settled(p)
                    snap("choice")
                    p.get_by_role("button", name="打开这份复盘", exact=True).first.click()
                    p.get_by_role("button", name="返回当前周期复盘", exact=True).wait_for()
                    web.settled(p)
                else:
                    p.reload()
                    art.wait_for(timeout=60000)
                    web.settled(p)
                assert rid == art.get_attribute(key)
                log["reopen"] = web.download_report(p, expected, out / "reopened.md")
                assert log["download"]["sha256"] == log["reopen"]["sha256"]
                assert ledger == web.ledger(db) and raw == independently(db)
                assert (
                    p.locator("[data-hz-review-model-calls]").get_attribute(
                        "data-hz-review-model-calls"
                    )
                    == "0"
                )
                assert not errors
                log["read_only"] = True
                print(out.relative_to(dst), log["overflow"], len(log["dialogs"]), flush=True)
            except Exception:
                snap("error")
                raise
            finally:
                save(out / "result.json", log)
                ctx.close()


if __name__ == "__main__":
    src, dst = map(lambda x: Path(x).resolve(), sys.argv[1:3])
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=os.environ["CHROME"], args=["--no-sandbox"])
        for token in sys.argv[3:]:
            case, w, period, *mode = token.split(":")
            run(b, src, dst, case, int(w), period, "fallback" in mode, "menu" in mode)
        b.close()
