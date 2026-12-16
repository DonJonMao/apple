"""Exercise the real pretraining reader with a gated, in-process synthetic reply."""

import json
import os
import sys
from contextlib import chdir, closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import pretraining_explanation_browser as test
from playwright.sync_api import sync_playwright

ROOT = Path.cwd()
AWAIT = "正在核对可选解释"


def wrapper(folder, mode):
    script = test.local_wrapper(ROOT, folder)
    source = script.read_text()
    assert source.count("reply = _checked(body)") == 1
    if mode == "timeout":
        source = source.replace("reply = _checked(body)", "raise TimeoutError('local test')")
    script.write_text(source)
    return script


def read_set(db, uid):
    with closing(test.Repository(db)) as repo:
        row = test.TrainingService(repo, initialize=False).get_set(uid)
        return {
            k: row[k]
            for k in ("set_uuid", "completion_state", "revision", "load_value", "reps", "rir")
        }


def sign_digest(db):
    with closing(test.Repository(db)) as repo:
        (event,) = repo.rows(
            "SELECT result_json FROM training_event WHERE action='issue_session_pretraining_review'"
        )
        return sha256(event[0].encode()).hexdigest()


def run(browser, dest, mode):
    out = dest / mode
    out.mkdir(parents=True)
    record = {"case": mode, "browser": browser.version, "errors": [], "remote_attempts": 0}
    with TemporaryDirectory() as temp, chdir(temp):
        folder = Path(temp)
        private = folder / ".local"
        private.mkdir()
        with test.MonkeyPatch.context() as mp:
            database, _, data = test.seeded.__wrapped__(private, mp)
        db = private / "healthzip.sqlite3"
        database.rename(db)
        with closing(test.Repository(db)) as repo, test.training_clock(test.SESSION_CUTOFF):
            session = test.TrainingService(repo).start_session(
                template_id=data["templates"][test.CHEST]
            )
        uid = session["exercises"][0]["sets"][0]["set_uuid"]
        record["first_set"] = uid
        with test.isolated_app(ROOT, folder, script=wrapper(folder, mode)) as base:
            ctx = browser.new_context(
                viewport={"width": 390, "height": 844}, timezone_id="Asia/Shanghai"
            )

            def route_local(route):
                if route.request.url.startswith(base + "/"):
                    route.continue_()
                else:
                    record["remote_attempts"] += 1
                    route.abort()

            ctx.route("http**/*", route_local)
            page = ctx.new_page()
            page.on("pageerror", lambda e: record["errors"].append(str(e)))
            page.set_default_timeout(5000)
            check = test.BrowserCheck(page, db, out)

            def review():
                return check.testid("session-review")

            def draft():
                return {
                    k: check.row(uid).locator(f'[data-field="{k}"]').input_value()
                    for k in ("load_value", "reps", "rir")
                }

            def snapshot(phase):
                record[phase] = {
                    "status": review().get_attribute("data-review-status"),
                    "visible": review().inner_text(),
                    "issue_sha256": sign_digest(db),
                    "set": read_set(db, uid),
                    "candidates": check.action("apply-review-option").count(),
                }
                print(mode, phase, record[phase]["visible"][:96], flush=True)

            try:
                page.goto(base + "/?workspace=strength")
                check.wait(lambda: check.testid("continue-training").is_visible())
                check.click("open-session")
                check.wait(
                    lambda: (folder / "attempts.txt").exists() and AWAIT in review().inner_text(),
                    "signed facts visible before reply",
                    timeout=45000,
                )
                snapshot("waiting")
                (original,) = test.read_issues(db)
                record["id"] = original["review_id"]
                assert record["waiting"]["status"] == "ready" and not (folder / "returned").exists()
                assert test.verify_review(check, original)
                check.screenshot("waiting.png")
                button = check.action("record-next").first
                record["button"] = button.inner_text()
                assert button.get_attribute("data-set-id") == uid
                check.click("record-next")
                check.wait(
                    lambda: check.frame.evaluate("document.activeElement.dataset.set") == uid
                )
                record["landed"] = check.frame.evaluate("document.activeElement.dataset.set")
                check.fill_row(uid, load="16", quantity="6", rir="2")
                record["draft_before"] = draft()
                assert record["draft_before"] == {"load_value": "16", "reps": "6", "rir": "2"}
                if mode == "late":
                    (folder / "instant.txt").write_text("2026-12-02T17:02:00+08:00")
                    check.click("complete-set", uid)
                    check.wait(lambda: review().get_attribute("data-review-status") == "locked")
                    snapshot("locked_before_reply")
                    assert record["locked_before_reply"]["set"]["reps"] == 6
                (folder / "release").touch()
                check.wait(lambda: (folder / "collected").exists(), "local worker")
                check.wait(
                    lambda: AWAIT not in review().inner_text(), "optional explanation settled"
                )
                page.wait_for_timeout(350)
                snapshot("final")
                assert test.read_issues(db) == [original]
                assert record["waiting"]["issue_sha256"] == record["final"]["issue_sha256"]
                assert record["waiting"]["candidates"] == record["final"]["candidates"] == 0
                priority = check.testid("muscle-judgment-priority")
                if mode == "late":
                    assert record["final"]["status"] == "locked"
                    assert (folder / "collected").read_text() == "rejected"
                    assert not priority.count()
                    assert record["locked_before_reply"]["set"] == record["final"]["set"]
                else:
                    record["draft_after"] = draft()
                    assert record["draft_after"] == record["draft_before"]
                    assert record["waiting"]["set"] == record["final"]["set"]
                    assert record["final"]["status"] == "ready" and test.verify_review(
                        check, original
                    )
                    check.testid("review-detail").locator("summary").first.click()
                    if mode == "timeout":
                        status = review().locator("summary").filter(has_text="查看解释状态").first
                        if status.count():
                            status.click()
                            record["message"] = status.locator("..").inner_text()
                            status.scroll_into_view_if_needed()
                        else:
                            record["message"] = review().inner_text().splitlines()[-1]
                        assert not priority.count()
                    else:
                        record["message"] = priority.first.inner_text()
                        assert "附加说明（只读）" in record["message"]
                        priority.first.scroll_into_view_if_needed()
                    print("feedback", record["message"], flush=True)
                check.screenshot("final.png")
                assert not record["errors"] and not record["remote_attempts"]
            finally:
                (folder / "release").touch()
                ctx.close()
                record["local_attempts"] = (
                    len((folder / "attempts.txt").read_text().splitlines())
                    if (folder / "attempts.txt").exists()
                    else 0
                )
                record["returned"] = int((folder / "returned").exists())
                (out / "receipt.json").write_text(
                    json.dumps(record, ensure_ascii=False, indent=1) + "\n"
                )
            assert record["local_attempts"] == 1 and record["returned"] == int(mode != "timeout")


def verify(path):
    proof = json.loads(path.read_text())
    assert proof["first_set"] == proof["landed"]
    assert "正在核对可选解释" in proof["waiting"]["visible"]
    assert proof["waiting"]["issue_sha256"] == proof["final"]["issue_sha256"]
    if proof["case"] == "timeout":
        assert "本次研判未完成" in proof["message"]
        assert "未在本次等待时间内返回" in proof["message"]
        assert "今天计划" in proof["final"]["visible"]
    if proof["case"] == "late":
        assert "已锁定" in proof["final"]["visible"]


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["CHROME"])
        for mode in sys.argv[2:] or ("timeout", "success", "late"):
            run(browser, Path(sys.argv[1]).resolve(), mode)
            verify(Path(sys.argv[1]) / mode / "receipt.json")
        browser.close()
