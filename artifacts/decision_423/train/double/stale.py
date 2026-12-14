"""Race an already displayed selector against evidence changes in a second real connection."""

import os
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory

from options import Repository, TrainingService, save_state, seed
from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import isolated_app
from training_reader_browser import read_issues
from ui import FIXTURES, ROOT, counts, draft, dump, open_tab, state


def one(browser, name):
    params = FIXTURES["normal"]["inputs"]
    out = Path.cwd() / "stale" / name
    out.mkdir(exist_ok=True, parents=True)
    result = {
        "input": params,
        "case": name,
        "browser": browser.version,
        "errors": [],
        "model_calls": 0,
    }
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        db = folder / ".local/healthzip.sqlite3"
        with chdir(folder), closing(Repository(db)) as repo:
            inst, sources = seed(repo, folder, **params)
        session = inst["session_id"]
        target = inst["sets"][0]["set_uuid"]
        result.update(session=session, target=target, source=sources[0]["set_uuid"])
        with isolated_app(ROOT, folder) as base:
            context = browser.new_context(viewport={"width": 390, "height": 844})
            context.route(
                "http**/*",
                lambda route: (
                    route.continue_() if route.request.url.startswith(base + "/") else route.abort()
                ),
            )
            context.on(
                "page",
                lambda page: page.on(
                    "pageerror", lambda error: result["errors"].append(str(error))
                ),
            )
            try:
                check = open_tab(context, db, out, base, str(session))
                check.fill_row(target, load="54", quantity="11", rir="0")
                result["initial"] = counts(check, [target])
                check.click("view-review-options", inst["id"])
                check.wait(lambda: check.action("apply-review-option").count() == 1)
                check.action("apply-review-option").scroll_into_view_if_needed()
                check.screenshot("active.png")
                (signed,) = read_issues(db)
                result["review_id"] = signed["review_id"]
                if name == "revoked":
                    (folder / ".local/knowledge").rename(folder / ".local/withdrawn")
                elif name == "locked":
                    tab = open_tab(context, db, out, base, str(session))
                    tab.fill_row(target, load="51", quantity="7", rir="2")
                    tab.complete_row(target)
                    state(tab, "locked")
                    tab.screenshot("locked.png")
                else:
                    with closing(Repository(db)) as repo:
                        if name == "corrected":
                            old = sources[0]
                            TrainingService(repo).edit_set(
                                old["set_uuid"], {"reps": 6}, base_revision=old["revision"]
                            )
                        elif name == "shoulder":
                            save_state(repo, pain="reported", pain_muscle="肩", pain_side="right",
                                       movement_impact="卧推过程中疼痛，无法完成动作")
                        elif name == "plan":
                            row = TrainingService(repo).get_set(target)
                            TrainingService(repo).update_set_target(target, {**row["planned"], "load_value": 70},
                                                                   base_revision=row["revision"])
                        elif name == "sore":
                            save_state(repo, muscle="胸", soreness=4)
                        elif name == "fatigue":
                            save_state(repo, fatigue=3)
                        else:
                            raise ValueError(name)
                result["before"] = counts(check, [target])
                check.click("apply-review-option", target)
                result["response"] = check.frame.locator("#app").get_attribute(
                    "data-last-receipt-status"
                )
                result["after"] = counts(check, [target])
                result["message"] = check.frame.locator("#app").inner_text()
                check.screenshot("rejected.png")
                assert result["response"] == "error" and "输入已保留" in result["message"]
                assert result["after"] == result["before"]
                assert (
                    not result["after"]["adoptions"]
                    and not check.action("apply-review-option").count()
                )
                if name == "plan":
                    assert result["after"]["sets"][0]["planned"]["load_value"] == 70
                else:
                    assert result["initial"]["sets"][0]["planned"] == result["after"]["sets"][0]["planned"]
                result["refusals"] = check.service_read(lambda svc: [dict(r) for r in svc.repo.rows(
                    "SELECT action,recorded_at,payload_json,result_json FROM training_event WHERE action='reject_session_review_option'")])
                assert len(result["refusals"]) == 1
                if name == "locked":
                    assert result["after"]["sets"][0]["reps"] == 7
                if check.action("history-back").count():
                    check.click("history-back")
                if name != "locked":
                    result["draft"] = draft(check, target)
                    assert result["draft"] == ["54", "11", "0"]
                    state(check, "stale")
                    check.click("refresh-advice")
                    state(check, "ready")
                    result["refreshed"] = check.testid("today-reading").inner_text()
                    if name == "plan":
                        assert "70 kg" in result["refreshed"]
                    else:
                        assert not check.action("view-review-options").count()
                    check.screenshot("refreshed.png")
                    assert draft(check, target) == result["draft"]
                assert read_issues(db)[0] == signed and not result["errors"]
                result["passed"] = True
            except Exception:
                check.screenshot("failure.png")
                (out / "failure.txt").write_text(check.frame.locator("#app").inner_text())
                raise
            finally:
                dump(out / "receipt.json", result)
                context.close()
        print(name, "PASS", flush=True)


if __name__ == "__main__":
    import sys

    with sync_playwright() as api:
        browser = api.chromium.launch(
            executable_path=os.environ["CHROME"], headless=True, args=["--no-sandbox"]
        )
        for case in sys.argv[1:] or ["revoked", "locked", "corrected", "sore", "fatigue", "shoulder", "plan"]:
            one(browser, case)
        browser.close()
