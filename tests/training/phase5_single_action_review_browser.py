"""Read and trace single-action pretraining coverage through the real workbench."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from phase3_session_review_browser import open_plan, open_review_details
from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import BrowserCheck, isolated_app

from healthzip.db.repository import Repository
from healthzip.science.contracts import instant
from healthzip.training.service import TrainingService
from healthzip.training.session_review import load_review
from healthzip.training.session_review_facts import _phase2_series

BENCH = "psa.ex.barbell_bench_press"
CHEST = "muscle.pectoralis_major"
EXERCISE_LABEL = "杠铃平板卧推"
COVERAGE_LABEL = f"可比训练记录仅覆盖{EXERCISE_LABEL}，肌群层面的证据有限。"


def fixture(database):
    at = (datetime.now(ZoneInfo("Asia/Shanghai")) - timedelta(days=3)).replace(
        hour=10, minute=0, second=0, microsecond=0,
    )
    with closing(Repository(database)) as repo:
        service = TrainingService(repo)
        bar = service.create_equipment("合成杠铃", "barbell")
        condition = {
            "equipment_instance_id": bar["id"], "load_basis": "external_total_kg",
            "load_basis_confirmed": True, "side": "bilateral", "repetition_semantics": "full_repetitions",
            "rom_protocol": "synthetic-full-rom", "settings": {}, "settings_confirmed": True,
            "reference_protocol": {"protocol_id": "synthetic-single-action", "version": "1",
                "reference_policy_id": "first_work_set", "effort_protocol": "rir-2", "tempo": "regular",
                "rest_protocol": "user-180s"},
        }
        history = []
        for offset, reps in enumerate((7, 8)):
            started = at + timedelta(days=offset)
            session = service.start_session("合成历史卧推", started_at=started.isoformat())
            action = service.add_exercise(session["id"], BENCH, condition)
            row = service.add_set(action["id"], {"completion_state": "completed", "set_type": "work",
                "load_value": 60, "load_unit": "kg", "reps": reps, "rir": 2,
                "started_at": (started + timedelta(minutes=3)).isoformat(),
                "ended_at": (started + timedelta(minutes=4)).isoformat()})
            service.end_session(session["id"], ended_at=(started + timedelta(minutes=20)).isoformat())
            history.append({"session_id": session["id"], "action_id": action["id"], "set_uuid": row["set_uuid"],
                            "reps": reps, "started_at": started.isoformat()})
        target = {"load_value": 60, "load_unit": "kg", "load_basis": "external_total_kg",
                  "reps_min": 8, "reps_max": 8}
        template = service.create_template("合成胸大肌单动作计划", [
            {"exercise_id": BENCH, "condition": condition, "targets": {"sets": [target]}},
        ], template_goals={"muscle_target_ids": [CHEST]})
        return template["id"], history


def verify(check, template_id, history, *, baseline):
    check.page.get_by_role("button", name="开始训练", exact=True).click()
    check.wait(lambda: check.testid("strength-home").is_visible(), "strength home")
    open_plan(check, template_id)
    session = check.active()
    action, = session["exercises"]
    summary = check.testid("session-review")
    review_id = summary.get_attribute("data-review-id")
    expect(summary.get_by_text("训练前回顾", exact=True)).to_be_visible()
    open_review_details(check)
    summary.get_by_text("本场训练目标", exact=True).click()
    expect(summary.get_by_text("目标肌群 · 胸大肌（模板）", exact=True)).to_be_visible()
    expect(check.testid("review-muscle-coverage")).to_contain_text("肌群映射尚未审核")
    limitation = check.testid("review-single-exercise-coverage")
    if baseline:
        expect(limitation).to_have_count(0)
        assert "肌群层面的证据有限" not in summary.inner_text()
    else:
        expect(limitation).to_have_text(COVERAGE_LABEL)
        expect(limitation).to_be_visible()

    latest = history[-1]
    expect(check.testid(f"previous-actual-{action['id']}")).to_contain_text("60 kg × 8 次")
    check.click("review-history", action["id"])
    reference = check.testid("review-history-reference")
    expect(reference).to_have_attribute("data-history-session-id", str(latest["session_id"]))
    original_group = reference.locator("[data-history-set-id]")
    expect(original_group).to_have_attribute("data-history-set-id", latest["set_uuid"])
    expect(original_group).to_contain_text("60 kg × 8 次")
    expect(check.frame.get_by_text(EXERCISE_LABEL, exact=True)).to_be_visible()
    check.click("history-back")
    expect(summary).to_have_attribute("data-review-id", review_id)

    with closing(Repository(check.database)) as repo:
        service = TrainingService(repo)
        review = load_review(repo, session["id"], review_id)
        assert review["goals"]["muscle_target_ids"] == [CHEST]
        scope = review["muscle_coverage"].get("comparable_exercises")
        assert scope == (None if baseline else [{"exercise_id": BENCH, "exercise_name": EXERCISE_LABEL}])
        frozen_action, = review["actions"]
        assert (frozen_action["instance_id"], frozen_action["exercise_id"]) == (action["id"], BENCH)
        frozen_group, = frozen_action["history"]["records"]
        assert frozen_group["set_uuid"] == latest["set_uuid"]
        cutoff = instant(review["cutoff_time"])
        observed = service.history_as_of(cutoff_time=review["cutoff_time"])
        events = service.events_as_of(cutoff_time=review["cutoff_time"])
        trajectories = _phase2_series(service, observed, events, [action], cutoff - timedelta(days=30),
                                     cutoff, "Asia/Shanghai")
        series, = trajectories[action["id"]]
        qualified_set_ids = [ref for point in series["points"] for ref in point["record_refs"]]
        assert set(qualified_set_ids) == {row["set_uuid"] for row in history}
        assert all(point["comparison_eligible"] for point in series["points"])
        assert service.get_set(latest["set_uuid"])["session_exercise_id"] == latest["action_id"]
    return {"cutoff_time": review["cutoff_time"], "target_id": CHEST,
            "qualifying_trajectory_count": 1, "qualified_set_ids": qualified_set_ids,
            "review_id": review_id, "current_action_id": action["id"], "exercise_id": BENCH,
            "persisted_comparable_exercises": scope,
            "historical_action": latest, "on_screen_coverage": None if baseline else limitation.inner_text(),
            "on_screen_mapping": check.testid("review-muscle-coverage").inner_text(),
            "original_action_and_group_read_back": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline", action="store_true")
    args = parser.parse_args()
    root, output = args.app_root.resolve(), args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    results = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        for width in (1440, 390):
            with TemporaryDirectory(prefix="synthetic-single-action-coverage-") as directory, browser.new_context(
                    viewport={"width": width, "height": 844}) as context:
                folder = Path(directory)
                database = folder / ".local/healthzip.sqlite3"
                template_id, history = fixture(database)
                with isolated_app(root, folder) as base:
                    context.route("http**/*", lambda route: route.continue_()
                                  if route.request.url.startswith(base + "/") else route.abort())
                    page = context.new_page()
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    try:
                        page.goto(base)
                        results[str(width)] = verify(BrowserCheck(page, database, output), template_id, history,
                                                     baseline=args.baseline)
                        assert not errors, errors
                    except Exception:
                        (output / f"failure-{width}.txt").write_text(page.locator("body").inner_text() + "\n" +
                            (folder / "synthetic-streamlit.log").read_text() + "\n" + "\n".join(errors))
                        page.screenshot(path=output / f"failure-{width}.png")
                        raise
        measured = ("app.py", "src/healthzip/training/session_review_facts.py",
                    "src/healthzip/ui/strength_component/workbench.js")
        receipt = {"entrypoint": "app.py", "synthetic_only": True, "baseline": args.baseline,
            "app_checkout_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
            "app_file_sha256": {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in measured},
            "browser": browser.version, "results": results}
        browser.close()
    (output / "browser-results.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
