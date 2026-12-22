"""Real Streamlit tabs and persistent Chromium, using only a temporary workspace.

Run with python tests/training/desktop_recovery_browser.py (optional CHROME).
"""
import os
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import TRANSPORT_CONTROL, BrowserCheck, isolated_app

from healthzip.db import workspace
from healthzip.db.repository import Repository
from healthzip.training import TrainingService


def seed(db):
    with closing(Repository(db)) as repo:
        svc = TrainingService(repo)
        legacy = dict(fingerprint="standalone", exercise_name="Bench", weight_kg=60.25, reps=8, rir=0)
        assert repo.insert_external("strength_set", legacy, legacy.keys())
        # A DOM attribute for the second session also names this earlier UUID.
        svc.start_session("同名数字", session_id="2")
        svc.end_session("2")
        assert svc.start_session("合成", session_id="A")["id"] == 2
        svc.add_exercise("A", "psa.ex.smith_incline_press",
                         {"load_basis": "external_total_kg", "load_basis_confirmed": True},
                         session_exercise_id="bench")
        for name in ("draft", "pending"):
            svc.add_set("bench", {"completion_state": "draft", "reps": 12}, set_id=name)


@contextmanager
def profile(browser, folder, base):
    context = browser.launch_persistent_context(
        str(folder / "synthetic-profile"), headless=True, executable_path=os.environ.get("CHROME"),
        args=["--no-sandbox"], viewport={"width": 1280, "height": 970},
    )
    context.route("http**/*", lambda route: route.continue_()
                  if route.request.url.startswith(base + "/") else route.abort())
    errors = []
    context.on("weberror", lambda event: errors.append(str(event.error)))
    context.add_init_script(TRANSPORT_CONTROL)
    try:
        yield context
        assert not errors, errors
    finally:
        context.close()


def visit(context, base, db):
    page = context.new_page()
    page.set_default_timeout(12000)
    check = BrowserCheck(page, db, db.parent)
    page.goto(base + "/?workspace=strength")
    check.wait(lambda: check.frame.locator("#app").inner_text().strip(), "workbench loaded")
    return check


def open_work(check):
    check.wait(lambda: check.testid("continue-training").count() or check.row("pending").count())
    if check.testid("continue-training").count():
        check.click("open-session")
    check.wait(lambda: check.row("pending").is_visible(), "loaded session")


def stored(check, identity):
    return check.service_read(lambda svc: svc.get_set(identity))


def delete_restore(check):
    check.row("draft").locator('[data-field="reps"]').fill("9")
    deleted = check.service_read(lambda svc: svc.delete_set("draft", base_revision=1))
    check.click("history", "bench")
    check.click("history-back")
    assert check.row("draft").count() == 0 and stored(check, "draft")["deleted_at"]
    check.service_read(lambda svc: svc.undo_event(deleted["event_id"], base_revision=2))
    check.click("history", "bench")
    check.click("history-back")
    check.wait(lambda: check.row("draft").is_visible())
    assert check.row("draft").locator('[data-field="reps"]').input_value() == "9"
    actual = stored(check, "draft")
    assert (actual["reps"], actual["revision"], actual["deleted_at"]) == (12, 3, None)
    print("PASS delete + undo, local 9, stored 12 at revision 3", flush=True)


def lose_response(check):
    check.fill_row("pending", load="45", quantity="9", rir="0")
    check.click("set-menu", "pending")
    check.delay_next_save_receipt(None)
    check.action("save-draft", "pending").click()
    check.wait(lambda: check.frame.evaluate("window.__transportTestDroppedId"), "real response dropped")
    key = check.frame.evaluate("window.__transportTestDroppedId")
    assert key and check.frame.locator("#app").get_attribute("data-pending-id") == key
    assert stored(check, "pending")["reps"] == 9
    return key


def retry(check, key):
    check.wait(lambda: check.action("retry").is_visible(), "pending command recovered")
    assert check.frame.locator("#app").get_attribute("data-pending-id") == key
    command, = check.frame.evaluate("""key => Object.entries(localStorage)
        .filter(([name])=>name.endsWith(':pending:'+key)).map(([,v])=>JSON.parse(v).command)""", key)
    assert command["id"] == key and command["payload"]["set_id"] == "pending"
    assert command["payload"]["base_revision"] == 1
    saved = command["payload"]["changes"]
    assert (float(saved["load_value"]), int(saved["reps"]), int(saved["rir"])) == (45, 9, 0)
    check.action("retry").click()
    check.idle()
    check.wait(lambda: check.frame.locator("#app").get_attribute("data-last-receipt-id") == key)
    assert not check.frame.evaluate("key => Object.keys(localStorage).some(n=>n.endsWith(':pending:'+key))", key)
    row = stored(check, "pending")
    assert (row["revision"], row["reps"], float(row["load_value"]), row["rir"]) == (2, 9, 45, 0)
    with closing(Repository(check.database, read_only=True)) as repo:
        assert repo.one("SELECT COUNT(*) FROM training_event WHERE event_id=? AND status='applied'", (key,))[0] == 1
        assert repo.one("SELECT COUNT(*) FROM training_effect WHERE kind='set' AND identity='pending' "
                        "AND revision=2")[0] == 1
    print("PASS process restart, retry", key, "one effect, 45 kg × 9, RIR 0", flush=True)


def edit_legacy(check):
    page = check.page
    check.action("management").click()
    page.locator(".st-key-strength_management_view").get_by_role("combobox").click()
    page.get_by_role("option", name="导入导出", exact=True).click()
    page.get_by_text("旧格式原始训练记录", exact=False).first.click()
    expect(page.get_by_role("textbox", name="原始次数")).to_have_value("8")
    check.service_read(lambda svc: svc.edit_legacy_set(1, {"reps": 11}, base_revision=1))
    page.locator(".st-key-legacy_1_notes input").fill("补记")
    page.get_by_role("button", name="保存旧记录原始字段更正").click()
    check.wait(lambda: check.service_read(lambda svc: svc.list_conflicts()), "legacy edit conflict")
    proposal, = check.service_read(lambda svc: svc.list_conflicts())
    assert proposal["proposed"] == {"notes": "补记"} and proposal["base_revision"] == 1
    actual = stored(check, 1)
    assert (actual["revision"], actual["reps"], actual["rir"]) == (2, 11, 0)
    print("PASS stale legacy form, only note proposed, retained 11", flush=True)


def stale_callback(check):
    open_work(check)
    check.click("set-menu", "draft")
    check.action("set-details", "draft").click()
    widget = check.page.get_by_role("textbox", name="实际完成次数", exact=True)
    expect(widget).to_have_value("12")
    initial = stored(check, "draft")
    activation = workspace.active()["activation_id"]
    workspace.activate(check.database, expected=activation)
    widget.fill("11")
    widget.press("Enter")
    check.page.get_by_text("此页属于先前工作区", exact=False).wait_for()
    assert stored(check, "draft") == initial
    assert "11" in check.page.locator("pre").first.inner_text()
    print("PASS old activation rejected, input 11 recoverable, 12 unchanged", flush=True)


def main():
    root = Path(__file__).resolve().parents[2]
    with TemporaryDirectory(prefix="desktop-synthetic-") as temp:
        folder = Path(temp)
        db = folder / ".local" / "healthzip.sqlite3"
        os.environ["HOME"] = str(folder)
        seed(db)
        with isolated_app(root, folder) as base, sync_playwright() as pw:
            with profile(pw.chromium, folder, base) as context:
                old = visit(context, base, db)
                edit_legacy(old)
                old.page.close()
                idle, active = (visit(context, base, db) for _ in range(2))
                open_work(active)
                delete_restore(active)
                key = lose_response(active)
                for check in (active, idle):
                    with check.page.expect_event("close"):
                        check.page.close(run_before_unload=True)
            with profile(pw.chromium, folder, base) as context:
                recovered = visit(context, base, db)
                retry(recovered, key)
                stale_callback(recovered)


if __name__ == "__main__":
    main()
