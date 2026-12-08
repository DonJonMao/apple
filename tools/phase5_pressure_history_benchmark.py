"""Time an issued synthetic stress report opened by its public app deep link."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from pathlib import Path
from time import perf_counter
from urllib.parse import urlencode

from playwright.sync_api import sync_playwright
from product_repair_browser_benchmark import frozen, frozen_plot_traces, isolated_app, write

ARCHIVE_COMMIT = "6a2e84cee2b6550b8a1696216102be9ad2a2c8e8"
TABLES = ("joint_period_report", "analysis_run", "workflow_run", "report_content_object")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def backup(source, target):
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original, closing(
            sqlite3.connect(target)) as copy:
        original.backup(copy)
        copy.execute("PRAGMA journal_mode=DELETE")


def ledger(database):
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        return {name: connection.execute(f"SELECT count(*) FROM {name}").fetchone()[0] for name in TABLES}


def navigate(page, uri, report_id, preview, samples, output, *, timeout):
    previous = page.evaluate("performance.timeOrigin")
    started = perf_counter()
    partial = {}
    samples["active"] = partial

    def elapsed():
        return round((perf_counter() - started) * 1000, 3)

    page.goto(uri, wait_until="commit", timeout=timeout)
    finding = page.wait_for_function("""({id,previous})=>{
      if(performance.timeOrigin===previous)return false;
      const main=document.querySelector('[data-testid=stMain]');
      const report=main?.querySelector('[data-hz-report-id]');
      if(report?.dataset.hzReportId!==id)return false;
      const title=[...main.querySelectorAll('h2,h3')].find(h=>h.textContent.trim().startsWith('本期主要发现'));
      const first=title?.closest('[data-testid=stMarkdownContainer]')?.querySelector('li');
      return first?.getClientRects().length?first.innerText:false;
    }""", arg={"id": report_id, "previous": previous}, timeout=timeout)
    partial["first_fact_ms"] = elapsed()
    painted = finding.json_value()
    reading = preview["reading_view"]
    assert painted == reading["findings"][0].replace("**", "")
    chart = page.wait_for_function("""id=>{
      const matching=[...document.querySelectorAll('.js-plotly-plot')].filter(p=>{
        const box=p.closest('[data-testid=stElementContainer]');
        return p.getClientRects().length&&Array.isArray(p.data)&&!p.closest('[data-stale=true]')&&
          [...(box?.classList??[])].some(key=>key.startsWith('st-key-multi_period_plot-')&&key.includes(id));
      });
      if(matching.length!==1)return false;
      return matching[0].data.map(t=>({name:t.name??null,x:Array.from(t.x??[]),y:Array.from(t.y??[])}));
    }""", arg=report_id, timeout=timeout)
    partial["facts_and_trend_ms"] = elapsed()
    state = page.wait_for_function("""id=>{
      const main=document.querySelector('[data-testid=stMain]');
      const status=document.querySelector('[data-testid=stStatusWidget]');
      const render=main?.querySelector('[data-hz-render][data-workspace=review]');
      const button=main?.querySelector('.st-key-close_saved_report button');
      const report=main?.querySelector('[data-hz-report-id]');
      if(report?.dataset.hzReportId!==id||!render||!button?.getClientRects().length||button.disabled||
          status?.getClientRects().length||main.querySelector('[data-stale=true],[data-testid=stException]'))return false;
      return {render_id:render.dataset.hzRender,server_ms:Number(render.dataset.serverMs),
        reading_view:report.dataset.readingView};
    }""", arg=report_id, timeout=timeout)
    partial["interactive_ms"] = elapsed()
    actual_state = state.json_value()
    assert actual_state["reading_view"] == reading["version"]
    assert chart.json_value() == frozen_plot_traces(reading)
    assert actual_state["render_id"] not in {row["render_id"] for row in samples["samples"]}
    samples["samples"].append({**partial, **actual_state, "report_id": report_id,
        "final_cleanup_ms": round(partial["interactive_ms"] - partial["facts_and_trend_ms"], 3)})
    samples.pop("active")
    write(output, samples)


def run(args):
    controller = json.loads((args.issuance / "receipt.json").read_text())
    generation = json.loads((args.issuance / "generation.json").read_text())
    assert controller["expected_commit"] == generation["expected_commit"] == ARCHIVE_COMMIT
    assert controller["fixture"] == generation["synthetic_fixture"] == "synthetic-100000"
    assert generation["period"] == "month" and generation["complete"] and not generation["smoke_only"]
    issued = generation["samples"][0]
    report_id = issued["report_id"]
    original = Path(controller["workspace"]) / "synthetic.sqlite3"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    profile = {"synthetic_only": True, "archive_issuer": ARCHIVE_COMMIT, "fixture": controller["fixture"],
        "fixture_original_signature": controller["original_files_before"], "cutoff": generation["cutoff"],
        "report_id": report_id, "app_checkout_head": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=args.source_root, text=True).strip(),
        "platform": platform.platform(), "cpu_affinity": sorted(os.sched_getaffinity(0)),
        "mode": "real archived report URL navigation to same report; same server and Chromium context",
        "concurrent_load": "dedicated CPU range, shared host and parallel isolated benchmark channels",
        "timing_scope": "before browser navigation to first fact, visible chart and active controls after DOM cleanup",
        "os_cache_cleared": False, "step_timeout_ms": args.timeout_ms, "requested_cold_count": 1,
        "requested_warm_count": args.warm, "samples": []}
    with tempfile.TemporaryDirectory(prefix="synthetic-archive-pressure-") as directory:
        folder = Path(directory)
        database = folder / ".local/healthzip.sqlite3"
        knowledge = folder / ".local/knowledge"
        knowledge.mkdir(parents=True)
        backup(original, database)
        for name in ("sources.sqlite3", "theories.sqlite3"):
            backup(Path(controller["shared_knowledge_root"]) / name, knowledge / name)
        profile["before_ledger"] = ledger(database)
        began = perf_counter()
        stored, preview, markdown = frozen(database, report_id)
        profile["driver_frozen_read_ms"] = round((perf_counter() - began) * 1000, 3)
        profile["content_ref"], profile["reading_ref"] = stored["content_ref"], stored["reading_ref"]
        expected_bytes = markdown.encode()
        profile["frozen_markdown_sha256"] = sha(expected_bytes)
        assert profile["frozen_markdown_sha256"] == issued["markdown_sha256"]
        assert (stored["content_ref"], stored["reading_ref"]) == (issued["content_ref"], issued["reading_ref"])
        write(args.output, profile)
        try:
            began = perf_counter()
            with isolated_app(args.source_root, folder) as base, sync_playwright() as playwright:
                profile["service_startup_ms"] = round((perf_counter() - began) * 1000, 3)
                browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
                profile["browser"] = browser.version
                with browser.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True) as context:
                    context.route("http**/*", lambda route: route.continue_()
                                  if route.request.url.startswith(base + "/") else route.abort())
                    page = context.new_page()
                    uri = base + "/?" + urlencode({"workspace": "review", "report": report_id})
                    for _ in range(args.warm + 1):
                        navigate(page, uri, report_id, preview, profile, args.output, timeout=args.timeout_ms)
                    with page.expect_download(timeout=args.timeout_ms) as download:
                        page.get_by_role("button", name="下载这份复盘", exact=True).click(timeout=args.timeout_ms)
                    downloaded = download.value.path().read_bytes()
                    assert downloaded == expected_bytes
                    profile["actual_download_matching_bytes"] = len(downloaded)
                browser.close()
        except Exception as exc:
            profile["failure"] = {"type": type(exc).__name__, "message": str(exc)}
            raise
        finally:
            profile["after_ledger"] = ledger(database)
            profile["ledger_deltas"] = {name: profile["after_ledger"][name] - value
                for name, value in profile["before_ledger"].items()}
            reloaded, _, reopened = frozen(database, report_id)
            profile["archive_unchanged"] = stored == reloaded and expected_bytes == reopened.encode()
            profile["complete"] = (len(profile["samples"]) == args.warm + 1
                and profile.get("actual_download_matching_bytes") is not None and profile["archive_unchanged"]
                and not any(profile["ledger_deltas"].values()))
            if len(profile["samples"]) == args.warm + 1 and args.warm:
                values = sorted(row["interactive_ms"] for row in profile["samples"][1:])
                profile["observed_warm_p95_ms"] = values[math.ceil(.95 * len(values)) - 1]
            write(args.output, profile)
    assert profile["complete"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--issuance", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--warm", type=int, default=30)
    parser.add_argument("--timeout-ms", type=int, default=120_000)
    args = parser.parse_args()
    assert args.warm >= 0 and args.timeout_ms > 0
    run(args)


if __name__ == "__main__":
    main()
