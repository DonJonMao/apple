"""Actual Streamlit report entry, local SQLite, generated fixtures and no network access."""

from __future__ import annotations

import argparse
import json
import os
import traceback
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import monthly_report_v3_browser as web
from cases import CASES, sign
from decision_replay_419 import open_summary, write
from playwright.sync_api import expect, sync_playwright

import healthzip

ROOT = Path(healthzip.__file__).resolve().parents[2]


def screen(page, out, width, scale):
    page.set_viewport_size({"width": width, "height": 900 if width == 1440 else 844})
    style = page.add_style_tag(content="html{font-size:150% !important}") if scale == 150 else None
    page.wait_for_timeout(180)
    page.screenshot(path=out / (f"{width}" + ("-150" if style else "") + ".png"))
    result = page.evaluate("""() => {
        const main=document.querySelector('[data-testid=stMain]');
        const base=main.querySelector('article.hz-decisions')||main.querySelector('article.hz-month');
        const elements=[...base.querySelectorAll('.hz-step,.hz-safety,.hz-track,.hz-session,.hz-question,.hz-area,.hz-week-row,.hz-headline,[data-hz-brief],.hz-selected-note,.hz-cell-value,.hz-column-number')];
        const textBounds = [...base.querySelectorAll('.hz-step,.hz-safety')].map(el=>{
          const range=document.createRange(); range.selectNodeContents(el);
          const r=range.getBoundingClientRect();
          return {name:el.className, text:range.toString(),bottom:r.bottom,scroll:Math.max(0,r.bottom-innerHeight),top:r.top};
        });
        return {textBounds, bars:[...base.querySelectorAll('.hz-pillar')].filter(n=>n.offsetWidth).map(n=>[n.dataset.value,n.getBoundingClientRect().width,n.getBoundingClientRect().height]),viewport:[innerWidth, innerHeight], overflow:Math.max(main.scrollWidth-main.clientWidth,base.scrollWidth-base.clientWidth),
          elements: elements.filter(e=>e.getBoundingClientRect().height>0).map(el=>{
            const r=el.getBoundingClientRect(), x=r.x+r.width/2,y=r.y+r.height/2;
            const hit=document.elementFromPoint(x,y);
            return {text:el.innerText, tag:el.className||el.tagName,top:r.top, bottom:r.bottom,left:r.left,right:r.right, font:getComputedStyle(el).fontSize,
              visible:r.top>=0 && r.bottom<=innerHeight&&r.left>=0&&r.right<=innerWidth,
              centerHit:!!hit&&el.contains(hit),horizontal:el.scrollWidth-el.clientWidth};
          })};
    }""")
    if style:
        article = page.locator("article.hz-decisions")
        tip = article.locator(".hz-step")
        result["keyboard"] = []
        if tip.count():
            for target in [tip, article.locator(".hz-safety")]:
                target.evaluate("el=>el.scrollIntoView({block:'center'})")
                result["keyboard"].append(
                    target.evaluate(
                        """el=>{const r=el.getBoundingClientRect(); return el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))}"""
                    )
                )
            btn = article.locator("button.hz-week-row,button.hz-track").first
            btn.evaluate("el=>el.scrollIntoView({block:'center'})")
            btn.press("Enter")
            modal = article.locator("dialog[open]")
            expect(modal).to_be_visible()
            modal.locator(".hz-proof-row summary").first.press("Space")
            expect(modal.locator(".hz-source").first).to_be_visible()
            page.screenshot(path=out / "large-proof.png")
            page.keyboard.press("Escape")
            expect(btn).to_be_focused()
            result["keyboard"].append(True)
            page.get_by_test_id("stMain").evaluate("e=>e.scrollTo(0,0)")
        style.evaluate("e=>e.remove()")
    return result


def check_charts(page, out, graph, raw, meta):
    article = page.locator("article.hz-decisions")
    view = json.loads(article.get_attribute("data-hz-view"))
    assert all(view[k] == v for k, v in graph.items())
    scans = meta["areas"] = []
    raw = {r["set_uuid"]: r for r in raw}
    marks = graph["marks"]
    is_week = view["period"] == "week"
    for i, s in enumerate(graph["scopes"]):
        areas = article.locator(".hz-area")
        if areas.count():
            btn = areas.nth(i)
            btn.click()
            expect(btn).to_have_attribute("aria-pressed", "true")
            page.wait_for_timeout(260)
        scope = {"target": s["label"], "opened": {}}
        scans.append(scope)
        scope["heading"] = article.locator(".hz-headline").inner_text()
        assert scope["heading"] == s["titles"]["last" if is_week else "month"]
        scope["text"] = article.inner_text()
        scope["body"] = (
            article.locator(".hz-no-pair,.hz-pair").first.inner_text()
            if article.locator(".hz-no-pair,.hz-pair").count()
            else ""
        )
        scope["action"] = article.locator(".hz-step").inner_text()
        scope["update"] = article.locator(".hz-update").inner_text()
        if s.get("brief"):
            for key, signed in [("body", "sleep"), ("action", "next"), ("update", "change")]:
                assert (s.get("guide", {}).get(signed) or s["brief"][key]) in scope[key]
            assert (s.get("guide", {}).get("safety") or s["brief"]["safety"]) in scope["text"]
        scope["opened"]["page"] = f"area-{i}.png"
        page.screenshot(path=out / f"area-{i}.png")

        if areas.count():
            article.locator(".hz-side").screenshot(path=out / f"area-{i}-action.png")
            scope["action_screen"] = f"area-{i}-action.png"

        def proof(btn, key, refs=None):
            title = btn.get_attribute("aria-label")
            start = perf_counter()
            btn.click()
            modal = article.locator("dialog.hz-proof")
            expect(modal).to_be_visible()
            opened = perf_counter() - start
            actual = modal.locator(".hz-proof-row").evaluate_all(
                """els=>els.map(e=>({ref:e.dataset.ref,revision:Number(e.dataset.revision),text:e.innerText,detail:e.querySelector('details').textContent}))"""
            )
            png = f"area-{i}-{key}.png"
            page.screenshot(path=out / png)
            scope["opened"][key] = {
                "label": title,
                "screenshot": png,
                "rows": actual,
                "open_s": opened,
            }
            assert actual, (key, title)
            if refs is not None:
                assert sorted(x["ref"] for x in actual) == sorted(set(refs)), (key, title, refs)
            for x in actual:
                r = raw[x["ref"]]
                p = marks[x["ref"]]
                assert r["revision"] == x["revision"] == p["revision"]
                assert (
                    r["session_exercise_id"] == p["session_exercise_id"]
                    and p["session_exercise_id"] in x["detail"]
                )
                assert r["ended_at"][:10] == p["date"] and p["date"] in x["text"]
                assert p["value"] == r["reps"] and f"{r['reps']} 次" in x["text"]
                assert r["exercise_name"] in x["text"] and f"第 {p['set_position']} 组" in x["text"]
                rir = "未填" if r["rir"] is None else f"{r['rir']:g} 次"
                assert "自报余力 " + rir in x["text"]
                if p.get("night"):
                    sleep = graph["sleep"][p["night"]]
                    assert format(sleep["minutes"], "g") + " 分钟" in x["text"]
            page.keyboard.press("Escape")
            expect(modal).not_to_be_visible()
            expect(btn).to_be_focused()
            scope["opened"][key]["focus_returned"] = True

        rows = s["rows"]
        if i == 0 and meta["case"] in ("third_target_counterexample", "W06"):
            # Persist the selected session or reference during appearance changes.
            control = (
                article.locator(".hz-toggle button").last
                if is_week
                else article.locator(".hz-session").nth(2)
            )
            control.click()

            def state():
                return article.evaluate("""el=>({
                    choice:el.querySelector('.hz-toggle [aria-pressed=true],.hz-session[aria-pressed=true]')?.getAttribute('aria-label'),
                    area:el.querySelector('.hz-area[aria-pressed=true]')?.innerText,
                    title:el.querySelector('.hz-headline').innerText,
                    day:el.querySelector('.hz-day-body')?.innerText,
                    data:el.dataset.hzReportId
                })""")

            meta["switch"] = {"before": state()}
            page.get_by_role("button", name="外观").click()
            page.get_by_text("深色", exact=True).last.click()
            page.locator("[data-hz-theme=dark]").wait_for()
            web.settled(page)
            page.keyboard.press("Escape")
            page.wait_for_timeout(250)
            meta["switch"]["after"] = state()
            control.scroll_into_view_if_needed()
            page.screenshot(path=out / "selected-dark.png")
            areas.last.click()
            areas.first.click()
            meta["switch"]["after_scope"] = state()
            if is_week:
                article.locator(".hz-toggle button").first.click()
            elif article.locator(".hz-back-month").count():
                article.locator(".hz-back-month").click()
        pairs = [ref for r in rows for pair in r["pairs"] for ref in pair]
        if graph["version"] != "working-set-graph-1":
            pairs += [ref for r in rows for e in r.get("evidence", []) for ref in e["refs"]]
            pairs += [
                ref
                for r in rows
                for ref in (r["last"]["refs"] if is_week else r["refs"])
                if marks[ref].get("night") or marks[ref].get("observations")
            ]
        if pairs:
            proof(article.locator(".hz-pair"), "body", pairs)
        else:
            assert article.locator(".hz-pair").count() == 0
        toggle = article.locator(".hz-expand")
        if toggle.count():
            toggle.click()
            expect(toggle).to_have_attribute("aria-expanded", "true")
            scope["expanded"] = article.inner_text()
        if is_week:
            buttons = article.locator(".hz-week-row")
            assert buttons.count() == len(rows)
            for j, row in enumerate(rows):
                btn = buttons.nth(j)
                proof(btn, "row-" + str(j), row["last"]["refs"])
                scope["opened"]["row-" + str(j)]["bars"] = btn.locator(".hz-bar").evaluate_all(
                    "els=>els.map(e=>[e.dataset.value,e.getBoundingClientRect().width])"
                )
            if len(rows) == 1 and rows[0]["last"]["before"] is None:
                article.get_by_role("button", name="比上周同期", exact=True).click()
                scope["aligned"] = article.inner_text()
                page.screenshot(path=out / f"area-{i}-aligned.png")
                article.get_by_role("button", name="比上次", exact=True).click()
        else:
            tracks = article.locator(".hz-track")
            assert tracks.count() == len(s["tracks"])
            for j, ids in enumerate(s["tracks"]):
                proof(
                    tracks.nth(j), "track-" + str(j), [ref for k in ids for ref in rows[k]["refs"]]
                )
            sessions = article.locator(".hz-session")
            scope["sessions"] = sessions.evaluate_all(
                """els=>els.map(e=>({id:e.dataset.session,date:e.dataset.date,name:e.getAttribute("aria-label"),text:e.innerText,stops:e.querySelectorAll(".hz-cell.stop").length,pressed:e.getAttribute("aria-pressed"),bar:e.querySelector(".hz-pillar")?.dataset.value}))"""
            )
            assert len(scope["sessions"]) == s["sessions"]
            for j, slot in enumerate(scope["sessions"]):
                if j not in (len(scope["sessions"]) - 2, len(scope["sessions"]) - 1):
                    continue
                col = sessions.nth(j)
                if not col.is_visible():
                    article.locator(".hz-all-dates summary").click()
                col.click()
                expect(col).to_have_attribute("aria-pressed", "true")
                refs = [
                    ref
                    for row in rows
                    for ref in row["refs"]
                    if str(marks[ref]["session_id"]) == slot["id"]
                ]
                proof(article.locator(".hz-selection .hz-more"), "day-" + str(j), refs)
                pairs = [a for r in rows for pair in r["pairs"] if pair[1] in refs for a in pair]
                if graph["version"] != "working-set-graph-1":
                    pairs = refs + [
                        ref
                        for r in rows
                        for e in r.get("evidence", [])
                        if e["refs"][-1] in refs
                        for ref in e["refs"]
                    ]
                if pairs:
                    proof(article.locator(".hz-pair"), "body-" + str(j), pairs)
                else:
                    assert not article.locator(".hz-pair").count()
            questions = article.locator("button.hz-question")
            for j in range(questions.count()):
                proof(questions.nth(j), "change-" + str(j))
        article.locator(".hz-values summary").click()
        scope["table"] = article.locator(".hz-values tbody").inner_text()
        n = article.locator(".hz-values tbody tr").count()
        assert n == sum(len(r["refs"]) for r in rows)
        article.locator(".hz-values summary").click()


def capture(browser, case, out):
    title = CASES[case]
    out.mkdir(parents=True)
    meta = dict(case=case, title=title, engine=browser.version, status="started")
    try:
        with TemporaryDirectory() as d, chdir(d):
            folder = Path(d)
            db = folder / ".local/healthzip.sqlite3"
            ts = perf_counter()
            options, report = sign(db, case)
            meta["seed_and_issue_s"] = perf_counter() - ts
            rid = meta["report_id"] = report["report_id"]
            meta["options"] = options
            meta["version"] = report["reading_view"]["version"]
            saved, summary, raw = web.saved_summary(db, rid)
            graph = summary.get("graph")
            write(out / "summary.json", summary)
            write(out / "raw.json", raw)
            (out / "report.md").write_text(saved["markdown"])
            before = meta["ledger_before"] = web.ledger(db)
            wrapper = web.wrapper(folder, cutoff=options["cutoff_time"], period=summary["period"])
            with web.isolated_app(ROOT, folder, script=wrapper) as base:
                ctx, page, errors = web.connect_page(browser, base, width=390)
                meta["errors"] = errors
                page.on(
                    "console", lambda msg: errors.append(msg.text) if msg.type == "error" else None
                )
                page.set_default_timeout(6000)
                try:
                    started = perf_counter()
                    open_summary(page, base + "/?workspace=review&report=" + rid, rid)
                    if graph:
                        page.locator("article.hz-decisions h2").first.wait_for()
                    meta["reopen_s"] = perf_counter() - started
                    (out / "screen.txt").write_text(page.get_by_test_id("stMain").inner_text())
                    for width, scale in ((390, 100), (1440, 100), (320, 100), (320, 150)):
                        meta[f"{width}-{scale}"] = screen(page, out, width, scale)
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.wait_for_timeout(150)
                    if case == "dense":
                        middle = page.locator(".hz-all-dates summary")
                        if middle.count():
                            middle.click()
                        target = page.locator('[data-date="2026-11-25"]')
                        target.click()
                        meta["selection"] = []
                        for w in (390, 320, 390):
                            page.set_viewport_size({"width": w, "height": 844})
                            page.wait_for_timeout(220)
                            seen = (
                                target.is_visible()
                                and target.get_attribute("aria-pressed") == "true"
                            )
                            meta["selection"].append(seen)
                            page.screenshot(path=out / f"dense-{len(meta['selection'])}.png")
                        page.locator(".hz-selection .hz-more").click()
                        refs = page.locator(".hz-proof-row").evaluate_all(
                            "els=>els.map(e=>e.dataset.ref)"
                        )
                        assert len(refs) == 9 and set(refs) == {
                            r["set_uuid"] for r in raw if r["ended_at"][:10] == "2026-11-25"
                        }
                        page.keyboard.press("Escape")
                        back = page.locator(".hz-back-month")
                        meta["return"] = back.is_visible()
                        if back.count():
                            back.click()
                            assert not back.is_visible()
                        else:
                            page.reload()
                            # Old reader has no return action. Reload this same frozen issuance
                            # before auditing its full-month set of pair links.
                            open_summary(page, base + "/?workspace=review&report=" + rid, rid)
                            page.locator("article.hz-decisions h2").first.wait_for()
                    if graph:
                        check_charts(page, out, graph, raw, meta)
                    else:
                        assert page.locator("article.hz-decisions").count() == 0
                        assert summary["coverage"]["recorded_work_sets"] == 0
                        assert summary["brief"]["finding"] in (out / "screen.txt").read_text()
                        assert summary["brief"]["action"] in saved["markdown"]
                    meta["model_calls"] = int(
                        page.locator("[data-hz-review-model-calls]").get_attribute(
                            "data-hz-review-model-calls"
                        )
                    )
                    meta["download"] = web.download_report(
                        page, saved["markdown"], out / "download.md"
                    )
                    meta["ledger_after"] = web.ledger(db)
                    assert (
                        not errors and meta["model_calls"] == 0 and before == meta["ledger_after"]
                    )
                    assert (out / "download.md").read_bytes() == (out / "report.md").read_bytes()
                    meta["status"] = "captured"
                finally:
                    ctx.close()
    except Exception:
        meta["status"] = "failure"
        meta["detail"] = traceback.format_exc()
        print(meta["detail"], flush=True)
    finally:
        write(out / "receipt.json", meta)
    print(case, meta["status"], flush=True)
    return meta["status"] == "captured"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("cases", nargs="*")
    args = parser.parse_args()
    dest = args.output.resolve()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["CHROME"], args=["--no-sandbox"])
        results = [capture(browser, name, dest / name) for name in (args.cases or CASES)]
        browser.close()
    assert all(results)
