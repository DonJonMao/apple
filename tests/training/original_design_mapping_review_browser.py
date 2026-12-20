"""Synthetic R3 approval reuse and R5 frozen target coverage through app.py."""
import argparse
import json
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from phase3_session_review_browser import open_plan
from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import BrowserCheck, isolated_app
from test_v171_phase1_governance import (
    EXERCISE,
    approve,
    candidate,
    evidence,
    observation_condition,
)

from healthzip.db.repository import Repository
from healthzip.training.anatomy import AnatomyReview
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from healthzip.training.session_review import load_review
from healthzip.workflows.calendar_facts import read_report_day
from healthzip.workflows.period_report import create_report
from tests.sleep_strength_fixture import import_sleep
from tests.synthetic_arrival import fixture_sql

CHEST = "muscle.pectoralis_major"
BACK = "muscle.latissimus_dorsi"
ROW = "psa.ex.barbell_bent_over_row"
GOALS = [CHEST, BACK]


def seed(folder, now, *, mixed):
    database = folder / ".local/healthzip.sqlite3"
    historical = (now - timedelta(days=4)).replace(hour=8, minute=0, second=0, microsecond=0)
    at = [historical - timedelta(hours=2)]
    author = evidence.__wrapped__(folder / ".local")
    rights = next(author)
    with closing(author), closing(Repository(database)) as repo, patch(
            "healthzip.training.service.timestamp", lambda value=None: timestamp(value) if value else at[0].isoformat()):
        svc = TrainingService(repo)
        condition = {**observation_condition(svc), "reference_protocol": {
            "protocol_id": "synthetic-track", "version": "1", "reference_policy_id": "first_work_set",
            "effort_protocol": "rir-2", "tempo": "regular", "rest_protocol": "user-180s"}}
        custom = [svc.create_exercise(f"合成胸部动作 {i}", "repetitions", "barbell", "external_total_kg",
                    exercise_id=f"custom.synthetic-frozen-chest-{i}")["exercise_id"] for i in (1, 2)]
        other = svc.create_exercise("目标尚未分配动作", "repetitions", "barbell", "external_total_kg",
                                    exercise_id="custom.synthetic-unassigned")["exercise_id"]
        selected = [(EXERCISE, CHEST, (8, 8)), *((action, CHEST, reps)
            for action, reps in zip(custom, ((7, 9), (9, 7))) if mixed), (ROW, BACK, (7, 7))]
        ledger = AnatomyReview(svc)
        reference = candidate()
        ledger.propose(reference)
        approve(ledger, reference, rights, reviewed_at=at[0].isoformat(), effective_from=at[0].isoformat())
        history = {}
        for visit in (0, 1):
            at[0] = historical + timedelta(days=visit)
            session = svc.start_session("合成可比历史", started_at=at[0].isoformat())
            for position, (action_id, target_id, reps) in enumerate(selected, start=1):
                start = at[0] + timedelta(minutes=position)
                planned = svc.add_exercise(session["id"], action_id, condition,
                                           reviewed_anatomy_snapshot=reference if action_id == EXERCISE else None)
                row = svc.add_set(planned["id"], {"completion_state": "completed", "set_type": "work",
                    "load_value": 60, "load_unit": "kg", "reps": reps[visit], "rir": 2,
                    "started_at": start.isoformat(), "ended_at": (start + timedelta(seconds=30)).isoformat()})
                history.setdefault(action_id, []).append(row["set_uuid"])
            end = at[0] + timedelta(minutes=20)
            svc.end_session(session["id"], ended_at=end.isoformat())
        at[0] = now - timedelta(minutes=20)
        setup = svc.start_session("合成条件确认", started_at=at[0].isoformat())
        svc.add_exercise(setup["id"], EXERCISE, condition)
        svc.end_session(setup["id"], ended_at=at[0].isoformat())
        wake = now - timedelta(hours=3)
        sleep_zone = timezone(timedelta(hours=7 - wake.hour))
        sleep_day = wake.astimezone(sleep_zone)
        for offset, duration in ((4, 450), (3, 420), (0, 400)):
            import_sleep(repo, sleep_day - timedelta(days=offset), duration)
        # A different device has no same-stream history for this observation.
        sleep_time = now - timedelta(days=2)
        import_sleep(repo, sleep_time, 390, namespace="synthetic-other-watch", device="synthetic-second-device")
        for offset, value, device in ((4, 58, "合成手表"), (3, 60, "合成手表"),
                                     (2, 62, "合成手表"), (1, 70, "更换的合成手表")):
            at_time = (now - timedelta(days=offset)).isoformat()
            raw = {"id": 100 + offset, "canonical_type": "resting_heart_rate_bpm", "normalized_value": value,
                "normalized_unit": "count/min", "raw_value": str(value), "raw_unit": "count/min",
                "source_name": "合成记录源", "device": device, "source_version": "synthetic-v1",
                "protocol_id": "synthetic-rhr", "start_utc": at_time, "end_utc": at_time, "record_status": "active"}
            fixture_sql(repo.conn, "INSERT INTO source_revision(table_name,record_id,available_at,payload_json,temporal_provenance) "
                              "VALUES('health_sample',?,?,?,'synthetic')", (raw["id"], at_time, json.dumps(raw)))
        repo.conn.commit()
        target = {"load_value": 60, "load_unit": "kg", "load_basis": "external_total_kg", "reps_min": 8, "reps_max": 8}
        items = [{"exercise_id": action_id, "condition": condition,
                  "targets": {"muscle_target_ids": [target_id], "sets": [target]}}
                 for action_id, target_id, _ in selected]
        template = svc.create_template("合成按目标冻结计划", items + [{"exercise_id": other, "condition": condition}],
                                       template_goals={"muscle_target_ids": GOALS})
        return database, template["id"], history


def verify(check, template_id, history, now, *, mixed, baseline):
    check.page.get_by_role("button", name="开始训练", exact=True).click()
    check.wait(lambda: check.testid("strength-home").is_visible(), "strength home")
    check.click("open-plan")
    check.click("start-session")
    check.wait(lambda: check.testid("training-workbench").is_visible(), "free workout")
    check.click("open-catalog")
    check.testid("catalog-search").fill("杠铃平板卧推")
    expect(check.testid("catalog-item-" + EXERCISE)).to_be_visible()
    check.click("catalog-select", EXERCISE)
    action, = check.active()["exercises"]
    expect(check.testid("exercise-anatomy-mapping")).to_have_count(0 if baseline else 1)
    set_id = action["sets"][0]["set_uuid"]
    check.fill_row(set_id, load="60", quantity="8", rir="2")
    check.complete_row(set_id)
    captured = check.active()
    check.click("open-finish")
    check.click("confirm-end")
    check.wait(lambda: check.testid("training-detail").is_visible(), "completed free workout")
    check.click("home")
    with closing(Repository(check.database)) as repo:
        svc = TrainingService(repo)
        assert svc.get_session(captured["id"])["session_status"] == "completed"
        assert svc.get_set(set_id)["completion_state"] == "completed"
        saved_version = action.get("reviewed_anatomy_snapshot")
        assert bool(saved_version) is not baseline
        report_cutoff = datetime.now(timezone.utc)
        day = report_cutoff.date().isoformat()
        report = create_report(repo, {"cutoff_time": report_cutoff.isoformat(), "timezone": "UTC"},
                               period="day", report_date=day, knowledge_root=check.database.parent / "knowledge")
        profiles = read_report_day(repo, report, day)["exposure"]["profiles"]
        assert [row["direct_count"] for row in profiles if row["target_id"] == CHEST] == ([] if baseline else [1])
    open_plan(check, template_id)
    review_panel = check.testid("session-review")
    review_id = review_panel.get_attribute("data-review-id")
    targets = check.testid("review-target-performance")
    if baseline:
        expect(targets).to_have_count(0)
        return {"adopted_mapping": False, "target_rows": 0, "direct_intervals_exposed": False}
    expect(targets).to_have_count(2)
    chest = targets.filter(has_text="胸大肌")
    back = targets.filter(has_text="背阔肌")
    expect(chest).to_contain_text("3 个可比动作" if mixed else "1 个可比动作")
    expect(chest).to_contain_text("已记录的动作方向分化" if mixed else "证据有限")
    expect(back).to_contain_text("1 个可比动作")
    expect(back).to_contain_text("证据有限")
    expect(check.testid("review-unassigned-target")).to_contain_text("动作目标待分配")
    expect(check.testid("review-action-order")).to_contain_text("杠铃平板卧推")
    chest.get_by_text("核对训练目标和动作轨迹").click()
    if mixed:
        expect(chest.get_by_text("同条件次数上升", exact=False).first).to_be_visible()
        expect(chest.get_by_text("同条件次数下降", exact=False).first).to_be_visible()
    review_panel.get_by_text("已审核解剖暴露", exact=True).click()
    expect(check.testid("review-anatomical-target").filter(has_text="胸大肌")).to_contain_text("场间间隔")
    review_panel.get_by_text("训练前身体记录", exact=True).click()
    expect(check.testid("review-body-baseline").filter(has_text="合成记录源")).to_have_count(1)
    expect(check.testid("review-body-baseline").filter(has_text="合成主睡眠手表")).to_have_count(1)
    expect(review_panel.get_by_text("同来源、设备和协议的历史记录日不足", exact=False)).to_be_visible()
    expect(review_panel.get_by_text("截止时尚无此指标的可用记录。", exact=True)).to_be_visible()
    current = check.active()
    with closing(Repository(check.database)) as repo:
        frozen = load_review(repo, current["id"], review_id)
        assert frozen["focus_preferences"] is None
        chest_profile = next(row for row in frozen["muscle_coverage"]["targets"] if row["target_id"] == CHEST)
        assert chest_profile["distinct_direct_sessions"] == 3 and len(chest_profile["inter_direct_exposure_intervals"]) == 2
        assert chest_profile["inter_direct_exposure_intervals"][0]["interval_seconds"] == 86400
        for row in frozen["actions"][:-1]:
            tracks = row["comparison_trajectories"]
            assert tracks
            refs = {ref for track in tracks for point in track["points"] for ref in point["record_refs"]}
            assert set(history[row["exercise_id"]]) & refs
        cutoff_label = review_panel.locator("small").filter(has_text="记录截止")
        reading = cutoff_label.inner_text()
        check.page.set_viewport_size({"width": 390 if mixed else 1440, "height": 844})
        expect(review_panel).to_have_attribute("data-review-id", review_id)
        expect(cutoff_label).to_have_text(reading)
        return {"adopted_mapping": True, "target_rows": 2, "comparable_chest_exercises": 3 if mixed else 1,
                "comparable_back_exercises": 1, "direct_sessions": 3, "direct_intervals": 2,
                "cutoff_visible": reading, "cutoff": frozen["cutoff_time"], "body_protocol_reference": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    results = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        for width in (1440, 390):
            with TemporaryDirectory(prefix="synthetic-frozen-mapping-") as directory, browser.new_context(
                    viewport={"width": width, "height": 844}) as context:
                folder = Path(directory)
                now = datetime.now(timezone.utc)
                mixed = width == 1440
                database, template, history = seed(folder, now, mixed=mixed)
                with isolated_app(args.root.resolve(), folder) as base:
                    context.route("http**/*", lambda route: route.continue_()
                                  if route.request.url.startswith(base + "/") else route.abort())
                    page = context.new_page()
                    try:
                        page.goto(base)
                        results[str(width)] = verify(BrowserCheck(page, database, args.output), template, history, now,
                                                     mixed=mixed, baseline=args.baseline)
                    except Exception:
                        (args.output / f"failure-{width}.txt").write_text(page.locator("body").inner_text()
                            + "\n" + (folder / "synthetic-streamlit.log").read_text())
                        raise
        results = {"chromium": browser.version, "synthetic_only": True, "results": results}
        browser.close()
    (args.output / "browser-results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
