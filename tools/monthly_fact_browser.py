"""Exercise frozen synthetic monthly reports using actual Chromium touch and keyboard input."""

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

import monthly_report_v3_browser as web
from monthly_fact_replay import BENCH, PULL, ROW, originals, read
from playwright.sync_api import expect, sync_playwright
from report_navigation_429r import click
from strength_workbench_browser_check import isolated_app

A = "matrix/down_first_e1r1b0"
B = "matrix/down_first_e1r1b1"
CASES = {
    A: (ROW, "坐姿绳索划船", ("32 次", "3→0", "180→360")),
    B: (ROW, "坐姿绳索划船", ("32 次", "3→0", "180→360")),
    "40/split": ("psa.ex.barbell_romanian_deadlift", "罗马尼亚硬拉", ("85 kg", "9→6")),
    "48/same_switch_load": (BENCH, "杠铃平板卧推", ("4×8", "60→67.5 kg", "3→0", "180→360")),
    "48/steady_up_fly1": (BENCH, "杠铃平板卧推", ("4×8", "0→3")),
    "28/restriction_middle": (BENCH, "杠铃平板卧推", ("11/10", "不适")),
}


def width_check(page):
    overflow = page.evaluate(
        """()=>[...document.querySelectorAll('html,body,[data-testid=stMain],.hz-decisions,.hz-overview,.hz-all,button[data-hz-fact]')].filter(e=>e.checkVisibility()&&e.scrollWidth>e.clientWidth+2).map(e=>[e.className,e.scrollWidth,e.clientWidth])"""
    )
    assert not overflow, overflow


def show(page, ctrl, ids, raw, touch, out):
    trigger = ctrl.inner_text()
    ctrl.evaluate("b=>b.scrollIntoView({block:'center'})")
    top = ctrl.evaluate("b=>b.getBoundingClientRect().top")
    click(ctrl, touch)
    dialog = page.locator(".hz-proof[open]")
    dialog.wait_for()
    rows = dialog.locator(".hz-proof-row").evaluate_all(
        """els=>els.filter(e=>e.checkVisibility()&&!e.closest("details:not([open])")).map(e=>[e.dataset.ref,+e.dataset.revision,e.innerText])"""
    )
    assert [r[0] for r in rows] == ids, (trigger, rows, ids)
    for uid, revision, text in rows:
        r = raw[uid]
        if r["set_date"] not in text:
            visible = dialog.locator(f'[data-ref="{uid}"]')
            visible.scroll_into_view_if_needed()
            expect(visible).to_be_in_viewport()
            expect(visible).to_contain_text(r["set_date"], use_inner_text=True)
            text = visible.inner_text()
        assert revision == r["revision"] and all(
            token in text
            for token in (r["set_date"], f"第 {r['set_number']} 组", f"{r['reps']} 次")
        ), (uid, text)
    if not (out / "opening.png").exists():
        page.screenshot(path=out / "opening.png")
    first = dialog.locator(".hz-proof-row").first
    click(first.locator("summary").first, touch)
    assert ids[0] in first.inner_text()
    if touch:
        click(dialog.locator(".hz-close"), True)
    else:
        page.keyboard.press("Escape")
    dialog.wait_for(state="hidden")
    page.wait_for_function("el=>el===document.activeElement", arg=ctrl.element_handle())
    shift = abs(ctrl.evaluate("b=>b.getBoundingClientRect().top") - top)
    assert shift < 3, (shift, trigger)
    return dict(text=trigger, ids=ids, focus=True, shift=shift)


def link_check(page, control, ids, raw, report, touch, out):
    params = parse_qs(urlsplit(control.get_attribute("href")).query)
    assert params["report"] == [report] and params["finding"][0].startswith("f1-finding-")
    click(control, touch)
    chooser = page.get_by_role("combobox", name="核对原组的日期与时刻")
    chooser.wait_for(timeout=45000)
    web.settled(page)
    assert parse_qs(urlsplit(page.url).query) == params
    opened = []
    for i, u in enumerate(ids):
        if i:
            chooser.click()
            chooser.press("ArrowDown")
            chooser.press("Enter")
        stamp = f"原组修订 {raw[u]['revision']} · {u}"
        expect(page.get_by_text(stamp, exact=True).first).to_be_visible(timeout=15000)
        web.settled(page)
        visible = page.get_by_test_id("stMain").inner_text()
        r = raw[u]
        assert all(
            t in visible
            for t in (r["set_date"], f"第 {r['set_number']} 组", f"{r['reps']} 次", u[:8])
        )
        opened.append(stamp)
        if i == 0:
            page.screenshot(path=out / "selection.png")
    width_check(page)
    click(page.get_by_role("link", name="← 返回月报概览"), touch)
    page.locator(f'article[data-hz-report-id="{report}"]').wait_for(timeout=45000)
    web.settled(page)
    return dict(href=params, selected=opened, returned=True)


def check(browser, base, source, key, width, out):
    ex, name, tokens = CASES[key]
    touch = width < 600
    raw = originals(source)
    ids = [u for u, r in raw.items() if r["exercise_id"] == ex]
    report = read(source / "result.json")["report"]
    with browser.new_context(
        viewport=dict(width=width, height=900),
        has_touch=touch,
        is_mobile=touch,
        locale="zh-CN",
        accept_downloads=True,
    ) as context:
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(12000)
        page.route(
            "**/*",
            lambda route: (
                route.continue_() if route.request.url.startswith(base + "/") else route.abort()
            ),
        )
        page.goto(base + "/?workspace=review&report=" + report)
        root = page.locator(f'article[data-hz-report-id="{report}"]')
        root.wait_for(timeout=45000)
        web.settled(page)
        assert not root.get_attribute("data-hz-fallback")
        out.mkdir(parents=True)
        page.screenshot(path=out / "overview.png")
        width_check(page)
        results = dict(
            width=width, touch=touch, chromium=browser.version, report=report, exercise=ex
        )
        overview = root.locator(".hz-overview")
        if key == "40/split":
            assert all(
                w in overview.inner_text()
                for w in (
                    "16 天",
                    "16 场",
                    "10 个动作",
                    "132 组",
                    "后蹲",
                    "6→9",
                    "罗马尼亚硬拉",
                    "9→6",
                )
            )
        if key in (A, B):
            assert all(t in overview.inner_text() for t in (
                "首组多 3 次", "后 2 组合计少 3 次", "总次数不变", "3→0 次", "180→360 秒"
            ))
            pull = [u for u, r in raw.items() if r["exercise_id"] == PULL and r["set_number"] == 3][
                -3:
            ]
            results["decline"] = show(
                page,
                overview.locator('.hz-highlight-line[data-kind="decline"]'),
                pull,
                raw,
                touch,
                out,
            )
        target = overview.locator(".hz-highlight-line").filter(has_text=name)
        if target.count():
            results["overview"] = show(page, target, ids, raw, touch, out)
        click(overview.locator(".hz-all>summary"), touch)
        line = overview.locator(".hz-directory-task").filter(has_text=name)
        assert all(word in line.inner_text() for word in tokens), (tokens, line.inner_text())
        results["directory"] = show(page, line, ids, raw, touch, out)
        count = overview.locator(".hz-directory-task").count()
        assert count == len({r["exercise_id"] for r in raw.values()})
        click(overview.locator(".hz-all>summary"), touch)
        areas = root.locator(".hz-area")
        if areas.count() > 1:
            for area in areas.all():
                click(area, touch)
                if name in root.locator(".hz-directory").inner_text():
                    break
        if key in (A, B):
            results["heading"] = show(page, root.locator(".hz-finding"), pull, raw, touch, out)
            results["sibling"] = show(
                page, root.locator(".hz-companions").filter(has_text=name), ids, raw, touch, out
            )
        entries = root.locator(".hz-entry")
        card = entries.filter(has_text=name) if entries.count() > 1 else entries
        click(card.locator("summary"), touch)
        card.locator(".hz-visit").first.wait_for()
        results["task"] = show(page, card.locator('[data-kind="task"]'), ids, raw, touch, out)
        slots = card.locator('[data-kind="slot"]')
        for i, slot in enumerate(slots.all(), 1):
            results["slot" + str(i)] = show(
                page, slot, [u for u in ids if raw[u]["set_number"] == i], raw, touch, out
            )
        for i, visit in enumerate(card.locator(".hz-visit").all()):
            visits = list(dict.fromkeys(raw[u]["session_exercise_id"] for u in ids))
            results["visit" + str(i)] = show(
                page,
                visit,
                [u for u in ids if raw[u]["session_exercise_id"] == visits[i]],
                raw,
                touch,
                out,
            )
        if key in (A, B, "48/same_switch_load"):
            for kind in ("rest_seconds", "rir"):
                expected = [u for u in ids if kind == "rir" or raw[u]["set_number"] > 1]
                results[kind] = show(
                    page, card.locator(f'[data-kind="{kind}"]'), expected, raw, touch, out
                )
        width_check(page)
        page.evaluate("document.documentElement.style.fontSize='24px'")
        width_check(page)
        results["font"] = page.evaluate("getComputedStyle(document.documentElement).fontSize")
        page.evaluate("document.documentElement.style.fontSize=''")
        cdp = context.new_cdp_session(page)
        cdp.send("Emulation.setPageScaleFactor", dict(pageScaleFactor=2))
        results["zoom"] = page.evaluate("visualViewport.scale")
        assert results["zoom"] == 2
        cdp.send("Emulation.setPageScaleFactor", dict(pageScaleFactor=1))
        click(page.locator(".hz-signed-text>summary"), touch)
        links = page.locator('[data-hz-brief="finding"] a').filter(has_text=name)
        if key in (A, B):
            expect(links).to_have_count(1)
            results["route"] = link_check(page, links, ids, raw, report, touch, out)
        elif key == "28/restriction_middle":
            control = links.filter(has_text="不适")
            results["route"] = link_check(
                page, control, [u for u in ids if raw[u]["pain_flag"]], raw, report, touch, out
            )
        if key == B:
            other = read(source.parent / Path(A).name / "result.json")["report"]
            token = results["route"]["href"]["finding"][0]
            # A valid token copied from another report must not fall through
            # to a default choice. Submit it in the actual browser address bar.
            other_receipt = read(source.parent / Path(A).name / "summary.json")["month_document"]
            from healthzip.workflows.monthly_facts import route_for

            foreign = route_for(other, other_receipt, other_receipt["directory"][0])
            for bad in (foreign, token.replace("finding", "body"), "claim-0"):
                page.goto(base + "/?workspace=review&report=" + report + "&finding=" + bad)
                back = page.get_by_role("link", name="← 返回月报概览")
                back.wait_for(timeout=45000)
                web.settled(page)
                assert "没有保存所选结论" in page.get_by_test_id("stMain").inner_text()
                assert not page.get_by_role("combobox", name="核对原组的日期与时刻").count()
                click(back, touch)
                root.wait_for(timeout=45000)
                web.settled(page)
            results["rejected"] = ["foreign_report", "wrong_role", "old_index"]
        results["download"] = web.download_report(
            page, (source / "month.md").read_text(), out / "download.md"
        )
        assert not errors, errors
        (out / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))
        print(key, width, "ok", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("cases", nargs="*")
    parser.add_argument("--width", type=int, action="append")
    args = parser.parse_args()
    with sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.getenv("CHROME"))
        for case in args.cases or CASES:
            with TemporaryDirectory() as temp:
                folder = Path(temp)
                source = args.root / case
                db = folder / ".local/healthzip.sqlite3"
                web.copy_database(source / ".local/healthzip.sqlite3", db)
                before = web.ledger(db)
                script = web.wrapper(folder, cutoff="2026-12-02T12:00:00+08:00")
                with isolated_app(web.ROOT, folder, script=script) as base:
                    for width in args.width or (320, 390, 1440):
                        check(browser, base, source, case, width, args.output / case / str(width))
                assert before == web.ledger(db)
        browser.close()


if __name__ == "__main__":
    main()
