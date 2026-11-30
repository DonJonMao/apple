"""Real product session-copy walkthrough using an isolated synthetic workspace."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/training"))

from playwright.sync_api import sync_playwright  # noqa: E402
from product_redesign_training_browser import RedesignCheck  # noqa: E402
from strength_workbench_browser_check import TRANSPORT_CONTROL, isolated_app  # noqa: E402

from healthzip.db.repository import Repository  # noqa: E402
from healthzip.training.service import TrainingService  # noqa: E402


def source_identity():
    names = ["src/healthzip/ui/strength_component/workbench.js",
             "src/healthzip/ui/training_bridge.py", "src/healthzip/training/service.py",
             "tools/session_copy_browser.py"]
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in names}


def fixture(database):
    today = datetime.now(ZoneInfo("Asia/Shanghai"))
    prior = (today - timedelta(days=today.weekday() + 6)).replace(hour=9, minute=0, second=0)
    with closing(Repository(database)) as repo:
        svc = TrainingService(repo)
        decoy = svc.start_session("同日较早另一场", started_at=(prior - timedelta(hours=2)).isoformat())
        svc.end_session(decoy["id"])
        session = svc.start_session("胸 A", started_at=prior.isoformat())
        for exercise_id, reps in [("psa.ex.smith_incline_press", [10, 9, 8]),
                                  ("psa.ex.cable_chest_fly", [12, 11]),
                                  ("psa.ex.cable_triceps_pushdown", [12, 10])]:
            exercise = svc.add_exercise(session["id"], exercise_id, {
                "load_basis": "plates_per_side_kg", "load_basis_confirmed": True,
            })
            for index, number in enumerate(reps):
                svc.add_set(exercise["id"], {"completion_state": "completed", "load_value": 30,
                    "load_unit": "kg", "reps": number, "rir": 2,
                    "ended_at": (prior + timedelta(minutes=index + 1)).isoformat()})
        svc.end_session(session["id"], ended_at=(prior + timedelta(minutes=50)).isoformat())
        return {"source": svc.get_session(session["id"]), "decoy_id": decoy["id"],
                "date": prior.date().isoformat(), "today": today.date().isoformat()}


class CopyCheck(RedesignCheck):
    def screenshot(self, name, *, full_page=False):
        # Capture the actual visible product viewport. A screenshot of the
        # entire tall iframe can contain clipped/blank compositor regions.
        iframe = self.frame.frame_element()
        iframe.evaluate("e=>e.scrollIntoView({block:'start'})")
        self.page.screenshot(path=str(self.output / name), full_page=full_page)

    def select_source(self, manifest):
        # The fixture's prior Tuesday can be in the preceding month.
        target = manifest["date"][:7]
        while True:
            title = self.frame.locator(".calendar-heading h2").inner_text()
            import re
            y, m = map(int, re.findall(r"\d+", title))
            month = f"{y}-{m:02}"
            if month == target:
                break
            self.click("prev-month" if month > target else "next-month")
        self.frame.locator(f'[data-date="{manifest["date"]}"]').click()
        self.idle()
        assert self.testid(f"session-card-{manifest['decoy_id']}").is_visible()
        self.click("open-session", manifest["source"]["id"])
        assert self.frame.locator(".topbar h1").inner_text() == "胸 A"
        self.screenshot("01-selected-chest-a.png")

    def run_before(self, manifest):
        self.select_source(manifest)
        assert self.action("copy-session").count() == 0
        self.passed("baseline_has_no_whole_session_copy", selected_session_id=manifest["source"]["id"])
        self.click("home")
        self.click("open-start")
        self.choose("上斜", "psa.ex.smith_incline_press")
        inst = self.active()["exercises"][0]
        self.click("history", inst["id"])
        source = manifest["source"]["exercises"][0]["sets"][0]
        self.click("copy-history", source["set_uuid"])
        saved = self.active()
        assert len(saved["exercises"]) == 1 and len(saved["sets"]) == 2
        assert saved["sets"][-1]["reps"] == 10 and saved["sets"][-1]["rir"] is None
        assert saved["completed_sets"] == 0
        self.screenshot("02-baseline-single-set-copy.png")
        self.passed("baseline_single_set_copy_only", copied_reps=10, completed_sets=0,
                    copied_exercises=1, rows_including_initial_blank=2)


    def run_after(self, manifest):
        original = self.service_read(lambda svc: svc.get_session(manifest["source"]["id"]))
        self.select_source(manifest)
        # Real double click delivers one stable pending business command.
        self.delay_next_save_receipt(None)
        self.action("copy-session").dblclick()
        self.wait(lambda: self.action("retry").count() > 0, timeout=15000)
        pending_id = self.frame.locator("#app").get_attribute("data-pending-id")
        assert len(self.service_read(lambda svc: svc.list_sessions(active_only=True))) == 1
        self.screenshot("02a-copy-receipt-timeout.png")
        self.action("retry").evaluate("e=>e.addEventListener('click',()=>{window.__transportTestGate=null},{capture:true,once:true})")
        self.action("retry").click()
        self.idle()
        assert self.frame.locator("#app").get_attribute("data-last-receipt-id") == pending_id
        self.passed("copy_timeout_same_id_retry", command_id=pending_id, copied_sessions=1)
        self.wait(lambda: self.testid("training-workbench").is_visible())
        copies = self.service_read(lambda svc: svc.list_sessions(active_only=True))
        assert len(copies) == 1
        copied = self.service_read(lambda svc: svc.get_session(copies[0]["id"]))
        assert copied["session_date"] == manifest["today"]
        assert copied["completed_sets"] == 0 and len(copied["exercises"]) == 3
        assert [[r["reps"] for r in i["sets"]] for i in copied["exercises"]] == [[10, 9, 8], [12, 11], [12, 10]]
        assert all(r["completion_state"] == "draft" and r["rir"] is None and r["weight_kg"] is None for r in copied["sets"])
        assert self.testid("copied-source").is_visible()
        self.screenshot("02-copied-today-three-exercises.png")
        self.passed("one_click_double_delivery_single_draft_session", session_id=copied["id"],
                    local_date=copied["session_date"], completed_sets=0, expected_reps=[[10, 9, 8], [12, 11], [12, 10]])
        second = copied["exercises"][0]["sets"][1]
        assert self.row(second["set_uuid"]).locator('[data-field="reps"]').input_value() == "9"
        self.row(second["set_uuid"]).locator('[data-field="reps"]').fill("10")
        self.row(second["set_uuid"]).locator('[data-field="rir"]').fill("2")
        self.page.reload()
        self.wait(lambda: self.testid("training-workbench").is_visible(), timeout=60000)
        assert self.row(second["set_uuid"]).locator('[data-field="reps"]').input_value() == "10"
        self.complete_row(second["set_uuid"])
        actual = self.service_read(lambda svc: svc.get_session(copied["id"]))
        assert actual["completed_sets"] == 1 and actual["exercises"][0]["sets"][1]["reps"] == 10
        assert self.service_read(lambda svc: svc.get_session(original["id"])) == original
        self.screenshot("03-second-set-changed-to-ten.png")
        self.passed("edit_second_set_refresh_and_complete", old_reps=9, today_reps=10, rir=2,
                    source_unchanged=True, completed_sets=1, draft_refresh=True)
        # Source reference opens exactly that session, including same-day decoy.
        self.click("open-copy-source", original["id"])
        assert self.testid("training-detail").is_visible()
        assert self.row(original["exercises"][0]["sets"][1]["set_uuid"]).inner_text()
        self.click("copy-session")
        assert self.testid("copy-session-choice").is_visible()
        self.screenshot("04-active-session-choice.png")
        self.click("continue-copy-active", copied["id"])
        assert self.testid("training-workbench").is_visible()
        assert len(self.service_read(lambda svc: svc.list_sessions())) == 3
        self.passed("continue_existing_without_merging", session_id=copied["id"])
        self.click("open-copy-source", original["id"])
        self.click("copy-session")
        self.click("copy-session-separate")
        self.wait(lambda: self.testid("training-workbench").is_visible())
        sessions = self.service_read(lambda svc: svc.list_sessions(active_only=True))
        assert len(sessions) == 2
        newer = next(s for s in sessions if s["id"] != copied["id"])
        self.passed("separate_copy_preserves_original_draft", original_active_id=copied["id"],
                    separate_id=newer["id"])
        self.geometry("copied-session")
        # Complete the normal end flow with remaining drafts retained.
        self.click("open-finish")
        self.click("confirm-end")
        self.wait(lambda: self.testid("training-detail").is_visible())
        ended = self.service_read(lambda svc: svc.get_session(newer["id"]))
        assert ended["session_status"] == "completed" and ended["completed_sets"] == 0
        assert self.service_read(lambda svc: svc.get_session(copied["id"])) == actual
        self.screenshot("05-ended-independent-copy.png")
        self.passed("end_session_preserves_drafts_and_actual_facts", ended_id=newer["id"], completed_sets=0)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--before", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    output = args.output.resolve()
    hashes = source_identity()
    with tempfile.TemporaryDirectory(prefix="session-copy-browser-") as temp:
        folder = Path(temp)
        database = folder / ".local/healthzip.sqlite3"
        database.parent.mkdir()
        manifest = fixture(database)
        with isolated_app(ROOT, folder) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width": 390, "height": 844}, record_video_dir=str(output / "video"))
            context.add_init_script(TRANSPORT_CONTROL.replace(
                "receipt?.action === 'save_set'", "['save_set','copy_session'].includes(receipt?.action)"))
            context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(base + "/?workspace=strength")
            check = CopyCheck(page, database, output)
            completed, failure = False, None
            try:
                check.wait(lambda: check.testid("strength-home").is_visible(), timeout=60000)
                (check.run_before if args.before else check.run_after)(manifest)
                assert not errors, errors
                completed = True
            except Exception as exc:
                failure = str(exc)
                page.screenshot(path=str(output / "failure.png"), full_page=True)
                raise
            finally:
                (output / "browser.json").write_text(json.dumps({"synthetic_only": True,
                    "fixture": manifest, "completed": completed, "failure": failure,
                    "results": check.results, "browser_errors": errors,
                    "source_before": hashes, "source_after": source_identity(),
                    "physical_safari_tested": False}, ensure_ascii=False, indent=2))
                (output / "streamlit.log").write_bytes((folder / "synthetic-streamlit.log").read_bytes())
                context.close()
                if page.video:
                    Path(page.video.path()).rename(output / "session-copy-demo.webm")
                browser.close()


if __name__ == "__main__":
    main()
