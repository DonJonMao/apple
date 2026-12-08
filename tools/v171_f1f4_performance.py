"""Verify and summarize the F1–F4 formal benchmark and atomic retry receipts."""

from __future__ import annotations

import argparse
import json
import math
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from original_design_performance import PHASES, case_record, comparison, maybe
from phase5_review_benchmark_summary import (
    CUTOFF,
    FIXTURES,
    LIMITS,
    digest,
    json_digest,
    verified_source_head,
)

AUDITED = "682e2ca977837d5065d2ebf3478a7cc65bd28201"
ARCHIVED = "f31b3841ae9aecf1b7de55fa3895071dfd8c8d19"
REPOSITORY = Path(__file__).resolve().parents[1]
RUNTIME_FILES = ("app.py", ".streamlit/config.toml", "pyproject.toml", "uv.lock")
WORKBENCH = "src/healthzip/ui/strength_component/workbench.js"
FROZEN_TABLES = {"joint_period_report", "analysis_run", "workflow_run", "report_content_object"}
ATOMIC_BROWSER_RECEIPT = Path("artifacts/v171_f1f4_review/million-atomic-and-browser.json")
BROWSER_MARKERS = ("report_received_ms", "report_worker_ms", "first_fact_ms", "facts_and_trend_ms",
                   "final_cleanup_ms", "app_final_render_server_ms", "driver_frozen_read_ms")


def summarize_stage(folder, phase, kind, checked):
    path = folder / f"{phase}.json"
    raw = maybe(path)
    stage = {"complete": checked["complete"], "receipt_sha256": digest(path) if checked["complete"] else None}
    if phase == "audit":
        stage["samples"] = [
            {key: sample[key] for key in ("label", "seconds") if key in sample}
            for sample in checked["samples"]
        ]
        stage["checks"] = {key: checked[key] for key in (
            "offline_reconstruction_exact", "offline_workflow_reconstruction_exact", "integrity", "raw_dependencies",
        )}
        if stage["complete"]:
            assert raw["source_changed"] is False
            assert checked["offline_reconstruction_exact"] and checked["offline_workflow_reconstruction_exact"]
            assert checked["raw_dependencies"]["exact_frozen_training_vs_asof"]
            assert checked["raw_dependencies"]["exact_frozen_body_vs_asof"]
        return stage

    timing = checked["timing"]
    stage.update(cold_n=timing["cold_n"], warm_n=timing["warm_n"], cold_s=timing["cold_s"],
                 warm_30_p95_s=timing["warm_30_p95_s"], samples_s_in_order=timing["samples_s_in_order"],
                 budget_status=checked["verified_budget_status"])
    if kind == "backend":
        stage["timer_definition"] = raw.get("cold_definition")
        if phase == "generation":
            stage["cold_save_boundary_to_response_s"] = checked["cold_save_boundary_to_full_response_s"]
            stage["cold_progress_stages"] = checked["cold_progress_stages"]
            stage["cold_markdown_sha256"] = checked["cold_frozen_markdown_sha256"]
        if stage["complete"]:
            assert timing["cold_n"] == 1 and timing["warm_n"] == 30 and not raw["source_changed"]
            assert list(raw["budgets"].values()) == [timing["cold_met"], timing["warm_30_p95_met"]]
        return stage

    rows = raw.get("samples", [])[:len(stage["samples_s_in_order"])]
    for row in rows:
        if "report_received_ms" in row:
            assert 0 <= row["report_received_ms"] <= row["first_fact_ms"]
    stage["browser_stages_s"] = {}
    for marker in BROWSER_MARKERS:
        marks = [row[marker] / 1000 for row in rows if marker in row]
        if marks:
            assert len(marks) == len(rows) and all(math.isfinite(mark) and mark >= 0 for mark in marks)
            stage["browser_stages_s"][marker.removesuffix("_ms")] = {
                "cold": marks[0], "warm_p95": sorted(marks[1:])[28] if len(marks) == 31 else None,
            }
    stage["layout"] = {
        "pass": checked["layout_pass"], "reading_captures_pass": checked["reading_captures_pass"],
        "native_chart_point_reached": bool(raw.get("native_point_selection")),
        "widths_missing_full_first_finding": [
            item["width"] for item in raw.get("layout_checks", ())
            if not item["complete_first_finding_in_viewport"]
        ],
        "widths_with_horizontal_overflow": [
            item["width"] for item in raw.get("layout_checks", ()) if not item["no_page_horizontal_overflow"]
        ],
    }
    downloads = checked["downloads"]
    stage["actual_markdown_downloads"] = {key: downloads[key] for key in (
        "observed_matching_bytes_n", "distinct_report_ids_n", "bytes_each", "sha256",
    )}
    if stage["complete"]:
        assert raw["existing_frozen_reports_unchanged"] and raw["download_frozen_markdown_exact"]
        assert downloads["observed_matching_bytes_n"] == 31 and downloads["distinct_report_ids_n"] == 1
        assert timing["cold_n"] == 1 and timing["warm_n"] == 30
        assert raw["budgets"]["cold_interactive_within_budget"] == timing["cold_met"]
        assert raw["budgets"]["warm_30_p95_within_budget"] == timing["warm_30_p95_met"]
    return stage


def summarize_case(root, side, label, kind, revision, *, verify_fixtures):
    checked = case_record(root, side, kind, label, verify_fixtures=verify_fixtures)
    directory = root / f"{side}-{kind}" / label
    metadata = maybe(directory / ("summary.json" if kind == "browser" else "receipt.json"))
    manifest = directory / ("measured-source-manifest.json" if kind == "browser" else "source-manifest.json")
    measured = maybe(manifest)
    runtime = {name: sha for name, sha in measured.items() if name.startswith("src/") or name in RUNTIME_FILES[:2]}
    if checked["revision"]:
        assert checked["revision"] == revision
    if metadata.get("source_root"):
        assert verified_source_head(Path(metadata["source_root"])) == revision
    if kind == "backend" and metadata.get("complete"):
        assert all(metadata.get(key) for key in ("raw_source_tables_unchanged", "original_fixture_files_unchanged",
                                                 "source_unchanged_across_all_phases"))
    if kind == "browser" and metadata.get("complete"):
        assert metadata["synthetic_only"] and not metadata["smoke_driver_trial_only"]
        assert metadata["original_reports_unchanged"] and not metadata["measured_source_changed"]
        _, health, sets = FIXTURES[label]
        assert metadata["counts"]["health_sample_count"] == health
        assert metadata["counts"]["training_set_count"] == sets
    stages = {phase: summarize_stage(directory, phase, kind, checked["stages"][phase]) for phase in PHASES[kind]}
    if checked["status"] == "complete":
        assert metadata["complete"] and all(stage["complete"] for stage in stages.values())
        assert runtime and {".streamlit/config.toml", "app.py"}.issubset(runtime)
        assert checked["knowledge_authority"]
    return {
        "source_revision": revision,
        "terminal_status": checked["status"], "exit_code": checked["exit_code"],
        "started_utc": checked["started_at_utc"], "ended_utc": checked["ended_at_utc"],
        "pinned_cpu_set": checked["pinned_cpu_set"], "host_load_note": checked["concurrent_load"],
        "platform": checked["platform"], "os_cache_cleared": checked["os_cache_cleared"],
        "driver_sha256": checked["benchmark_driver_sha256"],
        "browser_timer_definition": metadata.get("clock") if kind == "browser" else None,
        "measurements_source_manifest_sha256": checked["source_manifest_sha256"],
        "shared_runtime_source_sha256": json_digest(runtime) if runtime else None,
        "same_input_fixture_bytes": checked["recorded_fixture_file"],
        "knowledge_authority": checked["knowledge_authority"],
        "stages": stages,
    }


def assert_equal_when_recorded(cases, key):
    values = [case[key] for case in cases]
    if any(value is None for value in values):
        return None
    assert all(value == values[0] for value in values), key
    return True


def atomic_retry(runs, candidate_revision):
    receipt = maybe(runs / "final-million-atomic" / "atomic-receipt.json")
    if receipt:
        assert receipt["commit"] == candidate_revision and receipt["cutoff"] == CUTOFF
        assert receipt["fixture"] == "synthetic-1000000"
        assert receipt["inputs"] == {"health_sample": 1_000_001, "actual_work_groups": 10_000}
        assert receipt["trigger_failure"] == "synthetic mid-member insert failure"
        before, rollback = (receipt[key] for key in ("initial", "after_rollback"))
        assert before == rollback == dict.fromkeys(FROZEN_TABLES, 0)
    if receipt.get("after_retry"):
        counts = receipt["after_retry"]
        assert receipt["after_reads"] == counts and counts.keys() == FROZEN_TABLES
        assert counts["joint_period_report"] == counts["analysis_run"] == 1
        assert counts["workflow_run"] == 0 and counts["report_content_object"] > 0
        assert receipt["verified_originals"]["strength"]["ref"]
        assert receipt["verified_originals"]["body"]["source_revision_id"]
    return receipt


def atomic_browser_link(atomic, shipped_revision):
    path = REPOSITORY / ATOMIC_BROWSER_RECEIPT
    receipt = maybe(path)
    if not receipt or receipt["atomic_app_commit"] != atomic.get("commit"):
        return None
    assert receipt["atomic"] == atomic and receipt["browser_app_commit"] == shipped_revision
    browser = receipt["browser"]
    assert browser["report_id"] == atomic["report_id"]
    assert browser["before"] == browser["after"] == atomic["after_reads"]
    assert browser["views"].keys() == {"1440", "390"}
    for view in browser["views"].values():
        assert view["download_sha256"] == atomic["markdown_sha256"]
        for kind, original in atomic["verified_originals"].items():
            assert all(view[kind][key] == value for key, value in original.items())
    return {"receipt": ATOMIC_BROWSER_RECEIPT.as_posix(), "sha256": digest(path)}


def shipment_scope(candidate_revision, shipped_revision):
    paths = subprocess.check_output(
        ["git", "diff", "--name-only", candidate_revision, shipped_revision, "--", "src", *RUNTIME_FILES],
        cwd=REPOSITORY, text=True,
    ).splitlines()
    scope = {"revision": shipped_revision, "changed_application_files_since_measurement": paths}
    if paths:
        assert paths == [WORKBENCH], paths
        outside_card = []
        for revision in (candidate_revision, shipped_revision):
            source = subprocess.check_output(["git", "show", f"{revision}:{WORKBENCH}"], cwd=REPOSITORY, text=True)
            before, start, card = source.partition("  function reviewCard(")
            _, end, after = card.partition("\n  function reviewSummary()")
            assert start and end
            outside_card.append(before + after)
        assert outside_card[0] == outside_card[1]
        scope["difference"] = "Training workbench reviewCard can expand unassigned-action originals."
        scope["benchmark_scope"] = "The report generation, history-open and report-storage paths do not render this training component."
    return scope


def collect(runs, archive, *, candidate_revision, shipped_revision, verify_fixtures):
    subprocess.run(["git", "diff", "--quiet", ARCHIVED, AUDITED, "--", "src", *RUNTIME_FILES],
                   cwd=REPOSITORY, check=True)
    cases = {}
    for label, (fixture, health, sets) in FIXTURES.items():
        fresh = label.startswith("personal")
        root, baseline_tip, side = (runs, AUDITED, "baseline") if fresh else (archive, ARCHIVED, "final")
        baseline = {kind: summarize_case(root, side, label, kind, baseline_tip, verify_fixtures=verify_fixtures)
                    for kind in PHASES}
        candidate = {kind: summarize_case(runs, "final", label, kind, candidate_revision, verify_fixtures=verify_fixtures)
                     for kind in PHASES}
        comparability = {}
        for key in ("same_input_fixture_bytes", "knowledge_authority"):
            comparability[key + "_equal_in_all_four_runs"] = assert_equal_when_recorded(
                [*baseline.values(), *candidate.values()], key)
        for pair in (baseline, candidate):
            assert_equal_when_recorded(list(pair.values()), "shared_runtime_source_sha256")
        comparability["same_browser_timer_definition"] = assert_equal_when_recorded(
            [baseline["browser"], candidate["browser"]], "browser_timer_definition")
        comparability["same_backend_timer_definition"] = [
            assert_equal_when_recorded([baseline["backend"]["stages"][phase],
                                        candidate["backend"]["stages"][phase]], "timer_definition")
            for phase in ("generation", "read")]
        if fresh:
            comparability["same_fresh_driver"] = [
                assert_equal_when_recorded([baseline[kind], candidate[kind]], "driver_sha256")
                for kind in PHASES]
        deltas = {
            kind: {phase: comparison(baseline[kind]["stages"][phase], current, "cold_s", "warm_30_p95_s")
                   for phase, current in candidate[kind]["stages"].items() if phase in LIMITS}
            for kind in PHASES
        }
        cases[label] = {"fixture": {"name": fixture, "health_samples": health, "training_sets": sets},
                        "baseline_provenance": "fresh_recheck" if fresh else "prior_receipt_same_application_source",
                        "baseline": baseline, "candidate": candidate, "paired_input_checks": comparability,
                        "candidate_vs_baseline": deltas}
    atomic = atomic_retry(runs, candidate_revision)
    return {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(), "synthetic_only": True, "cutoff": CUTOFF,
        "timing": {"cold": 1, "warm": 30, "warm_p95_rank": 29, "threshold_seconds_cold_then_warm": LIMITS,
                   "browser_viewport": [1440, 1000], "os_cache_cleared": False,
                   "archived_browser_driver": "Same click-to-interactive boundary before the two added report-arrival and worker-duration markers"},
        "archived_pressure_baseline": {"recorded_source_revision": ARCHIVED, "audited_revision": AUDITED,
                                       "git_application_and_runtime_config_diff_empty": True},
        "timed_candidate_source": {"run_family": "final", "revision": candidate_revision},
        "shipped_application_source": shipment_scope(candidate_revision, shipped_revision),
        "cases": cases, "million_row_transaction_retry": atomic,
        "million_row_two_viewport_browser": atomic_browser_link(atomic, shipped_revision),
        "pressure_week": {"100k": "not_retested", "1m": "not_retested",
                          "prior_receipt": "docs/v171_original_design_completion.md"},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--candidate-revision", required=True, help="Measured application revision for the final-* runs")
    parser.add_argument("--shipped-revision", required=True, help="Application revision used for functional acceptance")
    parser.add_argument("--verify-fixtures", action="store_true", help="Hash staged browser fixtures after timing has ended")
    parser.add_argument("--require-complete", action="store_true")
    args = parser.parse_args()
    result = collect(args.runs, args.archive, candidate_revision=args.candidate_revision,
                     shipped_revision=args.shipped_revision,
                     verify_fixtures=args.verify_fixtures)
    if args.require_complete:
        for case in result["cases"].values():
            for side in ("baseline", "candidate"):
                assert all(run["terminal_status"] == "complete" for run in case[side].values())
            checks = case["paired_input_checks"]
            assert all(all(value) if isinstance(value, list) else value for value in checks.values())
        assert result["million_row_transaction_retry"]["after_reads"]
        assert result["million_row_two_viewport_browser"]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
