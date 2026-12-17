"""Exercise a copy of the replay's Workout-only ZIP after its actual import clock."""

import json
import os
import sys
from contextlib import chdir, closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import monthly_report_v3_browser as web
from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import isolated_app

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period


def check(workspace, source, out):
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        db = folder / ".local/healthzip.sqlite3"
        web.copy_database(source / "strength/watch/test.db", db)
        with chdir(folder), closing(Repository(db)) as repo:
            now = datetime.now(timezone.utc).isoformat()
            report = create_report(
                repo,
                dict(cutoff_time=now, timezone="Asia/Shanghai", selection_context={}),
                period="month",
                report_month="2026-11",
                knowledge_root=".local/knowledge",
            )
            rid = report["report_id"]
            md = load_report(repo, rid)["markdown"]
            s = read_multi_period(repo, report, fields=("observation_summary",))[
                "observation_summary"
            ]
            assert s["coverage"]["recorded_work_sets"] == s["coverage"]["sessions"] == 0
            assert len(s["workout_only"]["records"]) == 4 and "已导入运动 4 场" in md
        with isolated_app(workspace, folder) as base, sync_playwright() as driver:
            browser = driver.chromium.launch(executable_path=os.getenv("CHROME"))
            p = browser.new_page(
                viewport=dict(width=390, height=844), is_mobile=True, has_touch=True
            )
            p.route(
                "**/*",
                lambda route: (
                    route.continue_() if route.request.url.startswith(base) else route.abort()
                ),
            )
            p.goto(base + "/?workspace=review&report=" + rid)
            link = p.get_by_role("link", name="到训练页记录工作组")
            link.wait_for(state="visible")
            web.settled(p)
            text = p.locator("body").inner_text()
            assert "已导入运动 4 场" in text
            p.screenshot(path=out / "workouts.png")
            downloaded = web.download_report(p, md, out / "month.md")
            link.tap()
            p.wait_for_url("**/?workspace=strength")
            p.get_by_text("本次训练", exact=True).first.wait_for()
            web.settled(p)
            p.screenshot(path=out / "training.png")
            result = dict(
                browser=browser.version,
                coverage=s["coverage"],
                summary=s["workout_only"]["reading"],
                cutoff=now,
                download=downloaded,
                route="strength",
            )
            (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
            print(result)
            browser.close()


if __name__ == "__main__":
    check(Path.cwd(), *(Path(p).resolve() for p in sys.argv[1:]))
