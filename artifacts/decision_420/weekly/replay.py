"""Recreate isolated synthetic reports and inspect their actual workbench links."""
import argparse
import hashlib
import os
import sqlite3
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory

from decision_replay_419 import ROOT, history, open_summary, save_report, screen, web, write
from playwright.sync_api import sync_playwright

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from tests.integration.test_weekly_420 import _issue
from tests.muscle_judgment_fixture import BENCH, FLY, INCLINE, seed_judgment_user, training_clock
from tests.pretraining_fixture_419 import DAYS
from tests.weekly_fixture import END

ALL = BENCH, INCLINE, FLY
CASES = {
    "level_after_drop": ((12, 6, 6), {}),
    "level_alone": ((6, 6, 6), {}),
    "more_effort": ((8, 8, 8), {x: (3, 2, 0) for x in ALL}),
    "less_effort": ((8, 8, 8), {x: (0, 2, 3) for x in ALL}),
    "steady_effort": ((8, 8, 8), {x: (3, 3, 3) for x in ALL}),
    "incline_effort": ((8, 8, 8), {INCLINE: (3, 2, 0)}),
}


def fingerprint(db):
    ledger = web.ledger(db)
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        for table in ("strength_set", "training_event"):
            rows = conn.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
            ledger[table + "_sha256"] = hashlib.sha256(repr(rows).encode()).hexdigest()
    return ledger


def prepare(db, case, out):
    reps, efforts = CASES[case]
    with closing(Repository(db)) as repo:
        service = TrainingService(repo)
        rows = seed_judgment_user(repo, publication_dates=DAYS, bench=reps, incline=reps, fly=reps)["records"]
        for i, day in enumerate(DAYS):
            with training_clock(day + "T20:00:00+08:00"):
                for lift, values in efforts.items():
                    row = rows[day][lift]
                    if row["rir"] != values[i]:
                        service.edit_set(row["set_uuid"], {"rir": values[i]}, base_revision=row["revision"])
                        rows[day][lift] = service.get_set(row["set_uuid"])
        write(out / "inputs.json", dict(case=case, dates=DAYS, reps=reps, efforts=efforts, cutoff=END, originals=rows))
        saved, summary = _issue(repo)
        save_report(repo, saved, out)
        print(case, summary["brief"], flush=True)
    return saved, summary, rows


def frames(page, out, width, zoom):
    page.set_viewport_size({"width": width, "height": 900 if width == 1440 else 844})
    if zoom != 100:
        page.add_style_tag(content=f"html {{font-size:{zoom}% !important}}")
    page.wait_for_timeout(160)
    measurements = {}
    for key in ("finding", "body", "safety", "action", "update"):
        p = page.locator(f'[data-hz-brief="{key}"]')
        p.evaluate("e=>e.scrollIntoView({block:'center'})")
        page.wait_for_timeout(130)
        geometry = p.evaluate("""e=>{
          const b=e.getBoundingClientRect();
          const r=document.createRange();
          r.selectNodeContents(e);
          const lines=Array.from(r.getClientRects()).filter(a=>a.width>1);
          return {x:b.x, y:b.y, right:b.right, bottom:b.bottom, height:b.height,
                  horizontal_overflow:Math.max(0,...lines.flatMap(a=>[-a.left,a.right-innerWidth])),
                  vertical_clip: Math.max(0, -b.top, b.bottom-innerHeight),
                  hit:lines.every(a=>e.contains(document.elementFromPoint(a.left+a.width/2,a.top+a.height/2)))}
        }""")
        measurements[key] = geometry
        if width == 320 and zoom != 100 and key in ("safety", "action"):
            page.screenshot(path=out / f"history-320-150-{key}.png")
    return measurements


def visit(page, out, role, url, saved, rows, before):
    open_summary(page, url, saved["report_id"])
    link = page.locator(f'[data-hz-brief="{role}"] a').filter(has_text="上斜")
    assert link.count() == 1
    result = dict(text=link.inner_text(), url=link.get_attribute("href"))
    link.click()
    page.get_by_text("原组修订", exact=False).first.wait_for()
    web.settled(page)
    chooser = page.get_by_role("combobox", name="选择要核对的结论")
    page.wait_for_timeout(500)
    if "杠铃平板卧推" in result["text"]:
        chooser.wait_for()
        chooser.click()
        page.get_by_role("option").filter(has_text="上斜").click()
    observations = result["records"] = {}
    for day in reversed(DAYS):
        row = rows[day][INCLINE]
        match = f"原组修订 {row['revision']} · {row['set_uuid']}"
        if day != DAYS[-1]:
            menu = page.get_by_role("combobox", name="核对原组的日期与时刻")
            menu.click()
            options = page.get_by_role("option")
            if "dates" not in result:
                result["dates"] = options.all_inner_texts()
            choice = options.filter(has_text=day)
            if before and not choice.count():
                page.keyboard.press("Escape")
                observations[day] = {"available": False}
                continue
            choice.click()
        cap = page.get_by_text(match, exact=True)
        if day == DAYS[-1] and not cap.count() and chooser.count():
            page.wait_for_timeout(600)
            if not cap.count():
                chooser.click()
                page.get_by_role("option").filter(has_text="上斜").click()
        try:
            cap.wait_for(timeout=5000)
        except Exception:
            screen(page, out, role + "-error", reset=False)
            (out / "debug.txt").write_text(str([chooser.count(), page.get_by_role("combobox").all_text_contents()]))
            raise
        web.settled(page)
        cap.evaluate("e=>e.scrollIntoView({block:'center'})")
        page.wait_for_timeout(120)
        screen(page, out, role + "-" + day, reset=False)
        text = page.get_by_test_id("stMain").inner_text()
        assert match in text and "上斜哑铃卧推 · 第 1 组" in text
        observations[day] = dict(available=True, actual=match, reps=row["reps"], rir=row["rir"])
    return result


def run(browser, out, case, before):
    out.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory() as tmp, chdir(tmp):
        folder = Path(tmp)
        db = folder / ".local/healthzip.sqlite3"
        saved, summary, rows = prepare(db, case, out)
        stamp = fingerprint(db)
        script = web.wrapper(folder, cutoff=END, period="week")
        script.write_text(script.read_text().replace(str(web.ROOT / "app.py"), str(ROOT / "app.py")))
        with web.isolated_app(ROOT, folder, script=script) as base:
            measured = history(browser, base, db, out, saved, before=True, drill=False)
            result = dict(case=case, original_version=before, synthetic=True, browser=browser.version,
                          model_calls=0, download=measured["download"], report_id=saved["report_id"])
            ctx, page, errors = web.connect_page(browser, base, width=390)
            url = base + "/?workspace=review&report=" + saved["report_id"]
            try:
                result["screens"] = {}
                open_summary(page, url, saved["report_id"])
                for width, zoom in ((390, 100), (1440, 100), (320, 100), (320, 150)):
                    tag = f"history-{width}" + ("-150" if zoom == 150 else "")
                    boxes = measured[tag]["boxes"]
                    assert measured[tag]["overflow"] <= 1
                    for k, line in summary["brief"].items():
                        assert boxes[k]["text"] == line and line in saved["markdown"]
                        assert boxes[k]["font_px"] >= (23 if zoom == 150 else 16)
                    inspected = frames(page, out, width, zoom)
                    result["screens"][tag] = inspected
                    write(out / "checks.json", result)
                    for k, geom in inspected.items():
                        assert geom["horizontal_overflow"] <= 1, (k, geom)
                        assert geom["vertical_clip"] <= 1 and geom["hit"], (k, geom)
                page.set_viewport_size({"width": 390, "height": 844})
                for role in ("finding", "action"):
                    result[role] = visit(page, out, role, url, saved, rows, before)
                marker = page.locator("[data-hz-review-model-calls]")
                assert marker.get_attribute("data-hz-review-model-calls") == "0" and not errors
            finally:
                ctx.close()
            result["before"] = stamp
            result["after"] = fingerprint(db)
            write(out / "checks.json", result)
            assert result["before"] == result["after"]
        print(case, "ok", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--before", action="store_true")
    parser.add_argument("--cases", nargs="+", choices=CASES, default=list(CASES))
    args = parser.parse_args()
    for key in list(os.environ):
        if key.startswith("HEALTHZIP_"):
            del os.environ[key]
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    print("source", ROOT, flush=True)
    with sync_playwright() as playwright:
        browser = web.browser_launch(playwright)
        try:
            for case in args.cases:
                run(browser, args.out.resolve() / case, case, args.before)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
