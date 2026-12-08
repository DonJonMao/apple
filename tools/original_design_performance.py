"""Collect original-design performance receipts from the unchanged formal drivers."""

from __future__ import annotations

import argparse
import json
import math
import platform
import re
import sqlite3
import subprocess
import time
from datetime import datetime, timezone
from functools import cache
from pathlib import Path

from phase5_performance_summary import authority
from phase5_review_benchmark_summary import CUTOFF, FIXTURES, LIMITS, digest, load, timing

SIDES = ("baseline", "candidate", "final")
PHASES = {"backend": ("generation", "read", "audit"), "browser": ("generation", "reopen")}
BROWSER_MARKERS = ("first_fact_ms", "facts_and_trend_ms", "interactive_ms", "final_cleanup_ms",
                   "driver_frozen_read_ms", "app_final_render_server_ms")
SAVE_STAGE = "保存冻结版本"


def maybe(path):
    for attempt in range(4):
        try:
            return load(path)
        except FileNotFoundError:
            return {}
        except json.JSONDecodeError:
            # Formal drivers may be replacing a live progress receipt.
            if attempt == 3:
                raise
            time.sleep(0.05)


def status(verdict):
    return "insufficient_samples" if verdict is None else "pass" if verdict else "over_budget"


def distribution(samples, phase):
    assert len(samples) <= 31 and all(math.isfinite(value) and value >= 0 for value in samples)
    result = timing(samples, phase)
    return {**result, "cold_budget_status": status(result["cold_met"]),
            "warm_budget_status": status(result["warm_30_p95_met"])}


def verified_budgets(stage):
    labels = {scope: stage["timing"][f"{scope}_budget_status"] for scope in ("cold", "warm")}
    if not stage["complete"]:
        labels = {key: "insufficient_samples" if value == "pass" else value for key, value in labels.items()}
    return labels


def performance_sample_metrics(values):
    return {"cold": values[0] if values else None, "warm_p95": sorted(values[1:])[28] if len(values) == 31 else None,
            "samples_in_order": values}


def comparison(baseline, candidate, cold, warm):
    result = {}
    for label, key in (("cold", cold), ("warm_p95", warm)):
        old, new = baseline.get(key), candidate.get(key)
        if old is not None and old > 0 and new is not None:
            result[label] = {"delta": new - old, "candidate_over_baseline_ratio": new / old}
    return result


def backend_phase(raw, phase):
    if raw:
        assert raw["cutoff"] == CUTOFF and not raw["smoke_only"]
        if raw.get("complete"):
            assert not raw["source_changed"]
    rows = raw.get("samples", [])
    if phase == "audit":
        return {"complete": bool(raw.get("complete")), "samples": rows,
                **{key: raw.get(key) for key in ("offline_reconstruction_exact", "offline_workflow_reconstruction_exact",
                                                "integrity", "raw_dependencies", "referenced_unique_bytes")}}
    timed = rows[:31]
    labels = ["cold", *(f"warm-{index:02}" for index in range(1, 31))]
    assert [row["label"] for row in timed] == labels[:len(timed)]
    assert all(row["all_frozen_reading_fields_exact"] and row["all_response_metadata_and_keys_exact"] for row in timed)
    result = {"complete": bool(raw.get("complete")), "timing": distribution([row["seconds"] for row in timed], phase),
              "host_load_start_end": [raw.get("initial_host_load"), raw.get("final_host_load")],
              "report_ids": [row["report_id"] for row in timed],
              "supplementary_samples": [{"label": row["label"], "seconds": row["seconds"]} for row in rows[31:]]}
    if raw.get("complete"):
        assert result["timing"]["warm_30_p95_s"] == raw["warm"]["p95_s"]
    if phase == "generation":
        stages = (timed[0] if timed else raw.get("active", {})).get("stages", [])
        result["cold_progress_stages"] = stages
        save = next((row["elapsed_s"] for row in stages if row["stage"] == SAVE_STAGE), None)
        result["cold_save_boundary_to_full_response_s"] = timed[0]["seconds"] - save if timed and save is not None else None
        result["cold_frozen_markdown_sha256"] = timed[0]["markdown_sha256"] if timed else None
    return result


def browser_phase(raw, phase):
    if raw:
        assert raw["service_clock"] == CUTOFF
    rows = raw.get("samples", [])
    for row in rows:
        assert row["new_plot_dom_verified"] and row["final_rerun_stale_nodes_removed"] and row["one_reading_path"]
        assert 0 <= row["first_fact_ms"] <= row["facts_and_trend_ms"] <= row["interactive_ms"]
        assert math.isclose(row["interactive_ms"] - row["facts_and_trend_ms"], row["final_cleanup_ms"])
    ids = [row["report_id"] for row in rows]
    assert len({row["render_identity"] for row in rows}) == len(rows)
    result = {"complete": bool(raw.get("complete")),
              "timing": distribution([row["interactive_ms"] / 1000 for row in rows], phase),
              "markers_ms": {key: performance_sample_metrics([row[key] for row in rows]) for key in BROWSER_MARKERS},
              "report_ids": ids, "service_ready_ms_outside_timing": raw.get("service_ready_ms"),
              "layout_pass": raw.get("layout_pass"), "reading_captures_pass": raw.get("reading_captures_pass"),
              "existing_frozen_reports_unchanged": raw.get("existing_frozen_reports_unchanged"),
              "active_observation": raw.get("active_observation")}
    if raw.get("complete"):
        assert math.isclose(result["timing"]["warm_30_p95_s"], raw["warm"]["interactive_ms"]["p95"] / 1000)
    download = raw.get("download", {})
    downloaded = download.get("samples", [])
    for row in downloaded:
        assert row["frozen_markdown_bytes_exact"] and row["sha256"] == download["sha256"]
        assert row["report_id"] == ids[-1] and row["bytes"] == download["bytes"]
    result["downloads"] = {"observed_matching_bytes_n": len(downloaded),
                           "distinct_report_ids_n": len({row["report_id"] for row in downloaded}),
                           "scope": "last_report_only", "last_report_id": ids[-1] if downloaded else None,
                           "sha256": download.get("sha256"), "bytes_each": download.get("bytes"),
                           "seconds_in_order": [row["seconds"] for row in downloaded]}
    if phase == "reopen":
        result["history_selection_samples"] = [{"report_id": row["requested_report_id"],
            "search_preparation_ms_outside_open_timing": row["preparation"]["preparation_ms"]}
            for row in raw.get("history_selections", [])[:len(ids)]]
        assert [row["report_id"] for row in result["history_selection_samples"]] == ids
    return result


@cache
def checkout_revision(path):
    return subprocess.check_output(["git", "-C", path, "rev-parse", "HEAD"], text=True).strip()


def case_record(root, side, kind, size, *, verify_fixtures=False):
    directory = root / f"{side}-{kind}"
    folder = directory / size
    terminal = maybe(directory / f"{size}-command.json")
    meta = maybe(folder / ("summary.json" if kind == "browser" else "receipt.json"))
    source = meta.get("source_root")
    revision = terminal.get("revision") or meta.get("expected_commit") or (checkout_revision(source) if source else None)
    driver = None
    if terminal:
        assert terminal["fixture"] == FIXTURES[size][0] and terminal["period"] == size.split("-")[1]
        assert source and checkout_revision(source) == revision
        argv = terminal["argv"]
        assert argv[:2] == ["taskset", "-c"]
        assert all(argv[argv.index(flag) + 1] == expected for flag, expected in
                   (("--warm", "30"), ("--cutoff", CUTOFF), ("--period", terminal["period"])))
        assert not {"--smoke", "--history-only"}.intersection(argv)
        driver = Path(argv[4])
        if not driver.is_absolute():
            driver = Path(source) / driver if source else None
    collector = backend_phase if kind == "backend" else browser_phase
    stages = {}
    for phase in PHASES[kind]:
        path = folder / f"{phase}.json"
        raw = maybe(path)
        stages[phase] = collector(raw, phase)
        if "timing" in stages[phase]:
            stages[phase]["verified_budget_status"] = verified_budgets(stages[phase])
        if raw:
            stages[phase]["receipt"] = str(path.relative_to(root))
            first_failure = (raw.get("error") or raw.get("failure") or "").splitlines()[:1]
            stages[phase]["driver_failure"] = first_failure or None
            download = raw.get("download") or {}
            if download.get("samples"):
                assert digest(folder / download["body_artifact"]) == download["sha256"]
    files = meta.get("original_files_before") or {}
    fixture_file = files.get(FIXTURES[size][0])
    if verify_fixtures:
        source_file = directory / (size + "-temp") / FIXTURES[size][0]
        if source_file.is_file() and fixture_file is None:
            fixture_file = {"bytes": source_file.stat().st_size, "sha256": digest(source_file)}
    cpu = re.search(r"pinned CPUs ([\d,-]+)", meta.get("concurrent_load", ""))
    manifest = folder / ("measured-source-manifest.json" if kind == "browser" else "source-manifest.json")
    return {"revision": revision, "status": ("complete" if terminal["exit_code"] == 0 else "failed") if terminal
            else "pending" if folder.exists() or (directory / f"{size}.log").exists() else "not_started",
            "exit_code": terminal.get("exit_code"), "started_at_utc": terminal.get("start_utc") or meta.get("started_at_utc"),
            "ended_at_utc": terminal.get("end_utc"), "pinned_cpu_set": terminal["argv"][2] if terminal else cpu[1] if cpu else None,
            "concurrent_load": meta.get("concurrent_load"), "platform": meta.get("platform"),
            "os_cache_cleared": meta.get("os_cache_cleared"), "recorded_fixture_file": fixture_file,
            "raw_table_signatures": meta.get("before_raw_tables"), "source_counts": meta.get("counts"),
            "raw_source_tables_unchanged": meta.get("raw_source_tables_unchanged"),
            "benchmark_driver_sha256": digest(driver) if driver and driver.is_file() else None,
            "source_manifest_sha256": digest(manifest) if manifest.is_file() else None,
            "knowledge_authority": authority(meta) if meta.get("shared_knowledge_authority_unchanged") else None,
            "stages": stages}


def old_deep_link(root):
    raw = {side: maybe(root / f"deep-{side}.json") for side in SIDES}
    result = {}
    keys = ("report_id", "content_ref", "reading_ref", "frozen_markdown_sha256", "fixture_original_signature",
            "archive_issuer", "cutoff", "timing_scope", "browser", "platform", "cpu_affinity", "ledger_deltas",
            "actual_download_matching_bytes", "archive_unchanged", "concurrent_load", "os_cache_cleared")
    baseline = raw["baseline"]
    for side, entry in raw.items():
        if not entry:
            continue
        assert entry["cutoff"] == CUTOFF and entry["synthetic_only"]
        matched = all(entry[key] == baseline[key] for key in keys[:10])
        assert matched and not any(entry["ledger_deltas"].values())
        rows = entry["samples"]
        result[side] = {**{key: entry[key] for key in keys}, "revision": entry["app_checkout_head"],
                        "complete": entry["complete"], "same_old_report_and_timing_scope": matched,
                        "actual_download_n": int(entry.get("actual_download_matching_bytes") is not None),
                        "timing": distribution([row["interactive_ms"] / 1000 for row in rows], "reopen"),
                        "markers_ms": {key: performance_sample_metrics([row[key] for row in rows]) for key in
                                       ("first_fact_ms", "facts_and_trend_ms", "interactive_ms", "final_cleanup_ms")}}
    if baseline:
        for side in result.keys() - {"baseline"}:
            result[side]["relative_to_baseline"] = comparison(result["baseline"]["timing"], result[side]["timing"],
                                                                "cold_s", "warm_30_p95_s")
    return result


def save_diagnostics(root):
    result = {}
    roles = {"baseline-save-probe": "audited checkout", "optimization-save-probe": "initial working-tree optimization trial",
             "final-save-probe": "final formal checkout"}
    for label, role in roles.items():
        raw = maybe(root / label / "save-profile.json")
        if not raw:
            continue
        writes = raw["sqlite_write_timings"]
        elapsed = next(item["elapsed_s"] for item in raw["stages"] if item["stage"] == SAVE_STAGE)
        result[label] = {**raw, "source_role": role, "save_boundary_to_return_s_profiled": raw["elapsed_profiled_s"] - elapsed,
                         "sqlite_statements_s_excluding_commit": sum(item["seconds"] for key, item in writes.items()
                                                                    if key not in {"begin", "commit"}),
                         "sqlite_commit_s": writes["commit"]["seconds"],
                         "stored_utf8_bytes": sum(item["total_bytes"] for item in raw["stored_objects_by_kind"].values())}
    return result


def recovered_history(folder, baseline):
    raw = maybe(folder / "reopen.json")
    if not raw:
        return None
    metadata = maybe(folder / "summary.json")
    recovered = browser_phase(raw, "reopen")
    ids = set(recovered["report_ids"])
    archived_ids = set(baseline["stages"]["reopen"]["report_ids"])
    if ids:
        assert archived_ids and ids <= archived_ids
    recovered["separate_recovery_run"] = True
    recovered["reused_frozen_report_ids"] = sorted(ids)
    recovered["verified_budget_status"] = verified_budgets(recovered)
    recovered["full_driver_complete"] = bool(metadata.get("complete"))
    if metadata:
        assert metadata["synthetic_only"] and not metadata["smoke_driver_trial_only"]
    return recovered


def supplemental_browser_milestones(root):
    folder = root / "milestones-browser"
    results = {}
    for size in ("personal-month", "100k-month"):
        terminal = maybe(folder / (size + "-command.json"))
        metadata = maybe(folder / size / "summary.json")
        if not metadata:
            continue
        stages = {}
        for phase in ("generation", "reopen"):
            raw = maybe(folder / size / f"{phase}.json")
            if not raw:
                continue
            assert raw["service_clock"] == CUTOFF
            rows = raw["samples"]
            assert all(0 <= row["report_received_ms"] <= row["first_fact_ms"] <= row["facts_and_trend_ms"]
                       <= row["interactive_ms"] for row in rows)
            keys = ("report_received_ms", "report_worker_ms", *BROWSER_MARKERS)
            stages[phase] = {"complete": bool(raw.get("complete")), "sample_count": len(rows),
                             "markers_ms_in_order": {key: [row[key] for row in rows if key in row] for key in keys}}
        results[size] = {"revision": terminal.get("revision") or checkout_revision(metadata["source_root"]),
                         "exit_code": terminal.get("exit_code"), "stages": stages}
    return {"timing_only_outside_formal_budget_samples": True,
            "report_received_ms": "click to new frozen report DOM identity before sampling the first fact",
            "report_worker_ms": "worker elapsed duration read from the rendered completion caption", "runs": results}


def collect(root, baseline_million_history=None, *, verify_fixtures=False):
    cases = {kind: {size: {side: case_record(root, side, kind, size, verify_fixtures=verify_fixtures) for side in SIDES}
                    for size in FIXTURES} for kind in PHASES}
    for sizes in cases.values():
        for versions in sizes.values():
            baseline = versions["baseline"]
            for side in ("candidate", "final"):
                checked = versions[side]
                checked["relative_to_baseline"] = {phase: comparison(item["timing"], checked["stages"][phase]["timing"],
                    "cold_s", "warm_30_p95_s") for phase, item in baseline["stages"].items() if "timing" in item}
                for field in ("recorded_fixture_file", "raw_table_signatures", "knowledge_authority", "benchmark_driver_sha256"):
                    checked[field + "_matches_baseline"] = (checked[field] == baseline[field]
                        if checked[field] is not None and baseline[field] is not None else None)
    million_browser = cases["browser"]["1m-month"]["baseline"]
    if baseline_million_history and million_browser["status"] == "pending":
        million_browser["status"] = "interrupted_before_terminal_receipt"
    recovery = recovered_history(baseline_million_history, million_browser) if baseline_million_history else None
    if recovery and recovery["complete"] and recovery["full_driver_complete"]:
        for side in ("candidate", "final"):
            version = cases["browser"]["1m-month"][side]
            version["reopen_relative_to_verified_history_only_baseline"] = comparison(recovery["timing"],
                version["stages"]["reopen"]["timing"], "cold_s", "warm_30_p95_s")
    method_pairing = {}
    for size in FIXTURES:
        method_pairing[size] = {}
        for side in SIDES:
            backend, browser = (cases[kind][size][side] for kind in PHASES)
            method_pairing[size][side] = {key + "_exact": backend[key] == browser[key]
                if backend[key] is not None and browser[key] is not None else None
                for key in ("recorded_fixture_file", "knowledge_authority")}
    return {"captured_at_utc": datetime.now(timezone.utc).isoformat(), "synthetic_only": True, "cutoff": CUTOFF,
            "timing_design": {"cold_samples": 1, "warm_samples": 30, "p95_warm_order_statistic": 29,
                "budget_seconds_cold_then_warm_p95": LIMITS, "browser_viewport": [1440, 1000],
                "first_fact_includes_generation_wait_and_browser_paint": True,
                "separate_browser_job_wait_available_from_driver": False, "driver_frozen_read_outside_visible_timing": True,
                "os_page_cache_cleared": False, "reopen_and_old_deep_link_have_separate_timing_boundaries": True},
            "collector_environment": {"platform": platform.platform(), "python": platform.python_version(),
                                      "sqlite": sqlite3.sqlite_version},
            "version_roles": {"baseline": "audited checkout", "candidate": "initial implementation", "final": "final formal checkout"},
            "fixtures": {size: dict(zip(("file_name", "health_samples", "training_sets"), values)) for size, values in FIXTURES.items()},
            "pressure_weekly": {"100k": "not_rerun", "1m": "not_rerun",
                "prior_receipts": "docs/v171_phase5_validation.md",
                "prior_browser_generation": {"100k": {"baseline": "first_sample_timeout", "candidate": "cold_over_budget_6_samples"},
                                             "1m": {"baseline": "cold_over_budget_1_sample", "candidate": "cold_over_budget_2_samples"}},
                "prior_browser_baseline_list_reopen": {"100k": {"cold_s": 38.344, "warm_p95_s": 38.520},
                                                       "1m": {"cold_s": 39.944, "warm_p95_s": 39.642}}},
            "formal": cases, "old_report_deep_link": old_deep_link(root), "save_diagnostics": save_diagnostics(root),
            "supplementary_browser_milestones": supplemental_browser_milestones(root),
            "shared_inputs_between_formal_methods": method_pairing,
            "baseline_million_history_only_recovery": recovery,
            "million_atomic_and_exact_originals": maybe(root / "million-atomic" / "atomic-receipt.json")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline-million-history", type=Path, help="Separate output from the official history-only recovery")
    parser.add_argument("--verify-fixtures", action="store_true", help="Hash staged SQLite inputs after timed runs finish")
    args = parser.parse_args()
    data = collect(args.runs, args.baseline_million_history, verify_fixtures=args.verify_fixtures)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
