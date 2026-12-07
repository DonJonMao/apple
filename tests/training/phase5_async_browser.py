"""Open, leave, resume and retry an actual background report request in Chromium."""
from __future__ import annotations

import argparse
import json
import re
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from phase4_report_browser import BENCH, choose, open_reports
from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import isolated_app

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import report_identity_for_request

GENERATE = "生成这一天的复盘"
GATE_MODULE = """
from pathlib import Path
from time import monotonic, sleep
from healthzip.workflows import period_report

real_create = period_report.create_report

def gated_create(*args, **values):
    journal = Path("worker-requests.txt")
    ordinal = len(journal.read_text().splitlines()) + 1 if journal.exists() else 1
    with journal.open("a") as log:
        print(values.get("request_id"), file=log)
    release = Path(f"worker-release-{ordinal}")
    limit = monotonic() + 45
    while not release.exists() and monotonic() < limit:
        sleep(0.025)
    if not release.exists():
        raise RuntimeError("Synthetic report worker test timed out waiting for browser")
    if ordinal == 1:
        raise RuntimeError("Synthetic report worker failure")
    return real_create(*args, **values)

period_report.create_report = gated_create
"""


def wrapper(root, folder):
    (folder / "phase5_worker_gate.py").write_text(GATE_MODULE, encoding="utf-8")
    script = folder / "browser-app.py"
    script.write_text(f"""import importlib
import runpy
import sys

# Complete the plotting stack's optional imports before overlapping sessions.
for dependency in ("numpy", "pandas"):
    importlib.import_module(dependency)

sys.path.insert(0, {str(folder)!r})
import phase5_worker_gate
runpy.run_path({str(root / 'app.py')!r}, run_name="__main__")
""", encoding="utf-8")
    return script


def workspace(page, width, label):
    if width < 600:
        page.get_by_role("button", name=re.compile("^菜单 · ")).click()
        page.get_by_role("button", name=label, exact=True).click()
    else:
        page.get_by_test_id("stRadio").get_by_text(label, exact=True).first.click()


def report_job(page, previous=None):
    button = page.get_by_role("button", name=GENERATE, exact=True)
    button.click()
    page.wait_for_function("""previous => {
        const next = new URLSearchParams(location.search).get('report_job');
        return next && next !== previous;
    }""", arg=previous, timeout=15000)
    return parse_qs(urlsplit(page.url).query)["report_job"][0]


def worker_requests(folder):
    return (folder / "worker-requests.txt").read_text(encoding="utf-8").splitlines()


def save_training(database):
    with closing(Repository(database)) as repo:
        assert repo.one("SELECT count(*) FROM joint_period_report")[0] == 0
        service = TrainingService(repo)
        session = service.start_session("合成失败重试期间训练")
        action = service.add_exercise(session["id"], BENCH, {})
        saved = service.add_set(action["id"],
            {"completion_state": "completed", "load_value": 35, "load_unit": "kg", "reps": 8})
        assert saved["status"] == "saved"
        return saved["set_uuid"]


def verify(page, base, context, folder, width):
    database = folder / ".local/healthzip.sqlite3"
    open_reports(page, base, width)
    choose(page, "训练日", name="复盘内容")
    first = report_job(page)
    request_url = page.url
    button = page.get_by_role("button", name=GENERATE, exact=True)
    expect(button).to_be_disabled()
    expect(page.get_by_text("可以切页，返回后继续查看。", exact=False)).to_be_visible()
    workspace(page, width, "训练")
    expect(page.locator("[data-hz-report-id]")).to_have_count(0)
    saved = save_training(database)
    workspace(page, width, "复盘")
    expect(button).to_be_disabled()
    expect(page.get_by_text("可以切页，返回后继续查看。", exact=False)).to_be_visible()
    with context.new_page() as second:
        second.goto(request_url)
        expect(second.get_by_role("button", name=GENERATE, exact=True)).to_be_disabled(timeout=20000)
    assert worker_requests(folder) == [first]
    (folder / "worker-release-1").touch()
    warning = page.get_by_text("本次复盘任务未完成或已过期。", exact=False)
    expect(warning).to_be_visible(timeout=15000)
    expect(button).to_be_enabled()
    with closing(Repository(database)) as repo:
        assert repo.one("SELECT count(*) FROM joint_period_report")[0] == 0
        assert TrainingService(repo).get_set(saved)["reps"] == 8
    second = report_job(page, first)
    expect(button).to_be_disabled()
    assert worker_requests(folder) == [first, second]
    (folder / "worker-release-2").touch()
    report = report_identity_for_request(second)
    marker = page.locator(f'[data-hz-report-id="{report}"]')
    expect(marker).to_have_count(1, timeout=30000)
    expect(page.get_by_text("第 1 组 · 实际 35 kg × 8 次 · RIR 未填", exact=True)).to_be_visible()
    with closing(Repository(database)) as repo:
        assert repo.one("SELECT count(*) FROM joint_period_report")[0] == 1
        assert TrainingService(repo).get_set(saved)["reps"] == 8
    return {"failed": first, "retried": second, "reopened_pending": True,
            "second_tab_pending_disabled": True, "report": report, "worker_requests": [first, second],
            "published_reports": 1, "saved_actual": saved}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parents[2]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        versions = {}
        for width in (1440, 390):
            with TemporaryDirectory(prefix="synthetic-phase5-job-") as directory, \
                 browser.new_context(viewport={"width": width, "height": 844}) as context:
                folder = Path(directory)
                with isolated_app(root, folder, script=wrapper(root, folder)) as base:
                    context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
                    page = context.new_page()
                    try:
                        versions[str(width)] = verify(page, base, context, folder, width)
                    except Exception:
                        diagnostic = page.locator("body").inner_text() + "\n" + (folder / "synthetic-streamlit.log").read_text()
                        (output / f"failure-{width}.txt").write_text(diagnostic, encoding="utf-8")
                        page.screenshot(path=output / f"failure-{width}.png")
                        raise
        report = {"browser": browser.version, "synthetic_only": True, "results": versions}
        (output / "browser-results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        browser.close()


if __name__ == "__main__":
    main()
