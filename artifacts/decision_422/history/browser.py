"""V03. Exercise the signed reports on a shared synthetic November database."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from contextlib import chdir, closing, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import monthly_report_v3_browser as web
from decision_replay_419 import open_summary, write
from playwright.sync_api import expect, sync_playwright

import healthzip
from healthzip.db.repository import Repository
from tests.muscle_judgment_fixture import INCLINE, seed_judgment_user

ROOT = Path(healthzip.__file__).resolve().parents[2]
CASES = ("fall_after_omit", "fall_after_omit_no_intermediate_week", "fall_after_gain")


def prepare(folder):
    folder.mkdir()
    with chdir(folder), closing(Repository(folder / "seed.db")) as repo:
        seed = seed_judgment_user(
            repo,
            publication_dates=("2026-11-10", "2026-11-16", "2026-11-21", "2026-11-25"),
            bench=[11] * 4,
            incline=[13, 12, 10, 8],
            fly=[10] * 4,
            incline_last_after=10,
        )
        write(folder / "seed.json", seed)


def sign(source, seed, case, folder, out):
    # Leave the fixture and every write via the actual product services intact.
    # Redirect only the starting database, output directory and lifetime.
    spec = importlib.util.spec_from_file_location("longitudinal", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.OUT = out
    web.copy_database(seed / "seed.db", folder / "synthetic.db")
    module.TemporaryDirectory = lambda: nullcontext(folder)
    module.seed_judgment_user = lambda *_args, **_kwargs: json.loads(
        (seed / "seed.json").read_text()
    )
    reports = []
    original = module.load_report

    def read(repo, identity):
        report = original(repo, identity)
        reports.append(report)
        return report

    module.load_report = read
    result = module.run(
        case,
        (185, 185, 185 if case == "fall_after_gain" else None),
        values=(10, 11, 9),
        publish=case != "fall_after_omit_no_intermediate_week",
    )
    db = folder / ".local/healthzip.sqlite3"
    web.copy_database(folder / "synthetic.db", db)
    return db, result, reports[-2:]


def measure(page, output, width, scale):
    page.set_viewport_size({"width": width, "height": 900 if width == 1440 else 844})
    style = page.add_style_tag(content="html {font-size:150% !important}") if scale == 150 else None
    page.wait_for_timeout(220)
    name = f"{width}" + ("-150" if style else "")
    page.screenshot(path=output / f"{name}.png")
    result = page.evaluate("""() => {
        const main=document.querySelector('[data-testid=stMain]');
        const body=main.querySelector('.hz-decisions')||main;
        const elements=[...body.querySelectorAll('.hz-step,.hz-safety,.hz-track,.hz-session,.hz-question,.hz-week-row,.hz-headline,[data-hz-brief]')];
        return {viewport:[innerWidth, innerHeight], overflow:Math.max(main.scrollWidth-main.clientWidth,body.scrollWidth-body.clientWidth),
          elements: elements.map(el=>{
            const r=el.getBoundingClientRect(), x=r.x+r.width/2,y=r.y+r.height/2;
            const hit=document.elementFromPoint(x,y);
            return {text:el.innerText, top:r.top, bottom:r.bottom,left:r.left,right:r.right, font:getComputedStyle(el).fontSize,
              visible:r.top>=0 && r.bottom<=innerHeight&&r.left>=0&&r.right<=innerWidth,
              centerHit:!!hit&&el.contains(hit),horizontal:el.scrollWidth-el.clientWidth};
          })};
    }""")
    if style:
        style.evaluate("s=>s.remove()")
    return result


def inspect(page, button, key, output, rows):
    expect(button).to_have_count(1)
    title = button.get_attribute("aria-label")
    started = perf_counter()
    button.click()
    modal = page.locator("dialog.hz-proof")
    expect(modal).to_be_visible()
    opened = perf_counter() - started
    proof = modal.locator(".hz-proof-row")
    actual = proof.evaluate_all(
        """nodes=>nodes.map(n=>({id:n.dataset.ref,revision:Number(n.dataset.revision),text:n.innerText}))"""
    )
    assert [(x["id"], x["revision"]) for x in actual] == [
        (p["set_uuid"], p["revision"]) for p in rows
    ], (title, actual, rows)
    page.screenshot(path=output / f"{key}.png")
    for i, p in enumerate(rows):
        item = proof.nth(i)
        assert p["ended_at"][:10] in actual[i]["text"] and "第 1 组" in actual[i]["text"]
        assert f"{p['reps']} 次" in actual[i]["text"]
        assert f"自报余力 {p['rir']:g} 次" in actual[i]["text"]
        rest = "未填" if p["rest_recorded_s"] is None else f"手记 {p['rest_recorded_s']:g} 秒"
        assert f"实际休息 {rest}" in actual[i]["text"]
        if p["catalog_id"] == INCLINE:
            assert "上斜" in actual[i]["text"] and "每只20kg" in actual[i]["text"].replace(" ", "")
        item.locator("summary").click()
        text = item.inner_text()
        assert (
            f"原组修订 {p['revision']} · {p['set_uuid']}" in text
            and p["session_exercise_id"] in text
        )
        actual[i]["expanded"] = text
    page.keyboard.press("Escape")
    expect(modal).not_to_be_visible()
    expect(button).to_be_focused()
    return dict(label=title, records=actual, opened_s=opened, escape_focus=True)


def check_graph(page, period, output, raw, case, meta):
    graph = page.locator("article.hz-decisions")
    incline = sorted(
        [x for x in raw if x.get("catalog_id") == INCLINE], key=lambda x: x["ended_at"]
    )
    by_date = {r["ended_at"][:10]: r for r in incline}
    rows = [by_date[d] for d in ("2026-11-25", "2026-12-05", "2026-12-12", "2026-12-19")]
    filled = case == "fall_after_gain"
    meta["incline"] = rows
    title = graph.locator(".hz-headline").inner_text()
    assert (
        ("少 2 次" if period == "week" else "回落") in title and "平板" in title and "持平" in title
    ), title
    assert all(
        phrase in graph.locator(".hz-question[aria-label*=上斜]").inner_text()
        for phrase in ("少 2 次", "多 1 次", "185 秒")
    )
    if period == "week":
        latest = graph.locator(".hz-week-row").filter(has_text="上斜")
        label = latest.get_attribute("aria-label")
        assert all(s in label.replace(" ", "") for s in ("11次", "9次", "−2次", "每只20kg")), label
        bars = latest.locator(".hz-bar").evaluate_all(
            "a=>a.map(b=>[Number(b.dataset.value),b.getBoundingClientRect().width])"
        )
        assert [x[0] for x in bars] == [11, 9] and bars[0][1] > bars[1][1]
        meta["bars"] = bars
        meta["recent"] = inspect(page, latest, "recent", output, rows[-2:])
        old = graph.locator(".hz-question[aria-label*=上斜]")
        note = old.inner_text()
        assert all(s in note for s in ("少 2 次", "多 1 次", "185 秒", "11 月 25 日")), note
        assert ("本次未填" in note) != filled and not note.startswith("，")
        meta["question"] = inspect(page, old, "question", output, rows)
    else:
        track = graph.locator(".hz-track").filter(has_text="上斜")
        meta["track"] = inspect(page, track, "track", output, rows[1:])
        for p in rows[1:]:
            d = p["ended_at"][:10]
            slot = graph.locator(f'.hz-session[data-date="{d}"]')
            slot.click()
            expect(slot).to_have_attribute("aria-pressed", "true")
            group = graph.locator(".hz-selection .hz-more")
            selected = [
                r for r in raw if (r.get("ended_at") or "")[:10] == d and r.get("catalog_id")
            ]
            selected.sort(key=lambda x: x["catalog_id"] != INCLINE)
            if "平板" in graph.locator(".hz-track").first.inner_text():
                selected.reverse()
            meta[d] = inspect(page, group, "day-" + d[-2:], output, selected)
        old = graph.locator(".hz-question[aria-label*=上斜]")
        meta["question"] = inspect(page, old, "question", output, rows)


def run(browser, args, case):
    with TemporaryDirectory() as d:
        folder = Path(d)
        db, timeline, reports = sign(args.source, args.seed, case, folder, args.output)
        out = args.output / case
        before = web.ledger(db)
        receipt = dict(
            seed_sha256=hashlib.sha256((args.seed / "seed.db").read_bytes()).hexdigest(),
            original_sha256=hashlib.sha256(args.source.read_bytes()).hexdigest(),
            report_ids=[doc["report_id"] for doc in reports],
            ledger_before=before,
            engine="Chromium " + browser.version,
            model_calls=0,
        )
        with web.isolated_app(
            ROOT, folder, script=web.wrapper(folder, cutoff="2026-12-21T00:01:00+08:00")
        ) as base:
            ctx, page, errors = web.connect_page(browser, base, width=390)
            page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
            try:
                for period, doc in zip(("week", "month"), reports, strict=True):
                    output = out / period
                    output.mkdir()
                    identity = doc["report_id"]
                    meta = receipt[period] = {}
                    saved, summary, raw = web.saved_summary(db, identity)
                    write(output / "summary.json", summary)
                    write(output / "raw.json", raw)
                    page.set_viewport_size({"width": 390, "height": 844})
                    start = perf_counter()
                    open_summary(page, base + "/?workspace=review&report=" + identity, identity)
                    if not args.before:
                        page.locator("article.hz-decisions h2").first.wait_for()
                    meta["reopen_s"] = perf_counter() - start
                    (output / "screen.txt").write_text(page.get_by_test_id("stMain").inner_text())
                    for width, scale in ((390, 100), (1440, 100), (320, 100), (320, 150)):
                        measured = measure(page, output, width, scale)
                        meta[f"{width}-{scale}"] = measured
                        if not args.before:
                            assert measured["overflow"] <= 1 and all(
                                row["horizontal"] <= 1 for row in measured["elements"]
                            ), measured
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.wait_for_timeout(200)
                    if not args.before:
                        check_graph(page, period, output, raw, case, meta)
                    meta["download"] = web.download_report(
                        page, saved["markdown"], output / "download.md"
                    )
                    assert (output / "download.md").read_bytes() == (
                        out / ("month.md" if period == "month" else "2026-12-19.md")
                    ).read_bytes()
                    assert (
                        page.locator("[data-hz-review-model-calls]").get_attribute(
                            "data-hz-review-model-calls"
                        )
                        == "0"
                    )
                receipt["ledger_after"] = web.ledger(db)
                assert receipt["ledger_after"] == before and not errors, errors
            finally:
                receipt["errors"] = errors
                write(out / "browser.json", receipt)
                ctx.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("seed", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--before", action="store_true")
    args = parser.parse_args()
    args.seed = args.seed.resolve()
    args.output = args.output.resolve()
    args.source = args.source.resolve()
    assert Path.cwd() == ROOT
    if args.before and not args.seed.exists():
        prepare(args.seed)
    args.output.mkdir()
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=os.environ["CHROME"], args=["--no-sandbox"])
        for case in CASES:
            run(b, args, case)
            print(case, "OK", flush=True)
        b.close()
