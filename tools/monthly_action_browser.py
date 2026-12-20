"""Verify the eleven synthetic execution-change cases via real Chromium.

Use replay_focus.py output with its original isolated SQLite databases. Run once
with --expect-4300 on a 4.30.0 checkout to observe the defect. Use --archive
BASELINE_RECEIPTS against the *same* databases on the new reader. Neither option
is suitable for a new issuance. Normal mode checks each action against SQL.
"""

import argparse
import json
import os
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

import monthly_report_v3_browser as web
from monthly_fact_browser import width_check
from monthly_fact_replay import BENCH, originals, read
from playwright.sync_api import expect, sync_playwright
from report_navigation_429r import click
from strength_workbench_browser_check import isolated_app

# Direct fixture expectations. Position 1 only appears in the execution note
# of the top-set increase. Other effort-only observations do not add focus slots.
CASES = (
    "min",
    "40/rest",
    "45/more/alone_drop",
    "45/more/alone_top",
    "48/same_none_fixed",
    "48/steady_one",
    "48/steady_rest",
    "48/steady_rest_fly1",
    "48/steady_two",
    "48/steady_two_once",
    "48/steady_two_sleep",
)
SIGNED = '[data-hz-brief="action"]'
CHOOSER = "核对原组的日期与时刻"
BACK = "← 返回月报概览"


def expectations(source, raw):
    inputs = read(source / "input.json")["history"]
    visits = [(v["day"], a) for v in inputs for a in v["acts"] if a["ex"] == BENCH]
    by_slot = defaultdict(list)
    for u, row in raw.items():
        if row["exercise_id"] == BENCH:
            by_slot[row["set_number"]].append(u)
    assert len(by_slot) == len(visits[0][1]["reps"])
    result = {}
    for n, ids in by_slot.items():
        for uid, (day, act) in zip(ids, visits, strict=True):
            row = raw[uid]
            assert row["set_date"] == day and row["reps"] == act["reps"][n - 1]
            assert float(row["load_value"]) == act["load"] and row["load_unit"] == "kg"
            assert row["rir"] == act.get("rir", 2)
            assert row["rest_recorded_s"] == (act["rest"] if n > 1 else None)
            assert row["rest_recorded_method"] == ("manual" if n > 1 else None)
        if n > 1:
            result[n, "休息"] = ids[-2:]
        changed = raw[ids[-1]]["reps"] != raw[ids[0]]["reps"]
        if (n > 1 or changed) and raw[ids[-1]]["rir"] != raw[ids[0]]["rir"]:
            result[n, "余力"] = ids
    assert result
    return result


def associate(text, expected, raw):
    """Match visible wording to fixture fields independently of product IDs."""
    candidates = []
    for (slot, field), ids in expected.items():
        first = raw[ids[0]]
        name = first["exercise_name"]
        column = "rest_recorded_s" if field == "休息" else "rir"
        trajectory = "→".join(f"{raw[uid][column]:g}" for uid in ids)
        label = "手记休息" if field == "休息" else "自报余力"
        if all(t in text for t in (name, f"第 {slot} 组", label, trajectory)):
            candidates.append((slot, field))
    assert len(candidates) == 1, (text, candidates)
    return candidates[0]


def validate_point(text, row, *, dialog):
    unit = {"external_total_kg": "合计外重", "per_dumbbell_kg": "每只"}[row["load_basis"]]
    tokens = [
        row["set_date"],
        row["ended_at"][11:16],
        row["exercise_name"],
        f"第 {row['set_number']} 组",
        f"{unit}{row['load_value']} kg",
        f"{row['reps']} 次",
    ]
    rest = row["rest_recorded_s"]
    if dialog:
        tokens.extend(
            [
                f"自报余力 {row['rir']:g}",
                "实际休息 未填" if rest is None else f"实际休息 手记 {rest:g} 秒",
            ]
        )
    else:
        tokens.extend(
            [
                f"RIR {row['rir']:g}",
                "实际休息未记录" if rest is None else f"实际休息 {rest:g} 秒",
            ]
        )
    assert all(token in text for token in tokens), (tokens, text)


def modal(page, ctrl, raw, touch, image):
    ctrl.evaluate("b=>b.scrollIntoView({block:'center'})")
    top = ctrl.evaluate("b=>b.getBoundingClientRect().top")
    title = ctrl.inner_text()
    click(ctrl, touch)
    dialog = page.locator(".hz-proof[open]")
    dialog.wait_for()
    assert not dialog.locator("details.hz-proof-others").count()
    if ctrl.get_attribute("data-hz-fact"):
        label = ctrl.locator(".hz-step-label").inner_text()
        assert label and label in dialog.inner_text()
    evidence = []
    for row in dialog.locator(".hz-proof-row").all():
        uid = row.get_attribute("data-ref")
        point = raw[uid]
        row.scroll_into_view_if_needed()
        expect(row).to_contain_text(point["set_date"], use_inner_text=True)
        text = row.inner_text()
        validate_point(text, point, dialog=True)
        assert row.get_attribute("data-revision") == str(point["revision"])
        if not evidence and image:
            page.screenshot(path=image)
        toggle = row.locator("summary").first
        click(toggle, touch)
        assert f"原组修订 {point['revision']} · {uid}" in row.inner_text()
        assert f"实例 {point['session_exercise_id']}" in row.inner_text()
        evidence.append(dict(uid=uid, revision=point["revision"], text=text))
        click(toggle, touch)
    assert evidence
    if touch:
        click(dialog.locator(".hz-close"), True)
    else:
        page.keyboard.press("Escape")
    dialog.wait_for(state="hidden")
    page.wait_for_function("el=>document.activeElement===el", arg=ctrl.element_handle())
    shift = abs(ctrl.evaluate("b=>b.getBoundingClientRect().top") - top)
    assert shift < 3, (title, shift)
    return dict(title=title, points=evidence, focus=True, shift=shift)


def open_text(page, touch):
    details = page.locator("details.hz-signed-text")
    if details.get_attribute("open") is None:
        click(details.locator("summary").first, touch)
    return details.locator(SIGNED)


def reached(page, report):
    page.locator(f'article[data-hz-report-id="{report}"]').wait_for(timeout=45000)
    web.settled(page)
    assert not page.locator("[data-hz-fallback]").count()
    assert not page.locator(
        "[data-hz-review-model-calls]:not([data-hz-review-model-calls='0'])"
    ).count()
    width_check(page)


def visit(page, report, link, raw, touch, image):
    href, text = link.get_attribute("href"), link.inner_text()
    params = parse_qs(urlsplit(href).query)
    assert params["report"] == [report] and params["finding"][0].startswith("f1-action-")
    click(link, touch)
    chooser = page.get_by_role("combobox", name=CHOOSER)
    chooser.wait_for(timeout=45000)
    web.settled(page)
    assert parse_qs(urlsplit(page.url).query) == params
    first = chooser.input_value()
    if touch:
        chooser.tap()
    else:
        chooser.click()
    items = page.get_by_role("option")
    items.first.wait_for()
    options = items.all_inner_texts()
    assert options and first == options[0]
    page.keyboard.press("Escape")
    selected = []
    for i, label in enumerate(options):
        (uid,) = [u for u in raw if label.endswith(u[:8])]
        r = raw[uid]
        if i:
            if touch:
                chooser.tap()
                items.nth(i).tap()
            else:
                chooser.click()
                chooser.press("ArrowDown")
                chooser.press("Enter")
        stamp = f"原组修订 {r['revision']} · {uid}"
        expect(page.get_by_text(stamp, exact=True).first).to_be_visible(timeout=15000)
        web.settled(page)
        assert chooser.input_value() == label
        assert f"修订 {r['revision']} · {uid[:8]}" in label
        body = page.get_by_test_id("stMain").inner_text()
        assert text in body and label.split(" · 修订")[0] in body, (text, label, body)
        validate_point(body, r, dialog=False)
        selected.append(dict(uid=uid, revision=r["revision"], label=label, text=body))
        if i == len(options) - 1 and image:
            page.screenshot(path=image.with_name("last-" + image.name))
        if i == 0 and image:
            page.screenshot(path=image)
    width_check(page)
    click(page.get_by_role("link", name=BACK), touch)
    reached(page, report)
    return dict(href=href, title=text, points=selected, returned=True)


def rejection(page, base, report, touch, token, source):
    from healthzip.workflows.monthly_facts import route_for

    # Use an actual token from another generated report while retaining
    # the current report ID. A valid URL cannot change the source report.
    other = source.parent / "40/rest"
    doc = read(other / "summary.json")["month_document"]
    direct = next(p["fact_id"] for p in doc["layout"]["action"] if p["fact_id"])
    foreign = route_for(read(other / "result.json")["report"], doc, direct)
    for bad in (foreign, token.replace("action", "body"), token[:-1], "claim-0"):
        page.goto(f"{base}/?workspace=review&report={report}&finding={bad}")
        back = page.get_by_role("link", name=BACK)
        back.wait_for(timeout=45000)
        web.settled(page)
        assert "没有保存所选结论" in page.get_by_test_id("stMain").inner_text()
        assert not page.get_by_role("combobox", name=CHOOSER).count()
        click(back, touch)
        reached(page, report)
    return ["foreign_report", "wrong_role", "damaged_binding", "old_index"]


def inspect(page, base, report, case, source, raw, touch, out, legacy):
    expected = expectations(source, raw)
    signed = (source / "month.md").read_text(encoding="utf8")
    action = signed.split("## 下一步\n", 1)[1].strip().splitlines()[0]
    assert action
    for key, ids in expected.items():
        associate(action, {key: ids}, raw)
    page.goto(base + "/?workspace=review&report=" + report)
    reached(page, report)
    page.screenshot(path=out / "page.png")
    result = dict(
        action=action,
        expected=[dict(slot=k[0], field=k[1], ids=ids) for k, ids in expected.items()],
    )
    layers = {}
    locations = {"overview": "button.hz-next-check", "area": "button.hz-step"}
    if not legacy:
        locations["card"] = '.hz-entry [data-kind="check"]'
    for role, css in locations.items():
        if role == "card":
            cards = page.locator(".hz-entry")
            assert cards.count() == len({r["exercise_id"] for r in raw.values()})
            exercise = raw[next(iter(expected.values()))[0]]["exercise_name"]
            for card in cards.all():
                title = card.locator("summary").first
                click(title, touch)
                card.locator(".hz-visit").first.wait_for()
                if cards.count() > 1 and exercise not in title.inner_text():
                    assert not card.locator('[data-kind="check"]').count()
                else:
                    cue = card.locator(".hz-check")
                    expect(cue).to_be_visible()
                    assert exercise in cue.inner_text() and "实际休息" in cue.inner_text()
                    result["task_cue"] = cue.inner_text()
            width_check(page)
        controls = page.locator(css)
        assert controls.count() == (1 if legacy else len(expected)), (role, controls.count())
        result[role] = [
            modal(page, ctrl, raw, touch, None if i else out / (role + ".png"))
            | {"fact": ctrl.get_attribute("data-hz-fact")}
            for i, ctrl in enumerate(controls.all())
        ]
    paragraph = open_text(page, touch)
    assert paragraph.inner_text() == action
    links = paragraph.locator("a")
    assert links.count() == (1 if legacy else len(expected))
    result["links"] = []
    for i in range(links.count()):
        anchor = open_text(page, touch).locator("a").nth(i)
        fact = anchor.get_attribute("data-hz-fact")
        image = out / "chosen.png" if not i else None
        if i and "自报余力" in anchor.inner_text() and not (out / "reserve.png").exists():
            image = out / "reserve.png"
        item = visit(page, report, anchor, raw, touch, image)
        assert item["title"] in action and fact
        result["links"].append(item | {"fact": fact})
    for role in ("links", *locations):
        layer = {}
        for item in result[role]:
            ids = [r["uid"] for r in item["points"]]
            assert len(set(ids)) == len(ids)
            if legacy:
                assert action in item["title"]
                wanted = {u for ids_for_field in expected.values() for u in ids_for_field}
                item["missing"] = sorted(wanted.difference(ids))
                item["extra"] = sorted(set(ids).difference(wanted))
                assert item["missing"]
            else:
                match = associate(item["title"], expected, raw)
                assert match not in layer
                assert ids == expected[match], (role, match, ids, expected[match])
                assert item["fact"]
                layer[match] = item["fact"]
        if not legacy:
            assert set(layer) == set(expected)
            layers[role] = layer
    if not legacy:
        assert layers["links"] == layers["overview"] == layers["area"] == layers["card"]
    if case == "min":
        token = parse_qs(urlsplit(result["links"][0]["href"]).query)["finding"][0]
        result["rejected"] = rejection(page, base, report, touch, token, source)
    result["download"] = web.download_report(page, signed, out / "download.md")
    return result


def check(browser, base, source, case, width, out, args):
    touch = width < 600
    raw = originals(source)
    legacy = args.expect_4300 or bool(args.archive)
    version = read(source / "result.json")["version"]
    assert version == "joint-period-report-" + ("4.30.0" if legacy else "4.32.0")
    report = read(source / "result.json")["report"]
    out.mkdir(parents=True)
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
        page.set_default_timeout(15000)
        page.route(
            "**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort()
        )
        try:
            result = inspect(page, base, report, case, source, raw, touch, out, legacy)
            assert not errors, errors
            result.update(
                case=case,
                version=version,
                report=report,
                width=width,
                touch=touch,
                chromium=browser.version,
                known_mismatch=legacy,
            )
            if args.archive:
                previous = read(args.archive / case / str(width) / "receipt.json")
                for role in ("overview", "area", "links"):
                    for old, new in zip(previous[role], result[role], strict=True):
                        assert old["title"] == new["title"] and old["fact"] == new["fact"]
                        assert old.get("href") == new.get("href")
                        for a, b in zip(old["points"], new["points"], strict=True):
                            assert (a["uid"], a["revision"], a.get("label")) == (
                                b["uid"],
                                b["revision"],
                                b.get("label"),
                            )
                assert previous["download"]["sha256"] == result["download"]["sha256"]
                result["archive_matches"] = True
            (out / "receipt.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
            print(case, width, "known mismatch" if legacy else "ok", flush=True)
        except BaseException:
            page.screenshot(path=out / "failed.png")
            (out / "failed.txt").write_text(page.get_by_test_id("stMain").inner_text())
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("cases", nargs="*", help="Defaults to all eleven focus fixtures.")
    parser.add_argument("--width", type=int, action="append")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--expect-4300", action="store_true")
    group.add_argument("--archive", type=Path)
    args = parser.parse_args()
    if not set(args.cases).issubset(CASES):
        parser.error(f"Unknown fixture. Choose from {CASES}.")
    if not __debug__:
        parser.error("Use normal Python with assertions enabled")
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
                    for width in args.width or (1440, 390, 320):
                        check(
                            browser,
                            base,
                            source,
                            case,
                            width,
                            args.output / case / str(width),
                            args,
                        )
                assert before == web.ledger(db)
        browser.close()


if __name__ == "__main__":
    main()
