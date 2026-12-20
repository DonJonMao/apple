"""Replay the Phase 4 follow-up findings at fixed cutoffs in the real app."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from phase4_audit_browser import BENCH, ZONE, choose, clock, lines, main_text, settled, value_card
from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import isolated_app

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.calendar_facts import read_report_day
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_catalog import trajectory_page
from tests.synthetic_arrival import fixture_sql

SOURCE = "合成跨日跑表"
BODY_SOURCE = "合成静息心率来源"
CUTOFF = "2026-11-12T20:00:00+08:00"
EMPTY = "这份报告没有可展开的冻结轨迹。"


def workout(repo, batch, activity, start, end, visible, distance, source):
    identifier, inserted = repo.insert_workout(batch, {
        "fingerprint": f"synthetic-reaudit-{start}",
        "activity_type": f"HKWorkoutActivityType{activity}", "start_utc": start, "end_utc": end,
        "local_date": start[:10], "duration_seconds": 1800, "distance_value": distance, "distance_unit": "m",
        "source_name": source, "source_version": "1", "device": "合成设备",
        "metadata_json": '{"HKIndoorWorkout":"0"}',
    })
    assert inserted
    fixture_sql(repo.conn, "UPDATE source_revision SET available_at=? WHERE table_name='workout' AND record_id=?",
                      (visible, identifier))
    return f"workout:{identifier}"


def target(domain, day, *, revision=1):
    return {"outcome_selection": {"domain_id": domain, "target_source": "user_explicit",
                                  "effective_from": f"{day}T08:00:00+08:00", "revision": revision}}


def fixture(workspace):
    knowledge = workspace / ".local/knowledge"
    database = workspace / ".local/healthzip.sqlite3"
    reports = {}
    with closing(Repository(database)) as repo:
        batch = repo.create_batch(file_sha256="synthetic-phase4-follow-up", file_name="synthetic.xml",
                                  file_size=0, xml_member_path="export.xml")
        cross = workout(repo, batch, "Running", "2026-11-03T23:50:00+08:00", "2026-11-04T00:20:00+08:00",
                        "2026-11-04T09:00:00+08:00", 5000, SOURCE)
        bike = workout(repo, batch, "Cycling", "2026-11-05T07:00:00+08:00", "2026-11-05T07:30:00+08:00",
                        "2026-11-05T09:00:00+08:00", 12000, "合成骑行来源")
        walk = workout(repo, batch, "Walking", "2026-11-06T07:00:00+08:00", "2026-11-06T07:30:00+08:00",
                        "2026-11-06T09:00:00+08:00", 3000, "合成步行来源")
        workout(repo, batch, "Running", "2026-11-09T07:00:00+08:00", "2026-11-09T07:30:00+08:00",
                "2026-11-09T09:00:00+08:00", 5000, "合成同日跑步来源")
        workout(repo, batch, "Running", "2026-11-11T23:50:00+08:00", "2026-11-12T00:20:00+08:00",
                "2026-11-11T23:55:00+08:00", 5000, "合成尚未结束跑步来源")
        observed = "2026-11-08T08:00:00+08:00"
        assert repo.insert_sample(batch, {"fingerprint": "synthetic-reaudit-rhr",
            "raw_type": "HKQuantityTypeIdentifierRestingHeartRate", "canonical_type": "resting_heart_rate_bpm",
            "raw_value": "58", "raw_unit": "count/min", "normalized_value": 58, "normalized_unit": "bpm",
            "unit_status": "canonical", "start_utc": observed, "end_utc": observed, "created_at": observed,
            "local_date": observed[:10], "source_name": BODY_SOURCE, "device": "合成手表"})
        health_pk = repo.one("SELECT id FROM health_sample WHERE fingerprint='synthetic-reaudit-rhr'")[0]
        fixture_sql(repo.conn, "UPDATE source_revision SET available_at=? WHERE table_name='health_sample' AND record_id=?",
                          (observed, health_pk))
        repo.conn.commit()

        service = TrainingService(repo)
        day = "2026-11-10"
        with clock(f"{day}T09:00:00+08:00"):
            explicit = service.start_session("合成明确目标场", started_at=f"{day}T09:00:00+08:00")
            instance = service.add_exercise(explicit["id"], BENCH, {}, targets=target("maximal_strength", day))
            specified = service.add_set(instance["id"], {"completion_state": "completed", "reps": 5,
                "load_value": 40, "load_unit": "kg", "ended_at": f"{day}T09:02:00+08:00"})
        with clock(f"{day}T11:00:00+08:00"):
            plain = service.start_session("合成未指定目标场", started_at=f"{day}T11:00:00+08:00")
            unplanned = service.add_exercise(plain["id"], BENCH, {})
            unspecified = service.add_set(unplanned["id"], {"completion_state": "completed", "reps": 7,
                "load_value": 30, "load_unit": "kg", "ended_at": f"{day}T11:02:00+08:00"})
        scenarios = [
            ("cross_start", "2026-11-03", "2026-11-07T20:00:00+08:00"),
            ("cross_end", "2026-11-04", "2026-11-07T20:00:00+08:00"),
            ("late_import", "2026-11-03", "2026-11-04T06:00:00+08:00"),
            ("unfinished", "2026-11-11", "2026-11-12T00:10:00+08:00"),
            ("bike", "2026-11-05", CUTOFF), ("walk", "2026-11-06", CUTOFF),
            ("empty", "2026-11-07", CUTOFF), ("body", "2026-11-08", CUTOFF), ("run", "2026-11-09", CUTOFF),
            ("goal_only", day, f"{day}T10:00:00+08:00"), ("goal_mixed", day, CUTOFF),
        ]
        for key, date, cutoff in scenarios:
            analysis = {"cutoff_time": cutoff, "timezone": str(ZONE)}
            report = create_report(repo, analysis, period="day", report_date=date, knowledge_root=knowledge)
            detail = read_report_day(repo, report, date)
            reports[key] = {"id": report["report_id"], "date": date, "cutoff": cutoff,
                            "activities": [row["record_id"] for row in detail["activities"]]}
            if key == "body":
                observation, = detail["body"]["records"]
                reports[key].update(sample=str(observation["id"]), revision=observation["source_revision_id"])
        week = create_report(repo, {"cutoff_time": "2026-11-07T20:00:00+08:00", "timezone": str(ZONE)},
                             period="week", display_count=2, knowledge_root=knowledge)
        reports["week"] = {"id": week["report_id"]}
    return {"database": database, "reports": reports, "workouts": {"cross_start": cross, "bike": bike, "walk": walk},
            "instance": instance, "known": specified["set_uuid"], "unknown": unspecified["set_uuid"],
            "health_pk": health_pk}


def open_report(page, base, report):
    query = urlencode({"workspace": "review", "report": report["id"]})
    page.goto(f"{base}/?{query}")
    expect(page.locator(f'[data-hz-report-id="{report["id"]}"]')).to_have_count(1, timeout=30000)


def download(page, database, identity):
    with page.expect_download() as received:
        page.get_by_role("button", name="下载这份复盘", exact=True).click()
    raw = received.value.path().read_bytes()
    with closing(Repository(database)) as repo:
        assert raw == load_report(repo, identity)["markdown"].encode()
    return raw.decode(), hashlib.sha256(raw).hexdigest()


def activity_report(page, base, data, key, label, baseline):
    report = data["reports"][key]
    open_report(page, base, report)
    visible = main_text(page)
    body, digest = download(page, data["database"], report["id"])
    expected = bool(label) and not (baseline and key in {"cross_start", "bike", "walk"})
    count = "有氧运动 1 次" if baseline else "运动记录 1 次"
    if expected:
        assert len(report["activities"]) == 1
        for text in (visible, body):
            assert label in text and count in text and "当天没有可见训练记录" not in text, text
    else:
        assert report["activities"] == [] and count not in visible and count not in body
        assert "该日没有可见的训练记录。" in visible and "当天没有可见训练记录。" in body
    result = {**report, "markdown_sha256": digest, "view": lines(visible, r"没有可见的训练记录|运动.*次|分钟"),
              "download": lines(body, r"没有可见训练记录|运动.*次|分钟")}
    if expected and key in data["workouts"]:
        activity, _, _ = label.split(" · ")
        identity = data["workouts"][key]
        assert report["activities"] == [identity]
        choose(page, "完整轨迹", name="报告阅读")
        page.get_by_role("button", name=f"{activity} · 原始运动记录", exact=True).click()
        kilometres = {"跑步": "5,000", "步行": "3,000", "骑行": "12,000"}[activity]
        card = value_card(page, f"距离 {kilometres}.00 m · 时长 1,800.0 s", exact=False)
        expect(card.locator("[data-hz-report-record-ref]")).to_have_attribute("data-hz-report-record-ref", identity)
        raw = card.inner_text()
        assert report["date"] in raw
        if activity in {"步行", "骑行"}:
            assert not re.search(r"配速 [0-9]|速度 [0-9]", raw), raw
        result["raw"] = raw
    elif key == "empty":
        choose(page, "完整轨迹", name="报告阅读")
        expect(page.get_by_text(EMPTY, exact=True)).to_be_visible()
    return result


def check_week(page, base, data):
    report = data["reports"]["week"]
    open_report(page, base, report)
    choose(page, "完整轨迹", name="报告阅读")
    box = page.get_by_role("textbox", name="搜索动作或身体指标")
    box.fill(SOURCE)
    box.press("Enter")
    result = {}
    for metric, value in (("距离", "5,000.00 m"), ("时长", "1,800.0 s")):
        button = re.compile(f"^跑步 · {metric} · {SOURCE}")
        page.get_by_role("button", name=button).click()
        card = value_card(page, f"{metric} {value}")
        expect(card.locator("[data-hz-report-record-ref]")).to_have_attribute(
            "data-hz-report-record-ref", data["workouts"]["cross_start"])
        expect(card.get_by_text("2026-11-03", exact=True)).to_be_visible()
        expect(card.get_by_text(SOURCE, exact=False)).to_be_visible()
        result[metric] = card.inner_text()
    return {"id": report["id"], "record": data["workouts"]["cross_start"], "cards": result}


def open_goal_dropdown(page):
    # A rerun briefly mounts the dropdown before its scroll position settles.
    settled(page)
    select = page.get_by_test_id("stSelectbox").filter(has=page.get_by_text("训练结局", exact=True))
    select.scroll_into_view_if_needed()
    select.get_by_role("button", name="Open", exact=True).click()
    popup = page.get_by_role("listbox", name="训练结局")
    expect(popup).to_be_visible()
    return popup


def drill_goal(page, label, name, expected):
    option = open_goal_dropdown(page).get_by_role("option", name=label, exact=True)
    expect(option).to_be_visible()
    option.click()
    expect(page.get_by_role("combobox", name="训练结局")).to_have_value(label)
    expect(page.get_by_text("符合条件的冻结轨迹 1 条", exact=True)).to_be_visible()
    page.get_by_role("button", name=re.compile(name)).click()
    values = re.compile("实际 40 kg × 5 次" if label == "最大力量" else "实际 30 kg × 7 次")
    card = value_card(page, values, exact=False)
    expect(card.locator("[data-hz-report-record-ref]")).to_have_attribute("data-hz-report-record-ref", expected)
    expect(card.get_by_role("link", name="打开这条原记录的冻结链接", exact=True)).to_be_visible()
    return {"filter": label, "record": expected, "card": card.inner_text()}


def check_goals(page, base, data, baseline, *, mixed=False):
    report = data["reports"]["goal_mixed" if mixed else "goal_only"]
    open_report(page, base, report)
    expect(page.get_by_text("最大力量", exact=False).first).to_be_visible()
    body, digest = download(page, data["database"], report["id"])
    assert "最大力量" in body
    report = {**report, "markdown_sha256": digest}
    settled(page)
    choose(page, "完整轨迹", name="报告阅读")
    if baseline:
        popup = open_goal_dropdown(page)
        expect(popup.get_by_role("option", name="未指定", exact=True)).to_be_visible()
        expect(popup.get_by_role("option", name="最大力量", exact=True)).to_have_count(0)
        return {**report, "options": popup.get_by_role("option").all_inner_texts()}
    known = drill_goal(page, "最大力量", "合成明确目标场", data["known"])
    if not mixed:
        with closing(Repository(data["database"])) as repo:
            assert trajectory_page(repo, report["id"], outcome_domain="unspecified")["total"] == 0
        return {**report, "scoped": known, "unspecified_total": 0}
    page.get_by_role("button", name="返回轨迹列表", exact=True).click()
    expect(page.locator("[data-hz-report-series-id]")).to_have_count(0)
    unknown = drill_goal(page, "未指定", "合成未指定目标场", data["unknown"])
    page.get_by_role("button", name="返回轨迹列表", exact=True).click()
    expect(page.locator("[data-hz-report-series-id]")).to_have_count(0)
    assert drill_goal(page, "最大力量", "合成明确目标场", data["known"]) == known
    return {**report, "scoped": known, "unspecified": unknown, "returned_and_refiltered": 2}


def check_body(page, base, data, baseline):
    report = data["reports"]["body"]
    open_report(page, base, report)
    reading = f"日静息心率 · 58.0 bpm · {report['date']} 08:00"
    expect(page.get_by_text(reading, exact=True)).to_be_visible()
    body, digest = download(page, data["database"], report["id"])
    assert "共有 1 条日期内已知记录，涉及日静息心率。" in body
    report = {**report, "markdown_sha256": digest}
    settled(page)
    choose(page, "完整轨迹", name="报告阅读")
    if baseline:
        expect(page.get_by_text(EMPTY, exact=True)).to_be_visible()
        return {**report, "overview": reading, "trajectory": EMPTY}
    trail = re.compile(r"^日静息心率")
    page.get_by_role("button", name="清除轨迹筛选", exact=True).click()
    found = []
    for search in ("", "日静息心率"):
        if search:
            page.get_by_role("button", name="返回轨迹列表", exact=True).click()
            expect(page.locator("[data-hz-report-series-id]")).to_have_count(0)
            settled(page)
            query = page.get_by_role("textbox", name="搜索动作或身体指标")
            query.fill("没有这项合成记录")
            query.press("Enter")
            expect(page.get_by_text("没有符合这些条件的轨迹。", exact=True)).to_be_visible()
            settled(page)
            query = page.get_by_role("textbox", name="搜索动作或身体指标")
            query.fill(search)
            query.press("Enter")
            expect(page.get_by_role("button", name=trail)).to_be_visible()
        page.get_by_role("button", name=trail).click()
        card = value_card(page, reading)
        marker = card.locator("[data-hz-report-record-ref]")
        expect(marker).to_have_attribute("data-hz-report-record-ref", report["sample"])
        expect(marker).to_have_attribute("data-hz-report-record-revision", str(report["revision"]))
        expect(card.get_by_text(BODY_SOURCE, exact=False)).to_be_visible()
        expect(card.get_by_role("link", name="打开这条原记录的冻结链接", exact=True)).to_be_visible()
        found.append({"query": search, "reading": card.inner_text()})
    return {**report, "records": found}


def live_changes(data):
    with closing(Repository(data["database"])) as repo:
        service = TrainingService(repo)
        instance = data["instance"]
        with clock("2026-11-13T09:00:00+08:00"):
            replacement = service.replace_exercise(instance["id"], BENCH, {}, reason="新的训练目标",
                targets=target("hypertrophy", "2026-11-13", revision=2), base_revision=instance["revision"])
        assert replacement["planned"]["outcome_selection"]["domain_id"] == "hypertrophy"
        repo.conn.execute("UPDATE health_sample SET normalized_value=63, raw_value='63' WHERE id=?", (data["health_pk"],))
        repo.conn.commit()


def run_count(database):
    with closing(Repository(database)) as repo:
        return repo.one("SELECT count(*) FROM analysis_run")[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="synthetic-phase4-reaudit-") as folder:
        workspace = Path(folder)
        data = fixture(workspace)
        count = run_count(data["database"])
        with isolated_app(args.app_root.resolve(), workspace) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            results = {}
            for width in (1440, 390):
                with browser.new_context(viewport={"width": width, "height": 844}) as context:
                    context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
                    page = context.new_page()
                    try:
                        activities = dict(cross_start="跑步 · 30 分钟 · 5 公里", cross_end="", late_import="",
                                          unfinished="", bike="骑行 · 30 分钟 · 12 公里",
                                          walk="步行 · 30 分钟 · 3 公里", empty="", run="跑步 · 30 分钟 · 5 公里")
                        result = {key: activity_report(page, base, data, key, label, args.baseline)
                                  for key, label in activities.items()}
                        result["week"] = check_week(page, base, data)
                        result["goal_only"] = check_goals(page, base, data, args.baseline)
                        if not args.baseline:
                            result["goal_mixed"] = check_goals(page, base, data, False, mixed=True)
                        result["body"] = check_body(page, base, data, args.baseline)
                    except Exception:
                        (output / f"failure-{width}.txt").write_text(main_text(page), encoding="utf-8")
                        page.screenshot(path=output / f"failure-{width}.png")
                        raise
                    results[str(width)] = result
            if not args.baseline:
                live_changes(data)
                for width in (1440, 390):
                    with browser.new_context(viewport={"width": width, "height": 844}) as context:
                        page = context.new_page()
                        result = results[str(width)]
                        reopened_goals = check_goals(page, base, data, False, mixed=True)
                        reopened_body = check_body(page, base, data, False)
                        assert result["goal_mixed"] == reopened_goals, (result["goal_mixed"], reopened_goals)
                        assert result["body"] == reopened_body, (result["body"], reopened_body)
                        result["unchanged_after_live_changes"] = True
            assert run_count(data["database"]) == count
            payload = {"entrypoint": "app.py", "browser": browser.version, "synthetic_only": True,
                       "baseline": args.baseline, "read_created_runs": 0, "results": results}
            (output / "browser-results.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                                                         encoding="utf-8")
            browser.close()


if __name__ == "__main__":
    main()
