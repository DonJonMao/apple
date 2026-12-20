"""Click through Training Management in the real app with an intervening writer."""

from __future__ import annotations

import argparse
import json
import os
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from mobile_matrix import baseline, check, emit
from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import BrowserCheck, isolated_app

from healthzip.db.repository import Repository
from healthzip.training import TrainingService


def choose(page, title, label):
    widget = page.get_by_role("combobox", name=title, exact=True)
    widget.click()
    page.get_by_role("option", name=label, exact=True).click()
    expect(widget).to_have_value(label)


def exercise(root, browser, out, accept, width):
    out.mkdir()
    log = out / "trace.jsonl"
    db = out / ".local/healthzip.sqlite3"
    db.parent.mkdir()
    baseline(db)
    with closing(Repository(db)) as repo:
        svc = TrainingService(repo)
        svc.edit_set("r", {"reps": 9}, base_revision=1)
        conflict = svc.edit_set("r", {"reps": 10}, base_revision=1)["conflict_id"]
        emit(log, chosen=accept, conflicts=svc.list_conflicts(), initial=check(db, [(2, 9, False)]))
    with isolated_app(root, out) as base:
        page = browser.new_page(
            viewport={"width": width, "height": 900}, has_touch=width < 600, is_mobile=width < 600
        )
        page.route(
            "**/*",
            lambda route: (
                route.continue_() if route.request.url.startswith(base + "/") else route.abort()
            ),
        )
        page.goto(base + "/?workspace=strength")
        ui = BrowserCheck(page, db, out)
        page.set_default_timeout(15000)
        select = page.get_by_role("combobox", name="选择保留的版本", exact=True)
        confirm = page.get_by_role("button", name="确认解决冲突", exact=True)

        def record(case):
            assert not page.get_by_test_id("stException").count()
            if case in ("preview", "stale"):
                # Streamlit mounts its JSON component after the surrounding text.
                page.wait_for_function(
                    """n=>{const [active,candidate]=document.body.innerText.split('提交的更改');
                    return active?.includes('"reps":'+n)&&candidate?.includes('"reps":10')}""",
                    arg=9 if case == "preview" else 12,
                )
            page.screenshot(path=out / (case + ".png"), full_page=True)
            visible = page.locator("body").inner_text()
            emit(log, step=case, visible=visible)
            if case in ("preview", "stale"):
                reps = 9 if case == "preview" else 12
                current, proposed = visible.split("提交的更改")
                assert f'"reps":{reps}\n' in current and '"reps":10\n' in proposed

        def decide():
            if accept:
                choose(page, "选择保留的版本", "应用提交的更改")
            else:
                expect(select).to_have_value("保留当前事实")
            page.get_by_test_id("stStatusWidget").wait_for(state="hidden")

        def click():
            confirm.tap() if width < 600 else confirm.click()

        try:
            ui.wait(lambda: ui.testid("strength-home").is_visible())
            ui.action("management").click()
            choose(page, "训练管理", "历史冲突")
            confirm.wait_for()
            decide()
            old = page.locator(f".st-key-conflict_resolve_{conflict}_2")
            old.wait_for()
            record("preview")
            with closing(Repository(db)) as repo:
                TrainingService(repo).edit_set("r", {"reps": 12}, base_revision=2)
            click()
            page.locator(f".st-key-conflict_resolve_{conflict}_3").wait_for()
            expect(select).to_have_value("保留当前事实")
            expect(page.get_by_text("请核对最新内容后重新确认", exact=False)).to_be_visible()
            record("stale")
            with closing(Repository(db)) as repo:
                svc = TrainingService(repo)
                pending = svc.list_conflicts()
                assert [c["id"] for c in pending] == [conflict]
                emit(log, stale=check(db, [(3, 12, False)]), pending=pending)
            decide()
            click()
            expect(confirm).to_have_count(0)
            record("done")
            with closing(Repository(db)) as repo:
                assert not TrainingService(repo).list_conflicts()
            final = check(db, [(4, 10, False) if accept else (3, 12, False)])
            emit(log, final=final)
            return {"choose_proposal": accept, "width": width, "after": final}
        except Exception:
            record("failure")
            raise
        finally:
            page.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = Path.cwd()
    path = args.output.resolve()
    path.mkdir(parents=True)
    records = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["CHROME"])
        for width in (1440, 390, 320):
            for accept in (False, True):
                out = path / f"{width}-{'accept' if accept else 'keep'}"
                with patch.dict(
                    os.environ, HOME=str(out / "home"), XDG_CACHE_HOME=str(out / "cache")
                ):
                    records.append(exercise(root, browser, out, accept, width))
                print(records[-1], flush=True)
                (path / "results.json").write_text(
                    json.dumps(records, ensure_ascii=False, indent=2)
                )
        browser.close()


if __name__ == "__main__":
    main()
