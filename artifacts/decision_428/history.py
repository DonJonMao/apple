"""Replay previous synthetic issues and measure service and browser reads separately."""

import json
import os
import sqlite3
import sys
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

import monthly_report_v3_browser as web
from decision_replay_419 import open_summary
from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import isolated_app

from artifacts.decision_427 import history


def measure(browser, db, report, folder, hot):
    uid = report["report_id"]
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        dest = work / ".local/healthzip.sqlite3"
        web.copy_database(db, dest)
        before = web.ledger(dest)
        with isolated_app(Path.cwd(), work) as base:
            context, page, errors = web.connect_page(browser, base, width=390)
            samples = []
            for _ in range(1 + hot):
                start = perf_counter()
                open_summary(page, base + "/?workspace=review&report=" + uid, uid)
                article = page.locator(f'article[data-hz-report-id="{uid}"]')
                article.wait_for(state="visible")
                assert article.inner_text().strip()
                samples.append(perf_counter() - start)
            download = web.download_report(page, report["markdown"], folder / (uid + ".md"))
            context.close()
        assert not errors and web.ledger(dest) == before
    assert download["sha256"] == sha256(report["markdown"].encode()).hexdigest()
    return dict(
        id=uid,
        first=samples[0],
        hot=samples[1:],
        p95=sorted(samples[1:])[28] if hot == 30 else None,
        download=download,
        browser=browser.version,
        period=report["period"],
    )


def main():
    old, scale, folder = map(lambda p: Path(p).resolve(), sys.argv[1:])
    folder.mkdir(parents=True, exist_ok=False)
    archive = list(history.audit(old, 427))
    original = history.create_report
    service = []
    reading = []
    for kind in ("personal", "targets"):
        for period in ("week", "month"):
            copy = folder / f"{kind}-{period}.sqlite3"

            def create(repo, *args, **kwargs):
                document = original(repo, *args, **kwargs)
                with closing(sqlite3.connect(copy)) as conn:
                    repo.conn.backup(conn)
                return document

            with patch.object(history, "create_report", create):
                row = history.scale(scale, kind, period)
            service.append(row)
            (folder / "service.json").write_text(json.dumps(service, indent=1))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["CHROME"])
        for row in [*archive, *service]:
            kind = row.get("scenario")
            db = folder / f"{kind}-{row['period']}.sqlite3" if kind else old
            with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as c:
                candidates = c.execute(
                    "select report_id,markdown from joint_period_report"
                ).fetchall()
                ids = [
                    (uid, text)
                    for uid, text in candidates
                    if sha256(text.encode()).hexdigest() == row["sha256"]
                ]
            assert len(ids) == 1
            report = dict(
                report_id=ids[0][0], markdown=ids[0][1], period=row.get("period") or row["kind"]
            )
            metrics = measure(browser, db, report, folder, 30 if kind else 0)
            reading.append(dict(scenario=kind or "4.27", **metrics))
            print(kind, metrics["period"], metrics["first"], metrics["p95"], flush=True)
            (folder / "browser.json").write_text(json.dumps(reading, indent=1))
        browser.close()
    assert all(r["passed"] for r in service)


if __name__ == "__main__":
    main()
