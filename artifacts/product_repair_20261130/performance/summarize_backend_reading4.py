"""Derive six backend rows from compact original samples and strict receipts."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SUITE = Path(__file__).parent / "backend-reading4"


def read(path):
    return json.loads(path.read_text())


def distribution(phase):
    cold = [s for s in phase["samples"] if s["label"] == "cold"]
    warm = [s for s in phase["samples"] if s["label"].startswith("warm-")]
    assert len(cold) == 1 and [s["label"] for s in warm] == [f"warm-{i:02}" for i in range(1, 31)]
    values = [s["seconds"] for s in warm]
    p95 = sorted(values)[math.ceil(.95 * len(values)) - 1]
    assert phase["warm"]["n"] == 30 and phase["warm"]["p95_s"] == p95
    return {"cold_n": 1, "cold_s": cold[0]["seconds"], "warm_n": 30, "warm_p95_s": p95,
        "warm_max_s": max(values), "warm_seconds_in_original_order": values, "percentile_method": "nearest-rank"}


def main():
    suite = read(SUITE / "suite.json")
    assert suite["output_complete"] and len(suite["runs"]) == 6
    expected_source = read(Path(suite["expected_source_manifest"]))
    assert expected_source == read(SUITE / "expected-source-manifest-095e23e.json")
    expected_pairs = {(scale, period) for scale in ("personal", "100k", "1m") for period in ("week", "month")}
    assert {(r["scale"], r["period"]) for r in suite["runs"]} == expected_pairs
    rows, dependencies, common_source = [], [], None
    def order(r):
        return ({"personal": 0, "100k": 1, "1m": 2}[r["scale"]], {"week": 0, "month": 1}[r["period"]])
    for run in sorted(suite["runs"], key=order):
        folder = ROOT / run["output"]
        receipt = read(folder / "receipt.json")
        generation = read(folder / "generation.json")
        reading = read(folder / "read.json")
        audit = read(folder / "audit.json")
        assert run["exit_code"] == 0 and receipt["complete"] and not receipt["smoke_only"]
        assert all(p["exit_code"] == 0 for p in receipt["phases"])
        assert receipt["source_unchanged_across_all_phases"] and receipt["raw_source_tables_unchanged"]
        assert receipt["original_fixture_files_unchanged"] and receipt["shared_knowledge_authority_unchanged"]
        assert receipt["before_raw_tables"] == receipt["after_raw_tables"] and len(receipt["before_raw_tables"]) == 8
        assert receipt["expected_commit"] == suite["code_commit"]
        source = read(folder / "source-manifest.json")
        assert source == expected_source
        if common_source is None:
            common_source = source
        assert source == common_source
        for phase in (generation, reading, audit):
            assert phase["complete"] and not phase["source_changed"] and not phase["smoke_only"]
            assert phase["expected_commit"] == suite["code_commit"]
            if phase["phase"] in {"generation", "read"}:
                assert all(s.get("reading_view_version") == "report-reading-view-4" for s in phase["samples"] if s["label"] == "cold" or s["label"].startswith("warm-"))
            assert read(folder / phase["source_manifest"]) == source
        g, r = distribution(generation), distribution(reading)
        samples = generation["samples"]
        assert len(samples) == 31 and len(set(generation["new_explicit_report_ids"])) == 31
        assert [s["report_id"] for s in samples] == generation["new_explicit_report_ids"]
        assert generation["explicit_report_versions"] == 31
        assert generation["immutable_content_refs"] == generation["immutable_reading_refs"] == 1
        assert len({s["content_ref"] for s in samples}) == len({s["reading_ref"] for s in samples}) == 1
        assert len({s["reading_view_sha256"] for s in samples}) == len({s["markdown_sha256"] for s in samples}) == 1
        assert len({s["reading_response_sha256"] for s in samples}) == 31
        assert all(s["all_response_metadata_and_keys_exact"] and s["all_frozen_reading_fields_exact"]
                   and s["global_metric_count"] == 77 and "reading_view" not in s for s in samples)
        expected = samples[-1]
        for sample in reading["samples"][:31]:
            assert sample["report_id"] == expected["report_id"] and not sample["full_analysis_read"]
            for key in ("reading_response_sha256", "manifest_sha256", "content_ref", "reading_ref",
                        "frozen_reading_object_sha256", "reading_view_sha256", "markdown_sha256"):
                assert sample[key] == expected[key]
        assert reading["samples"][-1]["label"] == "one-question-W6"
        first = generation["first_complete_reading_response"]
        data = (folder / first["path"]).read_bytes()
        assert len(data) == first["bytes"] and hashlib.sha256(data).hexdigest() == first["sha256"]
        assert first["report_id"] == samples[0]["report_id"]
        assert audit["offline_reconstruction_exact"] and audit["offline_workflow_reconstruction_exact"]
        assert audit["integrity"]["global_metrics"] == 77
        dep = audit["raw_dependencies"]
        assert dep == read(folder / "raw-dependencies.json") and dep["complete"]
        assert dep["exact_frozen_training_vs_asof"] and dep["exact_frozen_body_vs_asof"]
        assert dep["every_completed_repetition_record_in_strength_series"]
        if run["scale"] != "personal":
            assert dep["strength_point_refs"] == audit["integrity"]["all_period_source_groups_preserved"] == 10000
            assert audit["integrity"]["unknown_condition_records_kept_separate"] == 10000
        cold = samples[0]
        assert [s["stage"] for s in cold["stages"]] == ["读取本期事实", "分析本期实际问题与适用说明", "比较多期实际记录", "整理可追溯报告", "保存冻结版本"]
        stages = []
        for i, boundary in enumerate(cold["stages"]):
            stop = cold["stages"][i + 1]["elapsed_s"] if i + 1 < len(cold["stages"]) else cold["seconds"]
            assert stop >= boundary["elapsed_s"]
            stages.append({"stage": boundary["stage"], "start_boundary_s": boundary["elapsed_s"], "duration_s": stop - boundary["elapsed_s"]})
        a = {s["label"]: s for s in audit["samples"]}
        row = {"scale": run["scale"], "period": run["period"], "output": run["output"], "generation": g, "reading": r,
            "generation_explicit_versions": 31, "immutable_content_refs": 1, "complete_reading_responses_saved": 1,
            "sample_metadata_json_bytes": (folder / "generation.json").stat().st_size,
            "first_complete_reading_response_bytes": first["bytes"], "markdown_utf8_bytes": cold["markdown_utf8_bytes"],
            "audit_export_n": 1, "audit_export_s": a["export"]["seconds"], "audit_export_bytes": a["export"]["export_bytes"],
            "offline_reconstruction_n": 1, "offline_reconstruction_s": a["offline_reconstruction"]["seconds"],
            "offline_workflow_verification_s": a["offline_workflow_verification"]["seconds"],
            "audit_file_signature": audit["audit_file_signature"], "audit_contains_fulltext_local_only": True,
            "integrity": audit["integrity"], "raw_dependencies": dep, "raw_source_tables": receipt["before_raw_tables"],
            "phase_process_status": receipt["phases"],
            "peak_tree_rss_mib": {p["phase"]: p["peak_tree_rss_kib"] / 1024 for p in receipt["phases"]},
            "cold_stage_durations": stages, "unattributed_start_overhead_s": cold["stages"][0]["elapsed_s"],
            "budgets": {"cold_generation_le_15s": g["cold_s"] <= 15, "warm_generation_30_p95_le_3s": g["warm_p95_s"] <= 3,
                "cold_read_le_3s": r["cold_s"] <= 3, "warm_read_30_p95_le_1s": r["warm_p95_s"] <= 1},
            "source_unchanged_across_all_phases": True, "expected_final_source_manifest_verified": True,
            "original_fixture_files_unchanged": True, "shared_knowledge_authority_unchanged": True}
        rows.append(row)
        dependencies.append({"scale": run["scale"], "period": run["period"], **dep, "exact_actual_export_reconstruction": True})
        print(run["scale"], run["period"], g["cold_s"], g["warm_p95_s"], r["cold_s"], r["warm_p95_s"], row["audit_export_s"], row["offline_reconstruction_s"], flush=True)
    result = {"complete": True, "data": "synthetic_only", "tested_code_commit": suite["code_commit"],
        "source_root": suite["source_root"], "source_manifest_files": len(common_source),
        "expected_final_source_manifest": suite["expected_source_manifest"], "parallelism": suite["parallelism"],
        "summary_driver_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), "runs": rows}
    def write(p, v):
        p.write_text(json.dumps(v, ensure_ascii=False, indent=2) + "\n")
    write(SUITE / "final-results.json", result)
    write(SUITE / "raw-dependency-checks.json", {"complete": True, "data": "synthetic_only",
        "tested_code_commit": suite["code_commit"], "method": "completed actual audit-phase full as-of/raw-reference/export assertions; not rerun", "scenarios": dependencies})


if __name__ == "__main__":
    main()
