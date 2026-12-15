"""Rebuild synthetic A. Read the real HTML and dialogs, before and after a late edit."""

import gzip
import json
import sys
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import monthly_report_v3_browser as web
from decision_replay_419 import save_report, write
from playwright.sync_api import sync_playwright

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.ui.report_graph import graph_html
from healthzip.ui.theme import _styles
from tests.decision_fixture_421 import build, training_clock

ROOT = Path.cwd()
OUT = Path(sys.argv[1]).resolve()
OUT.mkdir(parents=True)
METRICS = """() => {
 const root=document.querySelector('.hz-decisions'), header=document.querySelector('.st-key-app_header');
 const rect=e=>{const {x,y,width,height,bottom}=e.getBoundingClientRect();
   return {x,y,width,height,bottom,font:parseFloat(getComputedStyle(e).fontSize),
     visible:y>=0&&bottom<=innerHeight&&width>0&&e.contains(document.elementFromPoint(x+width/2,y+height/2))}};
 const nodes=[...root.querySelectorAll('.hz-headline,.hz-plot,.hz-pair,.hz-step,.hz-safety,.hz-update')];
 const bad=[...root.querySelectorAll('button,.hz-legend,.hz-num,.hz-column-number,.hz-date,.hz-night,.hz-step,.hz-safety,.hz-note,.hz-track')].filter(e=>e.offsetWidth && (e.scrollWidth-e.clientWidth>2 || (e.tagName==='BUTTON' && (e.offsetWidth<44 || e.offsetHeight<44)))).map(e=>[e.className,e.innerText.slice(0,45),e.scrollWidth,e.clientWidth,e.offsetWidth,e.offsetHeight]);
 const s=getComputedStyle(root), color=key=>s.getPropertyValue('--hz-'+key).trim();
 return {width:innerWidth,height:innerHeight,scroll:document.querySelector('[data-testid=stMain]').scrollWidth,
   material:getComputedStyle(header).backdropFilter,bar:getComputedStyle(header).backgroundColor,scheme:s.colorScheme,
   colors:Object.fromEntries('text card control accent button on selected muted purple old warn glass focus bg'.split(' ').map(k=>[k,color(k)])),
   boxes:Object.fromEntries(nodes.map(n=>[n.className.split(' ').pop(),rect(n)])),bad};
}"""


def contrast(theme):
    def color(c):
        c = c.strip("#")
        if len(c) in (3,4): c = "".join(x*2 for x in c)
        return [int(c[i : i + 2], 16) / 255 for i in range(0, len(c), 2)]

    def lum(rgb):
        return sum(
            c * (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4)
            for x, c in zip(rgb, [0.2126, 0.7152, 0.0722])
        )

    def ratio(a, b):
        low, high = sorted((lum(a), lum(b)))
        return round((high + 0.05) / (low + 0.05), 3)

    c = {k: color(v) for k, v in theme.items()}
    res = {}
    for fg, bg in [
        ("text", "card"),
        ("text", "selected"),
        ("muted", "card"),
        ("muted", "control"),
        ("purple", "selected"),
        ("warn", "card"),
        ("on", "button"),
        ("accent", "card"),
        ("old", "card"),
        ("old", "selected"),
        ("focus", "card"),
        ("focus", "selected"),
        ("accent", "selected"),
    ]:
        res[fg + "-" + bg] = ratio(c[fg], c[bg])
    for bg in [0, 1]:
        mix = [x * c["glass"][3] + bg * (1 - c["glass"][3]) for x in c["glass"][:3]]
        for fg in ("text", "muted", "focus"):
            res[fg + "-glass-on-" + str(bg)] = ratio(c[fg], mix)
    return res


def shot(p, folder, name, strict=False):
    web.settled(p)
    p.mouse.move(1, 1)
    p.get_by_test_id("stMain").evaluate("e=>e.scrollTo(0,0)")
    p.wait_for_timeout(200)
    m = p.evaluate(METRICS)
    p.screenshot(path=folder / (name + ".png"))
    (folder / (name + ".txt")).write_text(p.get_by_test_id("stMain").inner_text())
    m["ratios"] = contrast(m["colors"])
    print(
        name,
        [k for k, v in m["boxes"].items() if not v["visible"]],
        m["bad"][:3],
        m["scroll"],
        flush=True,
    )
    if strict:
        assert all(v["visible"] for k, v in m["boxes"].items() if k != "hz-update"), m
    assert m["scroll"] <= m["width"] + 1
    return m


def choose(p, theme, solid):
    p.get_by_role("button", name="外观").click()
    p.get_by_text({"dark": "深色", "light": "浅色"}[theme], exact=True).last.click()
    p.locator("[data-hz-theme=" + theme + "]").wait_for()
    web.settled(p)
    if solid != bool(p.locator("[data-material=solid]").count()):
        p.get_by_text("减少透明度", exact=True).last.click()
        p.locator("[data-material=" + ("solid" if solid else "glass") + "]").wait_for()
    p.keyboard.press("Escape")
    p.wait_for_timeout(150)
    web.settled(p)
    assert not p.get_by_text("减少透明度", exact=True).last.is_visible()
    p.locator(".hz-graph-body").wait_for()


def probe_action(p, folder, graph, control, refs, label, log):
    control.focus()
    start = perf_counter()
    control.press("Enter")
    panel = p.locator("dialog.hz-proof[open]")
    panel.wait_for()
    elapsed = perf_counter() - start
    p.screenshot(path=folder / (label + ".png"))
    rows = panel.locator(".hz-proof-row")
    ids = rows.evaluate_all("es=>es.map(e=>e.dataset.ref)")
    assert set(ids) == set(refs) and len(ids) == len(set(refs)), (ids, refs)
    for i, ref in enumerate(ids):
        row = rows.nth(i)
        mark = graph["marks"][ref]
        assert str(mark["revision"]) == row.get_attribute("data-revision")
        assert all(
            x in row.inner_text()
            for x in [
                mark["exercise"],
                mark["date"],
                mark["load"],
                f"{mark['value']:g} " + mark["unit"],
            ]
        )
        row.locator("summary").click()
        assert ref in row.inner_text() and mark["session_exercise_id"] in row.inner_text()
    log[label] = {"seconds": elapsed, "refs": ids, "text": panel.inner_text()}
    (folder / (label + ".txt")).write_text(panel.inner_text())
    p.keyboard.press("Escape")
    panel.wait_for(state="hidden")
    assert control.evaluate("e=>e===document.activeElement")
    log[label]["focus_returned"] = True


def select(p, c):
    start = perf_counter()
    c.press("Space")
    p.evaluate(
        "()=>new Promise(res=>requestAnimationFrame(()=>requestAnimationFrame(()=>res(true))))"
    )
    return perf_counter() - start


def inspect(p, out, view, period, receipt):
    (scope,) = view["scopes"]
    rows = scope["rows"]
    marks = view["marks"]
    incline = rows[1]
    receipt["switches"] = {}
    if period != "month":
        assert len(view["sleep"]) == 2
        assert all(v["minutes"] == 450 for v in view["sleep"].values())
        for mode, idx, before, delta in [
            ("last", 0, 10, 2),
            ("aligned", 1, 12 if period == "wed" else 11, 4 if period == "wed" else 3),
            ("last", 0, 10, 2),
        ]:
            c = p.locator(".hz-toggle button").nth(idx)
            sec = select(p, c)
            state = p.locator(".hz-graph-body")
            assert state.get_attribute("data-mode") == mode
            text = state.inner_text()
            assert (
                ("低" if idx else "少") + " " + str(delta) + " 次"
            ) in text and "夹胸持平" in text, text[:120]
            bars = state.locator(".hz-bar").evaluate_all(
                "es=>es.map(e=>[+e.dataset.value,e.getBoundingClientRect().width])"
            )
            assert [v for v, w in bars] == [before, 8, before, 8, 12, 12]
            assert all(abs(w / bars[-1][1] - v / 12) < 0.01 for v, w in bars)
            row = p.locator(".hz-week-row").nth(1)
            assert (
                "上斜" in row.inner_text()
                and "每只20 kg" in row.inner_text()
                and str(delta) in row.inner_text()
            )
            if idx:
                assert "上周同期" in text and "11/16" in text
            receipt["switches"].setdefault(mode, []).append(dict(seconds=sec, bars=bars, body=text))
            shot(p, out, mode)
            probe_action(p, out, view, row, incline[mode]["refs"], "incline-" + mode, receipt)
        probe_action(
            p,
            out,
            view,
            p.locator(".hz-pair"),
            [ref for r in rows for ref in r["last"]["refs"]],
            "sleep-pair",
            receipt,
        )
    else:
        columns = p.locator(".hz-pillar").evaluate_all(
            "es=>es.map(e=>[+e.dataset.value,e.getBoundingClientRect().height])"
        )
        assert [n for n, h in columns] == [8, 9, 10, 12, 10, 8] and all(
            abs(h / columns[3][1] - n / 12) < 0.01 for n, h in columns
        )
        receipt["columns"] = columns
        for day, value, minutes in [(16, 12, 450), (10, 10, 405), (25, 8, 450)]:
            date = f"2026-11-{day}"
            item = p.locator(f'.hz-session[data-date="{date}"]')
            sec = select(p, item)
            assert item.get_attribute("aria-pressed") == "true"
            refs = [uid for uid, m in marks.items() if m["date"] == date]
            assert sorted(marks[u]["value"] for u in refs) == [value, value, 12]
            text = p.locator(".hz-pair").inner_text()
            assert f"11/{day}" in text and ("6:45" if minutes == 405 else "7:30") in text
            if day == 10:
                assert "9 次 → 11/10 10 次" in text
            receipt["switches"][date] = dict(
                seconds=sec, body=text, selected=item.get_attribute("aria-label")
            )
            shot(p, out, date)
            probe_action(
                p, out, view, p.locator(".hz-selection button"), refs, date + "-sets", receipt
            )
            paired = [uid for row in rows for a, b in row["pairs"] if b in refs for uid in (a, b)]
            probe_action(p, out, view, p.locator(".hz-pair"), paired, date + "-sleep", receipt)
        p.locator(".hz-median summary").click()
        p.locator(".hz-median").scroll_into_view_if_needed()
        p.screenshot(path=out / "median.png")
        for i, r in enumerate(rows):
            row = p.locator(".hz-median-row").nth(i)
            if i < 2:
                assert all(
                    w in row.inner_text() for w in ["10/19", "10/26", "9.5", "1.5", "未维持到末次"]
                )
            assert len(r["aligned"]["refs"]) == 8
            probe_action(p, out, view, row, r["aligned"]["refs"], "median-" + str(i), receipt)
    p.locator(".hz-values summary").click()
    table = p.locator(".hz-values table")
    table.wait_for(state="visible")
    assert table.locator("tbody tr").count() == sum(len(r["refs"]) for r in rows)
    (out / "table.txt").write_text(table.inner_text())


def replay(out, report, summary):
    markup = graph_html(report, summary)
    title = "周报" if summary["period"] == "week" else "月报"
    (
        out / "replay.html"
    ).write_text(f"""<!doctype html><html lang=zh-CN><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>{title} · 签发只读回放</title>
 <style>{_styles()}
 body{{margin:0}}main{{max-width:1200px;margin:auto;padding:12px}}nav{{display:flex;align-items:center;gap:1rem;flex-wrap:wrap;padding:.4rem 0}}nav button{{min-height:44px;border-radius:2rem;padding:0 1rem;background:var(--hz-card);color:var(--hz-text);border:1px solid var(--hz-old)}}a{{color:var(--hz-accent)}}
 </style><body><div data-testid=stApp><main data-testid=stMain><nav data-material=glass data-hz-theme=light><a href=../../../../index.html>回对照页</a><b>{title} · 签发只读回放</b><button onclick="this.parentNode.dataset.hzTheme=this.parentNode.dataset.hzTheme=='dark'?'light':'dark'">切换明暗</button><a href=report.md>原件</a></nav>{markup}</main></div></body></html>""")


def audit(browser, case, folder):
    with TemporaryDirectory() as temp:
        work = Path(temp)
        database = work / ".local/healthzip.sqlite3"
        with chdir(work), closing(Repository(database)) as repo:
            data = build(repo, case)
            for key in ("records", "inputs"):
                write(folder / (key + ".json"), data[key])
            (folder / "review.json.gz").write_bytes(
                gzip.compress(json.dumps(data["review"], ensure_ascii=False).encode(), mtime=0)
            )
            for key, rep in data["reports"].items():
                out = folder / key
                out.mkdir()
                save_report(repo, rep, out)
                replay(out, rep, rep["multi_period"]["observation_summary"])
            if case == "A":
                row = data["records"]["2026-11-25"][1]
                uid = row["set_uuid"]
                signed = [
                    x["multi_period"]["observation_summary"]["graph"]["marks"][uid]
                    for x in data["reports"].values()
                ]
                checks = data["review"]["today_reading"]["checks"]
                opening = next(p for item in checks for p in item["records"] if p["id"] == uid)
                assert opening["revision"] == row["revision"] and all(
                    m["revision"] == row["revision"] and m["value"] == row["reps"] == 8
                    for m in signed
                )
                with training_clock("2026-12-06T12:00:00+08:00"):
                    changed = TrainingService(repo).edit_set(
                        uid, {"reps": 7}, base_revision=row["revision"]
                    )
                assert changed["revision"] > row["revision"]
                from healthzip.workflows.period_report import create_report,load_report
                from tests.integration.test_monthly_followup_handoff import _clock
                from unittest.mock import patch
                cutoff="2026-12-06T12:30:00+08:00"
                with patch("healthzip.workflows.period_report.datetime",_clock(cutoff)):
                    corrected=create_report(repo,dict(cutoff_time=cutoff,timezone="Asia/Shanghai",selection_context={}),period="month",report_month="2026-11",knowledge_root=work/"missing")
                co=folder/"corrected"
                co.mkdir()
                save_report(repo,corrected,co)
                fact=corrected["multi_period"]["observation_summary"]["graph"]["marks"][uid]
                assert fact["value"]==7 and fact["revision"]==changed["revision"]
                for old in data["reports"].values():
                    assert load_report(repo,old["report_id"])["markdown"]==old["markdown"]
                assert corrected["report_id"] not in {x["report_id"] for x in data["reports"].values()}
                write(co/"mark.json",fact)
                write(
                    folder / "revision.json",
                    dict(
                        id=uid,
                        weekly_and_monthly=signed,
                        pretraining=opening,
                        original=row,
                        later=changed,
                    ),
                )
        script = web.wrapper(work, cutoff="2026-12-06T12:30:00+08:00")
        with web.isolated_app(ROOT, work, script=script) as base:
            if case=="A":
                before=web.ledger(database)
                context,p,errors=web.connect_page(browser,base,width=390)
                p.goto(base+"/?workspace=review&report="+corrected["report_id"])
                p.locator(".hz-headline").wait_for(timeout=30000)
                shot(p,co,"corrected")
                assert json.loads(p.locator(".hz-decisions").get_attribute("data-hz-view"))["marks"][uid]==fact
                rec=web.download_report(p,corrected["markdown"],co/"download.md")
                assert before==web.ledger(database) and not errors
                write(co/"download.json",rec)
                context.close()
            for period, report in data["reports"].items():
                out = folder / period
                first = web.ledger(database)
                context, p, errors = web.connect_page(browser, base, width=390)
                console = []
                requests = []
                p.on("console", lambda m: console.append(m.text) if m.type == "error" else None)
                p.on(
                    "request",
                    lambda r: (
                        requests.append(r.url)
                        if not r.url.startswith((base, "data:", "blob:"))
                        else None
                    ),
                )
                rec = dict(
                    browser=browser.version,
                    period=period,
                    errors=errors,
                    console=console,
                    external=requests,
                    before=first,
                    views={},
                )
                try:
                    t = perf_counter()
                    p.goto(base + "/?workspace=review&report=" + report["report_id"])
                    p.locator(".hz-headline").wait_for(timeout=12000)
                    web.settled(p)
                    rec["open_s"] = perf_counter() - t
                    view = report["multi_period"]["observation_summary"]["graph"]
                    frozen = json.loads(p.locator(".hz-decisions").get_attribute("data-hz-view"))
                    assert all(frozen[k] == v for k, v in view.items())
                    views = rec["views"]
                    views["390"] = shot(p, out, "390", period != "wed")
                    assert views["390"]["scheme"] == "light"
                    inspect(p, out, view, period, rec)
                    if period != "wed":
                        p.reload()
                        p.locator(".hz-headline").wait_for()
                        web.settled(p)
                        for scheme in ["dark", "light"]:
                            if scheme == "dark":
                                p.emulate_media(color_scheme="dark")
                                assert p.evaluate(METRICS)["scheme"] == "dark"
                                p.emulate_media(color_scheme="light")
                            choose(p, scheme, False)
                            for width, height in [(390, 844), (1440, 900), (320, 844), (844, 390)]:
                                p.set_viewport_size(dict(width=width, height=height))
                                name = scheme + "-" + str(width)
                                views[name] = shot(p, out, name, width in (390, 1440))
                                assert views[name]["scheme"] == scheme
                        for width in [320, 390]:
                            p.set_viewport_size(dict(width=width, height=844))
                            style = p.add_style_tag(content="html{font-size:150%!important}")
                            name = "large-" + str(width)
                            views[name] = shot(p, out, name)
                            assert views[name]["boxes"]["hz-step"]["font"] >= 23
                            style.evaluate("s=>s.remove()")
                        p.emulate_media(reduced_motion="reduce", contrast="more")
                        views["contrast"] = shot(p, out, "contrast")
                        assert views["contrast"]["material"] == "none"
                        p.emulate_media(forced_colors="active")
                        views["forced"] = shot(p, out, "forced")
                        p.emulate_media(
                            forced_colors="none",
                            contrast="no-preference",
                            reduced_motion="no-preference",
                        )
                        fallback = p.add_style_tag(
                            content="*{backdrop-filter:none!important;-webkit-backdrop-filter:none!important}"
                        )
                        views["no-filter"] = shot(p, out, "no-filter")
                        fallback.evaluate("s=>s.remove()")
                        choose(p, "dark", True)
                        views["solid"] = shot(p, out, "solid")
                        assert views["solid"]["material"] == "none"
                        assert (
                            json.loads(p.locator(".hz-decisions").get_attribute("data-hz-view"))
                            == frozen
                        )
                    rec["download"] = web.download_report(
                        p, report["markdown"], out / "download.md"
                    )
                    rec["after"] = web.ledger(database)
                    rec["model_attempts"] = int(
                        p.locator("[data-hz-review-model-calls]").get_attribute(
                            "data-hz-review-model-calls"
                        )
                    )
                    assert not rec["model_attempts"] and first == rec["after"] and not errors
                except Exception:
                    p.screenshot(path=out / "failed.png")
                    print(p.get_by_test_id("stMain").inner_text()[:320], flush=True)
                    raise
                finally:
                    write(out / "receipt.json", rec)
                    context.close()


with sync_playwright() as pw:
    try:
        pw.webkit.launch().close()
    except Exception as e:
        (OUT / "webkit.log").write_text(str(e))
    browser = web.browser_launch(pw)
    for case in ["A", "A-wed"]:
        folder = OUT / case
        folder.mkdir()
        audit(browser, case, folder)
    browser.close()
