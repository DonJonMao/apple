"""Replay HZ421 controlled inputs and inspect actual workbench events, never a production DB."""

import gzip
import json
import os
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory

from options import Repository, seed
from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import BrowserCheck, isolated_app
from training_reader_browser import picture, read_issues

ROOT = Path(os.environ["ROOT"])
FIXTURES = json.loads(Path("options.json").read_bytes())


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def counts(check, targets):
    def read(svc):
        return {
            "sets": [
                {
                    k: svc.get_set(target)[k]
                    for k in (
                        "set_uuid",
                        "revision",
                        "planned",
                        "completion_state",
                        "load_value",
                        "reps",
                        "rir",
                    )
                }
                for target in targets
            ],
            "adoptions": [
                json.loads(r["result_json"])["adoption"]
                for r in svc.repo.rows(
                    "SELECT result_json FROM training_event WHERE action='apply_session_review_option' AND status='applied'"
                )
            ],
            "updates": len(
                svc.repo.rows(
                    "SELECT event_id FROM training_event WHERE action='update_set_target' AND status='applied'"
                )
            ),
        }

    return check.service_read(read)


def open_tab(context, db, out, base, sid):
    page = context.new_page()
    page.set_default_timeout(9000)
    check = BrowserCheck(page, db, out)
    page.goto(base + "/?workspace=strength")
    # A second tab may restore the current app view directly from local storage.
    check.wait(
        lambda: any(
            check.action(key).count() for key in ("open-session", "history-back", "record-next")
        ),
        "open or restore",
    )
    if check.action("open-session", sid).count():
        check.click("open-session", sid)
    elif check.action("history-back").count():
        check.click("history-back")
    state(check, "ready")
    return check


def state(check, status):
    check.wait(
        lambda: check.testid("session-review").get_attribute("data-review-status") == status, status
    )


def card_receipt(check, sources, targets):
    return [
        dict(
            source=sources.index(el.get_attribute("data-source-id")) + 1,
            revision=int(el.get_attribute("data-source-revision")),
            target=targets.index(el.locator("button").get_attribute("data-id")) + 1,
            id=el.get_attribute("data-candidate-id"),
            text=el.inner_text(),
        )
        for el in check.frame.locator("[data-candidate-id]").all()
    ]


def verify(check, out, instance, targets, sources, result, name, context, db, base, sid):
    position = {
        "unlicensed": None,
        "no_upper": None,
        "sore": None,
        "same_trial": None,
        "last_met_only": 2,
    }.get(name, 1)
    changed = name in {"reduced_load", "above_candidate"}
    initial = counts(check, targets)
    result.update(before=initial, summary=check.testid("today-reading").inner_text())
    result["views"] = [picture(check, "review", 390)]
    shortcut = check.action("view-review-options")
    assert bool(shortcut.count()) == bool(position), (name, result)
    focus = check.action("record-next").first.get_attribute("data-set-id")
    assert focus == targets[0]
    result.update(has_shortcut=shortcut.count(), first=focus)
    if position:
        assert shortcut.first.get_attribute("data-set-id") == targets[position - 1]
        if position == 2:
            assert "第 2 组" in shortcut.first.inner_text()
            assert "本组有可选进阶" not in result["summary"]
    if name == "last_met_only":
        assert "上次 12 次达到上限" in shortcut.first.inner_text()
    if name == "first_met_only":
        assert "第 2 组第 2 组" not in result["summary"]
        assert "第 2 组" in result["summary"] and "上次 6 次" in result["summary"]
    if name == "same_trial":
        assert "已在计划中" in result["summary"]
    if name == "sore":
        assert "胸酸痛很强" in result["summary"]
    (signed,) = read_issues(db)
    result["issue"] = signed["review_id"]
    (out / "signed.json.gz").write_bytes(
        gzip.compress(json.dumps(signed, ensure_ascii=False).encode())
    )
    check.fill_row(targets[0], load="57.5", quantity="9", rir="1")
    entries = ["advice"] + (["view-review-options"] if position else [])
    result["entries"] = {}
    for entry in entries:
        check.click(entry, instance)
        check.wait(
            lambda: check.frame.locator(
                '[data-candidate-id],[data-testid="no-numeric-option"]'
            ).count()
        )
        cards = card_receipt(check, sources, targets)
        assert [(card["source"], card["target"]) for card in cards] == (
            [(position, position)] if position else []
        )
        result["entries"][entry] = cards
        result["advice"] = check.frame.locator("#app").inner_text()
        result["views"].append(picture(check, entry, 390))
        if name in {"last_met_only", "above_candidate", "sore"} and entry == "advice":
            for w, big in [(1440, False), (320, False), (320, True), (390, True)]:
                result["views"].append(picture(check, entry, w, big))
            check.page.set_viewport_size({"width": 390, "height": 844})
        assert initial == counts(check, targets)
        if changed:
            assert not check.action("apply-review-option").count()
            assert "相比上次实绩上调 5 kg" in result["advice"]
            assert (
                "相比今天计划下调 5 kg" if name == "above_candidate" else "相比今天计划上调 15 kg"
            ) in result["advice"]
            check.click("check-option-plan", targets[position - 1])
            assert initial == counts(check, targets)
            assert check.action("apply-review-option").count() == 1
            check.screenshot("checked.png")
        if not position:
            assert not check.action("apply-review-option").count()
            if name in {"sore", "same_trial"}:
                assert "没有获许可" not in result["advice"]
            if name == "sore":
                assert "酸痛很强" in result["advice"] and check.action("pre-state").count()
            if name == "same_trial":
                assert "已在计划中" in result["advice"]
            check.click("history-back")
        elif entry == "advice":
            check.click("keep-plan")
            assert initial == counts(check, targets)
        else:
            if name == "normal":
                tab = open_tab(context, db, out, base, str(sid))
                tab.fill_row(targets[0], load="53", quantity="6", rir="0")
                tab.click("advice", instance)
                assert tab.action("apply-review-option").count() == 1
                result["second_tab_before"] = tab.frame.locator("#app").inner_text()
            check.action("apply-review-option").first.scroll_into_view_if_needed()
            check.screenshot("confirm.png")
            check.click("apply-review-option", targets[position - 1])
            result["saved"] = check.frame.locator("#app").get_attribute("data-last-receipt-status")
            state(check, "stale")
            check.screenshot("changed.png")
            assert result["saved"] == "saved"
            if name == "normal":
                tab.click("apply-review-option", targets[0])
                result["second_tab_status"] = tab.frame.locator("#app").get_attribute(
                    "data-last-receipt-status"
                )
                assert result["second_tab_status"] == "error"
                result["second_tab_after"] = tab.frame.locator("#app").inner_text()
                tab.screenshot("other-tab.png")
                assert not tab.action("apply-review-option").count()
                if tab.action("history-back").count():
                    tab.click("history-back")
                result["other_draft"] = draft(tab, targets[0])
                assert result["other_draft"] == ["53", "6", "0"]
    result["draft"] = draft(check, targets[0])
    assert result["draft"] == ["57.5", "9", "1"]
    result["after"] = after = counts(check, targets)
    if not position:
        assert initial == after
    else:
        assert after["updates"] == len(after["adoptions"]) == 1
        event = after["adoptions"][0]
        assert (
            event["target_set_uuid"] == targets[position - 1]
            and event["source_set_id"] == sources[position - 1]
        )
        assert (
            event["source_revision"] == cards[0]["revision"]
            and event["candidate_id"] == cards[0]["id"]
        )
        assert event["plan_checked"] is changed
        for n, (old, new) in enumerate(zip(initial["sets"], after["sets"]), 1):
            if n != position:
                assert old == new
            else:
                assert new["revision"] == old["revision"] + 1 and new["planned"]["load_value"] == 65
                assert new["planned"]["reps_min"] == new["planned"]["reps_max"] == 8
                assert new["reps"] is new["rir"] is new["load_value"] is None
    assert read_issues(db)[0] == signed
    for view in result["views"]:
        assert (
            view["width"] >= view["scroll"]
            and view["page_width"] >= view["page_scroll"]
            and not view["badControls"]
        ), view


def draft(check, uid):
    return [
        check.row(uid).locator(f'[data-field="{field}"]').input_value()
        for field in ("load_value", "reps", "rir")
    ]


def repeat(check, out, instance, targets, sources, result, name, context, db, base, sid):
    result["cycles"] = []
    result["start"] = counts(check, targets)["sets"][0]
    for i in range(3):
        state(check, "ready")
        review = check.testid("session-review")
        ident = review.get_attribute("data-review-id")
        data = {"review_id": ident, "summary": check.testid("today-reading").inner_text()}
        result["cycles"].append(data)
        check.screenshot(f"cycle-{i + 1}.png")
        if i == 0 and name == "normal":
            check.click("view-review-options", instance)
            check.click("apply-review-option", targets[0])
            state(check, "stale")
        else:
            assert (
                not check.action("view-review-options").count() and "已在计划中" in data["summary"]
            )
            check.click("advice", instance)
            assert not check.action("apply-review-option").count()
            data["detail"] = check.frame.locator("#app").inner_text()
            assert "已在计划中" in data["detail"]
            check.click("history-back")
        data["after"] = counts(check, targets)["sets"][0]
        if i < 2:
            check.click("refresh-advice")
            check.wait(
                lambda: review.get_attribute("data-review-id") not in (None, "", ident),
                "separate signed reviews",
            )
    ret = counts(check, targets)
    result["adoptions"] = ret["adoptions"]
    assert len({x["review_id"] for x in result["cycles"]}) == 3
    expected = 1 if name == "normal" else 0
    assert len(result["adoptions"]) == ret["updates"] == expected
    assert ret["sets"][0]["revision"] == result["start"]["revision"] + expected
    assert all(c["after"] == ret["sets"][0] for c in result["cycles"])


def record(browser, name, run):
    case = "same_trial" if name == "same" else name
    params = FIXTURES[case]["inputs"]
    out = Path.cwd() / ("ui" if run is verify else "repeat") / name
    out.mkdir(parents=True, exist_ok=True)
    result = {
        "case": name,
        "version": browser.version,
        "model_calls": 0,
        "input": params,
        "errors": [],
    }
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        db = folder / ".local/healthzip.sqlite3"
        with chdir(folder), closing(Repository(db)) as repo:
            inst, prev = seed(repo, folder, **params)
        targets = [r["set_uuid"] for r in inst["sets"]]
        sources = [r["set_uuid"] for r in prev]
        result.update(sources=sources, targets=targets)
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
                check = open_tab(context, db, out, base, str(inst["session_id"]))
                run(
                    check,
                    out,
                    inst["id"],
                    targets,
                    sources,
                    result,
                    name,
                    context,
                    db,
                    base,
                    inst["session_id"],
                )
                assert not result["errors"]
                result["passed"] = True
            except Exception:
                if context.pages:
                    last = context.pages[-1]
                    last.screenshot(path=out / "failure.png")
                    (out / "failure.txt").write_text(
                        "\n".join(f.locator("body").inner_text() for f in last.frames)
                    )
                raise
            finally:
                dump(out / "ui.json" if run is verify else Path(f"repeat_{name}.json"), result)
                context.close()
    print(name, "PASS", flush=True)


if __name__ == "__main__":
    import sys

    with sync_playwright() as api:
        browser = api.chromium.launch(
            executable_path=os.environ["CHROME"], headless=True, args=["--no-sandbox"]
        )
        for k in sys.argv[1:] or FIXTURES:
            record(browser, k, verify)
        browser.close()
