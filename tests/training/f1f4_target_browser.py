"""Read one real signed pretraining review at desktop and mobile widths."""
import argparse
import json
import subprocess
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from phase3_session_review_browser import open_plan, open_review_details
from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import BrowserCheck, isolated_app

from healthzip.db.repository import Repository
from healthzip.training.session_review import load_review
from tests.f1f4_target_fixture import BENCH, SECOND, seed_target_history, two_action_history

WIDTHS = (1440, 390)


def open_details(details):
    if details.get_attribute("open") is None:
        details.locator("summary").first.click()


def verify(check, template, originals, *, baseline):
    check.page.get_by_role("button", name="开始训练", exact=True).click()
    check.wait(lambda: check.testid("strength-home").is_visible(), "strength home")
    open_plan(check, template)
    session = check.active()
    view = check.testid("session-review")
    review_id = view.get_attribute("data-review-id")
    with closing(Repository(check.database)) as repo:
        signed = load_review(repo, session["id"], review_id)
    target, = signed["target_performance"]["targets"]
    bench, second = target["exercises"]
    assert (bench["direction"], second["direction"]) == ("mixed", "insufficient")
    assert target["declared_exercise_count"] == 2 and target["comparable_exercise_count"] == (2 if baseline else 1)
    assert target["status"] == ("mixed" if baseline else "single_exercise_only")
    assert target.get("historical_exercise_count") == (None if baseline else 2)
    assert target["attribution_basis"] == "declared_training_target"
    assert [action["exercise_id"] for action in signed["actions"]] == [BENCH, SECOND]
    assert [datetime.fromisoformat(action["cutoff_time"]) for action in signed["actions"]] == [
        datetime.fromisoformat(signed["cutoff_time"])] * 2
    row = check.testid("review-target-performance")
    details = row.locator("details").first
    cutoff_label = view.locator("small").filter(has_text="记录截止")
    cutoff_reading = cutoff_label.inner_text()
    views = {}
    for width in WIDTHS:
        check.page.set_viewport_size({"width": width, "height": 844})
        expect(view).to_have_attribute("data-review-id", review_id)
        expect(cutoff_label).to_have_text(cutoff_reading)
        expected = "已记录的动作方向分化 · 2 个可比动作" if baseline else (
            "仅有一个可比动作，肌群层面的证据有限 · 2 个计划动作 · 2 个有历史 · 1 个能比较方向")
        expect(row.locator("p").first).to_contain_text(expected)
        expect(check.testid("review-action-order")).to_have_text("动作顺序 · 杠铃平板卧推 → 合成第二个动作")
        open_review_details(check)
        open_details(details)
        if not baseline:
            expect(details.get_by_text("动作内的观察方向分化", exact=False)).to_be_visible()
        visible_rows = []
        for action in (bench, second):
            for track in action["tracks"]:
                node = details.locator("details").filter(has=check.frame.get_by_text(track["title"], exact=True))
                open_details(node)
                expect(node.get_by_text(track["title"], exact=True)).to_be_visible()
                for point in track["points"]:
                    ref, = point["record_refs"]
                    original = next(original for original in originals if original["record_ref"] == ref)
                    assert point["session_id"] == original["session_id"] and point["reps"] == original["value"]
                    if not baseline:
                        assert point["revision"] == original["revision"]
                    shown = f"原组 {ref}" if baseline else f"原组 {ref} · 原组修订 {original['revision']}"
                    expect(node.get_by_text(shown, exact=True)).to_be_visible()
                    expect(node.get_by_text(f"{original['load']} kg × {original['value']} 次", exact=False)).to_be_visible()
                    visible_rows.append(ref)
        second_action = next(action for action in session["exercises"] if action["catalog_id"] == SECOND)
        check.click("review-history", second_action["id"])
        reference = check.testid("review-history-reference")
        second_original, = [item for item in originals if item["exercise_id"] == SECOND]
        card = reference.locator(f'[data-history-set-id="{second_original["record_ref"]}"]')
        expect(card).to_contain_text("60 kg × 7 次")
        check.click("history-back")
        expect(view).to_have_attribute("data-review-id", review_id)
        views[str(width)] = {"coverage_text": expected, "cutoff_text": cutoff_reading,
                             "review_id": review_id, "original_refs": visible_rows, "individual_original": second_original}
    with closing(Repository(check.database)) as repo:
        assert load_review(repo, session["id"], review_id) == signed
    return {"viewports": views, "cutoff_time": signed["cutoff_time"], "schema_version": signed["schema_version"],
            "target": target, "originals": originals}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="synthetic-f4-browser-") as location, sync_playwright() as playwright:
        folder = Path(location)
        database = folder / ".local/healthzip.sqlite3"
        now = datetime.now(ZoneInfo("Asia/Shanghai"))
        template, originals = seed_target_history(database, now, two_action_history())
        with isolated_app(args.app_root.resolve(), folder) as base:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            with browser.new_context(viewport={"width": WIDTHS[0], "height": 844}) as context:
                context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
                page = context.new_page()
                page.goto(base)
                try:
                    receipt = verify(BrowserCheck(page, database, args.output), template, originals, baseline=args.baseline)
                except Exception:
                    (args.output / "failure.txt").write_text((folder / "synthetic-streamlit.log").read_text())
                    page.screenshot(path=args.output / "failure.png")
                    raise
            revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=args.app_root, text=True).strip()
            data = {"chromium": browser.version, "app_commit": revision, "synthetic_only": True, **receipt}
            browser.close()
    (args.output / "browser-results.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
