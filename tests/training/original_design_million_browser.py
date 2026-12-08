"""Open the same issued million-row report and its two frozen originals in Chromium."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from urllib.parse import urlencode

from original_design_history_browser import ledger
from phase4_audit_browser import record_card
from phase4_reaudit_browser import download
from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import isolated_app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True, help="Isolated synthetic ledger and atomic receipt")
    parser.add_argument("--app-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    receipt = json.loads((args.workspace / "atomic-receipt.json").read_text())
    assert receipt["fixture"] == "synthetic-1000000" and receipt["inputs"]["actual_work_groups"] == 10000
    database = args.workspace / ".local/healthzip.sqlite3"
    before = ledger(database)
    assert before == receipt["after_retry"]
    results = {}
    with isolated_app(args.app_root.resolve(), args.workspace) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        for width in (1440, 390):
            result = {}
            with browser.new_context(viewport={"width": width, "height": 844}, accept_downloads=True) as context:
                page = context.new_page()
                for kind, original in receipt["verified_originals"].items():
                    query = urlencode({"workspace": "review", "report": receipt["report_id"], "series": original["series_id"],
                                       "series_day": original["date"], "record": original["ref"]})
                    page.goto(f"{base}/?{query}")
                    marker = page.locator(f'[data-hz-report-record-ref="{original["ref"]}"]')
                    card = record_card(marker)
                    if kind == "body":
                        expect(marker).to_have_attribute("data-hz-report-record-revision", str(original["source_revision_id"]))
                    result[kind] = {**original, "visible_card": card.inner_text()}
                body, fingerprint = download(page, database, receipt["report_id"])
                assert fingerprint == receipt["markdown_sha256"] and len(body.encode()) == receipt["markdown_bytes"]
                result["download_sha256"] = fingerprint
            results[str(width)] = result
        version = browser.version
        browser.close()
    after = ledger(database)
    assert before == after
    payload = {"report_id": receipt["report_id"], "browser": version, "views": results, "before": before, "after": after}
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
