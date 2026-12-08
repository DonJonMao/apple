"""Sign reports in earlier checkouts and open their originals in the current app."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import isolated_app

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_catalog import trajectory_detail, trajectory_page
from healthzip.workflows.report_objects import audit_bundle, reconstruct_report
from healthzip.workflows.report_reading import number
from tests.health_change_fixture import CUTOFF, create_health_change_fixture

TABLES = ("joint_period_report", "analysis_run", "workflow_run", "report_content_object")


def digest(value):
    return hashlib.sha256(value).hexdigest()


def stable_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def db_path(folder):
    return folder / ".local" / "healthzip.sqlite3"


def counts(repo):
    return {name: repo.one(f"SELECT count(*) FROM {name}")[0] for name in TABLES}


def collect(repo, identities):
    before = counts(repo)
    evidence = {}
    for identity in identities:
        report = load_report(repo, identity, include_details=True)
        audit = audit_bundle(repo, identity)
        assert reconstruct_report(json.loads(stable_json(audit))) == report
        manifest, markdown = repo.one("SELECT payload_json,markdown FROM joint_period_report WHERE report_id=?", (identity,))
        assert markdown == report["markdown"]
        evidence[report["period"]] = {"report_id": identity, "version": report["version"],
            "analysis_run_id": report["analysis_run_id"], "manifest_sha256": digest(manifest.encode()),
            "markdown_sha256": digest(markdown.encode()), "details_sha256": digest(stable_json(report)),
            "audit_sha256": digest(stable_json(audit))}
    assert counts(repo) == before
    return {"reports": evidence, "ledger": before}


def sign(folder):
    database = db_path(folder)
    database.parent.mkdir(parents=True, exist_ok=True)
    create_health_change_fixture(database)
    with closing(Repository(database)) as repo:
        identities = []
        for period in ("day", "week", "month"):
            kwargs = {"report_date": "2026-11-20"} if period == "day" else {}
            report = create_report(repo, {"cutoff_time": CUTOFF, "timezone": "Asia/Shanghai"}, period=period,
                                   knowledge_root=folder / ".local" / "knowledge", **kwargs)
            identities.append(report["report_id"])
        return collect(repo, identities)


def issuer(checkout, work):
    env = {**os.environ, "PYTHONPATH": os.pathsep.join((str(checkout / "src"), str(checkout)))}
    output = subprocess.check_output([sys.executable, str(Path(__file__).resolve()), "--sign", str(work)],
                                     cwd=checkout, env=env, text=True)
    return json.loads(output)


def original_anchor(repo, report_id):
    directory = trajectory_page(repo, report_id, query="卧推", kind="strength")
    for entry in directory["items"]:
        series = entry["series_id"]
        detail = trajectory_detail(repo, report_id, series)
        for item in detail["items"]:
            row = item.get("row")
            if row and row.get("set_uuid") and item.get("session_id"):
                return {"series": series, "series_day": item["date"], "session": item["session_id"],
                        "record": item["record_ref"], "ordinal": row["set_number"], "unit": row["load_unit"],
                        "load": row["load_value"], "reps": row["reps"]}
    raise AssertionError(f"No frozen synthetic strength original for {report_id}")


def browser_check(browser, base, reports, anchors):
    results = {}
    for width in (1440, 390):
        observed = {}
        with browser.new_context(viewport={"width": width, "height": 860}, accept_downloads=True) as context:
            context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
            page = context.new_page()
            for period, report in reports.items():
                identity = report["report_id"]
                anchor = anchors[period]
                position = {key: anchor[key] for key in ("series", "series_day", "session", "record")}
                query = urlencode({"workspace": "review", "report": identity, **position})
                page.goto(f"{base}/?{query}")
                expect(page.locator(f'[data-hz-report-id="{identity}"]')).to_have_count(1, timeout=30000)
                expect(page.locator(f'[data-hz-report-record-ref="{anchor["record"]}"]')).to_have_count(1)
                shown = f"第 {anchor['ordinal']} 组 · 实际 {number(anchor['load'])} {anchor['unit']} × {number(anchor['reps'])} 次"
                expect(page.get_by_text(shown, exact=False)).to_be_visible()
                with page.expect_download() as event:
                    page.get_by_role("button", name="下载这份复盘", exact=True).click()
                received = digest(event.value.path().read_bytes())
                assert received == report["markdown_sha256"]
                observed[period] = {"download_sha256": received, "original_record_ref": anchor["record"], "reading": shown}
        results[str(width)] = observed
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sign", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--issuer", type=Path, action="append")
    parser.add_argument("--app-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.sign:
        print(json.dumps(sign(args.sign)))
        return
    if not args.output or not args.issuer:
        parser.error("specify --output and at least one --issuer")
    candidate = args.app_root.resolve()
    assert Path.cwd() == candidate
    results = {}
    with TemporaryDirectory(prefix="synthetic-original-legacy-") as directory, sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        for index, code in enumerate(args.issuer):
            code = code.resolve()
            folder = Path(directory) / str(index)
            old = issuer(code, folder)
            identities = [item["report_id"] for item in old["reports"].values()]
            with closing(Repository(db_path(folder))) as repo:
                candidate_open = collect(repo, identities)
                assert candidate_open == old
                anchors = {period: original_anchor(repo, item["report_id"]) for period, item in old["reports"].items()}
            with isolated_app(candidate, folder) as base:
                viewports = browser_check(browser, base, old["reports"], anchors)
            with closing(Repository(db_path(folder))) as repo:
                assert collect(repo, identities) == old
            version = old["reports"]["day"]["version"]
            results[version] = {"issuer_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=code, text=True).strip(),
                "reports": old["reports"], "viewports": viewports, "ledger_before": old["ledger"], "ledger_after": old["ledger"]}
        chromium = browser.version
        browser.close()
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"reader_commit": sha, "chromium": chromium, "synthetic_only": True,
        "old_versions": results}, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
