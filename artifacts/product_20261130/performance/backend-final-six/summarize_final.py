"""Derive the final six-row presentation from retained complete raw samples.

Evidence-only reader. It never rewrites original benchmark outputs or inputs.
"""

from __future__ import annotations

import gc
import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SUITE = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_text())


def sample_summary(samples, warm):
    cold = [s for s in samples if s["label"] == "cold"]
    hot = [s for s in samples if s["label"].startswith("warm-")]
    assert len(cold) == 1 and len(hot) == 30
    assert warm["n"] == 30 and warm["method"] == "nearest-rank"
    ordered = sorted(s["seconds"] for s in hot)
    assert ordered[math.ceil(0.95 * len(ordered)) - 1] == warm["p95_s"]
    return {
        "cold_n": 1,
        "cold_s": cold[0]["seconds"],
        "warm_n": len(hot),
        "warm_p95_s": warm["p95_s"],
        "warm_max_s": max(ordered),
        "warm_seconds_in_original_order": [s["seconds"] for s in hot],
    }


def main():
    suite = read(SUITE / "suite.json")
    checks = read(SUITE / "raw-dependency-checks.json")
    assert suite["output_complete"] and checks["complete"]
    assert len(suite["runs"]) == len(checks["scenarios"]) == 6
    rows = []
    for run in sorted(suite["runs"], key=lambda r: ({"personal": 0, "100k": 1, "1m": 2}[r["scale"]], {"week": 0, "month": 1}[r["period"]])):
        folder = ROOT / run["output"]
        receipt = read(folder / "receipt.json")
        assert receipt["complete"] and receipt["raw_source_tables_unchanged"]
        continued = bool(receipt.get("original_scenario"))
        generation_folder = ROOT / receipt["original_scenario"] if continued else folder
        original_receipt = read(generation_folder / "receipt.json")
        generation = read(generation_folder / "generation.json")
        samples = generation["samples"]
        ids = [s["report_id"] for s in samples]
        assert len(samples) == len(set(ids)) == 31
        assert len({s["content_ref"] for s in samples}) == 1
        assert len({s["reading_ref"] for s in samples}) == 1
        assert all(s["reading_view"]["global_metric_count"] == 77 for s in samples)
        if continued:
            equivalence = read(folder / "generation-equivalence.json")
            assert equivalence["complete_output_independently_verified"]
            assert equivalence["new_explicit_report_ids"] == ids
            assert equivalence["original_full_source_gate"] == "failed_and_retained"
            assert receipt["backend_dependency_files_exact"]
            assert receipt["source_unchanged_during_continuation"]
        else:
            assert generation["complete"] and receipt["source_unchanged_across_all_phases"]
        read_phase = read(folder / "read.json")
        audit = read(folder / "audit.json")
        assert read_phase["complete"] and audit["complete"]
        assert audit["offline_reconstruction_exact"]
        assert audit["offline_workflow_reconstruction_exact"]
        dependency = next(c for c in checks["scenarios"] if c["fixture"] == receipt["fixture"] and c["period"] == run["period"])
        assert dependency["exact_actual_export_reconstruction"]
        phases = {p["phase"]: p for p in original_receipt["phases"]}
        phases.update({p["phase"]: p for p in receipt["phases"]})
        cold = samples[0]
        stages = cold["stages"]
        durations = []
        for i, stage in enumerate(stages):
            end = stages[i + 1]["elapsed_s"] if i + 1 < len(stages) else cold["seconds"]
            durations.append({"stage": stage["stage"], "start_boundary_s": stage["elapsed_s"], "duration_s": end - stage["elapsed_s"]})
        audit_samples = {s["label"]: s for s in audit["samples"]}
        row = {
            "scale": run["scale"], "period": run["period"],
            "output": run["output"],
            "generation_raw": str((generation_folder / "generation.json").relative_to(ROOT)),
            "source_scope": run["source_scope"],
            "original_full_source_gate_failed_and_retained": continued,
            "generation": sample_summary(samples, equivalence["warm"] if continued else generation["warm"]),
            "reading": sample_summary(read_phase["samples"], read_phase["warm"]),
            "audit_export_n": 1, "audit_export_s": audit_samples["export"]["seconds"],
            "offline_reconstruction_n": 1, "offline_reconstruction_s": audit_samples["offline_reconstruction"]["seconds"],
            "audit_export_bytes": audit_samples["export"]["export_bytes"],
            "generation_explicit_versions": len(set(ids)), "immutable_content_refs": 1,
            "markdown_utf8_bytes": cold["markdown_utf8_bytes"],
            "raw_source_tables": original_receipt["before_raw_tables"],
            "raw_dependency_checks": dependency,
            "cold_stage_durations": durations,
            "unattributed_start_overhead_s": stages[0]["elapsed_s"],
            "phase_process_status": phases,
            "peak_tree_rss_mib": {k: v["peak_tree_rss_kib"] / 1024 for k, v in phases.items()},
            "artifact_writer": "external_orjson_compatible_evidence_writer" if (folder / "writer-method-generation.json").exists() else "original_stdlib_evidence_writer",
        }
        row["budgets"] = {
            "cold_generation_le_15s": row["generation"]["cold_s"] <= 15,
            "warm_generation_30_p95_le_3s": row["generation"]["warm_p95_s"] <= 3,
            "cold_read_le_3s": row["reading"]["cold_s"] <= 3,
            "warm_read_30_p95_le_1s": row["reading"]["warm_p95_s"] <= 1,
        }
        rows.append(row)
        print(run["scale"], run["period"], row["generation"]["cold_s"], row["generation"]["warm_p95_s"], row["reading"]["cold_s"], row["reading"]["warm_p95_s"], row["audit_export_s"], row["offline_reconstruction_s"], flush=True)
        del generation, samples, read_phase, audit
        gc.collect()
    result = {"complete": True, "data": "synthetic_only", "method": "derived from all six complete raw sample sets without dropping outliers", "suite": str((SUITE / "suite.json").relative_to(ROOT)), "derived_by_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), "runs": rows}
    (SUITE / "final-results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
