"""Issue in an old tree. Open the same synthetic copies again with the candidate."""
import argparse
import hashlib
import json
import os
import tempfile
from contextlib import chdir, closing
from pathlib import Path

import monthly_report_v3_browser as web
from decision_replay_419 import ROOT, open_summary, save_report, screen, seed, write
from playwright.sync_api import sync_playwright

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import REPORT_VERSION, load_report
from tools.weekly_replay import issue


def snapshot(db):
    with closing(Repository(db)) as repo:
        data = [tuple(r) for r in repo.rows("SELECT object_id,payload_json FROM report_content_object ORDER BY object_id")]
    return {**web.ledger(db), "objects": hashlib.sha256(repr(data).encode()).hexdigest()}


def run(browser, work, name, out, archive, previous):
    directory = out / name
    directory.mkdir(parents=True)
    db = work / ".local/healthzip.sqlite3"
    period = "month" if name == "M01" else "week"
    sealed = archive / (name + ".sqlite3")
    if previous:
        web.copy_database(sealed, db)
        expected = json.loads((previous / name / "signature.json").read_text())
        before = json.loads((previous / name / "receipt.json").read_text())
        assert snapshot(db) == before["end"]
        with closing(Repository(db)) as repo:
            for _ in range(31):
                report = load_report(repo, expected["report_id"])
                assert report["version"] == expected["version"]
                assert report["markdown"].encode() == (previous / name / "report.md").read_bytes()
            proof = save_report(repo, report, directory)
            assert proof == expected
    else:
        with closing(Repository(db)) as repo:
            options, rows = seed(repo, name)
            write(directory / "input.json", dict(name=name, options=options, period=period, rows=rows,
                  events=[dict(r) for r in repo.rows("SELECT * FROM training_event ORDER BY rowid")]))
            report = issue(repo, options, period)
            proof = save_report(repo, report, directory)
    state = {"begin": snapshot(db), "service": REPORT_VERSION, "browser": browser.version,
             "signed": proof["version"], "synthetic": True, "reads": 31 if previous else 1}
    script = web.wrapper(work, cutoff="2026-12-05T17:10:00+08:00", period=period)
    script.write_text(script.read_text().replace(str(web.ROOT / "app.py"), str(ROOT / "app.py")))
    with web.isolated_app(ROOT, work, script=script) as base:
        ctx, page, errors = web.connect_page(browser, base, width=390)
        uid = report["report_id"]
        for width in [390, 1440]:
            prefix = f"history-{width}"
            page.set_viewport_size({"width": width, "height": 844 if width == 390 else 900})
            open_summary(page, base + "/?workspace=review&report=" + uid, uid)
            screen(page, directory, prefix)
            if previous:
                # Compare the entire report workspace after the site header.
                # 4.22 adds a theme popover and replaces the old logo.
                def workspace(path):
                    _, marker, body = path.read_bytes().partition("返回当前周期复盘".encode())
                    assert marker and body
                    return marker+body
                assert workspace(directory / (prefix + ".txt")) == workspace(previous / name / (prefix + ".txt"))
            state[prefix] = web.download_report(page, report["markdown"], directory / (prefix + ".md"))
            assert state[prefix]["sha256"] == proof["sha256"]
            assert page.locator("[data-hz-review-model-calls]").get_attribute("data-hz-review-model-calls") == "0"
        assert not errors
        ctx.close()
    state["end"] = snapshot(db)
    assert state["begin"] == state["end"]
    write(directory / "receipt.json", state)
    if not previous:
        assert not sealed.exists()
        web.copy_database(db, sealed)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--cases", nargs="+", default=["ordinary", "M01", "W02"])
    args = parser.parse_args()
    os.environ["no_proxy"] = os.environ["NO_PROXY"] = "localhost,127.0.0.1"
    output, archive = args.out.resolve(), args.archive.resolve()
    previous = args.previous.resolve() if args.previous else None
    print(ROOT, REPORT_VERSION, flush=True)
    with sync_playwright() as playwright:
        browser = web.browser_launch(playwright)
        for name in args.cases:
            with tempfile.TemporaryDirectory() as path, chdir(path):
                run(browser, Path(path), name, output, archive, previous)
            print(name, "verified", flush=True)
        browser.close()


if __name__ == "__main__":
    main()
