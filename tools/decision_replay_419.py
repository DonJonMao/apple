"""Real, offline writer and Chromium checks. Use a clean output per build."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from contextlib import chdir, closing
from pathlib import Path
from time import perf_counter

import monthly_report_v3_browser as web
from monthly_reader_browser import (
    check_chart,
    failure_receipt,
    geometry,
    inject_failure,
    signed_prose,
)
from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import BrowserCheck
from training_reader_browser import clocked, picture, read_issues

import healthzip
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_objects import read_multi_period
from tests.decision_fixture_419 import seed_ordinary
from tests.pretraining_fixture_419 import scenario
from tests.weekly_419_fixture import SEQUENCES, seed_week_419
from tests.weekly_fixture import seed_week
from tools.weekly_replay import issue

ORDINARY = ("ordinary", "category", "session", "exercise", "mixed", "free", "single", "no_protocol", "history", "partial", "warmup")
PLAN = ("plan1", "plan12", "order_plan")
WEEK = (*ORDINARY, *SEQUENCES, *PLAN, *(f"W{i:02}" for i in range(1, 13)), "body", "load", "flat")
MONTH = ("M01", "M04", "M06")
TODAY = ("sleep_missing", "sleep225", "sleep480", "rise32", "down32", "diverge", "diverge-plain",
         "opposing", "both", "only_first", "backfill", "late_report", "revised", "ineligible", "first")
ROOT = Path(healthzip.__file__).resolve().parents[2]


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str) + "\n")


def seed(repo, name):
    if name in ORDINARY or name == "failure":
        return seed_ordinary(repo, name if name != "failure" else "ordinary")
    if name in SEQUENCES or name in PLAN:
        return seed_week_419(repo, name), SEQUENCES.get(name)
    return seed_week(repo, {"M01": "W02", "M04": "W04", "M06": "W05"}.get(name, name)), None


def save_report(repo, report, folder):
    text = report["markdown"].encode()
    saved = load_report(repo, report["report_id"])
    assert saved["markdown"].encode() == text
    detail = read_multi_period(repo, saved, fields=("observation_summary", "report_plan"))
    (folder / "report.md").write_bytes(text)
    proof = {k: saved.get(k) for k in ("report_id", "version", "content_signature", "created_at", "report_window",
                                        "cutoff_time", "input_snapshot", "freeze_request_id", "finding_links")}
    proof.update(sha256=hashlib.sha256(text).hexdigest(), synthetic=True, reopened_equal=True,
                 view=report["reading_view"]["version"], **detail)
    write(folder / "signature.json", proof)
    return proof


def screen(page, output, name, *, reset=True):
    web.settled(page)
    measured = geometry(page) if reset else {}
    measured["headings"] = page.locator("h2,h3,h4").evaluate_all("""els=>els.filter(e=>
        e.getBoundingClientRect().height && /下一步|下期关注|本周判断/.test(e.innerText))
        .map(e=>({text:e.innerText, y:e.getBoundingClientRect().y}))""")
    (output / f"{name}.txt").write_text(page.get_by_test_id("stMain").inner_text())
    page.screenshot(path=output / f"{name}.png")
    return measured


def open_summary(page, url, identity):
    page.goto(url)
    page.locator(f'[data-hz-report-id="{identity}"]').first.wait_for(state="attached", timeout=90000)
    web.settled(page)


def history(browser, base, db, out, report, *, before, drill=True):
    identity = report["report_id"]
    url = base + "/?workspace=review&report=" + identity
    context, page, errors = web.connect_page(browser, base, width=390)
    result = {}
    try:
        start = perf_counter()
        open_summary(page, url, identity)
        result["first_open_s"] = perf_counter() - start
        for width, scale in ((390, 100), (1440, 100), (320, 100), (320, 150)):
            page.set_viewport_size({"width": width, "height": 900 if width == 1440 else 844})
            if scale != 100:
                page.add_style_tag(content=f"html {{font-size:{scale}% !important}}")
            page.wait_for_timeout(160)
            name = f"history-{width}" + ("-150" if scale != 100 else "")
            measure = result[name] = screen(page, out, name)
            if not before and report["multi_period"]["observation_summary"].get("graph"):
                check_chart(page, report["multi_period"]["observation_summary"],report["markdown"])
                assert measure["overflow"] <= 1
                measure["step_px"]=page.locator(".hz-step").evaluate("e=>parseFloat(getComputedStyle(e).fontSize)")
                assert measure["step_px"]>=(23 if scale>100 else 16)
            elif not before:
                brief = report["multi_period"]["observation_summary"]["brief"]
                assert measure["overflow"] <= 1
                for part, text in brief.items():
                    if not text:
                        continue
                    box = measure["boxes"][part]
                    assert box["text"] == text and text in report["markdown"], (part, box)
                    if width >= 390 and part != "update":
                        assert box["visible"] and box["font_px"] >= 16, (part, box)
        if not before and not report["multi_period"]["observation_summary"].get("graph"):
            assert result["history-320-150"]["boxes"]["action"]["font_px"] >= 23
        page.set_viewport_size({"width": 390, "height": 844})
        open_summary(page, url, identity)
        result["download"] = web.download_report(page, report["markdown"], out / "history.md")
        if drill:
            for role in ("finding", "body", "action"):
                open_summary(page, url, identity)
                signed_prose(page)
                target = page.locator(f'[data-hz-brief="{role}"] a.hz-observation-link')
                if not target.count():
                    continue
                target.first.focus()
                page.keyboard.press("Enter")
                page.get_by_text("原组修订", exact=False).first.wait_for()
                screen(page, out, role)
                result[role] = page.get_by_test_id("stMain").inner_text()
                if role == "body":
                    page.get_by_role("combobox", name="核对原组的日期与时刻").click()
                    page.get_by_role("option").last.click()
                    page.wait_for_timeout(400)
                    screen(page, out, "other-end")
                    result["other"] = page.get_by_test_id("stMain").inner_text()
            if not before and out.name == "load":
                for title, exercise in [("平板", "psa.ex.barbell_bench_press"), ("上斜", "psa.ex.dumbbell_incline_press"),
                                        ("夹胸", "psa.ex.cable_chest_fly")]:
                    open_summary(page, url, identity)
                    signed_prose(page)
                    item = page.locator('[data-hz-brief="finding"] a.hz-observation-claim').filter(has_text=title)
                    item.click()
                    page.get_by_text("原组修订", exact=False).first.wait_for()
                    screen(page, out, "inline-" + title)
                    with closing(Repository(db)) as repo:
                        records = read_multi_period(repo, report, fields=("raw_training_records",))["raw_training_records"]
                    row, = [r for r in records if r["ended_at"][:10] == "2026-11-25" and r["catalog_id"] == exercise]
                    result[title] = row["set_uuid"]
                    assert "原组修订 " + str(row["revision"]) + " · " + row["set_uuid"] in page.get_by_test_id("stMain").inner_text()
                for day, field in (("25", "body"), ("21", "other")):
                    with closing(Repository(db)) as repo:
                        records = read_multi_period(repo, report, fields=("raw_training_records",))["raw_training_records"]
                    ref, = [r for r in records if r["ended_at"][:10] == "2026-11-" + day
                            and r["catalog_id"] == "psa.ex.dumbbell_incline_press"]
                    assert f"原组修订 {ref['revision']} · {ref['set_uuid']}" in result[field]
                    assert "450→450 分钟" in result[field]
        assert not errors
        assert page.locator("[data-hz-review-model-calls]").get_attribute("data-hz-review-model-calls") == "0"
        return result
    finally:
        write(out / "history.json", result)
        context.close()


def report_case(browser, folder, database, name, out, before, generate, archive):
    period = "month" if name in MONTH else "week"
    kwargs = {"week_start": "2026-11-23"} if name in PLAN else {}
    with closing(Repository(database)) as repo:
        options, rows = seed(repo, name)
        write(out / "inputs.json", {"case": name, "options": options, "period": period,
                                    "rows": rows, "kwargs": kwargs, "events": [dict(r) for r in repo.rows(
                                        "SELECT event_id,action,recorded_at,payload_json FROM training_event ORDER BY rowid")]})
        if not generate:
            report = issue(repo, options, period, **kwargs)
            save_report(repo, report, out)
    data = {"case": name, "synthetic": True, "model_calls": 0}
    if browser:
        script = web.wrapper(folder, cutoff=options["cutoff_time"], period=period)
        script.write_text(script.read_text().replace(str(web.ROOT / "app.py"), str(ROOT / "app.py")))
        if name == "failure":
            inject_failure(script)
        with web.isolated_app(ROOT, folder, script=script) as base:
            if generate:
                ctx, page, errors = web.connect_page(browser, base, width=390)
                page.goto(base + "/?workspace=review&report_mode=" + period)
                button = page.get_by_role("button", name="生成当前周期复盘" if period == "week" else "生成 2026-11 月报",
                                          exact=True)
                button.wait_for()
                data["entry"] = screen(page, out, "entry")
                started = perf_counter()
                button.click()
                if name == "failure":
                    data["failure"] = failure_receipt(page, database, out, 390, started)
                    identity = data["failure"]["id"]
                else:
                    marker = page.locator("[data-hz-report-id]").first
                    marker.wait_for(state="attached", timeout=120000)
                    data["generated"] = screen(page, out, "generated")
                    identity = marker.get_attribute("data-hz-report-id")
                with closing(Repository(database)) as repo:
                    report = load_report(repo, identity)
                    save_report(repo, report, out)
                if name != "failure":
                    if not before and report["multi_period"]["observation_summary"].get("graph"):
                        check_chart(page,report["multi_period"]["observation_summary"], report["markdown"])
                    elif not before:
                        for role in ("finding", "body", "action", "safety"):
                            line = report["multi_period"]["observation_summary"]["brief"][role]
                            box = data["generated"]["boxes"][role]
                            assert box["text"] == line and (not line or box["visible"]), (role, box)
                    data["download"] = web.download_report(page, report["markdown"], out / "generated.md")
                assert not errors
                ctx.close()
            ledger = web.ledger(database)
            history(browser, base, database, out, report, before=before)
            assert ledger == web.ledger(database)
            data["read_only_ledger"] = ledger
    if archive:
        web.copy_database(database, archive / (name + ".db"))
    write(out / "result.json", data)


def training_case(browser, folder, database, name, out, before):
    with closing(Repository(database)) as repo:
        bundle = scenario(repo, name, issue=False)
        write(out / "inputs.json", bundle["inputs"])
        for report in bundle["reports"]:
            target = out / report["period"]
            target.mkdir()
            save_report(repo, report, target)
    with web.isolated_app(ROOT, folder, script=clocked(ROOT, folder)) as base:
        ctx, page, errors = web.connect_page(browser, base, width=390)
        check = BrowserCheck(page, database, out)
        page.goto(base + "/?workspace=strength")
        check.wait(lambda: check.testid("continue-training").is_visible(), "active session")
        check.click("open-session")
        review = lambda: check.testid("session-review")  # noqa: E731
        check.wait(lambda: review().get_attribute("data-review-status") == "ready", "local review")
        saved, = read_issues(database)
        identity = review().get_attribute("data-review-id")
        assert identity == saved["review_id"] and saved["session_id"] == bundle["session"]["id"]
        text = review().inner_text()
        (out / "review.txt").write_text(text)
        write(out / "signature.json", {key: saved.get(key) for key in
                                        ("review_id", "cutoff_time", "schema_version", "session_id", "today_reading",
                                         "target_performance")})
        views = [picture(check, "review", w) for w in (390, 1440, 320)]
        views.append(picture(check, "review", 390, True))
        write(out / "geometry.json", views)
        page.reload()
        check.wait(lambda: review().get_attribute("data-review-id") == identity, "same review")
        assert len(read_issues(database)) == 1 and review().inner_text() == text and not errors
        ctx.close()
        write(out / "result.json", dict(case=name, synthetic=True, model_calls=0, reload_equal=True,
                                        review_id=identity))
        if not before:
            assert all(v["scroll"] <= v["width"] + 1 and not v["badControls"] for v in views)
            if name in ("rise32", "down32"):
                assert "分化" not in text
            if name == "sleep225":
                assert "3 小时 45" in text and "7 小时 30" in text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("training", "sign", "history", "generate"))
    parser.add_argument("out", type=Path)
    parser.add_argument("--before", action="store_true")
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--cases", nargs="+")
    args = parser.parse_args()
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    for key in list(os.environ):
        if key.startswith("HEALTHZIP_"):
            del os.environ[key]
    chosen = args.cases or (TODAY if args.mode == "training" else (*WEEK, *MONTH))
    print("source", ROOT, flush=True)
    with sync_playwright() as playwright:
        browser = web.browser_launch(playwright) if args.mode != "sign" else None
        for name in chosen:
            out = args.out.resolve() / name
            archive = args.archive.resolve() if args.archive else None
            out.mkdir(exist_ok=False, parents=True)
            with tempfile.TemporaryDirectory() as d, chdir(d):
                path = Path(d)
                db = path / ".local/healthzip.sqlite3"
                if args.mode == "training":
                    training_case(browser, path, db, name, out, args.before)
                else:
                    report_case(browser, path, db, name, out, args.before, args.mode == "generate", archive)
            print(name, "ok", flush=True)
        if browser:
            browser.close()


if __name__ == "__main__":
    main()
