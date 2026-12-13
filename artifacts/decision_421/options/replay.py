"""Controlled permission branch, using the real app, database and progression rules."""
from __future__ import annotations

import argparse
import gzip
import json
import shutil
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import BrowserCheck, isolated_app
from training_reader_browser import picture, read_issues

from healthzip.advice import save_profile
from healthzip.ai.muscle_judgment import existing_candidates
from healthzip.db.repository import Repository
from healthzip.state_log import save_state
from healthzip.training.current import save_equipment_loads
from healthzip.training.service import TrainingService
from tests.integration.test_review_candidate_flow import synthetic_authority
from tests.muscle_judgment_fixture import BENCH, training_clock

TARGET = {"load_basis": "external_total_kg", "load_value": 60, "load_unit": "kg", "reps_min": 8, "reps_max": 12, "rir": 2}


def seed(folder, db, unknown, warmup):
    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(folder)
        with closing(Repository(db)) as repo:
            service = TrainingService(repo)
            equipment = service.create_equipment("测试卧推架", "barbell")
            condition = {"equipment_instance_id": equipment["id"], "load_basis": "external_total_kg",
                         "load_basis_confirmed": True, "side": "both", "repetition_semantics": "simultaneous",
                         "rom_protocol": "synthetic-full-range", "settings": {"position": "fixed"},
                         "settings_confirmed": True, "reference_protocol": {"protocol_id": "standard",
                         "version": "1", "reference_policy_id": "first_work_set", "effort_protocol": "self_reported_RIR",
                         "tempo": "controlled", "rest_protocol": "180s"}}
            past = datetime.now(timezone.utc) - timedelta(days=6)
            with training_clock(past) as clock:
                old = service.start_session("上次训练")
                instance = service.add_exercise(old["id"], BENCH, condition)
                start = past + timedelta(minutes=1)
                end = start + timedelta(seconds=40)
                clock[0] = end
                previous = service.add_set(instance["id"], {"completion_state": "completed", "load_value": 60,
                    "load_unit": "kg", "reps": 12, "rir": 2, "quality_status": "acceptable", "pain_flag": False,
                    "stop_reason": "target_rir", "started_at": start.isoformat(), "ended_at": end.isoformat()})
                clock[0] = end + timedelta(minutes=2)
                service.end_session(old["id"])
            save_profile(repo, {"training_goal": "strength"})
            sets = [TARGET]
            if warmup:
                sets = [{"set_type": "warmup", "load_value": 20, "load_unit": "kg", "reps_min": 5}, TARGET]
                service.start_session("另一场训练")
            template = service.create_template("卧推", [{"exercise_id": BENCH, "condition": condition,
                                                    "targets": {"sets": sets}}])
            day = service.start_session("今天训练", template_id=template["id"])
            action = service.get_session(day["id"])["exercises"][0]
            save_equipment_loads(repo, action["id"], [50, 55, 60, 65], load_unit="kg")
            if not unknown:
                save_state(repo, fatigue=0, soreness=0, pain="denied")
            if warmup:
                other = service.create_equipment("备用卧推架", "barbell")
                same_name = service.add_exercise(day["id"], BENCH, {**condition, "equipment_instance_id": other["id"]})
                skipped = service.add_set(same_name["id"], {"completion_state": "skipped"}, planned=TARGET)
                assert skipped["completion_state"] == "skipped"
            return action["id"], service.get_set(action["sets"][-1]["set_uuid"]), previous


def dump(path, data):
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if path.suffix == ".gz":
        path.write_bytes(gzip.compress(text.encode()))
    else:
        path.write_text(text)


def changes(check):
    return check.service_read(lambda svc: {
        "groups": [dict(r) for r in svc.repo.rows(
            "SELECT set_uuid, revision, planned_json, load_value, load_unit, reps, rir, completion_state FROM strength_set")],
        "edits": [dict(r) for r in svc.repo.rows(
            "SELECT action, recorded_at, status, result_json FROM training_event WHERE action IN"
            "('apply_session_review_option','update_set_target','edit_set','delete_set') ORDER BY rowid")]})


def verify(browser, output, mode, after, seed_dir):
    output.mkdir(parents=True, exist_ok=True)
    result = {"mode": mode, "controlled_permission": mode != "unlicensed", "after": after}
    with TemporaryDirectory() as temporary:
        folder = Path(temporary)
        db = folder / ".local/healthzip.sqlite3"
        unknown = mode == "unknown"
        warmup = mode == "warmup"
        cache = seed_dir / (mode if warmup or unknown else "answered")
        marker = cache / "synthetic_input.json"
        if not marker.exists():
            cache.mkdir(parents=True)
            dump(marker, seed(cache, cache / ".local/healthzip.sqlite3", unknown, warmup))
        action, original, previous = json.loads(marker.read_text())
        db.parent.mkdir()
        shutil.copyfile(cache / ".local/healthzip.sqlite3", db)
        if mode != "unlicensed":
            with pytest.MonkeyPatch.context() as patch:
                patch.chdir(folder)
                synthetic_authority(folder / ".local/knowledge", "external_total_kg",
                                    actions=None if mode == "multiple" else ["heavier_lower_reps"])
        uid = original["set_uuid"]
        dump(output / "input.json", {"action_id": action, "original": original, "previous": previous})
        with isolated_app(Path.cwd(), folder) as base:
            context = browser.new_context(viewport={"width": 390, "height": 844})
            context.route("http**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.set_default_timeout(10000)
            check = BrowserCheck(page, db, output)

            def state(status):
                check.wait(lambda: check.testid("session-review").get_attribute("data-review-status") == status, status)

            def capture(label):
                text = check.frame.locator("#app").inner_text()
                (output / (label + ".txt")).write_text(text)
                sizes = [(390, False)]
                if mode == "multiple" and label in {"review", "advice"}:
                    sizes += [(1440, False), (320, False), (390, True)]
                result[label] = [picture(check, label, w, zoom) for w, zoom in sizes]
                for metrics in result[label]:
                    assert metrics["width"] >= metrics["scroll"] and metrics["page_width"] >= metrics["page_scroll"]
                    if after:
                        assert not metrics["badControls"], metrics["badControls"]
                return text

            try:
                page.goto(base + "/?workspace=strength")
                session_id = str(original["session_id"])
                check.wait(lambda: check.action("open-session", session_id).first.is_visible(), "active session")
                check.click("open-session", session_id)
                state("ready")
                signed, = read_issues(db)
                dump(output / "signed.json.gz", signed)
                candidates = existing_candidates(signed["actions"])
                result["candidates"] = candidates
                assert len(candidates) == {"unlicensed": 0, "multiple": 2}.get(mode, 1)
                assert all(c["target_set_uuid"] == uid and c["load"] == 65 and c["reps"] == 8 and
                           c["source_set_id"] == previous["set_uuid"] for c in candidates)
                result["before"] = changes(check)
                result["summary"] = check.testid("today-reading").inner_text()
                capture("review")
                if warmup:
                    first = check.service_read(lambda svc: svc.get_session_exercise(action)["sets"][0])
                    assert first["set_type"] == "warmup"
                    assert check.action("record-next").first.get_attribute("data-set-id") == first["set_uuid"]
                    if after:
                        assert check.action("view-review-options").get_attribute("data-set-id") == uid
                        assert "第 1 个工作组" in check.action("view-review-options").inner_text()
                if after:
                    assert ("本组有可选进阶" in result["summary"]) == bool(candidates)
                    if unknown:
                        assert "先核对疲劳" in result["summary"] and "状态未变" not in result["summary"]
                    else:
                        assert "上限" in result["summary"] and "12 次" in result["summary"]
                    if mode == "apply":
                        check.testid("review-groups").locator(":scope > summary").click()
                        evidence = check.testid("review-group")
                        assert evidence.get_attribute("data-set-id") == uid
                        assert int(evidence.get_attribute("data-revision")) == original["revision"]
                        evidence.locator(":scope > summary").click()
                        source = evidence.locator("[data-source-id]")
                        assert source.get_attribute("data-source-id") == previous["set_uuid"]
                        assert int(source.get_attribute("data-revision")) == previous["revision"]
                        assert "实际休息未填" in source.inner_text() and "约定休息 180 秒" in evidence.inner_text()
                        result["group"] = evidence.inner_text()
                        evidence.scroll_into_view_if_needed()
                        check.screenshot("group.png")
                        check.testid("review-groups").locator(":scope > summary").click()
                check.fill_row(uid, load="57.5", quantity="9", rir="1")
                entry = "view-review-options" if after and candidates else "advice"
                check.click(entry, action)
                detail = capture("advice")
                options = check.action("apply-review-option")
                assert options.count() == len(candidates)
                if after and candidates:
                    assert "60 kg × 8–12 次" in detail and "65 kg × 8 次" in detail
                    assert "60 kg × 12 次" in detail and "暂不采纳" in detail
                    assert "最优" not in detail
                    if mode == "multiple":
                        assert "双进阶" in detail and "较高负荷" in detail
                        options.last.scroll_into_view_if_needed()
                        check.screenshot("second-choice.png")
                    for c in candidates:
                        card = check.frame.locator(f'[data-candidate-id="{c["id"]}"]')
                        assert card.get_attribute("data-source-id") == previous["set_uuid"]
                        assert int(card.get_attribute("data-source-revision")) == previous["revision"]
                        assert card.locator("button").get_attribute("data-id") == uid
                        assert "第 1 个工作组" in card.locator("h3").inner_text()
                        if mode == "apply":
                            card.locator("details > summary").click()
                            assert previous["set_uuid"] in card.inner_text()
                            result["rule"] = card.inner_text()
                            card.scroll_into_view_if_needed()
                            check.screenshot("rule.png")
                elif not candidates:
                    assert "65 kg" not in detail and "65 kg" not in result["summary"]
                check.click("keep-plan" if after and candidates else "history-back")
                result["closed"] = changes(check)
                assert result["closed"] == result["before"]
                if mode in {"apply", "pain", "plan", "multiple", "warmup"}:
                    check.click(entry, action)
                    if mode in {"pain", "plan"}:
                        with closing(Repository(db)) as repo:
                            if mode == "pain":
                                save_state(repo, pain="reported", muscle="左胸")
                            else:
                                TrainingService(repo).update_set_target(uid, {**TARGET, "reps_min": 10},
                                                                        base_revision=original["revision"])
                    result["before_click"] = changes(check)
                    options.last.click()
                    check.idle()
                    if mode in {"pain", "plan"}:
                        assert check.frame.locator("#app").get_attribute("data-last-receipt-status") == "error"
                        assert not options.count()
                        result["error"] = check.frame.locator('[role="alert"]').first.inner_text()
                        capture("expired")
                        if after:
                            assert ("状态记录" if mode == "pain" else "计划已") in result["error"]
                        check.click("history-back")
                    state("stale")
                result["after_click"] = changes(check)
                if mode in {"apply", "multiple", "warmup"}:
                    edits = result["after_click"]["edits"][len(result["before_click"]["edits"]):]
                    untouched = [row for row in result["before_click"]["groups"] if row["set_uuid"] != uid]
                    assert untouched == [row for row in result["after_click"]["groups"] if row["set_uuid"] != uid]
                    assert [e["action"] for e in edits] == ["update_set_target", "apply_session_review_option"]
                    adoption = json.loads(edits[-1]["result_json"])["adoption"]
                    assert adoption["candidate_id"] == candidates[-1]["id"] and adoption["target_set_uuid"] == uid
                    assert adoption["source_set_id"] == previous["set_uuid"]
                else:
                    assert result["after_click"] == result.get("before_click", result["before"])
                saved = check.service_read(lambda svc: svc.get_set(uid))
                assert not any(saved.get(k) is not None for k in ("load_value", "reps", "rir"))
                assert saved["completion_state"] == "draft"
                expected = {**TARGET, "load_value": 65, "reps_max": 8} if mode in {"apply", "multiple", "warmup"} else (
                    {**TARGET, "reps_min": 10} if mode == "plan" else TARGET)
                assert saved["planned"] == expected
                row = check.row(uid)
                result["draft"] = [row.locator(f'[data-field="{k}"]').input_value() for k in ("load_value", "reps", "rir")]
                assert result["draft"] == ["57.5", "9", "1"]
                row.scroll_into_view_if_needed()
                check.screenshot("draft.png")
                if mode == "pain":
                    check.click("refresh-advice")
                    state("ready")
                    result["new_summary"] = check.testid("today-reading").inner_text()
                    assert not check.action("view-review-options").count() and "不适" in result["new_summary"]
                    capture("pain")
                    dump(output / "refreshed.json.gz", read_issues(db)[-1])
                assert read_issues(db)[0] == signed and not errors
                return result
            except Exception:
                check.screenshot("failure.png")
                (output / "failure.txt").write_text(str(errors) + "\n".join(f.locator("body").inner_text()
                    for f in page.frames) + (folder / "synthetic-streamlit.log").read_text())
                raise
            finally:
                context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--chromium")
    parser.add_argument("--seed-dir", type=Path, required=True)
    parser.add_argument("--after", action="store_true")
    parser.add_argument("--modes", nargs="+", default=["apply", "unlicensed", "pain", "plan", "multiple", "unknown", "warmup"])
    args = parser.parse_args()
    with sync_playwright() as api:
        browser = api.chromium.launch(executable_path=args.chromium, headless=True, args=["--no-sandbox"])
        for mode in args.modes:
            out = args.output.resolve() / mode
            data = verify(browser, out, mode, args.after, args.seed_dir.resolve())
            dump(out / "receipt.json", dict(data, browser=browser.version, model_calls=0))
            print(mode, data.get("error", ""), data["draft"], flush=True)
        browser.close()
