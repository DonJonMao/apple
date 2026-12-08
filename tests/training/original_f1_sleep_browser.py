"""Actual Chromium reading, sleep drilldown and download for the signed F1 reports."""
import argparse
import json
import re
import subprocess
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from original_design_history_browser import ledger
from phase4_reaudit_browser import download, open_report, settled
from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import isolated_app

import healthzip
from healthzip.db.repository import Repository
from healthzip.workflows.report_objects import read_multi_period
from tests.f1_sleep_review_fixture import CUTOFF, issue_f1_reports, seed_f1_sleep


def seed(workspace):
    database = workspace / ".local/healthzip.sqlite3"
    with closing(Repository(database)) as repo:
        originals = seed_f1_sleep(repo)
        reports = {}
        for period, report in issue_f1_reports(repo, workspace / ".local/knowledge").items():
            frozen = read_multi_period(repo, report)
            long = frozen["training_longitudinal_profile"]
            sleep, = frozen["sleep_strength"]["value"]["groups"]
            strength, = frozen["strength"]
            association = next(item for item in long["body_training_associations"] if item["relationship_id"] == "sleep_before_strength")
            explanation = next(item for item in long["competing_explanations"] if item["candidate_id"] == "sleep_before_strength")
            action, = long["action_performance_profiles"]
            series, = action["outcome_series"]
            references = [{field: row[field] for field in ("record_id", "source_record_id", "source_event_id", "revision")}
                          for row in series["points"]]
            reports[period] = {"id": report["report_id"], "report_version": report["version"],
                "original_sleep_rows": [{field: row[field] for field in (
                    "date", "record_refs", "sleep_minutes", "classification", "reps", "sleep_source_revisions")}
                    for row in sleep["rows"]],
                "reference_originals": references, "reference_coverage": association["coverage"],
                "counterexamples": [{"reason": pair["comparison_counterexample"], "actual": pair["outcome"]["record_id"],
                    "earlier": pair["comparison_previous"]["outcome"]["record_id"]}
                    for pair in explanation["contradictory_observations"]],
                "explanations": frozen["training_report_summary"]["explanations"],
                "sleep_summary": sleep["summary"], "series_id": strength["series_id"]}
    return database, originals, reports


def verify(page, base, database, report, originals, baseline):
    open_report(page, base, report)
    main = page.get_by_test_id("stMain")
    expect(main.get_by_role("heading", name="本期训练背景与反例")).to_be_visible()
    for line in report["explanations"]:
        expect(main.get_by_text(line, exact=True)).to_be_visible()
    markdown, digest = download(page, database, report["id"])
    assert all(line in markdown for line in report["explanations"])
    candidates = report["reference_coverage"]["candidate_outcomes"]
    paired = report["reference_coverage"]["distinct_paired_outcomes"]
    assert candidates == 3 and paired == (0 if baseline else 3)
    if baseline:
        assert "本期缺少足以解释次数变化的同条件睡眠对照" in markdown
    else:
        assert "本期有 3 场同条件训练可核对前置睡眠" in markdown
        assert "2026-11-18 睡眠 350 分钟，固定条件实际 10 次" in markdown
        assert "2026-11-19 睡眠 480 分钟，固定条件实际 8 次" in markdown
        assert len([line for line in report["explanations"] if "2026-11-17 睡眠 480 分钟，固定条件实际 10 次" in line]) == 2
        assert "repetitions" not in " ".join(report["explanations"])
        assert "上次" not in " ".join(report["explanations"])
    main.get_by_role("button", name=report["sleep_summary"], exact=True).click()
    expect(main.get_by_text(re.compile(r"候选 3 场；实际配对 3 场；不同完整主睡眠夜 3 夜"))).to_be_visible()
    selection = main.get_by_test_id("stSelectbox").filter(has_text="这条观察中的实际训练与睡眠")
    verified = []
    for index, original in enumerate(originals):
        session_label = f"{original['day']} · 场次 {original['session_id']}"
        if index:
            settled(page)
            selection.scroll_into_view_if_needed()
            selection.get_by_role("button", name="Open", exact=True).click()
            page.get_by_role("option", name=session_label, exact=True).click()
        selected = main.locator(f'[data-hz-selected-set-id="{original["set_uuid"]}"]')
        expect(selected).to_have_count(1)
        card = selected.locator("xpath=ancestor::*[@data-testid='stVerticalBlock'][1]")
        expect(card.get_by_text(f"60 kg × {original['reps']} 次 · RIR 2", exact=True)).to_be_visible()
        expect(main.get_by_text(re.compile(rf"^对应睡眠：{original['sleep_minutes']} min"))).to_be_visible()
        verified.append({"original": original, "visible_sleep_minutes": original["sleep_minutes"], "visible_reps": original["reps"]})
    bookmarked = []
    for original in originals:
        query = urlencode({"workspace": "review", "report": report["id"], "series": report["series_id"],
                           "series_day": original["day"], "session": original["session_id"], "record": original["set_uuid"]})
        page.goto(f"{base}/?{query}")
        anchor = page.locator(f'[data-hz-report-record-ref="{original["set_uuid"]}"]')
        expect(anchor).to_have_count(1)
        bookmarked.append(original["set_uuid"])
    return {"download_sha256": digest, "actual_sleep_and_original_cards": verified, "bookmarked_originals": bookmarked}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--comparison-root", type=Path, help="Read the exact same signed reports in a second checkout")
    parser.add_argument("--baseline-signature", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="synthetic-f1-sleep-review-") as tmp, sync_playwright() as playwright:
        workspace = Path(tmp)
        database, originals, reports = seed(workspace)
        before = ledger(database)
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        readers = {}
        for role, app_root in (("primary", args.app_root), ("comparison", args.comparison_root)):
            if app_root is None:
                continue
            views = {}
            with isolated_app(app_root.resolve(), workspace) as base:
                for width in (1440, 390):
                    with browser.new_context(viewport={"width": width, "height": 844}, accept_downloads=True) as context:
                        page = context.new_page()
                        views[str(width)] = {period: verify(page, base, database, report, originals, args.baseline_signature)
                                             for period, report in reports.items()}
            readers[role] = {"product_commit": revision(app_root), "viewports": views}
        if "comparison" in readers:
            assert readers["primary"]["viewports"] == readers["comparison"]["viewports"]
        version = browser.version
        browser.close()
        after = ledger(database)
    assert before == after
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"baseline_signature": args.baseline_signature, "chromium": version, "cutoff": CUTOFF,
        "issuer_commit": revision(Path(healthzip.__file__).resolve().parents[2]), "frozen": reports, "readers": readers,
        "ledger_before": before, "ledger_after": after}, ensure_ascii=False, indent=2) + "\n")


def revision(root):
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()


if __name__ == "__main__":
    main()
