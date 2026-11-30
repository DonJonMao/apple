"""Isolated Chromium reproduction and acceptance of special-group copying."""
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
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests/training"))

from playwright.sync_api import sync_playwright  # noqa: E402
from product_redesign_training_browser import RedesignCheck  # noqa: E402
from strength_workbench_browser_check import TRANSPORT_CONTROL, isolated_app  # noqa: E402

from healthzip.db.repository import Repository  # noqa: E402
from healthzip.training.service import TrainingService  # noqa: E402
from tests.integration.test_session_copy_relations import check_relations, special_session  # noqa: E402


def source_identity(app_root):
    names = ["src/healthzip/training/service.py", "src/healthzip/ui/training_bridge.py",
        "src/healthzip/ui/strength_component/workbench.js", "src/healthzip/ui/strength_component/workbench.css"]
    return {name: hashlib.sha256((app_root / name).read_bytes()).hexdigest() for name in names}


class SpecialCheck(RedesignCheck):
    def screenshot(self, name, **kwargs):
        self.frame.frame_element().evaluate("e=>e.scrollIntoView({block:'start'})")
        self.page.screenshot(path=str(self.output / name))

    def open_source(self, source):
        if not self.testid("strength-home").is_visible():
            self.click("home")
        self.frame.locator('[data-date="2026-11-24"]').click()
        self.idle()
        self.click("open-session", source["id"])

    def run_copy(self, source, before):
        self.open_source(source)
        self.screenshot("01-source-special-groups.png")
        # A real lost receipt + native doubleclick exercises the same ledger as ordinary copy.
        self.delay_next_save_receipt(None)
        self.action("copy-session").dblclick()
        self.wait(lambda: self.action("retry").count(), timeout=18000)
        pending_id = self.frame.locator("#app").get_attribute("data-pending-id")
        self.screenshot("01a-copy-receipt-timeout.png")
        self.action("retry").evaluate("e=>e.addEventListener('click',()=>{window.__transportTestGate=null},{capture:true,once:true})")
        self.action("retry").click()
        self.idle()
        assert self.frame.locator("#app").get_attribute("data-last-receipt-id") == pending_id
        sessions = self.service_read(lambda svc: svc.list_sessions(active_only=True))
        assert len(sessions) == 1
        copied = self.service_read(lambda svc: svc.get_session(sessions[0]["id"]))
        self.results["copied_relation_fields"] = [{k: row[k] for k in (
            "set_uuid", "relation_kind", "relation_group_id", "parent_set_uuid", "completion_state", "rir", "rir_qualifier")}
            for row in copied["sets"]]
        (self.output / "copied-draft.json").write_text(json.dumps(copied, ensure_ascii=False, indent=2))
        self.screenshot("02-copied-special-groups.png")
        if before:
            assert all(r["relation_kind"] is None and r["relation_group_id"] is None and r["parent_set_uuid"] is None for r in copied["sets"])
            self.passed("reproduced_all_special_relations_lost", source_relations=4, copied_relations=0)
            return
        check_relations(source, copied)
        assert self.frame.locator('[data-relation-kind="superset"]').count() == 2
        assert self.frame.locator('[data-relation-kind="drop"]').count() == 2
        assert copied["session_date"] == datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        self.page.reload()
        self.wait(lambda: self.testid("training-workbench").is_visible(), timeout=60000)
        assert self.frame.locator('[data-relation-kind="superset"]').count() == 2
        assert self.frame.locator('[data-relation-kind="drop"]').count() == 2
        assert self.service_read(lambda svc: svc.get_session(copied["id"])) == copied
        self.passed("special_relationships_survive_copy_retry_and_refresh", completed_sets=0,
            command_id=pending_id,
            source_unchanged=self.service_read(lambda svc: svc.get_session(source["id"])) == source)
        self.geometry("special-copy")
        self.page.set_viewport_size({"width": 1440, "height": 1600})
        self.screenshot("02a-copied-relations-desktop.png")
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.row(copied["exercises"][0]["sets"][2]["set_uuid"]).scroll_into_view_if_needed()
        self.page.screenshot(path=str(self.output / "02b-drop-chain-mobile.png"))
        self.row(copied["exercises"][1]["sets"][0]["set_uuid"]).scroll_into_view_if_needed()
        self.page.screenshot(path=str(self.output / "02c-cross-exercise-superset-mobile.png"))
        second = copied["exercises"][0]["sets"][1]
        self.fill_row(second["set_uuid"], load="25", quantity="10", rir="2")
        self.complete_row(second["set_uuid"])
        self.click("set-menu", copied["exercises"][1]["sets"][0]["set_uuid"])
        self.click("delete-set", copied["exercises"][1]["sets"][0]["set_uuid"])
        self.click("confirm-delete-set")
        self.click("open-finish")
        self.click("confirm-end")
        self.wait(lambda: self.testid("training-detail").is_visible())
        assert self.service_read(lambda svc: svc.get_session(copied["id"]))["completed_sets"] == 1
        assert self.service_read(lambda svc: svc.get_session(source["id"])) == source
        self.screenshot("03-independent-edit-delete-end.png")
        self.passed("edit_delete_and_end_copy_leave_original_exact")
        # A previous-day unfinished session must show its actual start date, without today wording.
        yesterday = datetime.now(ZoneInfo("Asia/Shanghai")) - timedelta(days=1)
        active = self.service_read(lambda svc: svc.start_session("跨日未结束", started_at=yesterday.isoformat()))
        self.open_source(source)
        self.click("copy-session")
        choice = self.action("continue-copy-active", active["id"])
        assert "继续这场训练" in choice.inner_text() and "继续今天" not in choice.inner_text()
        assert str(yesterday.day) in choice.inner_text()
        self.screenshot("04-continue-prior-day.png")
        self.click("continue-copy-active", active["id"])
        self.passed("previous_day_resume_uses_real_date_and_neutral_label", started_at=active["started_at"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--before", action="store_true")
    parser.add_argument("--app-root", type=Path, default=ROOT)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    output = args.output.resolve()
    app_root = args.app_root.resolve()
    before_source = source_identity(app_root)
    with tempfile.TemporaryDirectory(prefix="special-session-copy-") as temp:
        folder = Path(temp)
        database = folder / ".local/healthzip.sqlite3"
        database.parent.mkdir()
        with closing(Repository(database)) as repo:
            source = special_session(TrainingService(repo))
        with isolated_app(app_root, folder) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width": 390, "height": 844}, record_video_dir=str(output / "video"))
            context.add_init_script(TRANSPORT_CONTROL.replace("receipt?.action === 'save_set'", "['save_set','copy_session'].includes(receipt?.action)"))
            context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(base + "/?workspace=strength")
            check = SpecialCheck(page, database, output)
            complete, failure = False, None
            try:
                check.wait(lambda: check.testid("strength-home").is_visible(), timeout=60000)
                check.run_copy(source, args.before)
                assert not errors
                complete = True
            except Exception as exc:
                failure = str(exc)
                page.screenshot(path=str(output / "failure.png"))
                raise
            finally:
                (output / "browser.json").write_text(json.dumps({"complete": complete,
                    "before_mode": args.before, "synthetic_only": True, "failure": failure,
                    "app_root": str(app_root), "physical_phone_tested": False,
                    "source_session": source, "results": check.results, "browser_errors": errors,
                    "source_before": before_source, "source_after": source_identity(app_root)}, ensure_ascii=False, indent=2))
                (output / "streamlit.log").write_bytes((folder / "synthetic-streamlit.log").read_bytes())
                context.close()
                Path(page.video.path()).rename(output / "special-session-copy.webm")
                browser.close()


if __name__ == "__main__":
    main()
