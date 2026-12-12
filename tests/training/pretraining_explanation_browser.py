"""Real local Streamlit + Chromium. Only the clock and in-process transport are fixtures."""

import argparse
import gzip
import json
import os
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from playwright.sync_api import sync_playwright
from pytest import MonkeyPatch
from training_reader_browser import BrowserCheck, clocked, isolated_app, picture, read_issues

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from tests.integration.test_muscle_judgment_issuance import seeded
from tests.muscle_judgment_fixture import CHEST, SESSION_CUTOFF, training_clock


def local_wrapper(source, folder):
    script = clocked(source, folder)
    (folder / "instant.txt").write_text(SESSION_CUTOFF)
    fixture = f"""
import sys, time
sys.path.insert(0, {str(source)!r})
import healthzip.knowledge as knowledge
from healthzip.ui import health_explanation
from tests.integration.test_muscle_judgment_issuance import _runtime, _checked
if not hasattr(knowledge, "_original_reader"):
    knowledge._original_reader = knowledge.KnowledgeWorkbench
knowledge.KnowledgeWorkbench = lambda root, **kw: knowledge._original_reader(root, environment_kind='synthetic_test', **kw)
def controlled(_endpoint, _config, body, timeout):
    with Path('attempts.txt').open('a') as file:
        print('in-memory', file=file)
    start = time.monotonic()
    while not Path('release').exists():
        if time.monotonic() - start > timeout:
            raise TimeoutError('controlled response was not released')
        time.sleep(.02)
    reply = _checked(body)
    Path('returned').touch()
    return reply
if not hasattr(health_explanation, "_fixture_runtime"):
    health_explanation._fixture_runtime = _runtime(controlled)
health_explanation.muscle_judgment_request = lambda: health_explanation._fixture_runtime
if hasattr(session_review, "explain_live_review") and not hasattr(session_review, "_original_explanation"):
    session_review._original_explanation = session_review.explain_live_review
def traced(*args, **kwargs):
    result = session_review._original_explanation(*args, **kwargs)
    Path("collected").write_text("rejected" if result is None else "attached")
    return result
if hasattr(session_review, "_original_explanation"):
    session_review.explain_live_review = traced
"""
    script.write_text(script.read_text().replace("exec(compile(", fixture + "\nexec(compile("))
    return script


def exercise(root, browser, destination, *, first_work, baseline=False, handoff=False):
    destination.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as temp, chdir(temp):
        folder = Path(temp)
        private = folder / ".local"
        private.mkdir()
        with MonkeyPatch.context() as mp:
            database, _, fixture = seeded.__wrapped__(private, mp)
        db = private / "healthzip.sqlite3"
        database.rename(db)
        with closing(Repository(db)) as repo, training_clock(SESSION_CUTOFF):
            session = TrainingService(repo).start_session(template_id=fixture["templates"][CHEST])
        with isolated_app(root, folder, script=local_wrapper(root, folder)) as base:
            context = browser.new_context(viewport={"width": 390, "height": 844}, timezone_id="Asia/Shanghai")
            context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.set_default_timeout(5000)
            check = BrowserCheck(page, db, destination)
            try:
                page.goto(base + "/?workspace=strength")
                check.wait(lambda: check.testid("continue-training").is_visible(), "editable plan")
                start = perf_counter()
                check.click("open-session")
                if baseline:
                    check.wait(lambda: (folder / "attempts.txt").exists(), "4.17 controlled request")
                    check.wait(lambda: "正在核对整场回顾" in check.testid("session-review").inner_text())
                    before = {"pending": [picture(check, "pending", width) for width in (390, 1440)],
                              "issues_before_reply": len(read_issues(db)),
                              "status": check.testid("session-review").get_attribute("data-review-status")}
                    assert not before["issues_before_reply"] and before["status"] == "not_generated"
                    (folder / "release").touch()
                    check.wait(lambda: check.testid("session-review").get_attribute("data-review-status") == "ready")
                    saved, = read_issues(db)
                    before["id"] = saved["review_id"]
                    before["version"] = saved["schema_version"]
                    before["final"] = [picture(check, "result", width) for width in (390, 1440)]
                    before["calls"] = (folder / "attempts.txt").read_text().splitlines()
                    assert before["version"] == "session-pretraining-review-1.4.0"
                    assert before["calls"] == ["in-memory"] and not errors
                    return before
                check.wait(lambda: check.testid("session-review").get_attribute("data-review-status") == "ready",
                           "signed facts before response")
                visible = perf_counter() - start
                check.wait(lambda: (folder / "attempts.txt").exists(), "in-memory transport")
                check.wait(lambda: "正在核对可选解释" in check.testid("session-review").inner_text(),
                           "local reading with pending explanation")
                original, = read_issues(db)
                assert original["session_id"] == session["id"]
                assert not (folder / "returned").exists()
                result = {"first_work": first_work, "facts_visible_seconds": visible,
                          "id": original["review_id"], "reading": original["today_reading"],
                          "pending": [picture(check, "pending", width) for width in (390, 1440)]}
                assert original["today_reading"]["action"] in check.testid("session-review").inner_text()
                assert not check.action("apply-review-option").count()
                uid = session["exercises"][0]["sets"][0]["set_uuid"]
                selected = check.action("record-next").first.get_attribute("data-set-id")
                result["first_in_plan"] = uid
                result["first_button"] = selected
                if handoff:
                    uid = selected
                else:
                    assert selected == uid
                check.click("record-next")
                check.wait(lambda: check.frame.evaluate("document.activeElement.dataset.set") == uid)
                check.fill_row(uid, load="16", quantity="6", rir="2")
                if first_work:
                    (folder / "instant.txt").write_text("2026-12-02T17:02:00+08:00")
                    check.click("complete-set", uid)
                    check.wait(lambda: check.testid("session-review").get_attribute("data-review-status") == "locked")
                    result["actual_before_reply"] = check.service_read(lambda svc: {
                        k: svc.get_set(uid)[k] for k in ("set_uuid", "load_value", "reps", "rir", "revision")})
                    assert result["actual_before_reply"]["reps"] == 6
                released = perf_counter()
                (folder / "release").touch()
                check.wait(lambda: (folder / "returned").exists(), "simulated reply")
                if first_work:
                    # Wait until the worker completed; the page stays locked throughout.
                    check.wait(lambda: (folder / "collected").exists(), "late response discarded")
                    assert (folder / "collected").read_text() == "rejected"
                else:
                    check.wait(lambda: check.testid("muscle-judgment-priority").count() > 0, "read-only annotation")
                    assert "附加说明（只读）" in check.testid("muscle-judgment-priority").text_content()
                    result["attached"] = check.testid("muscle-judgment-priority").text_content()
                    result["draft_after_reply"] = {
                        name: check.row(uid).locator(f'[data-field="{name}"]').input_value()
                        for name in ("load_value", "reps", "rir")}
                    assert result["draft_after_reply"] == {"load_value": "16", "reps": "6", "rir": "2"}
                result["seconds_after_release"] = perf_counter() - released
                result["elapsed_including_controlled_hold"] = perf_counter() - start
                result["final"] = [picture(check, "result", width) for width in (390, 1440)]
                if not first_work:
                    check.testid("review-detail").locator("summary").first.click()
                    check.testid("muscle-judgment-priority").scroll_into_view_if_needed()
                    check.screenshot("annotation.png")
                result["issues_after_reply"] = len(read_issues(db))
                result["locked"] = check.testid("session-review").get_attribute("data-review-status") == "locked"
                result["late_explanation_visible"] = first_work and check.testid("muscle-judgment-priority").count() > 0
                result["candidates"] = check.action("apply-review-option").count()
                result["calls"] = (folder / "attempts.txt").read_text().splitlines()
                assert read_issues(db) == [original]
                assert result["locked"] == first_work and not result["late_explanation_visible"]
                assert not result["candidates"] and result["calls"] == ["in-memory"] and not errors

                def receipts():
                    with closing(Repository(db)) as connection:
                        return [row[0] for row in connection.rows(
                            "SELECT result_json FROM training_event WHERE action='issue_session_pretraining_review' ORDER BY rowid")]

                if not first_work:
                    # One real browser grant throughout, no change in data.
                    # The in-memory transport counts attempts; no socket.
                    (folder / "instant.txt").write_text("2026-12-02T17:01:00+08:00")
                    check.click("refresh-advice")
                    check.wait(lambda: len(receipts()) == 2, "second request receipt")
                    check.wait(lambda: check.testid("muscle-judgment-priority").count() > 0 and
                               check.action("refresh-advice").count() > 0, "post-refresh attachment")
                    result["refreshed"] = picture(check, "refreshed", 390)
                    result["refresh_calls"] = (folder / "attempts.txt").read_text().splitlines()
                    latest = json.loads(receipts()[-1])
                    result["refresh_id"] = latest.get("review_id")
                    result["same_signed_facts"] = result["refresh_id"] == result["id"]
                    if not handoff:
                        assert result["same_signed_facts"] and result["refresh_calls"] == ["in-memory"]
                        assert check.testid("muscle-judgment-priority").text_content() == result["attached"]
                        assert check.row(uid).locator('[data-field="reps"]').input_value() == "6"
                for index, raw in enumerate(receipts(), start=1):
                    (destination / f"issue-{index}.json.gz").write_bytes(gzip.compress(raw.encode(), mtime=0))
                assert not errors
                return result
            except Exception:
                page.screenshot(path=str(destination / "error.png"))
                (destination / "error.txt").write_text(str(errors) + "\n".join(f.locator("body").inner_text()
                    for f in page.frames) + (folder / "synthetic-streamlit.log").read_text())
                raise
            finally:
                (folder / "release").touch()
                context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--chromium")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--handoff-baseline", type=Path)
    args = parser.parse_args()
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    out = args.output.resolve()
    root = Path.cwd()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chromium, headless=True, args=["--no-sandbox"])
        result = {"browser": browser.version, "synthetic_only": True, "external_requests": 0, "scenarios": {}}
        if args.baseline:
            result["scenarios"]["before"] = exercise(args.baseline.resolve(), browser, out / "before",
                                                      first_work=False, baseline=True)
        if args.handoff_baseline:
            result["scenarios"]["before418"] = exercise(args.handoff_baseline.resolve(), browser, out / "before418",
                                                         first_work=False, handoff=True)
        for name in ("attached", "locked"):
            result["scenarios"][name] = exercise(root, browser, out / name, first_work=name == "locked")
            (out / "receipt.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
            print(name, "verified", flush=True)
        browser.close()


if __name__ == "__main__":
    main()
