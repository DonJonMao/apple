"""Open the older synthetic originals on a clean server per database."""

import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import monthly_report_v3_browser as web
from decision_replay_419 import open_summary
from history import archives
from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import isolated_app


def run(browser, root, dest, version, path):
    with TemporaryDirectory() as temp:
        work = Path(temp)
        db = work / ".local" / "healthzip.sqlite3"
        db.parent.mkdir()
        web.copy_database(path, db)
        with closing(sqlite3.connect(db)) as con:
            rows = con.execute(
                "SELECT report_id,payload_json,markdown FROM joint_period_report"
            ).fetchall()
        old = web.ledger(db)
        with isolated_app(root, work) as base:
            ctx, page, errors = web.connect_page(browser, base, width=390)
            page.set_viewport_size(dict(width=390, height=844))
            for uid, payload, md in rows:
                obj = json.loads(payload)
                key = dest / f"{version}-{obj['period']}"
                if key.with_suffix(".json").exists():
                    continue
                open_summary(page, base + "/?workspace=review&report=" + uid, uid)
                page.screenshot(path=key.with_suffix(".png"))
                result = web.download_report(page, md, key.with_suffix(".md"))
                assert not errors and web.ledger(db) == old
                result.update(id=uid, version=obj["version"], period=obj["period"], errors=errors)
                (dest / f"{key.name}.json").write_text(json.dumps(result, indent=1) + "\n")
                print(version, obj["period"], result["bytes"], flush=True)
            ctx.close()


if __name__ == "__main__":
    parent, dest = map(lambda n: Path(n).resolve(), sys.argv[1:3])
    dest.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["CHROME"], args=["--no-sandbox"])
        for number, db in archives(parent):
            if db.stem != "ordinary" and (len(sys.argv) == 3 or str(number) in sys.argv[3:]):
                run(browser, Path.cwd(), dest, number, db)
        browser.close()
