"""Seed reports with 2b411d2, then reopen that synthetic database with the reaudit fix."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from contextlib import closing
from pathlib import Path
from urllib.parse import urlencode

from phase4_legacy_report_check import receipt

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.calendar_facts import read_report_day
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_catalog import trajectory_detail, trajectory_page
from tests.integration.test_multi_period_boundaries import clock, revision
from tests.product_refresh_fixture import CONDITION, EXERCISE
from tests.synthetic_arrival import fixture_sql

CUTOFF = "2026-11-07T20:00:00+08:00"
LATER = "2026-11-09T20:00:00+08:00"
ZONE = "Asia/Shanghai"
RUN_DAY, GOAL_DAY, BODY_DAY = "2026-11-03", "2026-11-05", "2026-11-06"


def declared(domain, at, revision_no):
    return {"outcome_selection": {"domain_id": domain, "target_source": "user_explicit",
                                  "effective_from": at, "revision": revision_no}}


def make_report(repo, knowledge, day=None, *, cutoff=CUTOFF):
    return create_report(repo, {"timezone": ZONE, "cutoff_time": cutoff},
        period="day" if day else "week", report_date=day, knowledge_root=knowledge)


def report_receipt(repo, report):
    days = report["calendar_facts"].get("days") or {}
    return {**receipt(repo, report), "day_ref": days.get(report.get("report_date")),
            "directory_ref": report.get("trajectory_directory_ref")}


def seed(repo, knowledge):
    start = f"{GOAL_DAY}T10:00:00+08:00"
    end = f"{GOAL_DAY}T10:05:00+08:00"
    with clock(start):
        service = TrainingService(repo)
        service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        template = service.create_template("合成力量目标", [{"exercise_id": EXERCISE, "condition": CONDITION}],
                                           template_goals=declared("maximal_strength", start, 1))
        session = service.start_session("合成旧版目标场次", template_id=template["id"])
        action, = service.get_session(session["id"])["exercises"]
    with clock(end):
        group = service.add_set(action["id"], {"completion_state": "completed", "load_value": 60,
            "load_unit": "kg", "reps": 8, "started_at": start, "ended_at": end})
        service.end_session(session["id"], ended_at=end)
    body_at = f"{BODY_DAY}T07:00:00+08:00"
    revision(repo, 58, "resting_heart_rate_bpm", 58, body_at, source="合成复审手表")
    batch = repo.create_batch(file_sha256="synthetic-phase4-reaudit", file_name="synthetic.xml",
                              file_size=0, xml_member_path="")
    workout_id, inserted = repo.insert_workout(batch, {"fingerprint": "reaudit-midnight", "distance_value": 5000,
        "distance_unit": "m", "activity_type": "HKWorkoutActivityTypeRunning", "duration_seconds": 1800,
        "start_utc": f"{RUN_DAY}T23:50:00+08:00", "end_utc": "2026-11-04T00:20:00+08:00",
        "source_name": "合成复审跑表", "device": "Synthetic device", "metadata_json": '{"HKIndoorWorkout":"0"}'})
    assert inserted
    fixture_sql(repo.conn, "UPDATE source_revision SET available_at=? WHERE table_name='workout' AND record_id=?",
                      ("2026-11-04T09:00:00+08:00", workout_id))
    repo.conn.commit()

    reports = {"running": make_report(repo, knowledge, RUN_DAY), "goal": make_report(repo, knowledge, GOAL_DAY),
               "body": make_report(repo, knowledge, BODY_DAY), "week": make_report(repo, knowledge)}
    run, goal, body = [reports[name] for name in ("running", "goal", "body")]
    selected = read_report_day(repo, goal, GOAL_DAY)["sessions"][0]["actions"][0]["goals"]
    assert selected["outcome_selection"]["domain_id"] == "maximal_strength"
    record, = read_report_day(repo, body, BODY_DAY)["body"]["records"]
    assert record["normalized_value"] == 58 and record["id"] == "health_sample:58"
    strength, = trajectory_page(repo, goal["report_id"])["items"]
    assert trajectory_page(repo, goal["report_id"], outcome_domain="maximal_strength")["total"] == 0
    assert trajectory_page(repo, body["report_id"])["total"] == 0
    assert not read_report_day(repo, run, RUN_DAY)["activities"]
    assert "当天没有可见训练记录" in run["markdown"]
    week_workout, = read_report_day(repo, reports["week"], RUN_DAY)["activities"]
    assert week_workout["record_id"] == f"workout:{workout_id}"
    return {"reports": {name: report_receipt(repo, report) for name, report in reports.items()},
            "template_id": template["id"], "group_ref": group["set_uuid"], "goal": selected,
            "strength_series": strength["series_id"], "body_observation": record,
            "workout": week_workout, "missing_daily_activity": True}


def reopened(repo, knowledge, before):
    current_goal_at = "2026-11-08T09:00:00+08:00"
    with clock(current_goal_at):
        service = TrainingService(repo)
        template = service.get_template(before["template_id"])
        edited = service.update_template(template["id"], template["name"], template["items"],
            base_revision=template["revision"], template_goals=declared("hypertrophy", current_goal_at, 2))
    revision(repo, 58, "resting_heart_rate_bpm", 62, f"{BODY_DAY}T07:00:00+08:00",
             source="合成复审手表", available=current_goal_at)
    repo.conn.commit()
    assert edited["template_goals"]["outcome_selection"]["domain_id"] == "hypertrophy"

    run_count = repo.one("SELECT count(*) FROM analysis_run")[0]
    object_count = repo.one("SELECT count(*) FROM report_content_object")[0]
    reports = {name: load_report(repo, value["report_id"]) for name, value in before["reports"].items()}
    for name, report in reports.items():
        assert report_receipt(repo, report) == before["reports"][name]

    goal, body = (reports[name]["report_id"] for name in ("goal", "body"))
    track, = trajectory_page(repo, goal, outcome_domain="maximal_strength")["items"]
    assert track["series_id"] == before["strength_series"]
    group, = trajectory_detail(repo, goal, track["series_id"], record_ref=before["group_ref"])["items"]
    assert group["row"]["set_uuid"] == before["group_ref"]
    assert all(trajectory_page(repo, goal, outcome_domain=domain)["total"] == 0
               for domain in ("unspecified", "hypertrophy"))

    track, = trajectory_page(repo, body, kind="body", query="静息心率")["items"]
    sample, = trajectory_detail(repo, body, track["series_id"], record_ref="health_sample:58")["items"]
    assert sample["row"] == before["body_observation"] and sample["date"] == BODY_DAY
    assert not read_report_day(repo, reports["running"], RUN_DAY)["activities"]
    assert trajectory_page(repo, reports["running"]["report_id"], kind="activity")["total"] == 0
    assert repo.one("SELECT count(*) FROM report_content_object")[0] == object_count
    assert repo.one("SELECT count(*) FROM analysis_run")[0] == run_count

    new_run = make_report(repo, knowledge, RUN_DAY, cutoff=LATER)
    workout, = read_report_day(repo, new_run, RUN_DAY)["activities"]
    assert workout["record_id"] == before["workout"]["record_id"] and workout["distance_m"] == 5000
    new_body = make_report(repo, knowledge, BODY_DAY, cutoff=LATER)
    changed, = read_report_day(repo, new_body, BODY_DAY)["body"]["records"]
    assert changed["normalized_value"] == 62 and changed["source_revision_id"] != sample["row"]["source_revision_id"]
    for name, report in (("running", new_run), ("body", new_body)):
        assert report["report_id"] != before["reports"][name]["report_id"]
        assert report["analysis_run_id"] != before["reports"][name]["run_id"]
    return {"unchanged_reports": before["reports"], "read_created_runs": 0, "read_created_objects": 0,
            "old_filter_member": group["record_ref"], "latest_template_outcome": "hypertrophy",
            "body_original": sample["row"], "reanalysis": {"running": report_receipt(repo, new_run),
                "body": report_receipt(repo, new_body), "workout_ref": workout["record_id"], "body_revision": changed}}


def browser_check(database, workspace, before):
    from phase4_audit_browser import record_card
    from phase4_report_browser import choose
    from playwright.sync_api import expect, sync_playwright
    from strength_workbench_browser_check import isolated_app

    def saved_counts():
        with closing(Repository(database)) as repo:
            return (repo.one("SELECT count(*) FROM analysis_run")[0],
                    repo.one("SELECT count(*) FROM report_content_object")[0])

    counts = saved_counts()
    root = Path(__file__).resolve().parents[2]
    reads = {}
    with isolated_app(root, workspace) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(args=["--no-sandbox"])
        with browser.new_context(viewport={"width": 1440, "height": 900}) as context:
            for name, original in before["reports"].items():
                page = context.new_page()
                query = urlencode({"workspace": "review", "report": original["report_id"]})
                page.goto(f"{base}/?{query}")
                if name == "body":
                    expect(page.get_by_text(re.compile(r"日静息心率 · 58\.0 bpm"))).to_be_visible(timeout=30000)
                    choose(page, "完整轨迹", name="报告阅读")
                    page.get_by_role("button", name=re.compile("静息心率")).click()
                    marker = page.locator('[data-hz-report-record-ref="health_sample:58"]')
                    expect(marker).to_have_attribute("data-hz-report-record-revision",
                        str(before["body_observation"]["source_revision_id"]))
                    card = record_card(marker)
                    expect(card.get_by_text(re.compile(r"日静息心率 · 58\.0 bpm"))).to_be_visible()
                    expect(card.get_by_text(re.compile("合成复审手表"))).to_be_visible()
                    expect(card.get_by_text(re.compile(r"62\.0 bpm"))).to_have_count(0)
                with page.expect_download() as download:
                    page.get_by_role("button", name="下载这份复盘", exact=True).click()
                digest = hashlib.sha256(download.value.path().read_bytes()).hexdigest()
                assert digest == original["markdown_sha256"]
                reads[name] = {"report_id": original["report_id"], "download_sha256": digest}
                if name == "body":
                    reads[name]["body_original"] = card.inner_text().splitlines()
                page.close()
        browser.close()
    assert saved_counts() == counts
    return reads


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("seed", "check", "browser"))
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    database, knowledge = workspace / ".local/healthzip.sqlite3", workspace / ".local/knowledge"
    original = workspace / "legacy-seed.json"
    if args.mode == "seed" and database.exists():
        raise ValueError("Use a new synthetic workspace for the baseline reports")
    if args.mode == "browser":
        output = browser_check(database, workspace, json.loads(original.read_text(encoding="utf-8")))
        target = workspace / "legacy-browser.json"
    else:
        with closing(Repository(database)) as repo:
            if args.mode == "seed":
                output, target = seed(repo, knowledge), original
            else:
                output = reopened(repo, knowledge, json.loads(original.read_text(encoding="utf-8")))
                target = workspace / "legacy-reopened.json"
    target.write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
