"""Measure the shared pretraining deadline with two targets and a real loopback model."""

import argparse
import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from muscle_judgment_browser import (
    ROOT,
    BrowserCheck,
    _clock_script,
    _consent,
    _nav,
    _start_and_time,
    isolated_app,
)
from playwright.sync_api import expect, sync_playwright

from healthzip.ai.client import AIConfig, _endpoint
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from tests.muscle_judgment_fixture import (
    BACK,
    BENCH,
    CHEST,
    INCLINE,
    PULLDOWN,
    ROW,
    SESSION_CUTOFF,
    _items,
    seed_judgment_back_history,
    seed_judgment_user,
    training_clock,
)
from tests.muscle_judgment_public_fixture import seed_public_judgment_knowledge


def measure(config, sources, output):
    template_id = "synthetic-two-target-budget"
    with TemporaryDirectory(prefix="healthzip-pretraining-budget-") as temporary:
        folder = Path(temporary)
        database = folder / ".local" / "healthzip.sqlite3"
        library = folder / ".local" / "knowledge"
        seed_public_judgment_knowledge(library, endpoint=_endpoint(config.base_url), sources=sources)
        with closing(Repository(database)) as repo:
            seed_judgment_user(repo)
            seed_judgment_back_history(repo, days=("2026-10-20", "2026-10-27", "2026-11-03",
                                                   "2026-11-10", "2026-11-17", "2026-11-24"))
            with training_clock("2026-12-01T18:00:00+08:00"):
                TrainingService(repo).create_template("合成胸背计划", _items((BENCH, INCLINE), CHEST) +
                    _items((PULLDOWN, ROW), BACK, representative=PULLDOWN), template_id=template_id,
                    template_goals={"muscle_target_ids": [CHEST, BACK]})
        trace = output / "requests.jsonl"
        trace.touch(exist_ok=False)
        clock, wrapper = _clock_script(ROOT, folder, trace=trace, paired=True)
        clock.write_text(SESSION_CUTOFF)
        with sync_playwright() as playwright, isolated_app(ROOT, folder, script=wrapper) as base:
            with playwright.chromium.launch(headless=True, args=["--no-sandbox"]) as browser:
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
                page = context.new_page()
                _consent(page, base)
                _nav(page, 1440, "训练")
                check = BrowserCheck(page, database, output)
                _, review, elapsed = _start_and_time(check, template_id,
                                                     ready_timeout=int((config.timeout_seconds + 45) * 1000))
                entries = review["muscle_judgments"]
                assert {row["target_id"] for row in entries} == {CHEST, BACK}
                completed = [row for row in entries if row["status"] == "completed"]
                recommendations = check.testid("muscle-judgment-priority").filter(visible=True)
                expect(recommendations).to_have_count(int(bool(completed)))
                if len(completed) > 1:
                    check.frame.get_by_text("其他部位研判", exact=True).click()
                    expect(recommendations).to_have_count(len(completed))
                requests = [json.loads(line) for line in trace.read_text().splitlines()]
                closes = {"timeout", "time_budget_exhausted", "model_timeout"}
                result = {"chromium": browser.version, "model": config.model, "shared_budget_seconds": config.timeout_seconds,
                          "facts_visible_seconds": elapsed["facts_visible_seconds"],
                          "all_targets_settled_seconds": elapsed["judgment_visible_seconds"],
                          "first_signed_action_visible_seconds": elapsed["judgment_visible_seconds"] if completed else None,
                          "all_signed_actions_available_seconds": elapsed["judgment_visible_seconds"] if len(completed) == len(entries) else None,
                          "timeout_targets": sum(row.get("reason_code") in closes for row in entries),
                          "signed_target_count": len(completed), "target_count": len(entries),
                          "review_id": review["review_id"], "cutoff_time": review["cutoff_time"],
                          "targets": [{key: row.get(key) for key in ("target_id", "status", "reason_code")}
                                      | {"model_elapsed_ms": row["audit"].get("model_elapsed_ms")} for row in entries],
                          "provider_requests": [{key: request.get(key) for key in ("target", "timeout", "seconds", "error_type")}
                                                for request in requests]}
                (output / "budget.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
                return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-sources", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    config = AIConfig.from_env()
    if not config or urlsplit(config.base_url).hostname != "127.0.0.1" or not config.muscle_judgment_selection:
        parser.error("Configure the real IPv4 loopback provider in selection mode")
    args.output.mkdir(mode=0o700, parents=True)
    print(json.dumps(measure(config, args.public_sources, args.output), ensure_ascii=False))


if __name__ == "__main__":
    main()
