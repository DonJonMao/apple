"""Exercise real local review routes using only the synthetic extra_429.py output tree."""

import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import monthly_report_v3_browser as web
from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import isolated_app


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def click(control, touch):
    control.evaluate("b => b.scrollIntoView({block:'center'})")
    if touch:
        control.tap()
    else:
        control.focus()
        control.press("Enter")


def interact(page, link, role, expected, out, raw, graph, touch, *, primary=()):
    """Verify visible originals before inspecting any collapsed supplementary evidence."""
    marks = graph["marks"]
    panel = page.locator(".hz-decisions dialog[open]")
    click(link, touch)
    panel.wait_for()
    rows = panel.locator(".hz-proof-row")
    refs = rows.evaluate_all("""rows => rows.map(r=>({
        id:r.dataset.ref, revision:+r.dataset.revision,
        visible:!r.closest("details:not([open])") && r.checkVisibility(), text:r.innerText
    }))""")
    assert {r["id"] for r in refs} == set(expected), role
    visible = [r["id"] for r in refs if r["visible"]]
    assert visible and (not primary or visible[: len(primary)] == list(primary)), (
        role,
        visible,
        primary,
    )
    more = panel.locator(".hz-proof-others > summary")
    if more.count():
        more.click()
    for row, text in zip(refs, rows.all_inner_texts(), strict=True):
        ref = row["id"]
        assert row["revision"] == raw[ref]["revision"] == marks[ref]["revision"]
        assert raw[ref]["ended_at"][:10] in text and marks[ref]["exercise"] in text, (
            role,
            ref,
            text,
        )
        row["text"] = text
    if more.count():
        more.click()
    first = rows.first
    first.locator("summary").first.click()
    assert visible[0] in first.inner_text()
    if role == "sleep":
        for ref in primary:
            original = panel.locator(f'[data-ref="{ref}"]')
            night = graph["sleep"][marks[ref]["night"]]
            assert "练前主睡眠" in original.inner_text()
            assert f"{night['minutes']:g} 分钟" in original.inner_text()
            assert marks[ref]["set_position"] == 1
            if not original.locator("details[open]").count():
                original.locator("summary").first.click()
            assert ref in original.inner_text() and night["revisions"]
            for revision in night["revisions"]:
                assert revision["record_ref"] in original.inner_text()
                assert revision["revision_sha256"] in original.inner_text()
            original.locator("summary").first.click()
        assert panel.locator(".hz-pair-caption").count() == 3
        panel.evaluate("d=>d.scrollTop=0")
    if role in ("event", "event-row", "interruption", "visit"):
        assert "不适、动作质量受限" in first.inner_text()
    page.screenshot(path=out / (role + ".png"))
    page.keyboard.press("Escape")
    panel.wait_for(state="hidden")
    page.wait_for_function("b => document.activeElement === b", arg=link.element_handle())
    return {
        "trigger": link.inner_text(),
        "visible": visible,
        "originals": refs,
        "focus_returned": True,
    }


def check(browser, data, output, key, width, base, *, legacy=False):
    source = data / key
    summary = read(source / "summary.json")
    raw = {r["set_uuid"]: r for r in read(source / "raw.json")}
    identity = read(source / "result.json")["report"]
    expected = (source / "month.md").read_text(encoding="utf8")
    graph = summary["graph"]
    marks = graph["marks"]
    assert raw.keys() == marks.keys()
    scope = graph["scopes"][0]
    if key in ("split_effort", "split_rest", "split_load", "one_back", "load_back"):
        scope = next(s for s in graph["scopes"] if s["label"] == "胸大肌")
    events = scope.get("restrictions", [])
    folder = output / key / str(width)
    folder.mkdir(parents=True, exist_ok=False)
    touch = width < 600
    context = browser.new_context(
        viewport={"width": width, "height": 844 if touch else 940},
        has_touch=touch,
        is_mobile=touch,
        locale="zh-CN",
    )
    page = context.new_page()
    page.set_default_timeout(10000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route(
        "**/*",
        lambda route: route.continue_() if route.request.url.startswith(base) else route.abort(),
    )
    entry = page.locator(f'article[data-hz-report-id="{identity}"]')
    page.goto(base + "/?workspace=review&report=" + identity)
    entry.wait_for(timeout=45000)
    web.settled(page)
    assert not entry.get_attribute("data-hz-fallback")
    page.screenshot(path=folder / "default.png")
    (folder / "visible.txt").write_text(entry.inner_text())
    overflow = page.evaluate("""()=>Math.max(...[document.documentElement,
        document.querySelector('[data-testid=stMain]'), document.querySelector('.hz-decisions')]
        .map(e=>e.scrollWidth-e.clientWidth))""")
    assert overflow == 0, overflow
    result = dict(
        width=width, touch=touch, version=browser.version, report_id=identity, overflow=overflow
    )

    def see(role, control, refs, primary=()):
        result[role] = interact(
            page, control, role, refs, folder, raw, graph, touch, primary=primary
        )

    if scope is not graph["scopes"][0]:
        area = entry.locator(".hz-area").filter(has_text=scope["label"])
        click(area, touch)
        assert area.get_attribute("aria-pressed") == "true"
        page.screenshot(path=folder / "chest.png")
    header = entry.locator(".hz-finding")
    assert (
        (scope.get("highlight") or {}).get("title") or scope["titles"]["month"]
    ) in header.inner_text()
    see("title", header, scope["finding_refs"]["month"], [e["ref"] for e in events])
    if not legacy and key.startswith("restriction_"):
        assert len(events) == int(key != "restriction_none")
        assert entry.locator(".hz-restriction").count() == len(events)
    if not legacy and key in (
        "split_effort",
        "split_rest",
        "split_load",
        "one_back",
        "load_back",
        "one_fly",
        "load_fly",
    ):
        item = next(i for i in scope["progress"] if i["name"] == "杠铃平板卧推")
        assert len(item["refs"]) == 16
        assert set(item["refs"]) <= set(result["title"]["visible"])
        evidence = entry.locator(".hz-highlight-line").filter(has_text=item["name"])
        assert item["title"] in evidence.inner_text()
        see("overview", evidence, item["refs"])
        cost = {"split_effort": "3→0", "split_rest": "180→360"}.get(key)
        if cost:
            assert cost in header.inner_text() and cost in evidence.inner_text()
        else:
            assert "60→67.5 kg" in header.inner_text()
            assert entry.inner_text().count("67.5 kg 在所列场次中仅 1 场") == 1
        exercise = (
            entry.locator(".hz-entry").filter(has_text=item["name"])
            if len(scope["progress"]) > 1
            else entry.locator(".hz-entry")
        )
        click(exercise.locator("summary"), touch)
        see("last-visit", exercise.locator(".hz-visit").last, item["rows"][-1]["refs"])
        if not cost:
            assert entry.inner_text().count("67.5 kg 在所列场次中仅 1 场") == 1
        click(exercise.locator("summary"), touch)
    if events:
        (event,) = events
        ref = event["ref"]
        assert raw[ref]["ended_at"][:10] == event["date"]
        see("event", entry.locator(".hz-restriction"), [ref], [ref])
        item = next(item for item in scope["progress"] if ref in item["refs"])
        exercise = entry.locator(".hz-entry")
        if len(scope["progress"]) > 1:
            exercise = exercise.filter(has_text=item["name"])
        click(exercise.locator("summary"), touch)
        visit = next(v for v in item["rows"] if ref in v["refs"])
        see(
            "visit",
            exercise.locator(".hz-visit").filter(has_text=event["status"]),
            visit["refs"],
            [ref],
        )
        click(exercise.locator("summary"), touch)
        table = next(t for t in scope["tables"] if any(ref in row["refs"] for row in t["rows"]))
        if len(scope["tables"]) > 1:
            click(entry.locator(".hz-exercise").filter(has_text=table["name"]), touch)
        for row in table["rows"]:
            if ref in row["restriction_refs"] or ref in row["break_refs"]:
                role = "event-row" if ref in row["restriction_refs"] else "interruption"
                refs = [*row["restriction_refs"], *row["break_refs"]]
                see(
                    role,
                    entry.locator(".hz-exercise-table .hz-limit").filter(has_text=row["reason"]),
                    [*refs, *row["refs"]],
                    list(dict.fromkeys(refs)),
                )
    if not legacy and key in ("rise_sleep", "neutral_some", "flat_sleep"):
        pairs = scope["body_pairs"]
        primary = list(dict.fromkeys(r for pair in pairs for r in pair["refs"]))
        assert len(pairs) == 3 and len(primary) == 4
        assert set(primary) == {i for i, m in marks.items() if m["set_position"] == 1}
        body = entry.locator(".hz-body-facts .hz-pair")
        assert summary["brief"]["body"] in body.inner_text()
        see("sleep", body, list(marks), primary)
    if not legacy and key == "one_fly":
        assert len(result["title"]["visible"]) == 17
    result["download"] = web.download_report(page, expected, folder / "download.md")
    assert not errors, errors
    (folder / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(key, width, sorted(result.keys()), flush=True)
    context.close()


def run(browser, root, data, output, key, legacy):
    source = data / key
    assert (source / "input.json").is_file() and (source / "raw.json").is_file()
    with TemporaryDirectory() as path:
        folder = Path(path)
        db = folder / ".local/healthzip.sqlite3"
        web.copy_database(source / ".local/healthzip.sqlite3", db)
        before = web.ledger(db)
        with isolated_app(root, folder) as base:
            for width in (390, 1440, 320):
                check(browser, data, output, key, width, base, legacy=legacy)
        assert before == web.ledger(db)


if __name__ == "__main__":
    data, output = (Path(p).resolve() for p in sys.argv[1:3])
    with sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.getenv("CHROME"))
        for key in sys.argv[3:]:
            run(browser, Path.cwd(), data, output, key, os.getenv("CHECK_LEGACY") == "1")
        browser.close()
