"""Compare frozen week/month summary, original groups and true Chromium downloads."""

import argparse
import json
import re
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urljoin, urlsplit

from original_design_history_browser import ledger
from phase4_audit_browser import record_card
from phase4_reaudit_browser import download, open_report, settled
from phase4_report_browser import choose
from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import isolated_app
from test_v171_phase1_governance import (
    EXERCISE,
    approve,
    candidate,
    evidence,
    observation_condition,
)

from healthzip.db.repository import Repository
from healthzip.knowledge import store
from healthzip.training import anatomy
from healthzip.training import service as training_service
from healthzip.training.anatomy import AnatomyReview
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report
from healthzip.workflows.report_catalog import (
    report_finding_links,
    trajectory_detail,
    trajectory_page,
)
from healthzip.workflows.report_objects import read_multi_period
from tests.integration.test_v171_phase2_performance import PROTOCOL, TARGET, selection
from tests.integration.test_v171_training_associations import CUTOFF, WEIGHT, at, insert, sample

ZONE = "Asia/Shanghai"
TARGET_EXERCISES = (EXERCISE, "psa.ex.dumbbell_incline_press", "psa.ex.smith_incline_press")
OTHER = "psa.ex.barbell_overhead_press"
PROJECTION = "胸大肌直接组 2，共 1 场 / 1 个训练日；间接组 0，共 0 场 / 0 个训练日。目标定量覆盖 2 / 2 个已审核父组，全局合格工作父组 3 组。"


def issue(repo, knowledge, cutoff):
    return {period: create_report(repo, {"cutoff_time": cutoff, "timezone": ZONE}, period=period, knowledge_root=knowledge)
            for period in ("week", "month")}


def seed(workspace, baseline):
    database = workspace / ".local/healthzip.sqlite3"
    knowledge = workspace / ".local/knowledge"
    clock = [datetime.fromisoformat("2026-12-03T10:00:00+08:00")]

    def stamp(value=None):
        return timestamp(value) if value is not None else clock[0].isoformat()

    evidence_fixture = evidence.__wrapped__(workspace / ".local")
    with (closing(Repository(database)) as repo, closing(evidence_fixture) as context,
          patch.object(training_service, "timestamp", stamp), patch.object(anatomy, "timestamp", stamp),
          patch.object(store, "now", stamp)):
        library = next(context)
        insert(repo, [sample(WEIGHT, "summary-81kg-only", at(17, 7), 81, "kg", scale_id="scale-a")])
        body = issue(repo, knowledge, CUTOFF)
        training = TrainingService(repo)
        governance = AnatomyReview(training)
        condition = {**observation_condition(training), "reference_protocol": PROTOCOL}
        modes = {TARGET_EXERCISES[1]: {"equipment_type": "dumbbell", "implement_count": 2},
                 TARGET_EXERCISES[2]: {"equipment_type": "smith", "rail_angle": 0, "bar_mass_kg": 15,
                                       "bench_or_foot_setup": "synthetic bench position"}}
        conditions = {}
        for exercise, settings in modes.items():
            equipment = training.create_equipment("Synthetic " + settings["equipment_type"], settings["equipment_type"])
            conditions[exercise] = {**condition, **settings, "equipment_instance_id": equipment["id"],
                                    "settings": {**condition["settings"], **settings, "bench_angle": 30}}
        mapping = candidate()
        governance.propose(mapping)
        approve(governance, mapping, library, reviewed_at=stamp(), effective_from=stamp())

        def work(day, hour, exercises, *, planned=False, alternate_loads=False):
            clock[0] = datetime.fromisoformat(f"2026-12-{day:02d}T{hour:02d}:00:00+08:00")
            goals = {"muscle_target_ids": [TARGET], "outcome_selection": selection("hypertrophy", 1)} if planned else {}
            session = training.start_session(session_goals=goals)
            ids = []
            for exercise, values, mapped in exercises:
                action = training.add_exercise(session["id"], exercise, conditions.get(exercise, condition),
                                               reviewed_anatomy_snapshot=mapping if mapped else None)
                for index, reps in enumerate(values):
                    if planned and index == 0:
                        draft = training.add_set(action["id"], {"completion_state": "draft", "reference_set": True})
                    else:
                        draft = None
                    start = clock[0] + timedelta(minutes=1)
                    clock[0] = start + timedelta(minutes=2)
                    row = {"completion_state": "completed", "load_value": 40 + index if alternate_loads else 40,
                           "load_unit": "kg", "reps": reps, "rir": 2,
                           "quality_status": "acceptable", "pain_flag": False, "started_at": start.isoformat(), "ended_at": stamp()}
                    updated = (training.edit_set(draft["set_uuid"], row, base_revision=draft["revision"])
                               if draft else training.add_set(action["id"], row))
                    ids.append(updated["set_uuid"])
            training.end_session(session["id"], ended_at=stamp())
            return ids

        work(4, 9, [(EXERCISE, [8, 9], True)])
        work(4, 16, [(OTHER, [8], False)])
        mapped = issue(repo, knowledge, "2026-12-06T11:00:00+08:00")
        for report in mapped.values():
            current = report["calendar_facts"]["periods"][-1]
            target, = current["exposure"]["profiles"]
            assert (target["label"], target["direct_count"], len(target["direct_session_ids"]),
                    target["eligible_parent_sets"]) == ("胸大肌", 2, 1, 3)
            if not baseline:
                assert current["training"]["actual_training_day_count"] == 1 and current["training"]["actual_session_count"] == 2

        trend = links = None
        if not baseline:
            first = [(exercise, [8], False) for exercise in TARGET_EXERCISES]
            second = [(exercise, [value], False) for exercise, value in zip(TARGET_EXERCISES, (8, 10, 6), strict=True)]
            work(7, 9, first, planned=True)
            ref_ids = work(8, 9, second, planned=True)
            work(8, 17, [(OTHER, [8] * 23, False)], alternate_loads=True)
            trend = create_report(repo, {"cutoff_time": "2026-12-09T00:00:00+08:00", "timezone": ZONE}, period="month",
                                  knowledge_root=knowledge)
            index, trend_link = next((i, item) for i, item in enumerate(report_finding_links(repo, trend))
                                     if "各动作表现分化" in item["statement"])
            links = {**trend_link, "overview_index": index}
            assert set(item["record_ref"] for item in links["series_locations"].values()) == set(ref_ids)
            tracks = trajectory_page(repo, trend["report_id"], page=2, query="推举")
            assert tracks["page"] == 2 and len(tracks["items"]) >= 1 and tracks["total"] > 20
            page_track = tracks["items"][-1]
            original, = trajectory_detail(repo, trend["report_id"], page_track["series_id"])["items"]
            links["paged_track"] = {**page_track, "record_ref": original["record_ref"],
                                    "position": original["row"]["set_number"], "load_unit": original["row"]["load_unit"]}
            links["searched_track_total"] = tracks["total"]
            for sid, location in links["series_locations"].items():
                result = trajectory_detail(repo, trend["report_id"], sid, **location)
                if result["total"] != 1 or result["series"]["unit"] != "次":
                    raise AssertionError(result)

        r1_snapshots = {}
        for period, report in body.items():
            profile = read_multi_period(repo, report, fields=("training_longitudinal_profile",))["training_longitudinal_profile"]
            relationship = next(item for item in profile["body_training_associations"] if item["relationship_id"] == "body_mass_alongside_strength")
            explanation = next(item for item in profile["competing_explanations"] if item["candidate_id"] == relationship["relationship_id"])
            assert explanation["evidence_level"] == ("co_occurrence" if baseline else None)
            sample_row, = relationship["observations"]
            r1_snapshots[period] = {"value": sample_row["value"], "source_revision_saved": bool(sample_row["source_revision_id"]),
                                    "alongside": relationship["alongside"], "coverage": relationship["coverage"],
                                    "evidence_level": explanation["evidence_level"]}
        return database, {"body": body, "mapped": mapped, "trend": trend}, links, r1_snapshots


def verify(page, base, database, reports, links, baseline):
    results = {}
    for kind in ("body", "mapped"):
        for period, report in reports[kind].items():
            open_report(page, base, {"id": report["report_id"]})
            expect(page.get_by_test_id("stApp")).to_have_attribute("data-test-script-state", "notRunning")
            text = page.get_by_test_id("stMain").inner_text()
            body, digest = download(page, database, report["report_id"])
            assert len(re.findall(r"^## ", body, flags=re.M)) == 5
            assert ("显示近 8 个日历周" if period == "week" else "显示近 6 个日历月") in body
            assert not re.search(r"\b[a-f0-9]{32,}\b|raw_training_records|source_revision_id", body)
            if kind == "body":
                assert re.search(r"81(?:\.0+)? kg", body) and "本期训练背景与反例" not in body
                with closing(Repository(database)) as repo:
                    weight, = trajectory_page(repo, report["report_id"], kind="body", query="体重")["items"]
                    original, = trajectory_detail(repo, report["report_id"], weight["series_id"])["items"]
                choose(page, "完整轨迹", name="报告阅读")
                page.get_by_role("button", name=weight["label"], exact=True).click()
                marker = page.locator(f'[data-hz-report-record-ref="{original["record_ref"]}"]')
                expect(record_card(marker).get_by_text(re.compile(r"体重.*81(?:\.0+)? kg · 2026-11-17 07:00"))).to_be_visible()
            elif baseline:
                assert all(title not in body for title in ("胸大肌", "直接组", "间接组"))
            else:
                assert PROJECTION in body and PROJECTION in text
                assert "实际力量训练 2 场，分布于 1 个训练日" in text
                if period == "month":
                    assert "各月训练量与频率" in text and "2026-12 · 未完月" in body
            results[f"{kind}_{period}"] = {"markdown_sha256": digest, "target_line_in_markdown": PROJECTION in body,
                                          "target_line_in_overview": PROJECTION in text, "sections": 5}
    assert results["mapped_month"]["markdown_sha256"] != results["body_month"]["markdown_sha256"]
    if not baseline:
        report = reports["trend"]
        open_report(page, base, {"id": report["report_id"]})
        expect(page.get_by_text(links["statement"], exact=True).last).to_be_visible()
        page.get_by_role("button", name="查看本条发现的轨迹", exact=True).nth(links["overview_index"]).click()
        select_name = "这条发现关联的原组位轨迹"
        related = page.get_by_test_id("stSelectbox").filter(has=page.get_by_text(select_name, exact=True))
        visited = []
        for index, sid in enumerate(links["series_ids"]):
            if index:
                settled(page)
                related.scroll_into_view_if_needed()
                related.get_by_role("button", name="Open", exact=True).click()
                popup = page.get_by_role("listbox", name=select_name)
                popup.get_by_role("option", name=links["series_labels"][sid], exact=True).click()
            marker = page.locator(f'[data-hz-report-series-id="{sid}"]')
            expect(marker).to_have_count(1)
            link = page.get_by_role("link", name="打开这条轨迹的冻结链接", exact=True)
            q = parse_qs(urlsplit(link.get_attribute("href")).query)
            original = links["series_locations"][sid]
            assert q["record"] == [original["record_ref"]] and q["session"] == [str(original["session_id"])]
            expect(page.locator(f'[data-hz-report-record-ref="{original["record_ref"]}"]')).to_have_count(1)
            visited.append(links["series_labels"][sid])
        next_link = urljoin(base, link.get_attribute("href"))
        page.goto(next_link)
        expect(page.locator(f'[data-hz-report-series-id="{sid}"]')).to_have_count(1)
        page.get_by_role("button", name="返回轨迹列表", exact=True).click()
        expect(page.locator("[data-hz-report-series-id]")).to_have_count(0)
        settled(page)
        query = page.get_by_role("textbox", name="搜索动作或身体指标", exact=True)
        query.fill("推举")
        query.press("Enter")
        expect(page.get_by_text(f"符合条件的冻结轨迹 {links['searched_track_total']} 条", exact=True)).to_be_visible()
        page.get_by_role("button", name="下一轨迹页", exact=True).click()
        expect(page.get_by_text("轨迹页 2 / 2", exact=True)).to_be_visible()
        track = links["paged_track"]
        page.get_by_role("button", name=track["label"], exact=True).click()
        expect(page.locator(f'[data-hz-report-series-id="{track["series_id"]}"]')).to_have_count(1)
        expect(page.locator(f'[data-hz-report-record-ref="{track["record_ref"]}"]')).to_have_count(1)
        expect(page.get_by_text(re.compile(rf"第 {track['position']} 组 · 实际 .* {track['load_unit']}.*次"))).to_be_visible()
        results["trend"] = {"exact_original_anchors": len(visited), "trajectory_labels": visited,
                            "search_and_page_2_label": track["label"], "original_group_position": track["position"],
                            "original_load_unit": track["load_unit"]}
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="synthetic-r1-r4-summary-") as tmp, sync_playwright() as playwright:
        workspace = Path(tmp)
        database, reports, links, snapshots = seed(workspace, args.baseline)
        before = ledger(database)
        views = {}
        with isolated_app(args.app_root.resolve(), workspace) as base:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            for width in (1440, 390):
                with browser.new_context(viewport={"width": width, "height": 844}, accept_downloads=True) as context:
                    views[str(width)] = verify(context.new_page(), base, database, reports, links, args.baseline)
            version = browser.version
            browser.close()
        after = ledger(database)
    assert before == after
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"baseline": args.baseline, "chromium": version, "r1": snapshots,
        "ledger_before": before, "ledger_after": after, "viewports": views}, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
