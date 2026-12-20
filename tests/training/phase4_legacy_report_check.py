"""Seed Phase 4 audit reports with the baseline, then check them with the repaired app code."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

from phase4_report_browser import fixture

from healthzip.db.repository import Repository
from healthzip.workflows.calendar_facts import read_report_day
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_catalog import trajectory_detail, trajectory_page
from healthzip.workflows.report_objects import audit_bundle
from tests.synthetic_arrival import fixture_sql

PROVIDER = "synthetic-provider-id"


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def receipt(repo, report):
    package = audit_bundle(repo, report["report_id"])
    manifest = package["report_manifest"]
    return {"report_id": report["report_id"], "run_id": report["analysis_run_id"],
            "markdown_sha256": digest(report["markdown"]), "content_ref": manifest["content_ref"],
            "reading_ref": manifest["reading_ref"], "bundle_sha256": digest(json.dumps(package, sort_keys=True))}


def seed(workspace, database, knowledge):
    workspace.mkdir(parents=True, exist_ok=True)
    if database.exists():
        raise ValueError("Use a new synthetic workspace for the baseline snapshot")
    fixture_data = fixture(database, knowledge)
    training_date = date.fromisoformat(fixture_data["date"])
    running_date = (training_date - timedelta(days=1)).isoformat()
    cutoff = f"{training_date + timedelta(days=1)}T08:00:00+08:00"
    analysis = {"cutoff_time": cutoff, "timezone": "Asia/Shanghai"}
    with closing(Repository(database)) as repo:
        batch = repo.create_batch(file_sha256="synthetic-phase4-legacy", file_name="synthetic", file_size=0,
                                  xml_member_path="")
        identity, inserted = repo.insert_workout(batch, {
            "fingerprint": "synthetic-phase4-legacy", "activity_type": "HKWorkoutActivityTypeRunning",
            "start_utc": f"{running_date}T09:00:00+00:00", "end_utc": f"{running_date}T09:30:00+00:00",
            "duration_seconds": 1800, "distance_value": 5000, "distance_unit": "m", "metadata_json": '{"HKIndoorWorkout":"0"}',
            "source_name": "合成跑表", "source_version": "1", "device": "合成设备", "source_record_id": PROVIDER,
        })
        assert inserted
        fixture_sql(repo.conn, "UPDATE source_revision SET available_at=? WHERE table_name='workout' AND record_id=?",
                          (f"{running_date}T09:40:00+00:00", identity))
        repo.conn.commit()
        reports = {key: create_report(repo, analysis, period="day", report_date=day, knowledge_root=knowledge)
                   for key, day in (("running_day", running_date), ("training_day", str(training_date)))}
        reports.update({period: create_report(repo, analysis, period=period, display_count=2, knowledge_root=knowledge)
                        for period in ("week", "month")})
        daily = read_report_day(repo, reports["training_day"], str(training_date))
        activity = read_report_day(repo, reports["running_day"], running_date)["activities"][0]
        assert trajectory_page(repo, reports["training_day"]["report_id"])["total"] == 0
        assert "当天没有可见训练记录" in reports["running_day"]["markdown"]
        return {"analysis": analysis, "reports": {key: receipt(repo, report) for key, report in reports.items()},
                "training_date": str(training_date), "running_date": running_date, "work_set_ids": daily["training"]["work_set_ids"],
                "session_id": fixture_data["a2"], "run": activity}


def check(database, knowledge, original):
    with closing(Repository(database)) as repo:
        reports = {key: load_report(repo, before["report_id"]) for key, before in original["reports"].items()}
        runs = repo.one("SELECT count(*) FROM analysis_run")[0]
        for key, report in reports.items():
            assert receipt(repo, report) == original["reports"][key]
        report = reports["training_day"]["report_id"]
        tracks = trajectory_page(repo, report, query="卧推")["items"]
        original_groups = [item["record_ref"] for track in tracks for item in trajectory_detail(
            repo, report, track["series_id"], session_id=original["session_id"])["items"]]
        assert set(original_groups) == set(original["work_set_ids"]) and len(original_groups) == 23
        endpoints = {}
        for period in ("week", "month"):
            report = reports[period]["report_id"]
            these = {}
            for item in trajectory_page(repo, report, kind="activity", query="跑步")["items"]:
                detail = trajectory_detail(repo, report, item["series_id"], record_ref=PROVIDER)
                row, = detail["items"]
                assert row["record_ref"] == original["run"]["record_id"]
                assert row["row"]["source_revision_id"] == original["run"]["source_revision_id"]
                endpoint = detail["series"]["endpoint"]
                assert row["point"]["value"] == original["run"][endpoint]
                these[endpoint] = row["point"]["value"]
            assert set(these) == {"distance_m", "duration_seconds", "pace", "speed_m_s"}
            endpoints[period] = these
        assert repo.one("SELECT count(*) FROM analysis_run")[0] == runs

        selection = original["analysis"]
        cutoff = datetime.fromisoformat(selection["cutoff_time"]) + timedelta(minutes=10)
        fresh = create_report(repo, {**selection, "cutoff_time": cutoff.isoformat()}, period="day",
                              report_date=original["running_date"], knowledge_root=knowledge)
        assert "跑步 · 30 分钟 · 5 公里" in fresh["markdown"]
        assert fresh["report_id"] != reports["running_day"]["report_id"]
        assert fresh["analysis_run_id"] != reports["running_day"]["analysis_run_id"]
        return {"unchanged_reports": original["reports"], "reopened_original_set_ids": original_groups,
                "workout_endpoints": endpoints, "read_created_runs": 0, "new_report": receipt(repo, fresh)}


def check_browser(root, workspace, original):
    from phase4_report_browser import choose
    from playwright.sync_api import expect, sync_playwright
    from strength_workbench_browser_check import isolated_app

    results = {}
    with isolated_app(root, workspace) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(args=["--no-sandbox"])
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        for kind, report in original["reports"].items():
            page = context.new_page()
            location = urlencode({"workspace": "review", "report": report["report_id"]})
            page.goto(f"{base}/?{location}")
            if kind == "running_day":
                expect(page.get_by_text("跑步 · 30 分钟 · 5 公里", exact=True)).to_be_visible(timeout=30000)
                expect(page.get_by_text("当天未找到可用训练记录。", exact=True)).to_have_count(0)
            choose(page, "完整轨迹", name="报告阅读")
            query = page.get_by_role("textbox", name="搜索动作或身体指标")
            if kind == "training_day":
                search, track = "卧推", r"卧推.*补录首组的场次.*工作组"
                expected = set(original["work_set_ids"])
            else:
                search = "跑步"
                track = "^跑步 · " + ("原始运动记录" if kind == "running_day" else "距离")
                expected = {original["run"]["record_id"]}
            query.fill(search)
            query.press("Enter")
            page.get_by_role("button", name=re.compile(track)).click()
            markers = page.locator("[data-hz-report-record-ref]")
            expect(markers).to_have_count(len(expected), timeout=30000)
            refs = markers.evaluate_all("rows => rows.map(row => row.dataset.hzReportRecordRef)")
            assert set(refs) == expected
            if kind != "training_day":
                expect(page.get_by_text(re.compile(r"距离 5,000\.00 m"))).to_be_visible()
            with page.expect_download() as download:
                page.get_by_role("button", name="下载这份复盘", exact=True).click()
            sha = hashlib.sha256(download.value.path().read_bytes()).hexdigest()
            assert sha == report["markdown_sha256"]
            results[kind] = {**report, "visible_record_refs": refs, "download_sha256": sha}
            page.close()
        browser.close()
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("seed", "check", "browser"))
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    database, knowledge = workspace / ".local/healthzip.sqlite3", workspace / ".local/knowledge"
    original = workspace / "baseline-reports.json"
    if args.mode == "seed":
        output = seed(workspace, database, knowledge)
        original.write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return
    baseline = json.loads(original.read_text(encoding="utf-8"))
    if args.mode == "check":
        output = check(database, knowledge, baseline)
        target = "reopened-reports.json"
    else:
        output = check_browser(Path(__file__).resolve().parents[2], workspace, baseline)
        target = "legacy-browser.json"
    (workspace / target).write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
