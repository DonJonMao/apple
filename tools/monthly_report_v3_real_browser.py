"""One explicitly budgeted, synthetic M01 UI generation on the existing model.

Prepare with --help; only --execute-real reserves and sends the diagnostic.
Credentials remain in the parent/child process environment and are never written
to the wrapper, manifest or transport trace. This starts only an isolated app.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests/training"))

from monthly_report_v3_acceptance import (  # noqa: E402
    configured_loopback,
    reserve_requests,
    source_tree_digest,
    stamp,
    write_json,
)

from healthzip.ai.muscle_judgment import MuscleJudgmentClient  # noqa: E402
from healthzip.db.repository import Repository  # noqa: E402
from healthzip.workflows.period_report import load_report  # noqa: E402
from healthzip.workflows.report_objects import read_muscle_judgment  # noqa: E402
from tests.monthly_report_v3_fixture import CUTOFF, seed_monthly_v3  # noqa: E402
from tests.muscle_judgment_fixture import CHEST  # noqa: E402
from tests.muscle_judgment_public_fixture import seed_public_judgment_knowledge  # noqa: E402


def instrument_wrapper_source(source, trace):
    """Preserve the shared request clock wrapper and add isolated trace/consent."""
    before = (
        "from pathlib import Path\n"
        f"runpy.run_path({str(ROOT / 'tests/muscle_judgment_browser_trace.py')!r})['install']"
        f"(Path({str(trace)!r}),paired=True)\n"
        "st.session_state.setdefault('health_explanation_network_consent',True)\n"
    )
    return source.replace("runpy.run_path(", before + "runpy.run_path(", 1)


def real_wrapper(folder, trace):
    from monthly_report_v3_browser import wrapper

    script = wrapper(folder, cutoff=CUTOFF)
    script.write_text(instrument_wrapper_source(script.read_text(encoding="utf-8"), trace), encoding="utf-8")
    return script


def _download(page, report, target, *, live=False):
    label = "下载身体与力量联合报告" if live else "下载这份复盘"
    with page.expect_download() as event:
        page.get_by_role("button", name=label, exact=True).click()
    event.value.save_as(target)
    data = target.read_bytes()
    assert data == report["markdown"].encode()
    return {"bytes":len(data), "sha256":hashlib.sha256(data).hexdigest(), "frozen_exact":True}


def _trace_rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def run(args):
    from monthly_report_v3_browser import browser_launch, check_reading, connect_page, settled
    from playwright.sync_api import sync_playwright
    from strength_workbench_browser_check import isolated_app

    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    work = output / "workspace"
    work.mkdir()
    trace = output / "synthetic-transport.jsonl"
    trace.touch(mode=0o600)
    config = configured_loopback(schema=args.format != "json")
    config = replace(config, muscle_judgment_schema=args.format == "schema",
                     muscle_judgment_selection=args.format == "selection")
    provider = MuscleJudgmentClient(config)
    database = work / ".local/healthzip.sqlite3"
    with closing(Repository(database)) as repo:
        fixture = seed_monthly_v3(repo, "M01")
    source_registration = seed_public_judgment_knowledge(database.parent / "knowledge", endpoint=provider.endpoint,
                                                        sources=args.sources)
    script = real_wrapper(work, trace)
    write_json(output / "fixture.json", fixture)
    result = {"synthetic_only":True, "case":"M01", "repeat":"ui-M01-1", "mode":"diagnostic",
              "model":provider.identity, "source_tree_sha256":source_tree_digest(), "started_at":stamp(),
              "business_cutoff":CUTOFF, "actual_execution_clock":"UTC wall clock recorded independently",
              "isolated_consent_setup":True, "source_registration":source_registration,
              "independent_semantic_review":{"status":"pending", "reviewer_kind":None},
              "acceptance_complete":False}
    write_json(output / "receipt.json", result)
    env = {"HEALTHZIP_AI_API_KEY":config.api_key, "HEALTHZIP_AI_BASE_URL":config.base_url,
           "HEALTHZIP_AI_MODEL":config.model, "HEALTHZIP_AI_TIMEOUT_SECONDS":str(config.timeout_seconds),
           "HEALTHZIP_AI_ALLOW_SENSITIVE":"1" if config.allow_sensitive else "0",
           "HEALTHZIP_AI_MUSCLE_JUDGMENT_SCHEMA":{"selection":"selection", "schema":"1", "json":"0"}[args.format],
           "NO_PROXY":"127.0.0.1,localhost", "no_proxy":"127.0.0.1,localhost"}
    libraries = Path("/tmp/healthzip-browser-libs/extracted/usr/lib/aarch64-linux-gnu")
    if libraries.exists():
        env["LD_LIBRARY_PATH"] = str(libraries)
    public_env = {key:env[key] for key in ("LD_LIBRARY_PATH", "NO_PROXY", "no_proxy") if key in env}
    with patch.dict(os.environ, public_env), sync_playwright() as playwright:
        browser = browser_launch(playwright)
        result["chromium_version"] = browser.version
        try:
            with patch.dict(os.environ, env), isolated_app(ROOT, work, script=script) as base:
                context, page, errors = connect_page(browser, base, width=args.width)
                page.goto(base + "/?workspace=review&report_mode=month&report_month=2026-11")
                generate = page.get_by_role("button", name="生成 2026-11 月报", exact=True)
                generate.wait_for(timeout=90000)
                settled(page)
                chooser = page.get_by_role("combobox", name="本次建议参考的计划会话", exact=True)
                chooser.click()
                page.get_by_role("option", name="v3 已选择的下一次计划 · 2026-11-30", exact=True).click()
                settled(page)
                assert not _trace_rows(trace)
                # This is the only report request reservation. Internal repair
                # shares its existing production deadline and repair allowance.
                reserve_requests(args.ledger, "diagnostic", [("M01", "ui-M01-1")], 0)
                result["reserved_at"] = stamp()
                result["selected_plan_session_id"] = fixture["plan_session_id"]
                write_json(output / "receipt.json", result)
                started = perf_counter()
                generate.click()
                fact_link = page.get_by_role("link", name="打开已保存的事实版", exact=True)
                fact_link.wait_for(timeout=int((config.timeout_seconds + 45) * 1000))
                result["first_fact_visible_seconds"] = perf_counter() - started
                fact_id = parse_qs(urlsplit(fact_link.get_attribute("href")).query)["report"][0]
                with closing(Repository(database)) as repo:
                    fact = load_report(repo, fact_id)
                fact_bytes = fact["markdown"].encode()
                (output / "first-facts.md").write_bytes(fact_bytes)
                result.update(fact_report_id=fact_id, fact_sha256=hashlib.sha256(fact_bytes).hexdigest(),
                              fact_visible_at=stamp())
                page.screenshot(path=str(output / "facts-visible-before-model.png"))
                write_json(output / "receipt.json", result)
                page.locator("[data-hz-report-id]").wait_for(state="attached", timeout=int((config.timeout_seconds + 45) * 1000))
                result["final_report_visible_seconds"] = perf_counter() - started
                final_id = page.locator("[data-hz-report-id]").get_attribute("data-hz-report-id")
                final, _, _ = check_reading(page, database, final_id)
                with closing(Repository(database)) as repo:
                    judgment = read_muscle_judgment(repo, final, CHEST)
                    reopened_facts = load_report(repo, fact_id)
                assert final_id != fact_id and final.get("preceding_fact_report_id") == fact_id
                assert reopened_facts["markdown"].encode() == fact_bytes
                assert result["first_fact_visible_seconds"] < result["final_report_visible_seconds"]
                result.update(final_report_id=final_id, preceding_fact_report_id=final["preceding_fact_report_id"],
                    model_status=judgment["status"], model_reason=judgment.get("reason_code"),
                    facts_unchanged_after_model=True, final_visible_at=stamp())
                write_json(output / "judgment.json", judgment)
                (output / "model-month.md").write_text(final["markdown"], encoding="utf-8")
                before_reads = trace.read_bytes()
                result["live_download"] = _download(page, final, output / "live-download.md", live=True)
                assert trace.read_bytes() == before_reads
                page.screenshot(path=str(output / "model-result.png"))
                result["reopened"] = []
                for identity, expected, name in ((fact_id, fact, "facts"), (final_id, final, "model")):
                    page.goto(base + "/?workspace=review&report=" + identity)
                    check_reading(page, database, identity)
                    download = _download(page, expected, output / (name + "-reopened.md"))
                    assert trace.read_bytes() == before_reads
                    result["reopened"].append({"report_id":identity, "download":download, "new_model_calls":0})
                result["console_errors"] = errors
                result["calls"] = _trace_rows(trace)
                result["actual_call_count"] = len(result["calls"])
                assert result["actual_call_count"] == judgment.get("audit", {}).get("model_calls")
                assert 1 <= result["actual_call_count"] <= 2 and not errors
                result["fact_first_and_frozen_reads_pass"] = True
                result["finished_at"] = stamp()
                write_json(output / "receipt.json", result)
                context.close()
        except Exception as exc:
            result.update(error_type=type(exc).__name__, error=str(exc), finished_at=stamp(),
                          calls=_trace_rows(trace), fact_first_and_frozen_reads_pass=False)
            write_json(output / "receipt.json", result)
            raise
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sources", type=Path, default=Path("/dev/shm/healthzip-muscle-judgment-run/public-sources"))
    parser.add_argument("--ledger", type=Path, default=Path(".local/monthly-report-v3/model-budget.json"))
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--format", choices=("selection", "schema", "json"), default="selection")
    parser.add_argument("--execute-real", action="store_true")
    args = parser.parse_args()
    if not args.execute_real:
        parser.error("--execute-real is required to reserve and send the final UI diagnostic")
    run(args)


if __name__ == "__main__":
    main()
