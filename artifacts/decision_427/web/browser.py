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
from record_navigation_browser import expected as first
from record_navigation_browser import landing
from strength_workbench_browser_check import BrowserCheck, isolated_app

from artifacts.decision_425.periods.build import Repository, independently, save
from healthzip.workflows.period_report import load_report
from tests.integration.test_monthly_followup_handoff import CHECK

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
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as temp:
        tmp = Path(temp)
        db = tmp / ".local/healthzip.sqlite3"
        db.parent.mkdir()
        web.copy_database(work / ".local/healthzip.sqlite3", db)
        follow = case in {"early", "eight", "five"} and menu
        cutoff = "2026-12-06T14:00:00+08:00" if follow else data["cutoff"]
        with chdir(tmp), closing(Repository(db)) as repo:
            assert load_report(repo, rid)["markdown"] == expected
        raw = independently(db)
        if (work / "raw.json").exists():
            assert raw == json.loads((work / "raw.json").read_text())
        ledger = web.ledger(db)
        script = clock_app(ROOT, tmp)
        (tmp / "instant.txt").write_text(cutoff)
        with isolated_app(ROOT, tmp, script=script) as base:
            ctx, p, errors = web.connect_page(browser, base, width=width)
            p.set_viewport_size({"width": width, "height": {1440: 900, 320: 620}.get(width, 844)})
            p.emulate_media(
                color_scheme="dark" if width in (1440, 320) else "light",
                reduced_motion="reduce" if width == 320 else "no-preference",
            )
            if width == 320:
                ctx.new_cdp_session(p).send(
                    "Emulation.setEmulatedMedia",
                    {
                        "features": [
                            {"name": "prefers-reduced-transparency", "value": "reduce"},
                            {"name": "prefers-reduced-motion", "value": "reduce"},
                            {"name": "prefers-color-scheme", "value": "dark"},
                        ]
                    },
                )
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
                ".hz-decisions[data-hz-fallback=text]" if block else "article[data-hz-report-id]"
            )

            def snap(tag):
                p.screenshot(path=out / (tag + ".png"))
                (out / (tag + ".txt")).write_text(p.locator("body").inner_text())

            def expand(b, tag, keyboard=False, capture=True):
                b.evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})")
                before = b.bounding_box()
                mode = art.locator(".hz-graph-body").get_attribute("data-mode")
                if keyboard:
                    b.focus()
                    before = b.bounding_box()
                    p.keyboard.press("Enter")
                else:
                    b.click()
                dlg = art.locator("dialog[open]")
                dlg.wait_for()
                ids = dlg.locator("[data-ref]").evaluate_all(
                    "els=>els.map(e=>[e.dataset.ref,+e.dataset.revision])"
                )
                assert ids and all(raw[k]["revision"] == v for k, v in ids)
                if art.evaluate("e=>e.classList.contains('hz-indexed')"):
                    text = dlg.inner_text()
                    if tag == "action" and case in ("baseline", "eight", "five", "early"):
                        values = [raw[k]["reps"] for k, r in ids]
                        assert "杠铃平板卧推 · 第 4 组" in text
                        if follow:
                            assert (
                                values == {"eight": [6, 8], "five": [6, 5], "early": [6]}[case]
                            ), values
                    if case == "break" and tag == "last":
                        assert (
                            "11/21 未填" not in text
                            and "60 kg" in text
                            and "11 次" in text
                            and "65 kg" in text
                            and "8 次" in text
                        )
                        assert "−3 次" not in text and "换重" in text
                    if case == "one_higher" and tag in ("last", "aligned-facts"):
                        assert [raw[k]["reps"] for k, r in ids] == (
                            [11, 9] if tag == "last" else [5, 11, 9]
                        )
                    if case == "baseline" and tag.startswith("total"):
                        assert len(ids) == 4 and len({raw[k]["session_id"] for k, r in ids}) == 1
                    if case == "baseline" and tag == "final-set":
                        assert raw[ids[0][0]]["reps"] == 6 and "杠铃平板卧推 · 第 4 组" in text
                log["dialogs"].append(
                    dict(
                        name=tag,
                        refs=ids,
                        text=dlg.inner_text(),
                        label=b.get_attribute("aria-label"),
                        keyboard=keyboard,
                    )
                )
                assert dlg.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
                assert dlg.locator("button.hz-close").evaluate(
                    "e=>{const r=e.getBoundingClientRect();return r.y>=0&&r.bottom<=innerHeight&&e.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))}"
                )
                if capture:
                    snap(tag)
                if keyboard:
                    p.keyboard.press("Escape")
                else:
                    dlg.locator("button.hz-close").click()
                dlg.wait_for(state="hidden")
                assert b.evaluate("n=>document.activeElement===n")
                assert mode == art.locator(".hz-graph-body").get_attribute("data-mode")
                delta = abs(before["y"] - b.bounding_box()["y"])
                log["dialogs"][-1]["return_movement"] = delta
                return [k for k, _ in ids]

            try:
                if menu:
                    p.goto(base)
                    p.locator("footer.app-footer").wait_for()
                    if width < 940:
                        p.get_by_role("button", name="菜单 · 总览").first.click()
                        p.get_by_role("button", name="复盘", exact=True).first.click()
                    else:
                        p.locator(".st-key-desktop_navigation").get_by_text(
                            "复盘", exact=True
                        ).click()
                    p.get_by_text("复盘范围", exact=True).wait_for()
                    if period == "month":
                        p.locator("[data-testid=stRadio]").get_by_text("本月", exact=True).click()
                    p.get_by_role(
                        "button",
                        name=f"生成 {cutoff[:7]} 月报" if period == "month" else "生成当前周期复盘",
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
                    art.locator("[data-hz-monthly-first-finding]").first.wait_for()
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
                log["media"] = (
                    p.evaluate("""()=>({width:innerWidth,height:innerHeight,font:getComputedStyle(document.documentElement).fontSize,
                  dark:matchMedia('(prefers-color-scheme:dark)').matches,reduced:matchMedia('(prefers-reduced-motion:reduce)').matches,
                  transparency:matchMedia('(prefers-reduced-transparency:reduce)').matches})""")
                )
                log["boxes"] = art.locator(
                    ".hz-headline,.hz-step,.hz-safety,.hz-update,.hz-coverage,[data-hz-brief]"
                ).evaluate_all("""list=>list.map(n=>{
                 const r=n.getBoundingClientRect(); return {name:n.className||n.dataset.hzBrief,text:n.innerText,font:getComputedStyle(n).fontSize,
                  left:r.x,right:r.right,top:r.y,bottom:r.bottom,whole:r.y>=0&&r.bottom<=innerHeight}
                })""")
                log["small_targets"] = art.locator("button[data-hz-chart]").evaluate_all(
                    """list=>list.filter(n=>n.offsetWidth&&(n.offsetWidth<44||n.offsetHeight<44)).map(n=>n.className)"""
                )
                indexed = art.evaluate("e=>e.classList.contains('hz-indexed')")
                graph = art.locator(".hz-graph-body").count()
                log["indexed"] = indexed
                if indexed:
                    assert log["overflow"] <= 1
                    if width >= 390 and case in {
                        "baseline",
                        "early",
                        "eight",
                        "five",
                        "break",
                        "simple",
                        "plateau_easier",
                        "plateau_harder_stable",
                    }:
                        assert all(
                            box["whole"] for box in log["boxes"] if box["name"] not in {"hz-update"}
                        ), log["boxes"]
                    for cls, tag in [
                        ("button.hz-step", "action"),
                        ("button.hz-finding", "finding"),
                        ("button.hz-pair", "body"),
                    ]:
                        btn = art.locator(cls).first
                        if btn.count():
                            links = expand(btn, tag, True, tag != "finding")
                            if case == "baseline" and tag == "action":
                                assert [raw[k]["reps"] for k in links][-2:] == [7, 6]
                    more = art.locator(".hz-follow summary")
                    if more.count():
                        more.first.click()
                        log["source"] = art.locator(".hz-follow").first.inner_text()
                        snap("sources")
                        more.first.click()
                if block:
                    assert "未能展开大型图表" in log["initial"]
                    fallback = art.locator("details.hz-values")
                    if fallback.count():
                        fallback.locator("summary").click()
                        refs = fallback.locator("[data-ref]").evaluate_all(
                            "els=>els.map(e=>[e.dataset.ref,+e.dataset.revision])"
                        )
                        assert refs and all(raw[k]["revision"] == r for k, r in refs)
                        log["fallback_origins"] = len(refs)
                        snap("plain")
                elif not graph:
                    assert art.locator("[data-hz-brief=action]").is_visible()
                elif period == "week":
                    held = art.locator(".hz-held")
                    if held.count():
                        held.locator("summary").click()
                        log["held"] = held.locator(".hz-week-row").count()
                        log["all_week"] = art.locator(".hz-week-row:visible").count()
                        snap("held")
                        expand(held.locator(".hz-week-row").last, "held-last", True)
                    if indexed and case == "baseline":
                        assert (log["held"], log["all_week"]) == (9, 11)

                    buttons = art.locator(".hz-week-row,.hz-question").filter(visible=True)
                    if buttons.count():
                        expand(buttons.first, "last")
                    art.locator(".hz-toggle button").nth(1).click()
                    log["aligned"] = art.inner_text()
                    art.evaluate("e=>e.scrollIntoView({block:'start',behavior:'instant'})")
                    snap("aligned")
                    b = art.locator(".hz-week-row").first
                    if b.count() and b.is_visible():
                        expand(b, "aligned-facts", True)
                    art.locator(".hz-toggle button").first.click()
                    assert art.locator(".hz-graph-body").get_attribute("data-mode") == "last"
                else:
                    daily = art.locator(".hz-exercise-table")
                    if daily.count():
                        daily.evaluate("e=>e.scrollIntoView({block:'start',behavior:'instant'})")
                        snap("distribution")
                        log["totals"] = []
                        for i, btn in enumerate(daily.locator(".hz-day-total").all()):
                            refs = expand(btn, "total" + str(i), i % 2 == 1, i in (0, 4))
                            number = int(btn.get_attribute("data-total"))
                            assert sum(raw[k]["reps"] for k in refs) == number
                            log["totals"].append(number)
                        if case == "baseline":
                            assert log["totals"] == [32] * 5
                        btn = daily.locator(".hz-day-set").last
                        refs = expand(btn, "final-set", True)
                        assert refs == [btn.get_attribute("data-ref")]
                        for j, limit in enumerate(daily.locator(".hz-limit").all()[:2]):
                            checked = expand(limit, "limit" + str(j), True)
                            if case.startswith("step"):
                                assert len({raw[k]["load_value"] for k in checked}) == 2
                        log["tables"] = []
                        for i, tab in enumerate(art.locator(".hz-exercise").all() or [None]):
                            if tab:
                                tab.click()
                                assert tab.get_attribute("aria-pressed") == "true"
                            observed = daily.locator(".hz-day-set").evaluate_all(
                                "list=>list.map(n=>[n.dataset.ref,+n.dataset.revision,n.getAttribute('aria-label')])"
                            )
                            assert all(raw[k]["revision"] == r for k, r, _ in observed)
                            log["tables"].append(observed)
                            if case.startswith(("plateau", "rise")) or case in {
                                "no_progress",
                                "qualified",
                                "step",
                                "step_plateau",
                                "step_rebound",
                                "interval",
                                "rpe",
                            }:
                                for j, cell in enumerate(daily.locator(".hz-day-set").all()):
                                    ids = expand(cell, "cell" + str(j), j % 2 == 0, False)
                                    assert ids == [observed[j][0]]
                            if tab and i:
                                expand(
                                    daily.locator(".hz-day-set").first,
                                    "exercise" + str(i),
                                    True,
                                    False,
                                )
                                assert tab.get_attribute("aria-pressed") == "true"
                        art.locator(".hz-all-tracks > summary").click()
                        p.wait_for_timeout(160)
                    for i, b in enumerate(art.locator(".hz-mini-point").all()):
                        expand(b, "point" + str(i + 1), i % 2 == 0, i in (0, 4))
                    b = art.locator(".hz-order-link")
                    if b.count():
                        expand(b.first, "order", True)
                    b = art.locator(".hz-selection button").first
                    if b.count():
                        expand(b, "selected")
                    for i, b in enumerate(art.locator("button.hz-question:visible").all()[:2]):
                        expand(b, "boundary" + str(i), i % 2 == 1)
                    if case == "m01":
                        day = art.locator("button.hz-session:visible").first
                        day.click()
                        expand(art.locator(".hz-day-body").first, "day", True)
                        art.locator(".hz-back-month").click()
                if indexed:
                    table = art.locator(".hz-values")
                    table.locator("summary").click()
                    table.locator("tbody").wait_for()
                    seen = table.locator("tbody tr").evaluate_all(
                        "list=>list.map(n=>[n.dataset.ref,+n.dataset.revision,n.innerText])"
                    )
                    assert seen and all(raw[k]["revision"] == r for k, r, _ in seen)
                    if case in ("incline_prior", "two_prior") and period == "month":
                        assert len({k for k, r, t in seen}) == 117
                        assert {k for k, r, t in seen} == set(raw)
                        assert {k for table in log["tables"] for k, r, t in table} == set(raw)
                        assert all(str(raw[k]["reps"]) + " 次" in t for k, r, t in seen)
                    log["set_count"] = len(seen)
                    save(out / "set-table.json", seen)
                    expand(table.locator("button").last, "table-last", True, False)
                    table.locator("summary").click()
                    log["areas"] = []
                    for btn in art.locator(".hz-area").all():
                        btn.click()
                        log["areas"].append(art.locator(".hz-headline").inner_text())
                        action = art.locator("button.hz-step")
                        if action.count():
                            expand(action, "area" + str(len(log["areas"])), False, False)
                if graph:
                    signed = p.locator(".hz-signed-text")
                    signed.locator("summary").click()
                    for part in signed.locator("[data-hz-brief]").all():
                        assert part.text_content() in expected
                    signed.locator("summary").click()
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
                if menu:
                    p.reload()
                    art.wait_for(timeout=60000)
                    web.settled(p)
                    assert rid == art.get_attribute(key)
                    log["refresh"] = web.download_report(p, expected, out / "refresh.md")
                if follow:
                    web.copy_database(db, out / "signed.sqlite3")
                    for previous in ("week", "month"):
                        earlier = json.loads((work / (previous + ".json")).read_text())
                        previous_id = earlier["report"]
                        open_summary(
                            p, base + "/?workspace=review&report=" + previous_id, previous_id
                        )
                        prior = (work / (previous + ".md")).read_text()
                        log["prior_" + previous] = web.download_report(
                            p, prior, out / ("prior-" + previous + ".md")
                        )
                        assert log["prior_" + previous]["sha256"] == earlier["sha256"]
                        snap("prior-" + previous)
                assert ledger == web.ledger(db) and raw == independently(db)
                assert (
                    p.locator("[data-hz-review-model-calls]").get_attribute(
                        "data-hz-review-model-calls"
                    )
                    == "0"
                )
                log["read_only"] = True
                if case == "baseline" and period == "month" and menu:
                    (tmp / "instant.txt").write_text(CHECK)
                    workbench = out / "workbench"
                    workbench.mkdir(exist_ok=True)
                    c = BrowserCheck(p, db, workbench)
                    p.get_by_role("button", name="菜单 · 复盘", exact=True).first.click()
                    p.get_by_role("button", name="训练", exact=True).first.click()
                    c.wait(
                        lambda: c.testid("continue-training").is_visible(),
                        "continue",
                        timeout=60000,
                    )
                    c.click("open-session")
                    review = c.testid("session-review")
                    c.wait(lambda: review.get_attribute("data-review-status") in {"ready", "stale"})
                    if review.get_attribute("data-review-status") == "stale":
                        snap("stale")
                        c.click("refresh-advice")
                        log["rechecked_after_month"] = True
                    c.wait(lambda: review.get_attribute("data-review-status") == "ready")
                    c.idle()
                    exp = first(c.active(), 1, 1)
                    snap("training")
                    checks = {}
                    log["landing"] = landing(c, "record-next", "first", exp, checks)
                    assert checks["first-target"] and checks["first-visible"]
                    assert raw == independently(db)
                    log["first_group"] = checks
                    snap("landing")
                assert not errors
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
