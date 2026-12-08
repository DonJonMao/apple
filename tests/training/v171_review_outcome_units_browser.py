"""Follow recorded timed and distance groups from app.py to their frozen receipts."""

import argparse
import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urljoin

from original_design_history_browser import ledger
from phase4_audit_browser import choose, record_card
from phase4_reaudit_browser import download, open_report, settled
from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import BrowserCheck, isolated_app

from healthzip.db.repository import Repository
from healthzip.training.session_review import load_review
from tests.integration.test_v171_review_outcome_units import (
    NAMES,
    UNASSIGNED,
    observation_result,
    seed_units,
)

KINDS = (("duration", "时长", "秒", "s", "duration_s"), ("distance", "距离", "米", "m", "distance_m"))
CONTROLS = (("single", "不同日期的同条件观察不足"),
            ("missing_protocol", "训练协议未完整记录或与本次不同"))


def open_track(page, base, report_id, exercise):
    open_report(page, base, {"id": report_id})
    choose(page, "完整轨迹", name="报告阅读")
    settled(page)
    query = page.get_by_role("textbox", name="搜索动作或身体指标", exact=True)
    expect(query).to_be_visible()
    query.fill(exercise)
    expect(query).to_have_value(exercise)
    query.press("Enter")
    button = page.get_by_role("button", name=f"{exercise}（", exact=False).first
    expect(button).to_be_visible()
    button.click()


def verify_report(page, base, database, period, report, refs, *, baseline):
    identity = report["report_id"]
    open_report(page, base, {"id": identity})
    results = {}
    for _, _, label, _, _ in KINDS:
        if not baseline:
            expect(page.get_by_text(f"30 → 45 {label}", exact=False).first).to_be_visible(timeout=20000)
    markdown, digest = download(page, database, identity)
    assert markdown.encode() == report["markdown"].encode()
    for key, title, label, unit, _ in KINDS:
        open_track(page, base, identity, NAMES[key])
        results[key] = {"date_and_uuid": refs[key]}
        for observation in refs[key]:
            marker = page.locator(f'[data-hz-report-record-ref="{observation["uuid"]}"]')
            expect(marker).to_have_attribute("data-hz-report-record-revision", str(observation["revision"]))
            card = record_card(marker)
            reading = f"60 kg × {observation['value']} {label}"
            expect(card.get_by_text(reading, exact=False)).to_be_visible()
        if baseline:
            assert "方向未知" in markdown and f"30 → 45 {label}" not in markdown
        else:
            expect(page.get_by_text(f"30 → 45 {label}", exact=False).first).to_be_visible()
            chart = page.locator(".js-plotly-plot")
            page.wait_for_function("unit => Array.from(document.querySelectorAll('.js-plotly-plot')).some(plot => "
                                   "plot.layout?.yaxis?.title?.text === unit && plot.data?.[0]?.y?.join(',') === '30,45')",
                                   arg=unit)
            results[key]["chart"] = chart.evaluate_all("(plots, unit) => {const p=plots.find(x=>x.layout?.yaxis?.title?.text===unit); "
                                                     "return {axis:p.layout.yaxis.title.text, values:Array.from(p.data[0].y)};}", unit)
            original = refs[key][1]
            marker = page.locator(f'[data-hz-report-record-ref="{original["uuid"]}"]')
            link = record_card(marker).get_by_role("link", name="打开这条原记录的冻结链接", exact=True)
            location = urljoin(base, link.get_attribute("href"))
            page.goto(location)
            expect(marker).to_have_attribute("data-hz-report-record-revision", str(original["revision"]))
            expect(record_card(marker).get_by_text(f"60 kg × 45 {label}", exact=False)).to_be_visible()
            expect(page.locator("[data-hz-report-record-ref]")).to_have_count(1)
            results[key]["exact_original_link"] = True
    if not baseline:
        for key, _ in CONTROLS:
            open_track(page, base, identity, NAMES[key])
            expect(page.get_by_text("本期缺少不同日期的同条件可比观测。", exact=False).first).to_be_visible()
            if key == "missing_protocol":
                expect(page.get_by_text("训练条件或测量协议未完整记录", exact=True)).to_be_visible()
            for row in refs[key]:
                marker = page.locator(f'[data-hz-report-record-ref="{row["uuid"]}"]')
                expect(record_card(marker).get_by_text(f"60 kg × {row['value']} 秒", exact=False)).to_be_visible()
            results[key] = {"direction": "insufficient", "original_groups": refs[key]}
    return {"period": period, "report_id": identity, "markdown_sha256": digest, "outcomes": results}


def verify_workbench(page, base, database, workdir, session, original_review, refs, *, baseline):
    page.goto(base + "/?workspace=strength")
    check = BrowserCheck(page, database, workdir)
    check.wait(lambda: check.testid("continue-training").is_visible())
    check.testid("continue-training").click()
    panel = check.testid("session-review")
    check.wait(lambda: panel.get_attribute("data-review-status") in {"ready", "saved_bound"},
               "actual open whole-session review")
    review_id = panel.get_attribute("data-review-id")
    with closing(Repository(database)) as repo:
        review = load_review(repo, session, review_id)
    assert review["review_id"] == original_review["review_id"]
    assert review["cutoff_time"] == original_review["cutoff_time"]
    by_name = {a["exercise_name"]: a for a in review["actions"]}
    evidence = {}
    if not baseline:
        target = check.testid("review-target-performance").filter(has_text="胸大肌")
        target.get_by_text("核对训练目标和动作轨迹", exact=True).click()
        for key, title, label, unit, _ in KINDS:
            track = target.get_by_test_id("review-comparison-track").filter(has_text=NAMES[key])
            expect(track).to_have_count(1)
            track.locator("summary").click()
            expect(track).to_contain_text(f"同条件{title}上升")
            for observation in refs[key]:
                expect(track).to_contain_text(f"60 kg × {observation['value']} {label}")
                expect(track).to_contain_text(f"原组 {observation['uuid']} · 原组修订 {observation['revision']}")
            evidence[key] = {"unit": unit, "original_groups": refs[key], "comparison_dates": 2}
        for key, reason in CONTROLS:
            track = target.get_by_test_id("review-comparison-track").filter(has_text=NAMES[key])
            expect(track).to_have_count(1)
            track.locator("summary").click()
            expect(track).to_contain_text("可比较的场次不足")
            expect(track).to_contain_text(reason)
            for row in refs[key]:
                expect(track).to_contain_text(f"60 kg × {row['value']} 秒")
            evidence[key] = {"direction": "insufficient", "reason": reason, "original_groups": refs[key]}
        unassigned = by_name[UNASSIGNED]
        assert not unassigned["goals"]["muscle_target_ids"]
        instance_id = unassigned["instance_id"]
        open_tracks = check.testid("review-unassigned-action-tracks")
        if not open_tracks.is_visible():
            check.click("toggle-card", instance_id)
        open_tracks.get_by_text("核对这个动作的实际轨迹", exact=True).click()
        track = open_tracks.get_by_test_id("review-comparison-track")
        expect(track).to_have_count(1)
        track.locator("summary").click()
        expect(track).to_contain_text("同条件时长上升")
        for observation in refs["unassigned"]:
            expect(track).to_contain_text(f"60 kg × {observation['value']} 秒")
            expect(track).to_contain_text(f"原组 {observation['uuid']} · 原组修订 {observation['revision']}")
        evidence["unassigned"] = {"unit": "s", "original_groups": refs["unassigned"], "comparison_dates": 2}
    else:
        assert all(not by_name[NAMES[key]]["comparison_trajectories"] for key, *_ in KINDS)
    if not baseline:
        for key, _, label, _, field in KINDS:
            instance_id = by_name[NAMES[key]]["instance_id"]
            if not check.action("history", instance_id).is_visible():
                check.click("toggle-card", instance_id)
            check.click("history", instance_id)
            expect(check.frame.get_by_text(f"60 kg × 45 {label}", exact=False).first).to_be_visible()
            check.click("copy-history", refs[key][-1]["uuid"])
            with closing(Repository(database)) as repo:
                from healthzip.training.service import TrainingService

                copied = TrainingService(repo).get_session_exercise(instance_id)["sets"][-1]
                assert copied[field] == 45 and copied["load_value"] == "60" and copied["reps"] is None
                assert copied["completion_state"] == "draft" and copied["rir"] is None
            expect(check.testid(f"set-row-{copied['set_uuid']}").locator(f'input[data-field="{field}"]')).to_have_value("45")
            evidence[key]["copied_draft"] = {"measure": 45, "load_kg": 60, "status": "draft"}
            check.fill_row(copied["set_uuid"], load="60", quantity="46", rir="2", mode=field)
            check.complete_row(copied["set_uuid"])
            saved = check.service_read(lambda service: service.get_set(copied["set_uuid"]))
            assert saved[field] == 46 and saved["load_value"] == "60" and saved["load_unit"] == "kg"
            assert saved["completion_state"] == "completed" and saved["reps"] is None
            evidence[key]["daily_actual"] = {"measure": 46, "load_kg": 60, "status": "completed",
                                               "uuid": saved["set_uuid"], "revision": saved["revision"]}
    return {"review_id": review_id, "cutoff": review["cutoff_time"], "actions": evidence}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--legacy-reader", action="store_true", help="Only verify reports previously issued by the baseline source")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    results = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        for width in (1440, 390):
            with TemporaryDirectory(prefix="synthetic-outcome-units-") as folder, browser.new_context(
                    viewport={"width": width, "height": 850}, accept_downloads=True) as context:
                workdir = Path(folder)
                database, reports, review, refs, session = seed_units(workdir,
                    with_unassigned=not (args.baseline or args.legacy_reader))
                before = ledger(database)
                with isolated_app(args.app_root.resolve(), workdir) as base:
                    context.route("http**/*", lambda route: route.continue_()
                                  if route.request.url.startswith(base + "/") else route.abort())
                    page = context.new_page()
                    try:
                        item = {period: verify_report(page, base, database, period, report, refs,
                                                     baseline=args.baseline or args.legacy_reader)
                                for period, report in reports.items()}
                        after = ledger(database)
                        assert after == before
                        item["publication_ledgers_equal"] = True
                        if not args.legacy_reader:
                            item["workbench"] = verify_workbench(page, base, database, workdir, session, review,
                                                                refs, baseline=args.baseline)
                        if args.baseline:
                            item["reported_tracks"] = observation_result(database, reports, review)["report_tracks"]
                        results[str(width)] = item
                    except Exception:
                        views = [frame.locator("body").inner_text(timeout=3000) for frame in page.frames
                                 if frame.locator("body").count()]
                        (args.output / f"failure-{width}.txt").write_text(page.locator("body").inner_text()
                            + "\n" + "\n".join(views[1:]) + "\n" + (workdir / "synthetic-streamlit.log").read_text())
                        raise
        browser_version = browser.version
        browser.close()
    (args.output / "browser-results.json").write_text(json.dumps({"browser": browser_version, "synthetic_only": True,
                                                                  "results": results}, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
