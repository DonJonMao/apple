"""P3-01 through app.py, the real mobile workbench and the SQLite event log."""

from __future__ import annotations

import argparse
import json
import tempfile
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import BrowserCheck, isolated_app

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService

BENCH = "psa.ex.barbell_bench_press"


def fixture(database):
    historical = (datetime.now(ZoneInfo("Asia/Shanghai")) - timedelta(days=2)).replace(
        hour=10, minute=0, second=0, microsecond=0,
    )
    with closing(Repository(database)) as repo:
        svc = TrainingService(repo)
        bar = svc.create_equipment("合成杠铃", "barbell")
        condition = {
            "equipment_instance_id": bar["id"], "load_basis": "external_total_kg",
            "load_basis_confirmed": True, "side": "bilateral", "repetition_semantics": "full_repetitions",
            "rom_protocol": "synthetic-full-rom", "settings": {}, "settings_confirmed": True,
        }
        session = svc.start_session("合成历史卧推", started_at=historical.isoformat())
        bench = svc.add_exercise(session["id"], BENCH, condition)
        ids = []
        for index, reps in enumerate((8, 8, 7), 1):
            ended = historical + timedelta(minutes=index * 3)
            row = svc.add_set(bench["id"], {
                "completion_state": "completed", "load_value": 60, "load_unit": "kg", "reps": reps,
                "ended_at": ended.isoformat(), "quality_status": "acceptable", "pain_flag": False,
            })
            ids.append(row["set_uuid"])
        svc.end_session(session["id"], ended_at=(historical + timedelta(minutes=20)).isoformat())
        new = svc.create_exercise(
            "合成首次动作", "repetitions", "barbell", "external_total_kg",
            exercise_id="custom.synthetic-phase3-first",
        )
        target = {"load_value": 60, "load_unit": "kg", "load_basis": "external_total_kg",
                  "reps_min": 8, "reps_max": 8}
        template = svc.create_template("合成整场测试计划", [
            {"exercise_id": BENCH, "condition": condition, "targets": {"sets": [target] * 3}},
            {"exercise_id": new["exercise_id"], "condition": condition,
             "targets": {"sets": [{**target, "load_value": 20}]}},
        ])
        mismatch_exercise = svc.create_exercise(
            "合成器械差异动作", "repetitions", "barbell", "external_total_kg",
            exercise_id="custom.synthetic-phase3-mismatch",
        )
        other_history = svc.start_session("合成差异历史", started_at=historical.isoformat())
        historical_action = svc.add_exercise(other_history["id"], mismatch_exercise["exercise_id"], condition)
        mismatch_row = svc.add_set(historical_action["id"], {"completion_state": "completed",
            "load_value": 30, "load_unit": "kg", "reps": 5,
            "ended_at": (historical + timedelta(minutes=3)).isoformat()})
        svc.end_session(other_history["id"], ended_at=(historical + timedelta(minutes=10)).isoformat())
        second_bar = svc.create_equipment("合成另一杠铃", "barbell")
        mismatch_template = svc.create_template("合成器械差异计划", [{
            "exercise_id": mismatch_exercise["exercise_id"],
            "condition": {**condition, "equipment_instance_id": second_bar["id"]},
            "targets": {"sets": [{**target, "load_value": 30}]}},
        ])
        assert not repo.one("SELECT 1 FROM health_sample")
        assert not repo.one("SELECT 1 FROM training_event WHERE entity_type='anatomy_mapping'")
        return {"primary": (template["id"], session["id"], ids), "date": historical.strftime("%Y/%-m/%-d"),
                "incompatible": (mismatch_template["id"], other_history["id"], mismatch_row["set_uuid"])}


def open_plan(check, template_id):
    check.click("open-plan")
    selector = check.frame.get_by_label("已有计划", exact=True)
    closed = check.frame.locator("details:not([open]) > summary").filter(has_text="使用已有计划")
    if closed.count():
        closed.click()
    selector.select_option(template_id)
    check.click("start-session")
    check.wait(lambda: check.testid("training-workbench").is_visible())
    check.wait(lambda: check.testid("session-review").get_attribute("data-review-status") == "ready",
               "persisted whole-session review")


def open_review_details(check):
    detail = check.testid("review-detail")
    if detail.count() and detail.get_attribute("open") is None:
        detail.locator("summary").first.click()


def verify(check, template_id, history_id, history_rows, history_date):
    open_plan(check, template_id)
    session = check.active()
    bench, new = session["exercises"]
    summary = check.testid("session-review")
    review_id = summary.get_attribute("data-review-id")
    assert review_id
    assert "核对今日状态" in summary.inner_text()
    assert bench["exercise"]["name"] in check.action("record-next").inner_text()
    assert check.action("record-next").get_attribute("data-set-id") == bench["sets"][0]["set_uuid"]
    open_review_details(check)
    assert check.testid("review-muscle-coverage").count() == 1
    coverage = check.testid("review-muscle-coverage").inner_text()
    assert "肌群映射尚未审核，暂不能计算直接组和间接组" in coverage, coverage
    no_candidate = check.testid("review-no-candidate").inner_text()
    assert "可继续记录实际情况" in no_candidate and "可沿用原计划" not in no_candidate
    assert "60 kg × 8 次 × 3 组" in check.testid(f"original-plan-{bench['id']}").inner_text()
    assert "20 kg × 8 次 × 1 组" in check.testid(f"original-plan-{new['id']}").inner_text()
    previous = check.testid(f"previous-actual-{bench['id']}").inner_text()
    assert "上次实际完成" in previous and history_date in previous
    assert "第 3 组 · 60 kg × 7 次" in previous
    assert "首次记录" in check.testid(f"previous-actual-{new['id']}").inner_text()
    def navigation(width):
        return (check.page.get_by_role("button", name="菜单 · 训练", exact=False) if width <= 600 else
                check.page.get_by_role("radio", name="训练", exact=True))

    check.assert_widths("phase3_review", navigation=navigation)
    check.testid(f"exercise-card-{bench['id']}").screenshot(path=str(check.output / "bench-card-mobile.png"))
    check.click("review-history", bench["id"])
    history = check.testid("review-history-reference")
    assert history.get_attribute("data-history-session-id") == str(history_id)
    assert history_date in history.inner_text()
    assert [row.get_attribute("data-history-set-id") for row in history.locator("[data-history-set-id]").all()] == history_rows
    assert "60 kg × 7 次" in history.locator("[data-history-set-id]").nth(2).inner_text()
    check.click("history-back")
    check.click("advice", bench["id"])
    assert check.testid("no-numeric-option").is_visible()
    assert "当前没有获许可的数值选项" in check.testid("no-numeric-option").inner_text()
    assert not check.action("apply-review-option").count()
    check.click("history-back")
    actual = bench["sets"][0]["set_uuid"]
    check.fill_row(actual, load="60", quantity="8", rir="2")
    check.click("complete-set", actual)
    check.wait(lambda: check.testid("session-review").get_attribute("data-review-status") == "locked")
    assert check.testid("session-review").get_attribute("data-review-id") == review_id
    check.page.reload()
    check.wait(lambda: check.testid("training-workbench").is_visible(), "workbench restored after reload")
    check.wait(lambda: check.testid("session-review").get_attribute("data-review-status") == "locked")
    assert check.testid("session-review").get_attribute("data-review-id") == review_id
    assert not check.action("refresh-advice").count()
    assert check.row(actual).locator('[data-field="reps"]').input_value() == "8"
    stored = check.service_read(lambda svc: svc.get_session(session["id"]))
    rows = stored["exercises"][0]["sets"]
    assert [row["planned"]["reps_min"] for row in rows] == [8, 8, 8]
    assert [row["planned"]["reps_max"] for row in rows] == [8, 8, 8]
    assert rows[0]["completion_state"] == "completed" and rows[0]["reps"] == 8
    assert all(row["completion_state"] == "draft" for row in rows[1:])
    assert check.service_read(lambda svc: svc.conn.execute("SELECT COUNT(*) FROM current_training_advice").fetchone()[0]) == 0
    check.passed("P3-01", history_reference={"correct": 1, "action_instances_with_history": 1,
        "different_conditions": 0, "matching_reference_missing_from_page": 0},
        historical_set_trace={"correct": 1, "shown_action_references": 1, "matched_original_sets": 3},
        new_action_instances=1, same_review_after_reload=True, historical_values=[8, 8, 7],
        saved_plan_values=[8, 8, 8], no_numeric_option=True)


def verify_incompatible(check, template_id, history_id, history_row, history_date):
    check.click("home")
    open_plan(check, template_id)
    current_id = check.service_read(lambda svc: next(row["id"] for row in svc.list_sessions(active_only=True)
        if row["template_id"] == template_id))
    instance_id = check.service_read(lambda svc: svc.get_session(current_id)["exercises"][0]["id"])
    summary = check.testid(f"previous-actual-{instance_id}").inner_text()
    assert "有历史，条件不同" in summary and "30 kg × 5 次" in summary
    check.click("review-history", instance_id)
    history = check.testid("review-history-reference")
    assert history.get_attribute("data-history-session-id") == str(history_id)
    row = history.locator("[data-history-set-id]")
    assert row.get_attribute("data-history-set-id") == history_row and history_date in history.inner_text()
    row.locator("summary").click()
    assert "器械 · 历史" in row.inner_text()
    check.passed("P3-05-incompatible-only", condition_differences_visible=True, original_set_traceable=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--chromium")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory(prefix="synthetic-phase3-review-") as temporary:
        folder = Path(temporary)
        database = folder / ".local/healthzip.sqlite3"
        manifest = fixture(database)
        with isolated_app(root, folder) as base, sync_playwright() as playwright:
            options = {"executable_path": args.chromium} if args.chromium else {}
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"], **options)
            context = browser.new_context(viewport={"width": 390, "height": 844})
            context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            check = BrowserCheck(page, database, output)
            try:
                page.goto(base)
                page.get_by_role("button", name="开始训练", exact=True).click()
                check.wait(lambda: check.testid("strength-home").is_visible(), "strength home")
                verify(check, *manifest["primary"], manifest["date"])
                verify_incompatible(check, *manifest["incompatible"], manifest["date"])
                assert not errors, errors
                (output / "browser-results.json").write_text(json.dumps({
                    "entrypoint": "app.py", "browser": browser.version, "synthetic_only": True,
                    "history_reference": {"correct": 1, "action_instances_with_history": 2,
                        "different_conditions": 1, "matching_reference_missing_from_page": 0,
                        "action_instances_without_history": 1},
                    "historical_set_trace": {"correct": 2, "shown_action_references": 2, "matched_original_sets": 4},
                    "results": check.results,
                }, ensure_ascii=False, indent=2) + "\n")
                (output / "failure.txt").unlink(missing_ok=True)
                (output / "failure.png").unlink(missing_ok=True)
            except Exception:
                page.screenshot(path=str(output / "failure.png"))
                (output / "failure.txt").write_text(page.locator("body").inner_text() + "\n" +
                    (folder / "synthetic-streamlit.log").read_text() + "\n" + "\n".join(errors))
                raise
            finally:
                context.close()
                browser.close()


if __name__ == "__main__":
    main()
