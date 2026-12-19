"""Check alert and background routes independently against synthetic period SQL."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

import monthly_report_v3_browser as web
from monthly_action_browser import BACK, CHOOSER, modal, open_text, reached, validate_point
from monthly_fact_browser import width_check
from monthly_fact_replay import originals, read
from playwright.sync_api import expect, sync_playwright
from report_navigation_429r import click
from strength_workbench_browser_check import isolated_app

CASES = ("28/last_limit", "28/restriction_fourth", "40/restricted")


def get_expected(raw):
    # These controlled inputs have four completed visits to one work position,
    # without warmups, corrections, equipment changes or simultaneous entries.
    (alert,) = [u for u, r in raw.items() if r["pain_flag"]]
    limited = raw[alert]
    assert limited["quality_status"] == "technique_limited"
    visits = [
        u
        for u, r in raw.items()
        if r["exercise_id"] == limited["exercise_id"] and r["set_number"] == limited["set_number"]
    ]
    assert len(visits) == 4 and visits[-1] == alert
    assert all(raw[u]["quality_status"] == "acceptable" for u in visits[:-1])
    return alert, visits[-2]


def choose(page, report, control, row, prefix, touch, image):
    params = parse_qs(urlsplit(control.get_attribute("href")).query)
    assert params["report"] == [report] and params["finding"][0].startswith(prefix)
    click(control, touch)
    chooser = page.get_by_role("combobox", name=CHOOSER)
    chooser.wait_for(timeout=45000)
    web.settled(page)
    assert parse_qs(urlsplit(page.url).query) == params
    uid = row["set_uuid"]
    stamp = f"原组修订 {row['revision']} · {uid}"
    expect(page.get_by_text(stamp, exact=True).first).to_be_visible()
    label = chooser.input_value()
    assert label.endswith(f"修订 {row['revision']} · {uid[:8]}")
    chooser.click()
    expect(page.get_by_role("option")).to_have_count(1)
    assert page.get_by_role("option").inner_text() == label
    page.keyboard.press("Escape")
    text = page.get_by_test_id("stMain").inner_text()
    validate_point(text, row, dialog=False)
    width_check(page)
    page.screenshot(path=image)
    return dict(uid=uid, revision=row["revision"], url=page.url, label=label, text=text)


def inspect(page, base, source, touch, dest):
    raw = originals(source)
    alert, previous = get_expected(raw)
    report = read(source / "result.json")["report"]
    page.goto(base + "/?workspace=review&report=" + report)
    reached(page, report)
    result = dict(report=report, limited=alert, background=previous)
    for key, css, uid in [
        ("overview", ".hz-overview button.hz-next-check", alert),
        ("prior", ".hz-overview button.hz-background", previous),
        ("area", "button.hz-step", alert),
    ]:
        ctrl = page.locator(css)
        expect(ctrl).to_have_count(1)
        proof = modal(page, ctrl, raw, touch, dest / (key + ".png"))
        assert [r["uid"] for r in proof["points"]] == [uid]
        assert ("不适" in proof["points"][0]["text"]) == (uid == alert)
        result[key] = proof
    action = open_text(page, touch).locator("a")
    expect(action).to_have_count(1)
    assert raw[alert]["exercise_name"] in action.inner_text() and "限制" in action.inner_text()
    result["action"] = choose(
        page, report, action, raw[alert], "f1-action-", touch, dest / "alert.png"
    )
    prior = page.get_by_role("link", name="另看背景")
    expect(prior).to_have_count(1)
    assert raw[previous]["set_date"] in prior.inner_text()
    result["secondary"] = choose(
        page, report, prior, raw[previous], "background-", touch, dest / "prior.png"
    )
    assert "与受限原组分开" in result["secondary"]["text"]
    click(page.get_by_role("link", name=BACK), touch)
    reached(page, report)
    result["download"] = web.download_report(
        page, (source / "month.md").read_text(), dest / "download.md"
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--cases", nargs="+", choices=CASES, default=CASES)
    parser.add_argument("--widths", nargs="+", type=int, default=[320, 390, 1440])
    args = parser.parse_args()
    with sync_playwright() as pw:
        browser = web.browser_launch(pw)
        for key in args.cases:
            source = args.root / key
            with TemporaryDirectory() as tmp:
                folder = Path(tmp)
                db = folder / ".local/healthzip.sqlite3"
                web.copy_database(source / ".local/healthzip.sqlite3", db)
                before = web.ledger(db)
                script = web.wrapper(folder, cutoff="2026-12-02T12:00:00+08:00")
                with isolated_app(web.ROOT, folder, script=script) as base:
                    for width in args.widths:
                        dest = args.out / key / str(width)
                        dest.mkdir(parents=True)
                        touch = width <= 390
                        with browser.new_context(
                            viewport=dict(width=width, height=900),
                            has_touch=touch,
                            is_mobile=touch,
                            locale="zh-CN",
                            accept_downloads=True,
                        ) as context:
                            page = context.new_page()
                            page.set_default_timeout(12000)
                            page.route(
                                "**/*",
                                lambda route: (
                                    route.continue_()
                                    if route.request.url.startswith(base + "/")
                                    else route.abort()
                                ),
                            )
                            errors = []
                            page.on("pageerror", lambda e: errors.append(str(e)))
                            try:
                                result = inspect(page, base, source, touch, dest)
                                assert not errors, errors
                                assert web.ledger(db) == before
                                result.update(
                                    width=width,
                                    touch=touch,
                                    chromium=browser.version,
                                    ledger_unchanged=True,
                                )
                                (dest / "result.json").write_text(
                                    json.dumps(result, ensure_ascii=False, indent=2)
                                )
                                print(key, width, "PASS", flush=True)
                            except Exception:
                                page.screenshot(path=dest / "failure.png")
                                (dest / "failure.txt").write_text(
                                    page.get_by_test_id("stMain").inner_text()
                                )
                                raise
        browser.close()


if __name__ == "__main__":
    main()
