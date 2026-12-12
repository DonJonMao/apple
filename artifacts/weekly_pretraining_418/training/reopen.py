"""Observe the isolated, real app before and after reload, including a load discontinuity."""
from contextlib import chdir, closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
import argparse
import json
import os

from playwright.sync_api import sync_playwright
from training_reader_browser import (
    BENCH, CHECK, BrowserCheck, Repository, TrainingService, clocked, isolated_app, picture,
    read_issues, seed, training_clock,
)
from tests.f1f4_target_fixture import seed_target_history
from tests.integration.test_monthly_followup_handoff import _ready
from tests.muscle_judgment_fixture import CHEST, _session


def sample(browser, case, out):
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        db = folder / ".local/healthzip.sqlite3"
        with chdir(folder):
            actuals = []
            if case in ("interruption", "new-pair"):
                points = [(-9, 18, BENCH, 60, (8,)), (-6, 18, BENCH, 65, (10,)), (-3, 18, BENCH, 60, (11,))]
                if case == "new-pair":
                    points.append((-1, 18, BENCH, 60, (9,)))
                template, actuals = seed_target_history(db, datetime.fromisoformat(CHECK), points, plan=(BENCH,))
                with closing(Repository(db)) as repo, training_clock(CHECK):
                    session = TrainingService(repo).start_session(template_id=template)
            elif case == "with-prior":
                with closing(Repository(db)) as repo:
                    old, session = _ready(repo)
                    mid = _session(repo, "2026-12-03", {BENCH: 5}, order=[BENCH], target=CHEST)[BENCH]
                    with training_clock("2026-12-03T19:00:00+08:00"):
                        TrainingService(repo).edit_set(mid["set_uuid"], {"load_value": 65}, base_revision=mid["revision"])
                    _session(repo, "2026-12-04", {BENCH: 11}, order=[BENCH], target=CHEST)
            else:
                with closing(Repository(db)) as repo:
                    session, _ = seed(repo, case)
        root = Path.cwd()
        with isolated_app(root, folder, script=clocked(root, folder)) as base:
            ctx = browser.new_context(viewport={"width": 390, "height": 844}, timezone_id="Asia/Shanghai")
            ctx.route("http**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.set_default_timeout(6000)
            check = BrowserCheck(page, db, out)
            def card():
                return check.testid("session-review")
            def ready():
                return card().get_attribute("data-review-status") == "ready"
            page.goto(base + "/?workspace=strength")
            check.wait(lambda: check.testid("continue-training").is_visible(), "active session")
            start = perf_counter()
            check.click("open-session")
            check.wait(ready, "issued")
            latency = perf_counter() - start
            original = card().inner_text()
            signed, = read_issues(db)
            uid = card().get_attribute("data-review-id")
            assert uid == signed["review_id"] and session["id"] == signed["session_id"]
            target, = signed["target_performance"]["targets"]
            report = {
                "case": case, "review_id": uid, "version": signed["schema_version"], "elapsed_ready_s": latency,
                "text": original, "actuals": actuals, "issues_before": 1,
                "target": target, "issued_reading": signed.get("today_reading"), "reloads": [],
            }
            for width, height in ((390, 844), (1440, 900)):
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(300)
                at_width = card().inner_text()
                start = perf_counter()
                page.reload()
                check.wait(lambda: ready() and card().get_attribute("data-review-id") == uid, "reopened")
                elapsed = perf_counter() - start
                reopened = card().inner_text()
                assert reopened == at_width, (width, reopened, at_width)
                assert read_issues(db) == [signed], len(read_issues(db))
                report["reloads"].append({
                    "elapsed_reopen_s": elapsed, "same_issue": True, "same_text": True, "text_before_reload": at_width, "issues_after": 1,
                    "screen": picture(check, "reopen", width),
                })
            report["checks"] = {}
            if case == "with-prior":
                report["prior"] = old["report_id"]
                observation = next(a for e in signed["muscle_judgments"] for a in e["observation_actions"]
                                   if a["exercise_id"] == BENCH and a.get("prior_observation"))
                report["observation"] = observation
                report["checks"] = {
                    "no_skip": observation["status"] == "incompatible_conditions" and "followup" not in observation,
                    "prior_preserved": old["report_id"] == observation["prior_observation"]["source_id"],
                    "midpoint_preserved": mid["set_uuid"] in [a["id"] for a in observation.get("new_actuals", [])],
                    "interruption_visible": "中途" in original,
                }
            if actuals:
                expected = "insufficient" if case == "interruption" else "lower"
                report["checks"] = {
                    "scoped_direction": target.get("direction") == expected,
                    "both_loads": "60 kg" in original and "65 kg" in original,
                    "no_spurious_rise": "较上次多" not in original and "先升后" not in original,
                    "actuals_visible": False,
                }
                if check.action("recent-sets").count():
                    check.click("recent-sets")
                    first = check.testid("recent-sets").first
                    report["first_jump"] = first.inner_text()
                    ids = first.locator("[data-source-id]").evaluate_all(
                        "nodes=>nodes.map(n=>[n.dataset.sourceId,n.dataset.revision])")
                    report["jump_ids"] = ids
                    report["jump_screen"] = picture(check, "first-jump", 390)
                    report["checks"]["actuals_visible"] = ids == [
                        [point["record_ref"], str(point["revision"])] for point in reversed(actuals)]
            assert not errors
            ctx.close()
            return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--chromium")
    parser.add_argument("--baseline", action="store_true")
    args = parser.parse_args()
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "localhost,127.0.0.1"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chromium, headless=True, args=["--no-sandbox"])
        receipt = {"synthetic_only": True, "model_calls": 0, "browser": browser.version, "baseline": args.baseline,
                   "clock": CHECK, "cases": {}}
        for case in ("interruption", "new-pair", "with-prior", "follow"):
            result = sample(browser, case, args.output.resolve() / case)
            receipt["cases"][case] = result
            print(case, result["checks"], result["elapsed_ready_s"], [r["elapsed_reopen_s"] for r in result["reloads"]],
                  flush=True)
            (args.output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
        browser.close()
        if not args.baseline:
            assert all(all(item["checks"].values()) for item in receipt["cases"].values())


if __name__ == "__main__":
    main()
