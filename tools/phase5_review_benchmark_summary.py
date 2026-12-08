"""Verify and compact the isolated Phase 5 submission-recheck results."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import re
import sqlite3
import subprocess
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from functools import cache
from importlib.metadata import version
from pathlib import Path

from phase5_performance_summary import authority, frozen_store_counts, summarize

CUTOFF = "2026-11-22T00:00:00+08:00"
REVISIONS = {"baseline": "6a2e84cee2b6550b8a1696216102be9ad2a2c8e8", "candidate": "dd630ae"}
FIXTURES = {"personal-week": ("synthetic-two-year.sqlite3", 11680, 1672),
            "personal-month": ("synthetic-two-year.sqlite3", 11680, 1672),
            "100k-month": ("synthetic-100000.sqlite3", 100001, 10000),
            "1m-month": ("synthetic-1000000.sqlite3", 1000001, 10000)}
LIMITS = {"generation": (15, 3), "read": (3, 1), "reopen": (3, 1)}
BROWSER_STAGES = ("first_fact_ms", "facts_and_trend_ms", "interactive_ms", "final_cleanup_ms",
                  "driver_frozen_read_ms", "app_final_render_server_ms")
READ_IDENTITY = ("report_id", "reading_response_sha256", "manifest_sha256", "content_ref", "reading_ref",
                 "frozen_reading_object_sha256", "reading_view_sha256", "markdown_sha256")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def maybe_load(path):
    return load(path) if path.is_file() else None


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def json_digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


@cache
def verified_source_head(source):
    subprocess.run(["git", "-C", str(source), "diff", "--quiet", "HEAD", "--", "src", "app.py", ".streamlit"], check=True)
    return subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()


def timing(samples, phase):
    assert all(math.isfinite(value) and value >= 0 for value in samples)
    result = {"cold_n": int(bool(samples)), "warm_n": max(0, len(samples) - 1), "samples_s_in_order": samples,
              "cold_s": samples[0] if samples else None, "warm_30_p95_s": None,
              "cold_met": samples[0] <= LIMITS[phase][0] if samples else None, "warm_30_p95_met": None}
    if len(samples) == 31:
        distribution = summarize(samples, *LIMITS[phase])
        result.update(warm_30_p95_s=distribution["warm_p95_s"], warm_30_p95_met=distribution["warm_p95_within_budget"])
    return result


def command(raw, source, kind, expected_revision, label):
    argv = raw["argv"]
    assert argv[:2] == ["taskset", "-c"] and raw["revision"].startswith(expected_revision)
    assert verified_source_head(source) == raw["revision"]
    assert raw["period"] == label.split("-")[1] and raw["fixture"] == FIXTURES[label][0]
    for flag, val in (("--warm", "30"), ("--cutoff", CUTOFF), ("--period", raw["period"])):
        assert argv[argv.index(flag) + 1] == val
    assert "--smoke" not in argv and "--history-only" not in argv
    driver = Path(argv[4])
    actual_driver = driver if driver.is_absolute() else source / driver
    assert actual_driver.name == f"product_repair_{kind}_benchmark.py"
    portable = [*argv[:3], "$PYTHON", "$DRIVER", *argv[5:]]
    placeholders = {"--output": "$CASE_OUT", "--shared-knowledge-root": "$KNOWLEDGE_COPY",
                    "--synthetic": "$SQLITE_FIXTURE", "--database": "$SQLITE_FIXTURE",
                    "--expected-source-manifest": "$SOURCE_MANIFEST", "--cache-root": "$ISOLATED_CACHE",
                    "--source-root": "$FROZEN_SOURCE"}
    for flag, value in placeholders.items():
        if flag in portable:
            portable[portable.index(flag) + 1] = value
    return {"source_revision": raw["revision"], "start_utc": raw["start_utc"], "end_utc": raw["end_utc"],
            "exit_code": raw["exit_code"], "cpu_set": argv[2], "driver_sha256": digest(actual_driver),
            "argv_with_portable_paths": portable, "intentional_stop": raw.get("intentional_stop")}


def backend_stage(path, phase):
    raw = load(path)
    assert raw["cutoff"] == CUTOFF and not raw["smoke_only"]
    if phase == "audit":
        return {"stage_receipt_sha256": digest(path), "complete": raw["complete"], "samples": raw["samples"],
                "integrity": raw.get("integrity"), "raw_dependencies": raw.get("raw_dependencies"),
                "offline_reconstruction_exact": raw.get("offline_reconstruction_exact"),
                "offline_workflow_reconstruction_exact": raw.get("offline_workflow_reconstruction_exact"),
                "referenced_unique_bytes": raw.get("referenced_unique_bytes"), "error": raw.get("error")}
    rows = raw["samples"][:31]
    assert [sample["label"] for sample in rows] == (["cold", *(f"warm-{i:02}" for i in range(1, 31))][:len(rows)])
    for row in rows:
        assert row["global_metric_count"] == 77 and not row["current_full_analysis_returned"]
        assert row["all_frozen_reading_fields_exact"] and row["all_response_metadata_and_keys_exact"]
        if phase == "read":
            assert not row["full_analysis_read"]
    measured = timing([sample["seconds"] for sample in rows], phase)
    result = {"stage_receipt_sha256": digest(path), "complete": raw["complete"], "timing": measured,
              "observation_identities": [{key: row[key] for key in READ_IDENTITY} for row in rows],
              "storage_format": rows[0]["storage_format"] if rows else None,
              "host_load_start_end": [raw.get("initial_host_load"), raw.get("final_host_load")],
              "cold_progress_stages": rows[0]["stages"] if rows and phase == "generation" else None,
              "error": raw.get("error"), "last_active_observation": raw.get("active")}
    if raw["complete"]:
        assert len(rows) == 31 and raw["warm"]["p95_s"] == measured["warm_30_p95_s"]
        assert list(raw["budgets"].values()) == [measured["cold_met"], measured["warm_30_p95_met"]]
        if phase == "generation":
            ids = [row["report_id"] for row in rows]
            assert raw["new_explicit_report_ids"] == ids and len(set(ids)) == raw["explicit_report_versions"] == 31
            assert raw["immutable_content_refs"] == raw["immutable_reading_refs"] == 1
            original = raw["first_complete_reading_response"]
            assert digest(path.parent / original["path"]) == original["sha256"]
            result["first_reading_response_sha256"] = original["sha256"]
        else:
            result["timed_sql_query_count"] = [row["query_count"] for row in rows]
    return result


def browser_stage(path, phase):
    raw = load(path)
    assert raw["service_clock"] == CUTOFF
    rows = raw["samples"]
    assert len(rows) <= 31
    for row in rows:
        assert row["new_plot_dom_verified"] and row["final_rerun_stale_nodes_removed"] and row["one_reading_path"]
        assert 0 <= row["first_fact_ms"] <= row["facts_and_trend_ms"] <= row["interactive_ms"]
        assert math.isclose(row["interactive_ms"] - row["facts_and_trend_ms"], row["final_cleanup_ms"])
    measured = timing([row["interactive_ms"] / 1000 for row in rows], phase)
    stages = {key: [row[key] for row in rows] for key in BROWSER_STAGES}
    for values in stages.values():
        assert all(math.isfinite(value) and value >= 0 for value in values)
    ids = [row["report_id"] for row in rows]
    assert len({row["render_identity"] for row in rows}) == len(rows)
    if phase == "generation":
        assert len(set(ids)) == len(ids)
    else:
        assert ids == [row["requested_report_id"] for row in raw.get("history_selections", [])[:len(ids)]]
        assert len(set(ids)) == min(2, len(ids))
    download = raw.get("download", {})
    entries = download.get("samples", [])
    for row in entries:
        assert row["frozen_markdown_bytes_exact"] and row["sha256"] == download["sha256"]
        assert row["report_id"] == ids[-1] and row["bytes"] == download["bytes"]
    if entries:
        assert digest(path.parent / download["body_artifact"]) == download["sha256"] == rows[-1]["markdown_sha256"]
    if raw.get("complete"):
        assert len(entries) == len(rows) == 31 and raw["existing_frozen_reports_unchanged"]
        assert math.isclose(raw["warm"]["interactive_ms"]["p95"] / 1000, measured["warm_30_p95_s"])
        assert raw["budgets"]["cold_interactive_within_budget"] == measured["cold_met"]
        assert raw["budgets"]["warm_30_p95_within_budget"] == measured["warm_30_p95_met"]
        assert raw["layout_pass"] is not None and raw["reading_captures_pass"] is not None
    return {"stage_receipt_sha256": digest(path), "complete": bool(raw.get("complete")), "timing": measured,
            "stages_ms_in_order": stages, "report_ids_in_order": ids,
            "plot_sha256s": sorted({json_digest(row["actual_plots"]) for row in rows}),
            "first_finding_sha256s": sorted({json_digest(row["first_finding"]) for row in rows}),
            "markdown_sha256s": sorted({row["markdown_sha256"] for row in rows}),
            "download_exact_samples": entries, "error": (raw.get("failure") or "").splitlines()[:1],
            "last_active_observation": raw.get("active_observation"), "layout_pass": raw.get("layout_pass"),
            "reading_captures_pass": raw.get("reading_captures_pass"),
            "native_point_selection": raw.get("native_point_selection")}


def frozen_browser_ledger(database, generated, reopened, *, complete):
    sql = """SELECT report.report_id, reading.payload_json, report.markdown
             FROM joint_period_report AS report
             LEFT JOIN report_content_object AS reading
               ON reading.object_id=json_extract(report.payload_json, '$.reading_ref')
              AND reading.user_id=report.user_id"""
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("PRAGMA query_only=ON")
        rows = {identity: (json.loads(body)["analysis_run_id"], hashlib.sha256(text.encode()).hexdigest())
                for identity, body, text in conn.execute(sql)}
    issued = set(generated.get("report_ids_in_order", ()))
    viewed = set(reopened.get("report_ids_in_order", ()))
    assert issued <= rows.keys() and viewed <= issued
    assert set(generated.get("markdown_sha256s", ())) == {rows[identity][1] for identity in issued}
    assert set(reopened.get("markdown_sha256s", ())) == {rows[identity][1] for identity in viewed}
    distinct_analyses = len({run for run, _ in rows.values()})
    if complete:
        assert issued == rows.keys() and distinct_analyses == 1
    return {"table_counts": frozen_store_counts(database), "unique_bound_analyses": distinct_analyses,
            "actual_published_reports": len(rows), "published_without_completed_ui_observation": len(rows) - len(issued),
            "all_reopened_are_original_published_ids": True}


def read_case(root, kind, side, label, *, expected_revision=None):
    folder = root / f"{side}-{kind}"
    case = folder / label
    command_path = folder / (label + "-command.json")
    params = maybe_load(command_path)
    if kind == "browser" and side == "baseline" and label == "1m-month" and not case.exists():
        return {"status": "not_run_baseline_publication_failure"}
    meta = maybe_load(case / ("summary.json" if kind == "browser" else "receipt.json")) or {}
    status = "awaiting_terminal_receipt"
    if params:
        status = "complete" if params["exit_code"] == 0 else "nonzero_exit"
        if params.get("intentional_stop"):
            assert params["exit_code"] != 0
            status = "intentional_stop"
    result = {"status": status, "stages": {}}
    if not meta:
        return result
    fixture = folder / (label + "-temp") / FIXTURES[label][0]
    source = Path(meta["source_root"])
    if params:
        result["invocation"] = command(params, source, kind, expected_revision or REVISIONS[side], label)
        log = folder / (label + ".log")
        result["terminal_log_sha256"] = digest(log)
        if params["exit_code"] and log.stat().st_size:
            matches = re.findall(r'^\s*File "([^"]+)", line (\d+), in (\S+)', log.read_text(), re.M)
            result["terminal_stack"] = [{"file": Path(path).name, "line": int(lineno), "function": name}
                                        for path, lineno, name in matches]
    assert meta.get("synthetic_only") or meta.get("data") == "synthetic_only"
    result["environment"] = {key: meta[key] for key in ("platform", "os_cache_cleared", "concurrent_load")}
    result["fixture"] = {"filename": fixture.name, "bytes": fixture.stat().st_size, "sha256": digest(fixture),
                         "health_samples": FIXTURES[label][1], "training_sets": FIXTURES[label][2]}
    stage_names = ("generation", "reopen") if kind == "browser" else ("generation", "read", "audit")
    read_stage = browser_stage if kind == "browser" else backend_stage
    result["stages"] = {stage: read_stage(case / f"{stage}.json", stage) for stage in stage_names
                        if (case / f"{stage}.json").exists()}
    if kind == "browser":
        assert not meta["smoke_driver_trial_only"]
        counts = meta["counts"]
        assert counts["health_sample_count"] == result["fixture"]["health_samples"]
        assert counts["training_set_count"] == result["fixture"]["training_sets"]
        assert counts["full_report_count_before"] == 0
        result["measured_product_source_sha256"] = digest(case / "measured-source-manifest.json")
        result["product_version"] = meta["report_product"]
        result["environment"].update({key: meta[key] for key in ("logical_cpu", "initial_host_load")})
        if status == "complete":
            assert meta["complete"] and meta["product_source_stable"] and meta["original_reports_unchanged"]
            assert all(stage["complete"] for stage in result["stages"].values())
        if status != "awaiting_terminal_receipt":
            database = Path(meta["retained_synthetic_workspace"]) / ".local/healthzip.sqlite3"
            stages = result["stages"]
            result["frozen_ledger"] = frozen_browser_ledger(database, stages.get("generation", {}), stages.get("reopen", {}),
                                                            complete=status == "complete")
    else:
        assert not meta["smoke_only"] and meta["warm_samples_requested"] == 30
        result["measured_product_source_sha256"] = digest(case / "source-manifest.json")
        result["raw_source_tables"] = meta["before_raw_tables"]
        result["environment"].update({key: meta[key] for key in ("cpu_count", "memory")})
        result["frozen_ledger"] = (frozen_store_counts(Path(meta["workspace"]) / "synthetic.sqlite3")
                                   if status != "awaiting_terminal_receipt" else None)
        if status == "complete":
            assert meta["complete"] and meta["raw_source_tables_unchanged"] and meta["source_unchanged_across_all_phases"]
            assert meta["original_fixture_files_unchanged"] and all(stage["complete"] for stage in result["stages"].values())
            issued = result["stages"]["generation"]["observation_identities"][-1]
            assert all(row == issued for row in result["stages"]["read"]["observation_identities"])
            audit = result["stages"]["audit"]
            assert audit["offline_reconstruction_exact"] and audit["offline_workflow_reconstruction_exact"]
            assert audit["raw_dependencies"]["exact_frozen_training_vs_asof"] and audit["raw_dependencies"]["exact_frozen_body_vs_asof"]
            recorded = next(iter(meta["original_files_before"].values()))
            assert recorded["bytes"] == result["fixture"]["bytes"] and recorded["sha256"] == result["fixture"]["sha256"]
    if meta.get("shared_knowledge_authority_unchanged"):
        result["knowledge_authority"] = authority(meta)
    else:
        assert status != "complete"
    return result


def differing_paths(old, new, path=()):
    if type(old) is not type(new):
        yield path
    elif isinstance(old, dict):
        yield from (path + (key,) for key in old.keys() ^ new.keys())
        for key in old.keys() & new.keys():
            yield from differing_paths(old[key], new[key], path + (key,))
    elif isinstance(old, list):
        if len(old) != len(new):
            yield path
        for before, after in zip(old, new):
            yield from differing_paths(before, after, path + ("[]",))
    elif old != new:
        yield path


def cross_version(root, kind, label, baseline, candidate):
    if "fixture" not in baseline or "fixture" not in candidate:
        return None
    assert baseline["fixture"] == candidate["fixture"]
    same_authority = (baseline["knowledge_authority"] == candidate["knowledge_authority"]
                      if "knowledge_authority" in baseline and "knowledge_authority" in candidate else None)
    assert same_authority is not False
    result = {"input_bytes_and_sha256_match": True, "knowledge_authority_exact": same_authority,
              "both_complete": baseline["status"] == candidate["status"] == "complete"}
    if kind == "backend":
        result["raw_source_tables_exact"] = baseline["raw_source_tables"] == candidate["raw_source_tables"]
        if result["both_complete"]:
            old_view, new_view = (load(root / f"{side}-backend" / label / "first-reading-response.json")["reading_view"]
                                  for side in REVISIONS)
            paths = Counter("/".join(path) for path in differing_paths(old_view, new_view))
            result["reading_view_changed_paths"] = dict(sorted(paths.items()))
            allowed = {"multi_period/fact_id", "multi_period/body/[]/points/[]/fact_id",
                       "multi_period/training_longitudinal_profile/fact_id"}
            result["reading_view_same_except_recorded_fact_ids"] = set(paths) <= allowed
            gens = [item["stages"]["generation"]["observation_identities"][0] for item in (baseline, candidate)]
            result["markdown_exact"] = gens[0]["markdown_sha256"] == gens[1]["markdown_sha256"]
            raw = [item["stages"]["audit"]["raw_dependencies"] for item in (baseline, candidate)]
            result["raw_dependencies_same_except_multi_period_fact_id"] = (
                {k: v for k, v in raw[0].items() if k != "multi_period_fact_id"}
                == {k: v for k, v in raw[1].items() if k != "multi_period_fact_id"})
    else:
        if "invocation" in baseline and "invocation" in candidate:
            assert baseline["invocation"]["driver_sha256"] == candidate["invocation"]["driver_sha256"]
        result["observed_content"] = {phase: {key: baseline["stages"][phase][key] == candidate["stages"][phase][key]
            for key in ("plot_sha256s", "first_finding_sha256s", "markdown_sha256s")}
            for phase in ("generation", "reopen") if all(item["stages"].get(phase, {}).get("report_ids_in_order")
                for item in (baseline, candidate))}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--chromium", type=Path, required=True, help="Executable actually used by the runs")
    parser.add_argument("--browser-candidate-rerun", type=Path, help="Separate root with the corrected candidate browser runs")
    parser.add_argument("--rerun-candidate-revision", help="Candidate SHA for the corrected browser run")
    parser.add_argument("--allow-live", action="store_true", help="Write a provisional audit for active runs")
    arg = parser.parse_args()
    if bool(arg.browser_candidate_rerun) != bool(arg.rerun_candidate_revision):
        parser.error("the corrected browser run needs both its root and candidate SHA")
    outcomes = {}
    for kind in ("backend", "browser"):
        for label in FIXTURES:
            cases = {side: read_case(arg.runs, kind, side, label) for side in REVISIONS}
            cases["comparison"] = cross_version(arg.runs, kind, label, **cases)
            outcomes.setdefault(kind, {})[label] = cases
    if arg.browser_candidate_rerun:
        for label in FIXTURES:
            original = outcomes["browser"][label]
            recovered = read_case(arg.browser_candidate_rerun, "browser", "candidate", label,
                                  expected_revision=arg.rerun_candidate_revision)
            for key in ("fixture", "knowledge_authority"):
                if key in recovered and key in original["candidate"]:
                    assert recovered[key] == original["candidate"][key]
            cases = {"baseline": original["baseline"], "candidate": recovered}
            cases["comparison"] = cross_version(arg.runs, "browser", label, **cases)
            outcomes.setdefault("browser_corrected_candidate", {})[label] = cases
    pending = [(kind, label, side) for kind, cases in outcomes.items() for label, runs in cases.items()
               for side in REVISIONS if runs[side]["status"] == "awaiting_terminal_receipt"]
    if pending and not arg.allow_live:
        parser.error(f"benchmark run still awaiting a terminal receipt: {pending}")
    matched_methods = {}
    for method, rows in outcomes.items():
        if method == "backend":
            continue
        for label, cases in rows.items():
            for side in REVISIONS:
                backend, browser = outcomes["backend"][label][side], cases[side]
                if "fixture" not in backend or "fixture" not in browser:
                    continue
                assert backend["fixture"] == browser["fixture"]
                if "knowledge_authority" in backend and "knowledge_authority" in browser:
                    assert backend["knowledge_authority"] == browser["knowledge_authority"]
                matched_methods.setdefault(method, {}).setdefault(label, {})[side] = {
                    "fixture_bytes_exact": True,
                    "knowledge_authority_exact": True if "knowledge_authority" in backend and "knowledge_authority" in browser else None}
    chrome = subprocess.check_output([str(arg.chromium), "--version"], text=True).strip()
    result = {"synthetic_only": True, "captured_at_utc": datetime.now(timezone.utc).isoformat(), "cutoff": CUTOFF,
              "timezone": "Asia/Shanghai", "chromium": {"version": chrome, "executable_sha256": digest(arg.chromium),
              "playwright_version": version("playwright")}, "collector_python_version": platform.python_version(),
              "sqlite_version": sqlite3.sqlite_version, "timed_design": {"cold": 1, "warm": 30,
              "p95": "nearest-rank 29th of 30 warm samples", "budget_seconds_cold_then_warm_p95": LIMITS,
              "chromium_viewport": [1440, 1000], "fixture_count": 3, "scope_period_cases": 4,
              "frozen_driver_read_is_outside_user_visible_timer": True}, "pending": pending, "runs": outcomes,
              "same_parameters_between_backend_and_browser": matched_methods}
    arg.output.parent.mkdir(parents=True, exist_ok=True)
    arg.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
