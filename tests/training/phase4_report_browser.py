"""Run the normal report route and check frozen records in desktop and mobile Chromium."""
from __future__ import annotations

import argparse
import json
import re
from contextlib import closing, contextmanager
from datetime import datetime, time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urljoin, urlsplit
from zoneinfo import ZoneInfo

from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import isolated_app

from healthzip.db.repository import Repository
from healthzip.training import service as training_service
from healthzip.training import session_review
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import report_identity_for_request

BENCH = "psa.ex.barbell_bench_press"


@contextmanager
def clock(at):
    original = training_service.timestamp
    with patch.object(training_service, "timestamp", lambda value=None: original(at if value is None else value)), \
         patch.object(session_review, "timestamp", lambda value=None: original(at if value is None else value)):
        yield


def fixture(database, knowledge):
    zone = ZoneInfo("Asia/Shanghai")
    now = datetime.now(zone)
    day = (now - timedelta(minutes=90)).date()
    origin = min(now - timedelta(minutes=70), datetime.combine(day, time(17), zone))

    def at(minutes):
        return (origin + timedelta(minutes=minutes)).isoformat()

    with closing(Repository(database)) as repo:
        service = TrainingService(repo)
        with clock(at(-10)):
            machine = service.create_equipment("合成卧推器械", "barbell")
            condition = {"equipment_instance_id": machine["id"], "load_basis": "external_total_kg",
                "load_basis_confirmed": True, "side": "bilateral", "repetition_semantics": "full_repetitions",
                "settings_confirmed": True, "rom_protocol": "合成全行程", "settings": {}}
            target = {"load_value": 60, "load_unit": "kg", "reps_min": 8, "reps_max": 8}
            template = service.create_template("合成报告计划", [{"exercise_id": BENCH,
                    "condition": condition, "targets": {"sets": [target]}}])
            a1 = service.start_session("补录结束的场次", template_id=template["id"])
            a2 = service.start_session("补录首组的场次", template_id=template["id"])
            a1_bench = service.get_session(a1["id"])["exercises"][0]
            service.add_set(a1_bench["id"], {"set_type": "warmup", "completion_state": "completed", "reps": 5,
                "load_value": 25, "load_unit": "kg", "ended_at": at(-8), "pain_flag": False,
                "quality_status": "acceptable", "stop_reason": "plan_target"})
        def issue(identity, minute, token, refresh=False):
            with clock(at(minute)):
                request = session_review.capture_request(repo, identity, request_id=token,
                                                         refresh=refresh, knowledge_root=knowledge)
                result = session_review.issue_review(repo, request)
                assert result["status"] == "ready", result["status"]
                return result["review"]["review_id"]

        v1 = issue(a2["id"], 0, "browser-a2-first")
        v2 = issue(a2["id"], 30, "browser-a2-second", refresh=True)
        issued_after_end = issue(a1["id"], 31, "browser-a1-late")
        a2_bench = service.get_session(a2["id"])["exercises"][0]
        target_set = a2_bench["sets"][0]
        with clock(at(50)):
            saved = service.edit_set(target_set["set_uuid"], {"completion_state": "completed",
                "reps": 8, "load_value": 60, "load_unit": "kg", "rir": 2,
                "started_at": at(20), "ended_at": at(21), "pain_flag": False,
                "quality_status": "acceptable", "stop_reason": "plan_target"}, base_revision=target_set["revision"])
            for number in range(2, 24):
                service.add_set(a2_bench["id"], {"reps": 8, "load_value": 60, "load_unit": "kg", "rir": 2,
                    "completion_state": "completed", "ended_at": at(21 + number / 10)})
            service.end_session(a2["id"], ended_at=at(25))
            service.end_session(a1["id"], ended_at=at(20))
        assert session_review.review_state(repo, a1["id"], knowledge_root=knowledge)["status"] == "locked_without_review"
        assert session_review.review_state(repo, a2["id"], knowledge_root=knowledge)["review"]["review_id"] == v1
        return {"date": origin.date().isoformat(), "today": now.date().isoformat(), "a1": a1["id"], "a2": a2["id"],
                "v1": v1, "v2": v2, "r": issued_after_end, "first_group": saved["set_uuid"]}


def choose(page, text, *, name=None):
    root = page.get_by_test_id("stRadio")
    if name:
        root = root.filter(has=page.get_by_text(name, exact=True))
    root.get_by_text(text, exact=True).click()


def open_reports(page, base, width):
    page.goto(base)
    if width < 600:
        page.get_by_role("button", name="菜单 · 总览", exact=False).click()
        page.get_by_role("button", name="复盘", exact=True).click()
    else:
        page.get_by_test_id("stRadio").get_by_text("复盘", exact=True).first.click()
    expect(page.get_by_text("复盘内容", exact=True)).to_be_visible(timeout=15000)


def select_training_date(page, day):
    widget = page.get_by_test_id("stDateInput").filter(has_text="选择训练日期")
    expect(widget).to_be_visible()
    date_input = widget.locator("input")
    selected = date_input.input_value().replace("/", "-")
    if selected == day:
        return
    calendar = widget.get_by_test_id("stDateInputCalendarButton")
    if not calendar.count():
        date_input.fill(day.replace("-", "/"))
        date_input.press("Enter")
        return
    calendar.click()
    dialog = page.get_by_role("dialog")
    when = datetime.fromisoformat(day)
    if selected[:7] != day[:7]:
        dialog.get_by_role("button", name="Previous month", exact=True).click()
    label = f"{when:%A, %B} {when.day}, {when:%Y}"
    dialog.get_by_role("button", name=label, exact=True).click()


def generate_report(page, label, period, *, ready_timeout=120000):
    def current_request():
        return parse_qs(urlsplit(page.url).query).get("report_job", [None])[0]

    previous = current_request()
    page.get_by_role("button", name=label, exact=True).click()
    page.wait_for_function("""({previous, period}) => {
        const query = new URLSearchParams(location.search);
        const request = query.get('report_job');
        return query.get('report_mode') === period && request && request !== previous;
    }""", arg={"previous": previous, "period": period}, timeout=30000)
    identity = report_identity_for_request(current_request())
    # Switching periods can first show a report saved in an earlier browser
    # session. Wait for this request's frozen identity and its final widgets.
    page.wait_for_function("""identity => {
        const app = document.querySelector('[data-testid="stApp"]');
        const shown = document.querySelector('[data-hz-report-id]');
        return app?.dataset.testScriptState === 'notRunning' &&
            shown?.dataset.hzReportId === identity;
    }""", arg=identity, timeout=ready_timeout)
    return identity


def check_period(page, period_label, fixture_data, output, width):
    choose(page, period_label, name="复盘范围")
    expect(page.get_by_test_id("stApp")).to_have_attribute("data-test-script-state", "notRunning")
    report = generate_report(page, "生成当前周期复盘", "week" if period_label == "本周" else "month")
    finding = page.get_by_role("button", name="查看本条发现的轨迹", exact=True).first
    expect(finding).to_be_visible(timeout=120000)
    overview = page.get_by_test_id("stMain").inner_text()
    assert fixture_data["first_group"] not in overview and fixture_data["v1"] not in overview
    assert not re.search(r"\b(?:[0-9a-f]{64}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\b", overview)
    finding.click()
    expect(page.get_by_role("button", name="返回原报告", exact=True)).to_be_visible()
    expect(page.locator(f'[data-hz-report-record-ref="{fixture_data["first_group"]}"]')).to_have_count(1)
    actual = "第 1 组 · 实际 60 kg × 8 次 · RIR 2"
    original = page.get_by_text(actual, exact=True)
    expect(original).to_be_visible()
    assert page.locator("[data-hz-report-id]").first.get_attribute("data-hz-report-id") == report
    original.evaluate("element => element.scrollIntoView({block: 'center'})")
    page.screenshot(path=output / f"{period_label}-{width}-original.png")
    link = page.get_by_role("link", name="打开这条轨迹的冻结链接", exact=True).get_attribute("href")
    with page.context.new_page() as frozen:
        frozen.goto(urljoin(page.url, link))
        for _ in range(2):
            expect(frozen.get_by_text(actual, exact=True)).to_be_visible()
            expect(frozen.locator(f'[data-hz-report-record-ref="{fixture_data["first_group"]}"]')).to_have_count(1)
            expect(frozen.locator(f'[data-hz-report-id="{report}"]')).to_have_count(1)
            frozen.reload()

    query = page.get_by_role("textbox", name="搜索动作或身体指标")
    query.fill("卧推")
    query.press("Enter")
    page.get_by_role("button", name="下一轨迹页", exact=True).click()
    expect(page.get_by_text("轨迹页 2 / 2", exact=True)).to_be_visible()
    page.get_by_role("button", name="返回原报告", exact=True).click()
    expect(finding).to_be_visible()
    choose(page, "完整轨迹", name="报告阅读")
    expect(page.get_by_text("轨迹页 2 / 2", exact=True)).to_be_visible()
    expect(query).to_have_value("卧推")
    assert page.locator("[data-hz-report-id]").first.get_attribute("data-hz-report-id") == report
    return {"id": report, "group": fixture_data["first_group"], "actual": actual,
            "restored_page": 2, "restored_query": "卧推", "identities_hidden_in_overview": True,
            "frozen_link_reloaded": True}


def check_day(page, fixture_data, output, width):
    choose(page, "训练日", name="复盘内容")
    select_training_date(page, fixture_data["date"])
    generate_report(page, "生成这一天的复盘", "day")
    a1 = page.locator(f'[data-hz-day-session="{fixture_data["a1"]}"]')
    a2 = page.locator(f'[data-hz-day-session="{fixture_data["a2"]}"]')
    expect(a1).to_have_attribute("data-hz-binding-status", "locked_without_review", timeout=120000)
    expect(a2).to_have_attribute("data-hz-bound-review-id", fixture_data["v1"])
    expect(page.get_by_text("这场只记录了热身。", exact=True)).to_be_visible()
    link = page.get_by_role("link", name="打开这份冻结报告的链接", exact=True).get_attribute("href")
    assert link
    page.goto(page.url.split("?")[0] + link)
    expect(a1).to_have_attribute("data-hz-binding-status", "locked_without_review", timeout=20000)
    expect(a2).to_have_attribute("data-hz-bound-review-id", fixture_data["v1"])
    page.reload()
    expect(a2).to_have_attribute("data-hz-bound-review-id", fixture_data["v1"], timeout=20000)
    expect(page.get_by_test_id("stApp")).to_have_attribute("data-test-script-state", "notRunning")
    page.get_by_text("这场只记录了热身。", exact=True).evaluate(
        "element => element.scrollIntoView({block: 'center'})")
    page.screenshot(path=output / f"日复盘-{width}.png")
    return {"a1": "locked_without_review", "a2": fixture_data["v1"], "reloaded": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parents[2]
    with TemporaryDirectory(prefix="synthetic-phase4-reports-") as folder:
        workspace = Path(folder)
        fixture_data = fixture(workspace / ".local/healthzip.sqlite3", workspace / ".local/knowledge")
        with isolated_app(root, workspace) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            results = {}
            for width in (1440, 390):
                context = browser.new_context(viewport={"width": width, "height": 844})
                context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
                page = context.new_page()
                try:
                    open_reports(page, base, width)
                    results[str(width)] = {period: check_period(page, period, fixture_data, output, width)
                                           for period in ("本周", "本月")}
                    results[str(width)]["day"] = check_day(page, fixture_data, output, width)
                except Exception:
                    (output / f"failure-{width}.txt").write_text(page.locator("body").inner_text() + "\n" +
                        (workspace / "synthetic-streamlit.log").read_text(), encoding="utf-8")
                    page.screenshot(path=output / f"failure-{width}.png")
                    raise
                finally:
                    context.close()
            (output / "browser-results.json").write_text(json.dumps({"browser": browser.version, "synthetic_only": True,
                "results": results}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            browser.close()


if __name__ == "__main__":
    main()
