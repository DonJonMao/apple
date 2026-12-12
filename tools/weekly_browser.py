"""Exercise actual application buttons and durable receipts. Only synthetic workspaces."""
import argparse
import json
import os
import tempfile
from contextlib import closing
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit

import monthly_report_v3_browser as web
from monthly_reader_browser import failure_receipt, geometry, inject_failure, reflow
from playwright.sync_api import sync_playwright

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from tests.weekly_fixture import seed_week


def screen(page, folder, label):
    web.settled(page)
    measure = geometry(page)
    measure["controls"] = page.evaluate("""()=>[...document.querySelectorAll('h2,h3,h4,button,.hz-month-meta')].
       filter(e=>/下期关注|生成当前周期复盘|下一步|部位表现研判|共同观察与反例|周报/.test(e.innerText)).
       map(e=>({name:e.innerText,y:e.getBoundingClientRect().y,bottom:e.getBoundingClientRect().bottom,
                collapsed:!!e.closest('details:not([open])')}))""")
    page.screenshot(path=folder / (label + ".png"))
    (folder / (label + ".txt")).write_text(page.get_by_test_id("stMain").inner_text())
    return measure


def ready(page, folder, label, db, *, require):
    page.locator("[data-hz-report-id]").first.wait_for(state="attached", timeout=60000)
    measure = screen(page, folder, label)
    assert not page.get_by_test_id("stException").count()
    identity = page.locator("[data-hz-report-id]").first.get_attribute("data-hz-report-id")
    with closing(Repository(db)) as repo:
        report = load_report(repo, identity)
    if require:
        assert measure["overflow"] <= 1
        brief = report["multi_period"]["observation_summary"]["brief"]
        for key in ("finding", "body", "action", "safety", "update"):
            if brief[key]:
                box = measure["boxes"][key]
                assert box["text"] == brief[key] and brief[key] in report["markdown"]
                if key != "update":
                    assert box["visible"] and box["font_px"] >= 16, (folder, key, box)
    download = web.download_report(page, report["markdown"], folder / (label + ".md"))
    return {"id": identity, "geometry": measure, "download": download}


def check_originals(page, base, folder, identity, db):
    with closing(Repository(db)) as repo:
        report = load_report(repo, identity)
        summary = web.read_multi_period(repo, report, fields=("observation_summary",))["observation_summary"]
    receipt = {}
    for role in ("action", "finding", "body"):
        if "brief_links" in summary:
            links = summary["brief_links"][role]
            link = summary["evidence"][links[0]] if links else None
        else:
            link = next((e for e in summary["evidence"] if e["role"] == role), None)
        if not link:
            continue
        page.goto(base + "/?workspace=review&report=" + identity)
        target = page.locator(f'[data-hz-brief="{role}"] a.hz-observation-link')
        target.wait_for()
        web.settled(page)
        target.click()
        page.get_by_text("原组修订", exact=False).first.wait_for()
        receipt[role] = screen(page, folder, role)
        text = page.get_by_test_id("stMain").inner_text()
        points = {p["id"]: p for p in summary["records"]}
        ref = link["refs"][-1 if role == "body" else 0]
        assert f"原组修订 {points[ref]['revision']} · {ref}" in text
        receipt[role]["initial"] = [points[ref]["date"], points[ref]["exercise"], ref, points[ref]["revision"]]
        if role == "body":
            page.get_by_role("combobox", name="核对原组的日期与时刻").click()
            page.get_by_role("option").last.click()
            other = link["refs"][0]
            page.get_by_text(f"原组修订 {points[other]['revision']} · {other}", exact=False).first.wait_for()
            receipt[role]["other"] = [points[other]["date"], other, points[other]["revision"]]
            screen(page, folder, "paired")
    return receipt


def run(browser, root, output, case, width, before, archive, count):
    folder = output / f"{case}-{width}-{count}"
    folder.mkdir(parents=True, exist_ok=False)
    data = {"case": case, "chromium": browser.version, "synthetic": True}
    with tempfile.TemporaryDirectory() as d:
        work = Path(d)
        db = work / ".local/healthzip.sqlite3"
        with closing(Repository(db)) as repo:
            seed = seed_week(repo, case)
        script = web.wrapper(work, cutoff=seed["cutoff_time"], period="week")
        script.write_text(script.read_text().replace(str(web.ROOT / "app.py"), str(root / "app.py"))
                          .replace(f"value=datetime.fromisoformat({seed['cutoff_time']!r})",
                                   "value=datetime.fromisoformat(open('time.txt').read())"))
        clock = work / "time.txt"
        clock.write_text(seed["cutoff_time"])
        if case == "failure":
            inject_failure(script)
        with web.isolated_app(root, work, script=script) as base:
            context, page, errors = web.connect_page(browser, base, width=width)
            page.set_viewport_size({"width": width, "height": 844 if width == 390 else 900})
            url = "/?workspace=review&report_mode=week"
            page.goto(base + url)
            button = page.get_by_role("button", name="生成当前周期复盘", exact=True)
            button.wait_for()
            web.settled(page)
            if count != 8:
                page.get_by_role("button", name="比较范围").click()
                field = page.get_by_role("spinbutton", name="显示日历周数")
                field.fill(str(count))
                field.press("Enter")
                page.wait_for_timeout(400)
                web.settled(page)
                page.keyboard.press("Escape")
            data["entry"] = screen(page, folder, "entry")
            started = perf_counter()
            button.click()
            if case == "failure":
                data["failure"] = failure_receipt(page, db, folder, width, started)
                identity = data["failure"]["id"]
            else:
                page.locator("[data-hz-report-id]").first.wait_for(state="attached", timeout=90000)
                data["to_fact_seconds"] = perf_counter() - started
                data["generated"] = ready(page, folder, "generated", db, require=not before)
                identity = data["generated"]["id"]
            query = "?" + urlsplit(page.url).query
            data["query"] = query
            ledger = web.ledger(db)
            assert ledger["joint_period_report"] == 1
            if case == "W02":
                page.goto(base + "/" + query)
                page.locator("[data-hz-report-id], [data-testid=stAlert]").first.wait_for(state="attached")
                web.settled(page)
                data["task_open"] = bool(page.locator(f'[data-hz-report-id="{identity}"]').count())
                if not before:
                    assert data["task_open"], query
                clock.write_text("2026-11-30T08:00:00+08:00")
                extra, fresh, issues = web.connect_page(browser, base, width=width)
                fresh.goto(base + url)
                fresh.get_by_role("button", name="生成当前周期复盘", exact=True).wait_for()
                data["monday"] = screen(fresh, folder, "monday")
                data["last_week_leaked"] = bool(fresh.locator("[data-hz-report-id]").count())
                if not before:
                    assert not data["last_week_leaked"] and not issues
                extra.close()
            started = perf_counter()
            page.goto(base + "/?workspace=review&report=" + identity)
            page.locator("[data-hz-report-id]").first.wait_for(state="attached")
            web.settled(page)
            data["reopen_seconds"] = perf_counter() - started
            data["history"] = ready(page, folder, "history", db, require=not before)
            if "generated" in data:
                assert data["generated"]["download"]["sha256"] == data["history"]["download"]["sha256"]
            if not before and case != "failure":
                if width == 390:
                    data["scale"] = reflow(page, folder)
                    page.set_viewport_size({"width": width, "height": 844})
                data["links"] = check_originals(page, base, folder, identity, db)
            assert not errors and ledger == web.ledger(db)
            data["read_only_ledger"] = ledger
            assert page.locator("[data-hz-review-model-calls]").get_attribute("data-hz-review-model-calls") == "0"
            context.close()
        if case == "W02":
            with web.isolated_app(root, work, script=script) as new:
                context, page, errors = web.connect_page(browser, new, width=width)
                page.goto(new + "/" + query)
                page.locator("[data-hz-report-id], [data-testid=stAlert]").first.wait_for(state="attached")
                web.settled(page)
                data["restart"] = bool(page.locator(f'[data-hz-report-id="{identity}"]').count())
                if not before:
                    assert data["restart"]
                    for field, value in [("report_count", str(52 if count != 52 else 4)), ("week_start", "2026-11-16"),
                                         ("report_plan", "invalid")]:
                        from urllib.parse import parse_qs, urlencode
                        params = {k: v[0] for k, v in parse_qs(query[1:]).items()}
                        page.goto(new + "/?" + urlencode({**params, field: value}))
                        page.get_by_text("已过期", exact=False).first.wait_for()
                        assert not page.locator("[data-hz-report-id]").count()
                        data["rejected_" + field] = True
                assert ledger == web.ledger(db) and not errors
                context.close()
            if archive:
                web.copy_database(db, archive / (folder.name + ".db"))
    (folder / "receipt.json").write_text(json.dumps(data, ensure_ascii=False, indent=2))
    print(folder, "ok", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, default=Path.cwd())
    parser.add_argument("--before", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--cases", nargs="+", default=["W02", "W04", "W05", "W11", "W12"])
    parser.add_argument("--widths", nargs="+", type=int, default=[390, 1440])
    parser.add_argument("--count", type=int, default=8)
    args = parser.parse_args()
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    for key in list(os.environ):
        if key.startswith(("HEALTHZIP_AI_", "HEALTHZIP_DB")):
            del os.environ[key]
    with sync_playwright() as playwright:
        browser = web.browser_launch(playwright)
        for case in args.cases:
            for width in args.widths:
                run(browser, args.checkout.resolve(), args.output, case, width, args.before, args.archive, args.count)
        browser.close()


if __name__ == "__main__":
    main()
