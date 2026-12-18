"""Real Chromium checks of pre-upgrade links and frozen local report speed.

With repository, src, tools and tests/training on PYTHONPATH, pass the root
containing the 235 original replays and a fresh evidence output directory.
Use --benchmark with the synthetic monthly_report_v3_scale SQLite output to
time the active writer's 132-, 136- and 966-set reports instead.
Use --retry to force a write failure on an isolated copy and exercise recovery.
"""
import argparse
import json
import statistics
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from urllib.parse import urlsplit

import monthly_report_v3_browser as web
from playwright.sync_api import sync_playwright
from report_archive_checks import OLD, check_graph, read, replay_database
from strength_workbench_browser_check import isolated_app

from healthzip.db.repository import Repository
from healthzip.workflows import period_report

ROOT = Path(period_report.__file__).resolve().parents[3]
DATE = "核对原组的日期与时刻"
GROUP = "选择要核对的结论"


def options(page, name, pick=None):
    control = page.get_by_role("combobox", name=name, exact=True)
    control.click()
    items = page.get_by_role("option")
    items.first.wait_for()
    labels = items.all_text_contents()
    if pick is None:
        page.keyboard.press("Escape")
    else:
        items.nth(pick).click()
    return labels


def assert_record(page, row, label):
    ref = row["set_uuid"]
    page.locator(f'[data-hz-selected-set-id="{ref}"]').wait_for(state="attached")
    web.settled(page)
    assert page.get_by_role("combobox", name=DATE).input_value() == label
    assert f"原组修订 {row['revision']} · {ref}" in page.get_by_test_id("stMain").inner_text()


def archive_entries(page, base, control, probes, raw, out):
    """Confirm archived membership, including the old error. Never bless it as new output."""
    result = []
    for probe in probes:
        detail = page.locator("details.hz-signed-text")
        if detail.get_attribute("open") is None:
            detail.locator("summary").first.click()
        link = detail.locator(f'a[href="{probe["href"]}"]')
        assert link.inner_text() == probe["text"]
        link.click()
        page.locator("[data-hz-selected-set-id]").wait_for(state="attached")
        web.settled(page)
        assert page.url == base + "/" + probe["href"]
        choices = probe["choices"]
        names = choices.get(GROUP, [])
        if names:
            assert page.get_by_role("combobox", name=GROUP).input_value() == names[0]
            assert options(page, GROUP) == names
        else:
            assert not page.get_by_role("combobox", name=GROUP).count()
        ordered = []
        for index in range(max(1, len(names))):
            expected = probe["refs"][index * 4:(index + 1) * 4]
            records = [raw[r["exercise"], r["set_position"], r["date"]] for r in expected]
            assert all(row["reps"] == r["value"] and row["revision"] == r["revision"]
                       for row, r in zip(records, expected, strict=True))
            labels = [
                f"{row['ended_at'][:10]} {row['ended_at'][11:16]} · {row['exercise_name']}（第 {row['set_number']} 组）"
                f" · 第 {row['set_number']} 组 · 第 {row['load_value']} 档 · {row['reps']} 次"
                for row in records
            ]
            if index:
                assert options(page, GROUP, index) == names
            else:
                assert labels == choices[DATE]
            assert_record(page, records[0], labels[0])
            assert options(page, DATE) == labels
            for j in range(1, len(records)):
                assert options(page, DATE, j) == labels
                assert_record(page, records[j], labels[j])
            ordered.append(dict(series=names[index] if names else None, dates=labels,
                                refs=[row["set_uuid"] for row in records]))
        assert sum(len(g["refs"]) for g in ordered) == len(probe["refs"])
        result.append(dict(href=probe["href"], statement=probe["text"], groups=ordered))
        page.screenshot(path=out / (urlsplit(page.url).query.split("=")[-1] + ".png"))
        page.get_by_role("link", name="← 返回月报概览").click()
        control.wait_for()
        web.settled(page)
    return result


def one(browser, base, identity, text, raw, output, width, history):
    output.mkdir(parents=True)
    errors = []
    context = browser.new_context(viewport={"width": width, "height": 844 if width < 600 else 940},
                                  locale="zh-CN", is_mobile=width < 600, has_touch=width < 600,
                                  accept_downloads=True)
    try:
        page = context.new_page()
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
        entry = page.locator(f'article[data-hz-report-id="{identity}"]')
        button = entry.locator("button.hz-finding:visible").first
        start = perf_counter()
        page.goto(base + "/?workspace=review&report=" + identity)
        button.wait_for(timeout=90000)
        first = perf_counter() - start
        web.settled(page)
        assert not entry.get_attribute("data-hz-fallback")
        page.screenshot(path=output / "report.png")
        if history:
            rows = archive_entries(page, base, button, history, raw, output)
            receipt = dict(archived=rows)
        else:
            panel = entry.locator("dialog[open] .hz-proof-row")
            trigger = button.inner_text()
            button.scroll_into_view_if_needed()
            start = perf_counter()
            button.click()
            panel.first.wait_for(timeout=30000)
            opened = perf_counter() - start
            visible = panel.evaluate_all("es=>es.map(e=>[e.dataset.ref,Number(e.dataset.revision)])")
            assert visible and all(raw[i] == rev for i, rev in visible)
            page.keyboard.press("Escape")
            panel.first.wait_for(state="hidden")
            receipt = dict(open_evidence_s=opened, trigger=trigger, records=len(visible))
        download = web.download_report(page, text, output / "download.md")
        assert not errors, errors
        return dict(receipt, width=width, first_screen_s=first, download=download)
    finally:
        context.close()


def check(browser, source, folder, key, *, expected=None):
    folder.mkdir(parents=True)
    with TemporaryDirectory() as temp:
        tmp = Path(temp)
        db = tmp / ".local/healthzip.sqlite3"
        web.copy_database(source, db)
        with closing(Repository(db)) as repo:
            rows = repo.rows("""SELECT * FROM strength_set WHERE deleted_at IS NULL
                AND completion_state='completed' AND set_type='work' AND set_date LIKE '2026-11-%'""")
            if expected:
                assert len(rows) == expected
                if key == "targets":
                    assert repo.one("SELECT file_sha256 FROM import_batch")[0] == "synthetic-personal-two-years-27112026"
                else:
                    assert repo.one("SELECT json_extract(payload_json,'$.version') FROM joint_period_report")[0] == OLD
                cutoff = "2026-12-01T00:00:00+08:00" if key == "targets" else "2026-12-02T12:00:00+08:00"
                doc = period_report.create_report(
                    repo, dict(cutoff_time=cutoff, timezone="Asia/Shanghai", selection_context={}),
                    period="month", report_month="2026-11", knowledge_root=tmp / "empty",
                )
                rid, text = doc["report_id"], doc["markdown"]
                raw = check_graph(repo.conn, doc, expected)
                history = None
            else:
                data = source.parent.parent
                old = read(data / "result.json")
                assert old["version"] == OLD
                rid = old["report"]
                text = (data / "month.md").read_text()
                history = read(data.parent / "probe_routes.json")[key]
                assert [len(p["refs"]) for p in history] == [16, 4 if key.endswith("1") else 28]
                raw = {(r["exercise_name"], r["set_number"], r["set_date"]): r for r in rows}
                assert len(rows) == len(raw)
        before = web.ledger(db)
        samples = []
        with isolated_app(ROOT, tmp) as base:
            for n, width in enumerate(([1440] * 5) if expected else [1440, 390]):
                observation = one(browser, base, rid, text, raw, folder / str(n), width, history)
                print(key, width, n, observation["first_screen_s"], flush=True)
                samples.append(observation)
        assert before == web.ledger(db)
        item = dict(report_id=rid, work_sets=len(rows), browser=browser.version,
                    version=period_report.REPORT_VERSION, ledger_unchanged=True, samples=samples)
        if expected:
            summaries = {}
            for field in ["first_screen_s", "open_evidence_s", "download_s"]:
                values = [r["download"]["seconds"] if field == "download_s" else r[field] for r in samples]
                summaries[field] = dict(n=len(values), raw=values, median=statistics.median(values), maximum=max(values))
            item["performance"] = summaries
        (folder / "result.json").write_text(json.dumps(item, ensure_ascii=False, indent=2) + "\n")


def interrupted(browser, source, out, width):
    """A real SQLite write error, the last valid receipt and an idempotent reload."""
    out.mkdir(parents=True)
    with TemporaryDirectory() as temp:
        tmp = Path(temp)
        db = tmp / ".local/healthzip.sqlite3"
        web.copy_database(source, db)
        with closing(Repository(db)) as repo:
            rid, old, version = repo.one("""SELECT report_id,markdown,json_extract(payload_json,'$.version')
                FROM joint_period_report""")
            assert version == OLD and web.ledger(db)["joint_period_report"] == 1
            repo.conn.execute("""CREATE TRIGGER reject_new_issue BEFORE INSERT ON joint_period_report
                BEGIN SELECT RAISE(ABORT, 'synthetic interrupted publication'); END""")
            repo.conn.commit()
        before = web.ledger(db)
        script = web.wrapper(tmp, cutoff="2026-12-02T12:00:00+08:00")
        with isolated_app(ROOT, tmp, script=script) as base, browser.new_context(
                viewport={"width": width, "height": 844 if width < 600 else 940},
                is_mobile=width < 600, has_touch=width < 600, accept_downloads=True) as context:
            context.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
            page = context.new_page()
            page.goto(base + "/?workspace=review&report_mode=month&report_month=2026-11")
            page.get_by_role("button", name="生成 2026-11 月报", exact=True).click()
            retry = page.get_by_role("button", name="重试生成 2026-11 月报", exact=True)
            retry.wait_for(timeout=90000)
            web.settled(page)
            warning = page.get_by_text("训练记录已保留，本次月报未生成。").inner_text()
            assert "synthetic interrupted publication" not in page.get_by_test_id("stMain").inner_text()
            assert before == web.ledger(db)
            link = page.get_by_role("link", name="查看上次有效月报")
            assert rid in link.get_attribute("href") and "2026-11" in link.inner_text()
            page.screenshot(path=out / "failed.png")
            with context.expect_page() as event:
                link.click()
            history = event.value
            history.locator(f'article[data-hz-report-id="{rid}"]').wait_for(timeout=90000)
            web.settled(history)
            earlier = web.download_report(history, old, out / "previous.md")
            history.close()
            assert before == web.ledger(db)
            with closing(Repository(db)) as repo:
                repo.conn.execute("DROP TRIGGER reject_new_issue")
                repo.conn.commit()
            retry.click()
            entry = page.locator("article[data-hz-report-id]")
            entry.wait_for(timeout=90000)
            web.settled(page)
            new = entry.get_attribute("data-hz-report-id")
            assert new and new != rid
            with closing(Repository(db)) as repo:
                doc = period_report.load_report(repo, new)
                assert doc["version"] == period_report.REPORT_VERSION
                assert period_report.load_report(repo, rid)["markdown"] == old
                check_graph(repo.conn, doc, 132)
            current = web.download_report(page, doc["markdown"], out / "retried.md")
            page.screenshot(path=out / "retried.png")
            after = web.ledger(db)
            assert after["joint_period_report"] == 2
            for table in ("strength_set", "training_event", "source_revision"):
                assert before[table] == after[table]
            page.reload()
            entry.wait_for(timeout=90000)
            web.settled(page)
            assert entry.get_attribute("data-hz-report-id") == new and web.ledger(db) == after
            receipt = dict(width=width, warning=warning, previous=earlier, retried=current,
                           ledger_before=before, ledger_after=after, failed_insert_rolled_back=True,
                           retry_id=new, previous_id=rid, no_change_after_reload=True, browser=browser.version)
            (out / "result.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replay", type=Path)
    parser.add_argument("output", type=Path)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--benchmark", type=Path)
    actions.add_argument("--retry", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        raise ValueError("Use normal Python")
    args.output.mkdir(parents=True)
    with sync_playwright() as handle:
        browser = web.browser_launch(handle)
        try:
            if args.retry:
                for width in (390, 1440):
                    interrupted(browser, replay_database(args.replay / "40/split"), args.output / str(width), width)
            elif args.benchmark:
                for key, path, n in [
                    ("split", replay_database(args.replay / "40/split"), 132),
                    ("row_cost_split", replay_database(args.replay / "48/row_cost_split"), 136),
                    ("targets", args.benchmark, 966),
                ]:
                    check(browser, path, args.output / key, key, expected=n)
            else:
                for key in ("down_first_e1r1b0", "down_first_e1r1b1"):
                    check(browser, replay_database(args.replay / "matrix" / key), args.output / key, key)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
