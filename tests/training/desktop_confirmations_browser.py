"""Run `PYTHONPATH=src python tests/training/desktop_confirmations_browser.py` from the repo.

Exercise the shipped component, real command handler and an independent SQLite
writer. Requires Playwright and Chromium. Set CHROME to use a local browser.
"""

import os
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.ui.training_bridge import _scope, _session, handle_command


def main():
    with (
        TemporaryDirectory() as root,
        closing(Repository(Path(root) / "test.db")) as db,
        closing(Repository(Path(root) / "test.db")) as second,
        sync_playwright() as pw,
    ):
        svc, peer = TrainingService(db), TrainingService(second)
        svc.start_session("合成", session_id="s")
        svc.add_exercise("s", "psa.ex.smith_incline_press", {}, session_exercise_id="x")
        svc.add_set("x", dict(reps=7, load_value=60, load_unit="kg", rir=0), set_id="r")
        browser = pw.chromium.launch(
            executable_path=os.environ.get("CHROME"), headless=True, args=["--no-sandbox"]
        )
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.set_default_timeout(4500)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        root_dir = Path(__file__).resolve().parents[2]
        page.goto((root_dir / "src/healthzip/ui/strength_component/index.html").as_uri())
        page.evaluate(
            """()=>{
                window.cmd=[];
                window.addEventListener('message', e=>{
                    if(e.data.type==='streamlit:setComponentValue')cmd.push(e.data.value);
                });
            }"""
        )
        state = {"session_id": "s"}

        def render(receipt=None):
            snapshot = {
                "db_scope": _scope(db, svc.user_id),
                "session": _session(svc, "s"),
                "calendar": [],
                "month": "2026-03",
                "today": "2026-03-01",
            }
            page.evaluate(
                """args=>window.dispatchEvent(new MessageEvent('message',{
                    source:window,data:{type:'streamlit:render',args}
                }))""",
                dict(snapshot=snapshot, receipt=receipt, open_record="initial"),
            )
            assert not errors, errors

        def action(key):
            return page.locator(f'[data-action="{key}"]').first

        def requests():
            # Drain earlier postMessage calls, including any unexpected extra command.
            return page.evaluate("""()=>new Promise(resolve=>{
                function drain(event){
                    if(event.source===window&&event.data==='drain'){
                        window.removeEventListener('message',drain);
                        resolve(window.cmd);
                    }
                }
                window.addEventListener('message',drain);
                window.postMessage('drain','*');
            })""")

        def send(name, n):
            page.wait_for_function("n=>cmd.length>=n", arg=n)
            commands = requests()
            assert len(commands) == n and commands[-1]["action"] == name, commands
            receipt = handle_command(db, commands[-1], state)
            assert receipt["status"] == "saved", receipt
            return receipt

        def press(key):
            action(key).focus()
            page.keyboard.press("Enter")
            page.keyboard.press("Enter")

        render()
        action("set-menu").click()
        action("delete-set").click()
        assert "7 次" in page.inner_text("body")
        action("confirm-delete-set").focus()
        peer.edit_set("r", dict(reps=12), base_revision=1)
        render()
        assert action("confirm-delete-set").is_disabled() and "12 次" in page.inner_text("body")
        page.keyboard.press("Enter")
        page.keyboard.press("Escape")
        assert action("confirm-delete-set").count() == 0
        assert requests() == []
        assert svc.get_set("r")["reps"] == 12 and not svc.get_set("r")["deleted_at"]
        print("stale delete refused, Enter blocked, Escape left the dialog")
        if not action("delete-set").count():
            action("set-menu").click()
        action("delete-set").click()
        press("confirm-delete-set")
        render(send("delete_set", 1))
        assert svc.get_set("r")["deleted_at"]
        action("undo").click()
        render(send("undo", 2))
        assert not svc.get_set("r")["deleted_at"]
        print("double Enter produced one deletion, undo restored the same UUID")
        page.locator('[data-field="reps"]').first.fill("9")
        action("open-finish").click()
        press("confirm-end")
        first = send("save_set", 3)
        peer.add_set("x", {"reps": 6}, set_id="sibling")
        render(first)
        assert action("confirm-end").is_disabled() and "新增 1 组" in page.inner_text("body")
        assert len(requests()) == 3 and svc.get_session("s")["session_status"] == "in_progress"
        print("matching acknowledgement plus peer addition did not close the session")
        page.keyboard.press("Escape")
        page.locator('[data-set="r"][data-field="reps"]').fill("10")
        action("open-finish").click()
        press("confirm-end")
        saved = send("save_set", 4)
        page.keyboard.press("Escape")
        render(saved)
        assert len(requests()) == 4 and svc.get_session("s")["session_status"] == "in_progress"
        print("cancel while waiting for own save ignored its delayed acknowledgement")
        page.locator('[data-set="r"][data-field="reps"]').fill("13")
        page.locator('[data-set="sibling"][data-field="reps"]').fill("11")
        action("open-finish").click()
        page.get_by_label("未完成草稿处理").select_option("discard")
        press("confirm-end")
        render(send("save_set", 5))
        render(send("save_set", 6))
        render(send("end_session", 7))
        assert svc.get_session("s")["session_status"] == "completed"
        with closing(Repository(db.path, read_only=True)) as check:
            assert [
                tuple(r)
                for r in check.rows(
                    "SELECT reps,deleted_at IS NOT NULL FROM strength_set ORDER BY id"
                )
            ] == [(13, 1), (11, 1)]
            assert (
                check.one("SELECT count(*) FROM training_event WHERE action='workbench_command'")[0]
                == 7
            )
            assert (
                check.one(
                    "SELECT count(*) FROM training_event e JOIN training_publication USING(event_id) "
                    "JOIN fact_publication USING(sequence) "
                    "WHERE e.action='workbench_command' AND published_us IS NOT NULL"
                )[0]
                == 7
            )
        assert len(requests()) == 7
        assert not errors, errors
        print(
            "reviewed discard after two proven draft saves committed once and verified from a new connection"
        )
        browser.close()


if __name__ == "__main__":
    main()
