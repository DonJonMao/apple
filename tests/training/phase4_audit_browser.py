"""Compare the five Phase 4 audit paths in the real Streamlit app with Chromium."""
from __future__ import annotations

import argparse
import json
import re
from contextlib import ExitStack, closing
from datetime import datetime, time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import pytest
from phase4_report_browser import BENCH, choose, clock, generate_report, open_reports
from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import isolated_app

from healthzip import advice
from healthzip.db.repository import Repository
from healthzip.knowledge import KnowledgeWorkbench, store
from healthzip.training import current, session_review
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from tests.integration.test_daily_training_page import ordinary_setup

ZONE = ZoneInfo("Asia/Shanghai")
RULE = "TC-progression-load-repetition-options"
CANDIDATES = "查看当时的回顾"
DOWNLOAD = "下载身体与力量联合报告"
RUN_SOURCE = "合成户外跑步来源"


def fixture(folder):
    now = datetime.now(ZONE)
    training_day = now.date() - timedelta(days=1)
    running_day = now.date()

    def at(hour, minute):
        return datetime.combine(training_day, time(hour, minute), ZONE).isoformat()

    class SetupClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(at(8, 40)).astimezone(tz)

    knowledge = folder / ".local/knowledge"
    with pytest.MonkeyPatch.context() as monkeypatch, clock(at(8, 40)), \
         patch.object(store, "now", lambda: at(8, 40)), patch.object(current, "datetime", SetupClock), \
         patch.object(advice, "datetime", SetupClock):
        repo, service, instance, *_ = ordinary_setup(folder, monkeypatch)
        advice.save_profile(repo, {"training_goal": "strength"})
        warm = service.start_session("合成仅热身场")
        timed = service.start_session("合成晚补录场")
        bar = service.create_equipment("合成历史器械", "barbell")
        new_bar = service.create_equipment("合成更换器械", "barbell")
        action = service.create_exercise("合成器械差异动作", "repetitions", "barbell", "external_total_kg",
                                         exercise_id="custom.synthetic-audit-mismatch")
        condition = instance["condition"]
        current_action = service.add_exercise(instance["session_id"], action["exercise_id"],
                                              {**condition, "equipment_instance_id": new_bar["id"]})
        warm_bench = service.add_exercise(warm["id"], BENCH, condition)
        timed_bench = service.add_exercise(timed["id"], BENCH, condition)
    with closing(repo):
        old = datetime.fromisoformat(at(8, 0)) - timedelta(days=2)
        # Backfill the older action before issuing the review, retaining its actual time.
        with clock(at(8, 45)):
            history = service.start_session("合成器械历史场", started_at=old.isoformat())
            previous = service.add_exercise(history["id"], action["exercise_id"],
                                            {**condition, "equipment_instance_id": bar["id"]})
            historical = service.add_set(previous["id"], {"completion_state": "completed",
                "load_value": 30, "load_unit": "kg", "reps": 5, "ended_at": (old + timedelta(minutes=3)).isoformat()})
            service.end_session(history["id"], ended_at=(old + timedelta(minutes=10)).isoformat())
            warmup = service.add_set(warm_bench["id"], {"set_type": "warmup", "completion_state": "completed",
                "load_value": 25, "load_unit": "kg", "reps": 5, "ended_at": at(8, 44), "pain_flag": False,
                "quality_status": "acceptable", "stop_reason": "plan_target"})

        def issue(sid, at_time, name, *, refresh=False):
            with clock(at_time):
                request = session_review.capture_request(repo, sid, request_id=name, refresh=refresh,
                                                         knowledge_root=knowledge)
                result = session_review.issue_review(repo, request)
                assert result["status"] == "ready", result
                return result["review"]

        sid = instance["session_id"]
        v1 = issue(sid, at(9, 0), "audit-v1")
        v2 = issue(sid, at(9, 30), "audit-v2", refresh=True)
        warm_review = issue(warm["id"], at(9, 35), "audit-warm")
        mismatched = next(item for item in v1["actions"] if item["instance_id"] == current_action["id"])
        assert mismatched["history"]["status"] == "history_not_comparable", mismatched
        bench_review = next(item for item in v1["actions"] if item["instance_id"] == instance["id"])
        options = [{"group": group_index, "option": option_index, "load": option["load"], "reps": option["reps"],
                    "reason": (option.get("basis") or {}).get("repetitions_origin")}
                   for group_index, group in enumerate(bench_review["groups"], 1)
                   for option_index, option in enumerate(group["options"], 1) if option["load"] is not None]
        assert len(options) == 3 and {(v["load"], v["reps"]) for v in options} >= {(55, 8), (60, 8)}, options
        assert session_review.review_reading_status(v1) == "permitted"
        with clock(at(10, 0)):
            target = instance["sets"][0]
            first = service.edit_set(target["set_uuid"], {"completion_state": "completed",
                "reps": 7, "load_value": 62.5, "load_unit": "kg", "rir": 2,
                "started_at": at(9, 20), "ended_at": at(9, 21), "pain_flag": False,
                "quality_status": "acceptable", "stop_reason": "plan_target"}, base_revision=target["revision"])
            extras = [service.add_set(instance["id"], {"reps": 8, "load_value": 60, "load_unit": "kg", "rir": 2,
                       "completion_state": "completed", "ended_at": at(9, 22)}) for _ in range(22)]
            service.end_session(sid, ended_at=at(9, 25))
            service.end_session(warm["id"], ended_at=at(9, 20))
        with clock(at(17, 30)):
            timed_first = service.add_set(timed_bench["id"], {"completion_state": "completed",
                "reps": 6, "load_value": 45, "load_unit": "kg", "started_at": at(17, 0), "ended_at": at(17, 1)})
            service.add_set(timed_bench["id"], {"completion_state": "completed",
                "reps": 5, "load_value": 47.5, "load_unit": "kg", "started_at": at(17, 2), "ended_at": at(17, 4)})
            service.end_session(timed["id"], ended_at=at(17, 5))
        assert session_review.review_state(repo, sid, knowledge_root=knowledge)["review"]["review_id"] == v1["review_id"]
        assert session_review.review_state(repo, warm["id"], knowledge_root=knowledge)["status"] == "locked_without_review"

        stop = now - timedelta(seconds=5)
        # Keep the start in the current local calendar week even just after midnight.
        start = max(stop - timedelta(minutes=30), datetime.combine(running_day, time(), ZONE))
        batch = repo.create_batch(file_sha256="synthetic-browser-audit-workout", file_name="synthetic.xml",
                                  file_size=0, xml_member_path="export.xml")
        workout_id, inserted = repo.insert_workout(batch, {"fingerprint": "synthetic-browser-audit-run",
            "activity_type": "HKWorkoutActivityTypeRunning", "start_utc": start.isoformat(), "end_utc": stop.isoformat(),
            "local_date": stop.date().isoformat(), "duration_seconds": 1800, "distance_value": 5000,
            "distance_unit": "m", "source_name": RUN_SOURCE, "source_version": "1", "device": "Synthetic Watch",
            "metadata_json": json.dumps({"HKIndoorWorkout": "0"})})
        assert inserted
        repo.conn.commit()
    database = folder / ".local/healthzip.sqlite3"
    repo.path.rename(database)
    return {"database": database, "day": training_day.isoformat(), "running_day": running_day.isoformat(),
            "workout_id": f"workout:{workout_id}", "warm": str(warm["id"]), "warmup": warmup["set_uuid"],
            "timed": str(timed["id"]), "timed_first": timed_first["set_uuid"], "sid": str(sid),
            "v1": v1["review_id"], "v2": v2["review_id"], "warm_review": warm_review["review_id"],
            "history": historical["set_uuid"], "history_date": old.date().isoformat(), "options": options,
            "working": [row["set_uuid"] for row in [first, *extras]], "revision": first["revision"]}


def select_day(page, day):
    choose(page, "训练日", name="复盘内容")
    widget = page.get_by_test_id("stDateInput").filter(has_text="选择训练日期")
    expect(widget).to_be_visible()
    date_input = widget.locator("input")
    selected = date_input.input_value().replace("/", "-")
    if selected != day:
        calendar = widget.get_by_test_id("stDateInputCalendarButton")
        if calendar.count():
            calendar.click()
            dialog = page.get_by_role("dialog")
            when = datetime.fromisoformat(day)
            if selected[:7] != day[:7]:
                dialog.get_by_role("button", name="Previous month", exact=True).click()
            label = f"{when:%A, %B} {when.day}, {when:%Y}"
            dialog.get_by_role("button", name=label, exact=True).click()
        else:
            date_input.fill(day.replace("-", "/"))
            date_input.press("Enter")
    return generate_report(page, "生成这一天的复盘", "day")


def download(page, database, identity):
    with page.expect_download() as received:
        page.get_by_role("button", name=DOWNLOAD, exact=True).click()
    body = received.value.path().read_bytes()
    with closing(Repository(database)) as repo:
        assert load_report(repo, identity)["markdown"].encode("utf-8") == body
    return body.decode("utf-8")


def settled(page):
    expect(page.get_by_test_id("stApp")).to_have_attribute("data-test-script-state", "notRunning", timeout=30000)


def main_text(page):
    settled(page)
    return page.get_by_test_id("stMain").inner_text()


def lines(text, pattern):
    return [line.strip() for line in text.splitlines() if re.search(pattern, line)]


def frozen_location(page, label="打开这份冻结报告的链接"):
    return urljoin(page.url, page.get_by_role("link", name=label, exact=True).get_attribute("href"))


def session_card(page, sid):
    marker = page.locator(f'[data-hz-day-session="{sid}"]')
    return record_card(marker)


def record_card(marker):
    expect(marker).to_have_count(1)
    return marker.locator("xpath=ancestor::*[@data-testid='stVerticalBlock'][1]")


def item_text(page, identity):
    marker = page.locator(f'[data-hz-report-record-ref="{identity}"]')
    return record_card(marker).inner_text()


def value_card(page, reading, *, exact=True):
    value = page.get_by_text(reading, exact=exact)
    rows = page.locator("[data-hz-report-record-ref]")
    card = page.get_by_test_id("stVerticalBlock").filter(has=rows).filter(has=value).last
    expect(card.get_by_text(reading, exact=exact)).to_be_visible()
    return card


def check_running(page, fixture_data, baseline):
    identity = select_day(page, fixture_data["running_day"])
    visible = main_text(page)
    body = download(page, fixture_data["database"], identity)
    absent = r"当天未找到可用训练记录|当天没有可见训练记录|该日没有可见的训练(?:场次|记录)"
    evidence = {"report": identity, "view": lines(visible, f"跑步|运动记录|有氧运动|力量训练|{absent}"),
                "markdown": lines(body, f"跑步|有氧运动|完成工作组|力量训练|{absent}")}
    if baseline:
        assert re.search(absent, visible) and re.search(absent, body), evidence
    else:
        assert not re.search(absent, visible + body), evidence
        assert "力量" in visible and "力量" in body
        for read in (visible, body):
            assert "跑步" in read and re.search(r"(?:跑步|有氧运动|运动记录)\s*1\s*次", read), read
            assert re.search(r"5 (?:公里|km)|5,?000(?:\.0+)? (?:米|m)", read), read
            assert re.search(r"30 (?:分钟|min)|1,?800 (?:秒|s)", read), read
        choose(page, "完整轨迹", name="报告阅读")
        page.get_by_role("button", name=re.compile("跑步.*原始运动记录")).click()
        assert RUN_SOURCE in item_text(page, fixture_data["workout_id"])
    choose(page, "周月复盘", name="复盘内容")
    return evidence


def check_workout_details(page, fixture_data, baseline):
    def verify(label, shortcuts):
        choose(page, label, name="复盘范围")
        settled(page)
        identity = generate_report(page, "生成当前周期复盘", "week" if label == "本周" else "month")
        choose(page, "完整轨迹", name="报告阅读")
        query = page.get_by_role("textbox", name="搜索动作或身体指标")
        query.fill("跑步")
        query.press("Enter")
        found = {}
        for title, expected in shortcuts:
            selector = re.compile(f"^跑步 · {title}")
            page.get_by_role("button", name=selector).click()
            expect(page.get_by_role("heading", name=selector)).to_be_visible()
            reading = f"跑步 · {title} · 读数未记录" if baseline else expected
            card = value_card(page, reading, exact=not baseline)
            expect(card.locator("[data-hz-report-record-ref]")).to_have_attribute(
                "data-hz-report-record-ref", fixture_data["workout_id"]
            )
            text = card.inner_text()
            assert RUN_SOURCE in text and fixture_data["running_day"] in text, text
            found[title] = text
        return {"report": identity, "workout": fixture_data["workout_id"], "row_text": found}

    endpoints = [("距离", "距离 5,000.00 m"), ("时长", "时长 1,800.0 s"),
                 ("配速", "配速 6:00/km（360 s/km）"), ("速度", "速度 2.78 m/s")]
    return {"week": verify("本周", endpoints), "month": verify("本月", endpoints[:1])}


def check_sessions(page, data, baseline):
    identity = select_day(page, data["day"])
    visible = main_text(page)
    body = download(page, data["database"], identity)
    timed = session_card(page, data["timed"]).inner_text()
    timed_body = body.split("场 · 合成晚补录场", 1)[1].split("\n## ", 1)[0]
    a1 = session_card(page, data["warm"])
    a2 = session_card(page, data["sid"])
    expect(a1.get_by_text("这场只记录了热身。", exact=True)).to_be_visible()
    expect(a1.locator("[data-hz-day-session]")).to_have_attribute("data-hz-binding-status", "locked_without_review")
    expect(a2.locator("[data-hz-day-session]")).to_have_attribute("data-hz-bound-review-id", data["v1"])
    assert "23" in visible and len(data["working"]) == 23

    if baseline:
        a2.get_by_text("训练前计划与可比历史", exact=True).click()
        expect(a2.get_by_text(re.compile("实际 30 kg × 5 次"))).to_be_visible()
        assert not a2.get_by_text("同动作历史，器械不同", exact=True).count()
        assert re.search(r"实际结束 .*17:01", timed) and re.search(r"实际结束 .*17:01", timed_body)
        assert not a2.get_by_role("button", name=CANDIDATES, exact=True).count()
    else:
        targets = a2.get_by_text("核对历史组", exact=True)
        for target in targets.all():
            target.click()
        expect(a2.get_by_text(re.compile("实际 30 kg × 5 次"))).to_be_visible()
        expect(a2.get_by_text("同动作历史，器械不同", exact=True)).to_be_visible()
        assert a2.locator(f'[data-hz-report-set-id="{data["history"]}"]').count() == 1
        for read in (timed, timed_body):
            assert re.search(r"整场实际结束 .*17:05", read), read
            assert re.search(r"首组完成 .*17:01", read), read
            assert re.search(r"首组入账 .*17:30", read), read
        assert "09:20" in a1.inner_text() and "09:25" in a2.inner_text()
    history = lines(a2.inner_text(), r"可比历史|器械不同|30 kg × 5 次")
    times = {"view": lines(timed, "结束|首组|入账"), "markdown": lines(timed_body, "结束|首组|入账")}
    location = frozen_location(page)
    candidates = {"bound": data["v1"], "late": data["v2"], "expected": data["options"],
                  "actual": "62.5 kg × 7 次", "visible": False}
    if not baseline:
        candidates.update(check_candidates(page, data, location))
    choose(page, "完整轨迹", name="报告阅读")
    if baseline:
        expect(page.get_by_text("符合条件的冻结轨迹 0 条", exact=True)).to_be_visible()
        tracks = {"caption": "符合条件的冻结轨迹 0 条", "expected_working_groups": data["working"]}
    else:
        tracks = check_tracks(page, data, identity)
    return {"report": identity, "history": {"lines": history, "group": data["history"]},
            "times": {**times, "session": data["timed"], "first_group": data["timed_first"]},
            "candidates": candidates, "tracks": tracks, "location": location}


def check_candidates(page, data, location):
    before = record_counts(data["database"], data)
    a2 = session_card(page, data["sid"])
    a2.get_by_role("button", name=CANDIDATES, exact=True).click()
    expect(a2.get_by_text("当时签发的可选项", exact=True)).to_be_visible()
    opened = a2.inner_text()
    for option in data["options"]:
        position = f"第 {option['group']} 组 · 选项 {option['option']}"
        reading = f"{option['load']:g} kg × {option['reps']} 次"
        selected = opened.split(position, 1)[1].split("组 · 选项", 1)[0]
        assert reading in selected and option["reason"] in selected, selected
    assert "原计划" in opened and "实际 62.5 kg × 7 次" in opened
    with page.context.new_page() as replay:
        replay.goto(location)
        for _ in range(2):
            a2 = session_card(replay, data["sid"])
            expect(a2.locator("[data-hz-day-session]")).to_have_attribute("data-hz-bound-review-id", data["v1"])
            a2.get_by_role("button", name=CANDIDATES, exact=True).click()
            expect(a2.get_by_text("当时签发的可选项", exact=True)).to_be_visible()
            replay.reload()
    assert before == record_counts(data["database"], data)
    return {"visible": True, "reopened": True, "unchanged_event_and_run_counts": True,
            "option_lines": lines(opened, r"选项|× [78] 次|沿用用户计划次数下限")}


def check_tracks(page, data, identity):
    page.get_by_role("button", name="清除轨迹筛选", exact=True).click()
    query = page.get_by_role("textbox", name="搜索动作或身体指标")
    query.fill("卧推")
    query.press("Enter")
    tracks = page.get_by_role("button", name=re.compile("卧推.*Synthetic next ordinary"))
    expect(tracks.first).to_be_visible()
    labels = tracks.all_text_contents()
    recovered = set()
    for name in labels:
        name = name.strip()
        page.get_by_role("button", name=name, exact=True).click()
        expect(page.get_by_role("heading", name=name, exact=True)).to_be_visible()
        marker = page.locator("[data-hz-report-series-id]")
        expect(marker).to_have_count(1)
        count = int(marker.get_attribute("data-hz-report-detail-total"))
        rows = page.locator(f'[data-hz-report-record-session="{data["sid"]}"]')
        expect(rows).to_have_count(count)
        recovered.update(rows.evaluate_all("nodes => nodes.map(node => node.dataset.hzReportRecordRef)"))
        original = page.locator(f'[data-hz-report-record-ref="{data["working"][0]}"]')
        if original.count():
            expect(original).to_have_attribute("data-hz-report-record-revision", str(data["revision"]))
            sample = item_text(page, data["working"][0])
            assert "第 1 组 · 实际 62.5 kg × 7 次 · RIR 2" in sample, sample
            sample_card = record_card(original)
            link = urljoin(page.url, sample_card.get_by_role("link", name="打开这条原记录的冻结链接",
                                                           exact=True).get_attribute("href"))
    assert recovered == set(data["working"]), (len(recovered), labels)
    warm = page.get_by_role("button", name=re.compile("卧推.*合成仅热身场.*热身"))
    warm.first.click()
    assert "热身 · 实际 25 kg × 5 次" in item_text(page, data["warmup"])
    page.get_by_role("button", name="返回轨迹列表", exact=True).click()
    expect(page.locator(f'[data-hz-report-id="{identity}"]')).to_have_attribute("data-hz-report-panel", "完整轨迹")
    expect(query).to_have_value("卧推")
    expect(page.get_by_text(re.compile("轨迹页 1 /"))).to_be_visible()
    page.goto(link)
    assert "62.5 kg × 7 次" in item_text(page, data["working"][0])
    return {"recovered": sorted(recovered), "warmup": data["warmup"], "sample": sample,
            "revision": data["revision"], "restored_query": "卧推", "restored_page": 1, "deep_link": True}


def record_counts(database, data):
    with closing(Repository(database)) as repo:
        service = TrainingService(repo)
        row = service.get_set(data["working"][0])
        return (repo.one("SELECT COUNT(*) FROM training_event WHERE action='issue_session_pretraining_review'")[0],
                repo.one("SELECT COUNT(*) FROM analysis_run")[0], row["revision"], row["planned"])


def check_revocation(browser, stack, contexts, folder, data, results):
    def open_candidate(page, *, restricted):
        card = session_card(page, data["sid"])
        expect(card.locator("[data-hz-day-session]")).to_have_attribute("data-hz-bound-review-id", data["v1"])
        card.get_by_role("button", name=CANDIDATES, exact=True).click()
        if not restricted:
            expect(card.get_by_text(re.compile("第 .+ 组 · 选项"))).to_have_count(3)
            return ""
        notice = card.get_by_text("当前权限限制了原回顾的候选与依据。", exact=True)
        expect(notice).to_be_visible()
        expect(card.get_by_text(re.compile("第 .+ 组 · 选项"))).to_have_count(0)
        expect(card.get_by_text(re.compile("实际 62.5 kg × 7 次"))).to_be_visible()
        assert all(option["reason"] not in card.inner_text() for option in data["options"])
        return notice.inner_text()

    before = record_counts(data["database"], data)
    pages = {}
    for width, context in contexts.items():
        page = stack.enter_context(context.new_page())
        page.goto(results[width]["sessions"]["location"])
        open_candidate(page, restricted=False)
        pages[width] = page
    with closing(KnowledgeWorkbench(folder / ".local/knowledge")) as library:
        library.lib.theory_state(RULE, "0.1.0", "revoked", actor="Synthetic Chromium acceptance",
                                 rationale="Synthetic permission withdrawn after candidate read.")
    for width, page in pages.items():
        page.reload()
        notice = open_candidate(page, restricted=True)
        with browser.new_context(viewport={"width": int(width), "height": 844}) as context:
            fresh = context.new_page()
            fresh.goto(results[width]["sessions"]["location"])
            assert open_candidate(fresh, restricted=True) == notice
        results[width]["sessions"]["candidates"]["revoked"] = {"notice": notice, "reload": True,
                                                                  "new_connection": True}
    assert record_counts(data["database"], data) == before


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--app-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--baseline", action="store_true")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="synthetic-phase4-audit-") as folder:
        workspace = Path(folder)
        data = fixture(workspace)
        with isolated_app(args.app_root.resolve(), workspace) as base, sync_playwright() as playwright, \
             ExitStack() as stack:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            results, contexts = {}, {}
            for width in (1440, 390):
                context = stack.enter_context(browser.new_context(viewport={"width": width, "height": 844}))
                contexts[str(width)] = context
                context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
                page = context.new_page()
                try:
                    open_reports(page, base, width)
                    running = check_running(page, data, args.baseline)
                    workouts = check_workout_details(page, data, args.baseline)
                    sessions = check_sessions(page, data, args.baseline)
                    results[str(width)] = {"running": running, "workouts": workouts, "sessions": sessions}
                except Exception:
                    (output / f"failure-{width}.txt").write_text(page.locator("body").inner_text() + "\n" +
                        (workspace / "synthetic-streamlit.log").read_text(), encoding="utf-8")
                    page.screenshot(path=output / f"failure-{width}.png")
                    raise
            if not args.baseline:
                check_revocation(browser, stack, contexts, workspace, data, results)
            for result in results.values():
                result["sessions"]["location"] = urljoin("/", result["sessions"]["location"].split(base, 1)[1])
            payload = {"entrypoint": "app.py", "browser": browser.version, "synthetic_only": True,
                       "baseline": args.baseline, "results": results}
            (output / "browser-results.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                                                         encoding="utf-8")


if __name__ == "__main__":
    main()
