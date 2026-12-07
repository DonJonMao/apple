"""Verify and summarize official Phase 5 synthetic report performance receipts."""

import argparse
import hashlib
import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path

RUN_FOLDERS = {
    "baseline": {"backend": "baseline-matched", "browser": "baseline-browser"},
    "candidate": {"backend": "candidate-backend", "browser": "candidate-browser"},
}
SCALES = ("personal", "100k", "1m")
PERIODS = ("week", "month")
CUTOFF = "2026-11-22T00:00:00+08:00"
FROZEN_TABLES = ("joint_period_report", "analysis_run", "report_content_object", "workflow_run")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def summarize(samples, cold_limit, warm_limit):
    assert len(samples) == 31
    warm = sorted(samples[1:])
    p95 = warm[math.ceil(len(warm) * 0.95) - 1]
    return {"cold_s": samples[0], "warm_p95_s": p95, "samples_s_cold_then_warm": samples,
            "cold_limit_s": cold_limit, "warm_limit_s": warm_limit,
            "cold_within_budget": samples[0] <= cold_limit, "warm_p95_within_budget": p95 <= warm_limit}


def command(directory, label):
    entry = load(directory / f"{label}-command.json")
    if "not_run" in entry:
        return {"commit": entry["commit"], "not_run": entry["not_run"]}, None
    argv = entry["command"]
    fixture = argv[argv.index("--synthetic" if "--synthetic" in argv else "--database") + 1]
    assert argv[argv.index("--cutoff") + 1] == CUTOFF
    assert argv[argv.index("--warm") + 1] == "30" and "--smoke" not in argv
    portable_argv, driver_digest = list(argv), None
    portable_argv[3] = "$PYTHON"
    if Path(argv[4]).is_absolute():
        driver_digest = hashlib.sha256(Path(argv[4]).read_bytes()).hexdigest()
        portable_argv[4] = "$validation_root/tools/" + Path(argv[4]).name
    paths = {"--output": "$run_root/" + label, "--shared-knowledge-root": "$knowledge_copy",
             "--synthetic": "$synthetic_backup", "--database": "$synthetic_backup", "--source-root": "$frozen_root",
             "--expected-source-manifest": "$expected_manifest", "--cache-root": "$isolated_cache"}
    for argument, alias in paths.items():
        if argument in portable_argv:
            portable_argv[portable_argv.index(argument) + 1] = alias
    stop_fields = ("intentional_stop", "stop_requested_at_utc", "stop_requested_signal",
                   "completed_exact_downloads_before_stop")
    return {"commit": entry["commit"], "exit_code": entry["exit_code"], "cpu_set": argv[2],
            "argv_with_portable_paths": portable_argv, "browser_driver_sha256_at_collection": driver_digest,
            **{key: entry[key] for key in stop_fields if key in entry}}, Path(fixture)


def partial(report, kind):
    browser_run = kind != "backend"
    stages = ("generation", "reopen") if browser_run else ("generation", "read", "audit")
    result = []
    for phase in stages:
        try:
            stage = load(report / f"{phase}.json")
        except (FileNotFoundError, json.JSONDecodeError):
            continue
        samples = stage.get("samples", [])
        timed = [row["interactive_ms"] / 1000 for row in samples] if browser_run else [row["seconds"] for row in samples]
        failed = stage.get("failure") or stage.get("error", {}).get("message") or ""
        observed = None
        if browser_run and len(samples) == 31:
            assert all(row["new_plot_dom_verified"] and row["final_rerun_stale_nodes_removed"] and row["one_reading_path"]
                       for row in samples)
            if phase == "reopen":
                assert [row["requested_report_id"] for row in stage["history_selections"]] == [
                    row["report_id"] for row in samples]
            limits = (15, 3) if phase == "generation" else (3, 1)
            timing = summarize(timed, *limits)
            observed = {key: value for key, value in timing.items() if key != "samples_s_cold_then_warm"}
        downloads = stage.get("download", {}).get("samples", [])
        assert all(sample["frozen_markdown_bytes_exact"] for sample in downloads)
        result.append({"phase": phase, "complete": bool(stage.get("complete")), "samples_s_in_order": timed,
            "observed_complete_distribution_in_unfinished_run": observed,
            "recorded_download_count": len(downloads), "exact_downloads": downloads,
            "error_first_line": failed.splitlines()[0] if failed else None,
            "error_type": stage.get("error", {}).get("type"), "last_active_stages": stage.get("active", {}).get("stages"),
            "report_ids_in_sample_order": [row["report_id"] for row in samples] if browser_run else None,
            "first_fact_ms": [row["first_fact_ms"] for row in samples] if browser_run else None,
            "facts_and_trend_ms": [row["facts_and_trend_ms"] for row in samples] if browser_run else None})
    return result


def frozen_store_counts(database):
    if not database.is_file():
        return None
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("PRAGMA query_only=ON")
        return {table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in FROZEN_TABLES if conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()}


def failed_store_counts(report):
    receipt = load(report / "receipt.json")
    if receipt.get("data") != "synthetic_only" or "workspace" not in receipt:
        return None
    return frozen_store_counts(Path(receipt["workspace"]) / "synthetic.sqlite3")


def unchanged_history_ledger(seed, database):
    before, after = frozen_store_counts(seed), frozen_store_counts(database)
    assert before == after and before.keys() == set(FROZEN_TABLES)
    return {"seed_table_counts": before, "final_table_counts": after,
            "table_deltas": {table: after[table] - before[table] for table in before}}


def authority(about):
    name, _, *databases = about["shared_knowledge_authority_before"]
    assert about["shared_knowledge_authority_unchanged"]
    return {"schema": name, "databases": {kind: {"schema_version": state[0], "revision": version[1],
        "logical_sha256": logical, "content_sha256": content} for kind, state, version, logical, content in databases}}


def backend(directory, label, invocation):
    receipt = load(directory / "receipt.json")
    assert receipt["complete"] and receipt["data"] == "synthetic_only" and not receipt["smoke_only"]
    assert receipt["expected_commit"] == invocation["commit"]
    assert all(receipt[field] for field in ("raw_source_tables_unchanged", "original_fixture_files_unchanged",
                                            "source_unchanged_across_all_phases"))
    gen, read, audit = (load(directory / f"{phase}.json") for phase in ("generation", "read", "audit"))
    for phase in (gen, read, audit):
        assert phase["complete"] and not phase["source_changed"] and phase["cutoff"] == CUTOFF
    assert gen["explicit_report_versions"] == len(set(gen["new_explicit_report_ids"])) == 31
    assert gen["immutable_content_refs"] == gen["immutable_reading_refs"] == 1
    read_timed = read["samples"][:31]
    identity = gen["samples"][-1]
    same_identity_fields = ("report_id", "reading_response_sha256", "manifest_sha256", "content_ref", "reading_ref",
                            "frozen_reading_object_sha256", "reading_view_sha256", "markdown_sha256")
    for sample in read_timed:
        assert all(sample[key] == identity[key] for key in same_identity_fields) and not sample["full_analysis_read"]
    samples = [(source, source["samples"][:31], *limits) for source, limits in ((gen, (15, 3)), (read, (3, 1)))]
    timing = {}
    for source, rows, cold_limit, warm_limit in samples:
        for row in rows:
            assert row["all_frozen_reading_fields_exact"] and row["all_response_metadata_and_keys_exact"]
            assert row["global_metric_count"] == 77 and not row["current_full_analysis_returned"]
        phase = summarize([row["seconds"] for row in rows], cold_limit, warm_limit)
        assert phase["warm_p95_s"] == source["warm"]["p95_s"]
        assert list(source["budgets"].values()) == [phase["cold_within_budget"], phase["warm_p95_within_budget"]]
        timing[source["phase"]] = phase
    assert audit["offline_reconstruction_exact"] and audit["offline_workflow_reconstruction_exact"]
    fixture = next(iter(receipt["original_files_before"].values()))
    expected_manifest = load(Path(receipt["expected_source_manifest"]))
    assert load(directory / "source-manifest.json") == expected_manifest
    assert all(load(directory / phase["source_manifest"]) == expected_manifest for phase in (gen, read, audit))
    return {"invocation": invocation, "label": label, "fixture": receipt["fixture"], "fixture_backup": fixture,
        "raw_source_tables": receipt["before_raw_tables"], "raw_dependencies": audit["raw_dependencies"],
        "integrity": audit["integrity"], "knowledge_authority": authority(receipt), "timing": timing,
        "environment": {key: receipt[key] for key in ("platform", "cpu_count", "memory", "concurrent_load",
                                                        "os_cache_cleared", "started_at_utc", "finished_at_utc")},
        "host_load_by_phase": {stage["phase"]: [stage["initial_host_load"], stage["final_host_load"]]
                               for stage in (gen, read, audit)},
        "audit_seconds": {row["label"]: row["seconds"] for row in audit["samples"]},
        "audit_file": next(iter(audit["audit_file_signature"].values())), "exact_offline_reconstruction": True,
        "generated_report_ids": gen["new_explicit_report_ids"], "reopened_report_id": identity["report_id"],
        "reopen_sql_returned_no_full_analysis": True, "exact_frozen_sql_reads": len(read_timed),
        "source_manifest_sha256": hashlib.sha256((directory / "source-manifest.json").read_bytes()).hexdigest(),
        **{key: identity[key] for key in same_identity_fields if key != "report_id"}}


def browser_ledger(summary, database, report_ids, history_only=False):
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("PRAGMA query_only=ON")
        rows = conn.execute("""
            SELECT report.report_id, json_extract(reading.payload_json, '$.analysis_run_id')
            FROM joint_period_report AS report
            LEFT JOIN report_content_object AS reading
            ON reading.object_id = json_extract(report.payload_json, '$.reading_ref')
            AND reading.user_id = report.user_id
            """).fetchall()
        assert set(report_ids) == {row[0] for row in rows}
        new_count = len(rows) - summary["counts"]["full_report_count_before"]
        assert new_count == (0 if history_only else len(report_ids))
        distinct_analyses = {run for report, run in rows if report in report_ids}
        assert len(distinct_analyses) == 1 and None not in distinct_analyses
        return {"preexisting_reports": summary["counts"]["full_report_count_before"], "final_reports": len(rows),
                "new_report_identities": new_count, "unique_analyses_in_frozen_reports": len(distinct_analyses)}


def browser(directory, label, invocation, fixture, backend_result):
    profile = load(directory / "summary.json")
    assert profile["complete"] and profile["synthetic_only"] and not profile["smoke_driver_trial_only"]
    assert profile["product_source_stable"] and profile["original_reports_unchanged"]
    history_only = "--history-only" in invocation["argv_with_portable_paths"]
    if history_only:
        assert backend_result and profile["copied_reports_unchanged"]
    with fixture.open("rb") as content:
        actual = {"sha256": hashlib.file_digest(content, "sha256").hexdigest(), "bytes": fixture.stat().st_size}
    if backend_result is not None and not history_only:
        assert actual == backend_result["fixture_backup"]
    phases = [("reopen", (3, 1))] if history_only else [("generation", (15, 3)), ("reopen", (3, 1))]
    evidence = [(load(directory / f"{phase}.json"), limits) for phase, limits in phases]
    report_ids = backend_result["generated_report_ids"] if history_only else evidence[0][0]["distinct_new_report_ids"]
    database = Path(profile["retained_synthetic_workspace"]) / ".local/healthzip.sqlite3"
    ledger = browser_ledger(profile, database, report_ids, history_only)
    if history_only:
        ledger.update(unchanged_history_ledger(fixture, database))
    result = {"invocation": invocation, "label": label, "counts": profile["counts"], "fixture_backup": actual,
        "knowledge_authority": authority(profile), "product_version": profile["report_product"],
        "render_observation_timeout_ms": profile.get("render_observation_timeout_ms", 30_000),
        "input_matches_backend_backup": None if history_only or backend_result is None else True,
        "history_only": history_only, "backend_issued_history_ids_verified": True if history_only else None,
        "environment": {key: profile[key] for key in ("platform", "logical_cpu", "concurrent_load", "os_cache_cleared",
                                                       "initial_host_load", "final_host_load")},
        "measured_source_sha256": hashlib.sha256((directory / "measured-source-manifest.json").read_bytes()).hexdigest(),
        "report_ledger": ledger, "timing": {}}
    for phase, limits in evidence:
        assert phase["complete"] and phase["service_clock"] == CUTOFF
        rows = phase["samples"]
        assert all(row["new_plot_dom_verified"] and row["final_rerun_stale_nodes_removed"] and row["one_reading_path"]
                   and row["selected_period"] == profile["period"] for row in rows)
        records = phase["download"]["samples"]
        assert len(records) == 31 and all(row["frozen_markdown_bytes_exact"] for row in records)
        assert phase["existing_frozen_reports_unchanged"]
        selected = phase.get("history_selections", [])
        if selected:
            assert [row["requested_report_id"] for row in selected] == [row["report_id"] for row in rows]
            assert len({row["report_id"] for row in rows}) == 2
        assert all(row["report_id"] in report_ids for row in rows)
        if backend_result is not None:
            assert rows[0]["markdown_sha256"] == backend_result["markdown_sha256"]
        timing = summarize([row["interactive_ms"] / 1000 for row in rows], *limits)
        assert math.isclose(timing["warm_p95_s"], phase["warm"]["interactive_ms"]["p95"] / 1000)
        assert timing["cold_within_budget"] == phase["budgets"]["cold_interactive_within_budget"]
        assert timing["warm_p95_within_budget"] == phase["budgets"]["warm_30_p95_within_budget"]
        result["timing"][phase["phase"]] = {**timing, "service_ready_ms_outside_timing": phase["service_ready_ms"],
            "first_fact_ms": [row["first_fact_ms"] for row in rows], "facts_and_trend_ms": [row["facts_and_trend_ms"] for row in rows],
            "report_ids_in_sample_order": [row["report_id"] for row in rows], "layout_pass": phase["layout_pass"],
            "layout_by_width": [{key: row[key] for key in ("width", "no_page_horizontal_overflow", "complete_first_finding_in_viewport")}
                                for row in phase["layout_checks"]],
            "reading_captures_pass": phase["reading_captures_pass"], "native_point_selected_set_count": phase["native_point_selection"]["selected_set_count"],
            "exact_download_samples_s": [row["seconds"] for row in records], "download_bytes": phase["download"]["bytes"],
            "download_sha256": phase["download"]["sha256"], "existing_frozen_reports_unchanged": True,
            "plotted_values_sha256": hashlib.sha256(json.dumps(rows[0]["actual_plots"]).encode()).hexdigest(),
            "markdown_sha256": rows[0]["markdown_sha256"]}
        assert all(row["actual_plots"] == rows[0]["actual_plots"] and row["markdown_sha256"] == rows[0]["markdown_sha256"] for row in rows)
    return result


def compare(baseline, candidate, kind):
    if kind == "browser-history":
        assert baseline["backend_issued_history_ids_verified"] and candidate["backend_issued_history_ids_verified"]
    else:
        assert baseline["fixture_backup"] == candidate["fixture_backup"]
    assert baseline["knowledge_authority"] == candidate["knowledge_authority"]
    keys = ("raw_source_tables", "integrity", "raw_dependencies", "reading_view_sha256", "markdown_sha256")
    checks = {key: baseline[key] == candidate[key] for key in keys} if kind == "backend" else {
        f"{phase}_{key}": baseline["timing"][phase][key] == candidate["timing"][phase][key]
        for phase in baseline["timing"] for key in ("markdown_sha256", "plotted_values_sha256")}
    differences = {}
    for phase, old in baseline["timing"].items():
        new = candidate["timing"][phase]
        differences[phase] = {"cold_delta_s": new["cold_s"] - old["cold_s"],
            "warm_p95_delta_s": new["warm_p95_s"] - old["warm_p95_s"],
            "baseline_misses": [key for key in ("cold", "warm_p95") if not old[f"{key}_within_budget"]],
            "candidate_misses": [key for key in ("cold", "warm_p95") if not new[f"{key}_within_budget"]],
            "candidate_only_misses": [key for key in ("cold", "warm_p95")
                                      if old[f"{key}_within_budget"] and not new[f"{key}_within_budget"]]}
    return {"same_knowledge_authority": True, "byte_identical_fixture_backup": kind != "browser-history",
        "matching_backend_issued_history": kind == "browser-history", "matching_content_checks": checks,
        "timing_deltas_and_budget_misses": differences}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline-pressure-browser", type=Path)
    parser.add_argument("--candidate-pressure-browser", type=Path)
    parser.add_argument("--baseline-browser-history", type=Path)
    parser.add_argument("--candidate-browser-history", type=Path)
    parser.add_argument("--allow-incomplete", action="store_true",
                        help="Export trustworthy completed pairs and identify pending or failed runs")
    args = parser.parse_args()
    pressure = {"baseline": args.baseline_pressure_browser, "candidate": args.candidate_pressure_browser}
    history = {"baseline": args.baseline_browser_history, "candidate": args.candidate_browser_history}
    with closing(sqlite3.connect(":memory:")) as conn:
        sqlite_limit = conn.getlimit(sqlite3.SQLITE_LIMIT_LENGTH)
    result = {"cutoff": CUTOFF, "timezone": "Asia/Shanghai", "warm_quantile": "nearest-rank", "pairs": [],
              "unavailable": [], "sqlite_version_at_collection": sqlite3.sqlite_version,
              "sqlite_length_limit_at_collection_bytes": sqlite_limit}
    for scale in SCALES:
        for period in PERIODS:
            backend_rows = {}
            kinds = ["backend", "browser"]
            if all(history.values()) and (scale == "100k" or (scale, period) == ("1m", "week")):
                kinds.append("browser-history")
            for kind in kinds:
                label = f"{'backend' if kind == 'backend' else 'browser'}-{scale}-{period}"
                rows = {}
                for side, folders in RUN_FOLDERS.items():
                    folder = history[side] if kind == "browser-history" else args.runs / folders[kind]
                    if kind == "browser" and scale != "personal" and pressure[side]:
                        folder = pressure[side]
                    report = folder / label
                    try:
                        invocation, fixture = command(folder, label)
                    except (FileNotFoundError, json.JSONDecodeError):
                        invocation, failure = None, "awaiting_terminal_receipt"
                    else:
                        if "not_run" in invocation:
                            failure = "upstream_run_did_not_complete"
                        elif kind == "browser-history" and invocation.get("intentional_stop"):
                            assert invocation["exit_code"] != 0
                            failure = "supplemental_tail_intentionally_stopped"
                        else:
                            failure = "nonzero_exit" if invocation["exit_code"] != 0 else None
                    if failure:
                        if not args.allow_incomplete:
                            parser.error(f"{side} {label} has no complete outcome ({failure})")
                        ledger = None
                        if failure == "supplemental_tail_intentionally_stopped":
                            profile = load(report / "summary.json")
                            database = Path(profile["retained_synthetic_workspace"]) / ".local/healthzip.sqlite3"
                            ledger = unchanged_history_ledger(fixture, database)
                        result["unavailable"].append({"side": side, "kind": kind, "label": label, "status": failure,
                            "invocation": invocation, "retained_diagnostic_samples": partial(report, kind),
                            "history_ledger": ledger,
                            "database_counts_after_failed_backend": failed_store_counts(report)
                            if kind == "backend" and failure == "nonzero_exit" else None})
                        continue
                    if kind == "backend":
                        rows[side] = backend(report, label, invocation)
                    else:
                        previous = backend_rows.get(side)
                        rows[side] = browser(report, label, invocation, fixture, previous)
                        if previous is not None:
                            assert rows[side]["knowledge_authority"] == previous["knowledge_authority"]
                if kind == "backend":
                    backend_rows = rows
                if rows:
                    comparison = compare(rows["baseline"], rows["candidate"], kind) if len(rows) == 2 else None
                    result["pairs"].append({"kind": kind, "scale": scale, "period": period, **rows, "comparison": comparison})
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
