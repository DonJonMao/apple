"""Read the packaged synthetic 18/48 monthly replays in Chromium using SQL expectations.

Run from the checkout with PYTHONPATH=src:.:tools:tests/training. The replay root must
contain the named synthetic cases. Only their temporary copies are opened by the app.
"""

import argparse
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

import monthly_report_v3_browser as web
from playwright.sync_api import expect, sync_playwright
from report_navigation_429r import click
from strength_workbench_browser_check import isolated_app

# Chronological session pairs (zero based), newest selected comparison first.
CASES = {
    "last_rebound": (
        18,
        [(2, 3), (1, 2), (0, 1)],
        ("2 次共同", "1 次反例", "420→390 分钟", "8→10 次"),
    ),
    "different_actions": (18, [(2, 3), (1, 2), (0, 1)], ("高位下拉", "10→7 次", "7→10 次", "全身")),
    "pair_up_down": (48, [(2, 3)], ("62.5 kg", "只对上这两次", "7 小时→7 小时 30 分", "9→8 次")),
    "pair_down_up": (48, [(0, 1)], ("60 kg", "只对上这两次", "7 小时→7 小时 30 分", "11→10 次")),
}


def sql_rows(database):
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        identity, markdown = db.execute(
            "SELECT report_id, markdown FROM joint_period_report"
        ).fetchone()
        sets = db.execute(
            "SELECT set_uuid, revision, set_number, load_value, reps, ended_at, exercise_id "
            "FROM strength_set ORDER BY ended_at"
        ).fetchall()
        assert len(sets) in (12, 24) and all(
            s["exercise_id"] in {"psa.ex.barbell_bench_press", "psa.ex.lat_pulldown"} for s in sets
        )
        nights = {}
        for row in db.execute(
            "SELECT record_id, payload_json, available_at FROM source_revision "
            "WHERE table_name='health_sample'"
        ):
            original = json.loads(row["payload_json"])
            assert (
                original["canonical_type"] == "sleep_stage"
                and original["device"] == "synthetic-watch"
            )
            a, b = (
                datetime.fromisoformat(original[key].replace("Z", "+00:00"))
                for key in ("start_utc", "end_utc")
            )
            nights[row["available_at"][:10]] = {
                "source": "health_sample:" + str(row["record_id"]),
                "minutes": int((b - a).total_seconds() // 60),
            }
    assert len(nights) == 4
    return identity, markdown, [{**r, **nights[r["ended_at"][:10]]} for r in sets]


def check_width(page):
    sizes = page.evaluate("""() => [innerWidth,document.documentElement.scrollWidth,
        document.body.scrollWidth,document.querySelector('[data-testid=stMain]').scrollWidth]""")
    assert max(sizes) <= sizes[0] + 1, sizes
    return sizes


def graph_pair(page, control, sets, pairs, touch):
    primary = list(dict.fromkeys(item["set_uuid"] for p in pairs for item in p))
    click(control, touch)
    dialog = page.locator(".hz-decisions dialog[open]")
    dialog.wait_for()
    rows = dialog.locator(".hz-proof-row")
    shown = rows.evaluate_all("""rows => rows.filter(r=>!r.closest("details:not([open])") &&
        r.checkVisibility()).map(r=>r.dataset.ref)""")
    assert primary == shown, (primary, shown)
    assert dialog.locator(".hz-pair-caption").count() == len(pairs)
    assert set(rows.evaluate_all("els=>els.map(e=>e.dataset.ref)")) == {r["set_uuid"] for r in sets}
    background = [r["set_uuid"] for r in sets if r["set_uuid"] not in primary]
    fold = dialog.locator(".hz-proof-others")
    assert fold.count() == int(bool(background))
    if background:
        assert not fold.evaluate("d=>d.open")
        click(fold.locator(":scope > summary"), touch)
        assert fold.evaluate("d=>d.open")
        actual = fold.locator(".hz-proof-row").evaluate_all("els=>els.map(e=>e.dataset.ref)")
        assert sorted(actual) == sorted(background)
    for row in sets:
        card = dialog.locator(f'[data-ref="{row["set_uuid"]}"]')
        # Proof rows use content-visibility:auto. Read each as it comes into view.
        card.scroll_into_view_if_needed()
        expect(card).to_contain_text(row["ended_at"][:10], use_inner_text=True)
        role = "primary" if row["set_uuid"] in primary else "background"
        assert card.get_attribute("data-evidence-role") == role
        expect(card).to_contain_text(f"{row['reps']} 次", use_inner_text=True)
        if row.get("source"):
            expect(card).to_contain_text(f"{row['minutes']} 分钟", use_inner_text=True)
        else:
            assert not card.locator(".hz-night").count()
        click(card.locator("summary").first, touch)
        text = card.inner_text()
        assert all(t in text for t in (row["set_uuid"], f"原组修订 {row['revision']}"))
        if row.get("source"):
            assert row["source"] in text
        if row.get("digest"):
            assert row["digest"] in text
        click(card.locator("summary").first, touch)
    page.keyboard.press("Escape")
    dialog.wait_for(state="hidden")
    page.wait_for_function("b => document.activeElement === b", arg=control.element_handle())
    return {
        "open": primary,
        "background": len(background),
        "opened_background": background,
        "focus_returned": True,
    }


def choose(page, label, index, size):
    box = page.get_by_role("combobox", name=label)
    box.click()
    choices = page.get_by_role("option")
    expect(choices).to_have_count(size)
    entries = choices.all_text_contents()
    choices.nth(index).click()
    return entries


def verify_endpoints(page, pair, legacy):
    options = []
    for i, row in enumerate(pair):
        stamp = f"原组修订 {row['revision']} · {row['set_uuid']}"
        if i == 1:
            labels = choose(page, "核对原组的日期与时刻", i, len(pair))
            for name, expected in zip(labels, pair, strict=True):
                required = [
                    expected["ended_at"][:10],
                    f"第 {expected['set_number']} 组",
                    str(expected["load_value"]),
                    f"{expected['reps']} 次",
                    "卧推"
                    if expected["exercise_id"] == "psa.ex.barbell_bench_press"
                    else "高位下拉",
                ]
                if not legacy:
                    required.extend((expected["set_uuid"][:8], f"修订 {expected['revision']}"))
                assert all(token in name for token in required), (name, required)
                options.append(name)
        expect(page.get_by_text(stamp, exact=True).first).to_be_visible()
        web.settled(page)
        visible = page.get_by_test_id("stMain").inner_text()
        for source in pair:
            assert f"主睡眠 {source['minutes']} 分钟" in visible and source["source"] in visible, (
                visible
            )
        check_width(page)
    return options


def match_comparison(label, pairs):
    """Map the picker text to the dates, load, position and outcomes from SQL."""
    matches = []
    for a, b in pairs:
        required = (
            a["ended_at"][:10],
            b["ended_at"][:10],
            f"第 {a['set_number']} 组",
            f"{float(a['load_value']):g} kg",
            f"{a['minutes']}→{b['minutes']} 分钟",
            f"{a['reps']}→{b['reps']} 次",
        )
        if all(token in label for token in required):
            matches.append((a, b))
    assert len(matches) == 1, (label, matches)
    return matches[0]


def verified_route(page, control, identity, pairs, touch, legacy, *, all_loads=False):
    href = control.get_attribute("href")
    params = parse_qs(urlsplit(href).query)
    assert params["report"] == [identity] and params["workspace"] == ["review"]
    (token,) = params["finding"]
    assert (
        (token == "body" or token.startswith("claim-")) if legacy else token.startswith("f1-body-")
    )
    click(control, touch)
    page.get_by_role("combobox", name="核对原组的日期与时刻").wait_for(timeout=45000)
    web.settled(page)
    assert parse_qs(urlsplit(page.url).query) == params
    pair_picker = page.get_by_role("combobox", name="选择要核对的结论")
    assert pair_picker.count() == int(len(pairs) > 1)
    if all_loads:
        # Equal-time items can be ordered differently in independent replays.
        # Require a bijection, and verify the displayed first pair before switching.
        default = max(pairs, key=lambda p: (p[0]["ended_at"][:10], -p[0]["set_number"]))
        pair_picker.click()
        choices = page.get_by_role("option")
        expect(choices).to_have_count(len(pairs))
        labels = choices.all_text_contents()
        page.keyboard.press("Escape")
        pairs = [match_comparison(label, pairs) for label in labels]
        assert pairs[0] == default
        assert len({a["set_uuid"] for a, b in pairs}) == len(pairs)
    selections = []
    for n, pair in enumerate(pairs):
        if n:
            labels = choose(page, "选择要核对的结论", n, len(pairs))
            for label, (a, b) in zip(labels, pairs, strict=True):
                assert all(
                    t in label
                    for t in (
                        a["ended_at"][:10],
                        b["ended_at"][:10],
                        f"{a['minutes']}→{b['minutes']}",
                        f"{a['reps']}→{b['reps']}",
                    )
                ), label
        selections.append(verify_endpoints(page, pair, legacy))
    click(page.get_by_role("link", name="← 返回月报概览"), touch)
    page.locator(f'article[data-hz-report-id="{identity}"]').wait_for(timeout=45000)
    web.settled(page)
    assert "finding" not in parse_qs(urlsplit(page.url).query)
    return {"href": href, "options": selections}


def check_sleep_groups(page, identity, sets, touch):
    """Four visits, three positions, two falls then one counterexample per position."""
    steps = [(sets[i], sets[i + 3]) for i in range(9)]
    assert all(a["set_number"] == b["set_number"] and a["minutes"] > b["minutes"] for a, b in steps)
    assert [a["reps"] > b["reps"] for a, b in steps] == [True] * 6 + [False] * 3
    panel = page.get_by_test_id("stExpander").filter(has_text="身体证据与反例")
    groups = {
        "全部睡眠对照": steps,
        "有睡眠对照的回落": steps[:6],
        "摘要最近一对睡眠": [steps[6]],
        "摘要睡眠反例": [steps[6]],
    }
    checked = {}
    for title, pairs in groups.items():
        if not panel.locator("details").first.evaluate("d=>d.open"):
            click(panel.locator("summary").first, touch)
        control = panel.get_by_role("link", name=f"{title} · {len(pairs)} 对", exact=True)
        check_width(page)
        checked[title] = verified_route(
            page, control, identity, pairs, touch, False, all_loads=len(pairs) > 1
        )
    return checked


def check_load_details(page, identity, sets, touch):
    """Exercise the two load-specific links and every pair in the directory."""
    pairs = [(sets[i], sets[i + 3]) for i in (0, 1, 2, 6, 7, 8)]
    assert all(
        a["load_value"] == b["load_value"] and a["set_number"] == b["set_number"] for a, b in pairs
    )
    panel = page.get_by_test_id("stExpander").filter(has_text="身体证据与反例")
    direct = panel.locator("a.hz-observation-claim[data-hz-fact]")
    results = []
    for i in range(3):
        toggle = panel.locator("summary").first
        if not panel.locator("details").first.evaluate("d=>d.open"):
            click(toggle, touch)
        expect(direct).to_have_count(2)
        text = panel.inner_text()
        assert all(t in text for t in ("分开核对", "回落", "2 次场间对照", "6 对")), text
        check_width(page)
        if i == 2:
            control = panel.get_by_role("link", name="核对配对两场的身体记录")
            result = verified_route(page, control, identity, pairs, touch, False, all_loads=True)
        else:
            control = direct.nth(i)
            pair = match_comparison(control.inner_text(), pairs)
            assert pair[0]["set_number"] == 1
            result = verified_route(page, control, identity, [pair], touch, False)
        results.append(result)
    assert len({r["href"] for r in results}) == 3
    assert results[0]["options"] != results[1]["options"]
    return results


def run(browser, data, folder, name, widths, legacy, work, details):
    group, selected, terms = CASES[name]
    location = data / str(group) / name
    database = work / ".local/healthzip.sqlite3"
    web.copy_database(
        location / ("records.db" if group == 18 else ".local/healthzip.sqlite3"), database
    )
    identity, markdown, sets = sql_rows(database)
    per_action = {
        exercise: [r for r in sets if r["exercise_id"] == exercise]
        for exercise in dict.fromkeys(r["exercise_id"] for r in sets)
    }
    assert all(len(rows) == 12 for rows in per_action.values())
    assert (name == "different_actions") == (len(per_action) == 2)
    expected = [(rows[3 * a], rows[3 * b]) for rows in per_action.values() for a, b in selected]
    assert markdown.encode() == (location / "month.md").read_bytes()
    script = web.wrapper(work, cutoff="2026-12-02T12:00:00+08:00")
    with isolated_app(web.ROOT, work, script=script) as base:
        for width in widths:
            touch = width <= 390
            before = web.ledger(database)
            context = browser.new_context(
                viewport={"width": width, "height": 868},
                has_touch=touch,
                is_mobile=touch,
                locale="zh-CN",
                accept_downloads=True,
            )
            page = context.new_page()
            page.set_default_timeout(10000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route(
                "**/*",
                lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort(),
            )
            prefix = folder / str(width)
            try:
                page.goto(base + "/?workspace=review&report=" + identity)
                article = page.locator(f'article[data-hz-report-id="{identity}"]')
                article.wait_for(timeout=45000)
                web.settled(page)
                summary = {
                    "width": check_width(page),
                    "touch": touch,
                    "case": name,
                    "report": identity,
                    "chromium": browser.version,
                    "historical": legacy,
                }
                control = page.locator(".hz-body-facts .hz-pair")
                if name == "different_actions":
                    overview = page.locator(".hz-overview-body")
                    summary["overview"] = graph_pair(page, overview, sets, expected, touch)
                    for j, (area, rows) in enumerate(
                        zip(("胸大肌", "背阔肌"), per_action.values(), strict=True)
                    ):
                        click(page.locator(".hz-area").filter(has_text=area), touch)
                        summary[area] = graph_pair(
                            page, control, rows, expected[3 * j : 3 * j + 3], touch
                        )
                else:
                    summary["dialog"] = graph_pair(page, control, sets, expected, touch)
                summary["download"] = web.download_report(page, markdown, prefix.with_suffix(".md"))
                click(page.locator(".hz-signed-text > summary"), touch)
                control = page.locator("[data-hz-brief=body] a").first
                text = control.inner_text()
                summary["shown"] = text
                if not legacy:
                    cue = control.evaluate("""a => [getComputedStyle(a).textDecorationLine,
                        getComputedStyle(a,'::after').content]""")
                    assert "underline" in cue[0] and "看配对" in cue[1], cue
                    summary["link_cue"] = cue
                    dates = "→".join(s["ended_at"][5:10].replace("-", "/") for s in expected[0])
                    if name == "different_actions":
                        assert "11/03→11/24" in text
                    else:
                        assert dates in text and "反例" in text
                    assert all(t in text for t in (*terms, "卧推", "第 1 组")), text
                control.evaluate("e=>e.scrollIntoView({block:'center'})")
                page.screenshot(path=str(prefix) + ".png")
                summary["route"] = verified_route(page, control, identity, expected, touch, legacy)
                if details and name == "last_rebound":
                    summary["groups"] = check_sleep_groups(page, identity, sets, touch)
                if details and group == 48:
                    summary["details"] = check_load_details(page, identity, sets, touch)
                assert (
                    page.locator("[data-hz-review-model-calls]").get_attribute(
                        "data-hz-review-model-calls"
                    )
                    == "0"
                )
                assert not errors and before == web.ledger(database)
                summary.update(ledger_unchanged=True, new_model_calls=0, page_errors=errors)
                prefix.with_suffix(".json").write_text(
                    json.dumps(summary, ensure_ascii=False, indent=2)
                )
                endpoints = len(expected) + sum(
                    len(r["options"]) for r in summary.get("details", ())
                )
                endpoints += sum(len(r["options"]) for r in summary.get("groups", {}).values())
                print("PASS", name, width, "endpoints", endpoints * 2, flush=True)
            except Exception:
                page.screenshot(path=str(prefix) + "-failed.png")
                prefix.with_suffix(".txt").write_text(page.get_by_test_id("stMain").inner_text())
                raise
            finally:
                context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replay", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cases", nargs="+", choices=CASES, default=list(CASES))
    parser.add_argument("--widths", nargs="+", type=int, default=[1440, 390, 320])
    version = parser.add_mutually_exclusive_group()
    version.add_argument("--legacy", action="store_true")
    version.add_argument("--details", action="store_true", help="Read all split-load comparisons")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    for key in list(os.environ):
        if "OPENAI" in key or "MODEL" in key or "API_KEY" in key:
            del os.environ[key]
    with sync_playwright() as pw:
        browser = web.browser_launch(pw)
        for name in args.cases:
            dest = args.output.resolve() / name
            dest.mkdir()
            with TemporaryDirectory(prefix="body-browser-") as work:
                run(
                    browser,
                    args.replay.resolve(),
                    dest,
                    name,
                    args.widths,
                    args.legacy,
                    Path(work),
                    args.details,
                )
        browser.close()


if __name__ == "__main__":
    main()
