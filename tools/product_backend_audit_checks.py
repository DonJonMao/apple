"""Check new multi-period raw dependencies in completed synthetic benchmark copies.

The benchmark's own audit checks the canonical 77 metrics and old/current task
identities. This additionally compares every frozen multi-period input with a
fresh as-of read, without changing either original fixture or report content.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from contextlib import closing
from datetime import timedelta
from pathlib import Path

from healthzip.analytics.body_metrics import _rows
from healthzip.db.repository import Repository
from healthzip.science.body_catalog import METRIC_CATALOG
from healthzip.science.contracts import canonical_hash, instant
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_objects import audit_bundle, reconstruct_report


def verify(folder):
    receipt = json.loads((folder / "receipt.json").read_text())
    assert receipt["complete"] and receipt["raw_source_tables_unchanged"]
    continuation = bool(receipt.get("original_scenario"))
    if continuation:
        assert receipt["backend_dependency_files_exact"]
        assert receipt["source_unchanged_during_continuation"]
        assert receipt["original_source_gate_failure_retained"]
        generation_folder = Path(receipt["original_scenario"])
        equivalence = json.loads((folder / "generation-equivalence.json").read_text())
        assert equivalence["complete_output_independently_verified"]
        assert equivalence["original_full_source_gate"] == "failed_and_retained"
        ids = equivalence["new_explicit_report_ids"]
        source_scope = "backend_exact_UI_only_delta_original_gate_failed_final_reader_audit_measured"
    else:
        assert receipt["source_unchanged_across_all_phases"]
        generation_folder = folder
        source_scope = "unchanged_full_measured_source"
    database = Path(receipt["workspace"]) / "synthetic.sqlite3"
    generation = json.loads((generation_folder / "generation.json").read_text())
    if not continuation:
        assert generation["complete"]
        ids = generation["new_explicit_report_ids"]
    assert len(set(ids)) == 31
    audit = json.loads((folder / "audit.json").read_text())
    identity = audit["report_id"]
    assert identity in ids
    with closing(Repository(database)) as repo:
        report = load_report(repo, identity, include_details=True)
        multi = report["multi_period"]
        bounds = multi["window"]
        service = TrainingService(repo, initialize=False)
        events = service.events_as_of(cutoff_time=bounds["cutoff_time"],
            window_start=bounds["start"], window_end=bounds["end"], _replay_only=True)
        expected_training = service.history_as_of(cutoff_time=bounds["cutoff_time"],
            include_incomplete=True, _events=events)
        assert multi["raw_training_records"] == expected_training
        expected_body = []
        for table in ("health_sample", "body_measurement"):
            expected_body.extend(_rows(repo, table, tuple(METRIC_CATALOG),
                instant(bounds["start"]) - timedelta(days=2), instant(bounds["end"]),
                bounds["cutoff_time"], bounds.get("source_filter") or ()))
        assert multi["raw_body_records"] == expected_body
        completed_repetition_refs = {row["set_uuid"] for row in expected_training
            if row.get("completion_state") == "completed" and not row.get("conflicted")
            and row.get("reps") is not None and row.get("load_value") is not None
            and instant(bounds["start"]) <= instant(row["ended_at"]) < instant(bounds["end"])}
        grouped = {ref for series in multi["strength"] for point in series["points"]
                   for ref in point["record_refs"]}
        assert grouped == completed_repetition_refs
        assert len(report["current"]["metrics"]) == 77
        # The report is fully reconstructible from the benchmark's real export,
        # independently of live source tables or public-library availability.
        export_path = Path(audit["audit_path"])
        with export_path.open() as source:
            restored = reconstruct_report(json.load(source))
        assert restored == report
        # Object construction is also exact if exported afresh from its frozen
        # references; this does not read the current knowledge library.
        assert reconstruct_report(audit_bundle(repo, identity)) == report
        return {"fixture": receipt["fixture"], "period": generation["period"],
            "source_identity_scope": source_scope,
            "report_id": identity, "global_metric_count": 77,
            "exact_frozen_training_vs_asof": True, "raw_training_records": len(expected_training),
            "exact_frozen_body_vs_asof": True, "raw_body_records": len(expected_body),
            "every_completed_repetition_record_in_strength_series": True,
            "strength_point_refs": len(grouped), "source_refs_sha256": canonical_hash(sorted(grouped)),
            "exact_actual_export_reconstruction": True, "multi_period_fact_id": multi["fact_id"],
            "markdown_sha256": hashlib.sha256(report["markdown"].encode()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    suite = json.loads((args.suite / "suite.json").read_text())
    assert suite["output_complete"]
    result = {"data": "synthetic_only", "scope": "completed benchmark copied workspaces",
              "original_fixtures_opened_for_writing": False, "scenarios": []}
    for run in suite["runs"]:
        assert run["exit_code"] == 0
        result["scenarios"].append(verify(Path(run["output"])))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        print("verified", run["scale"], run["period"], flush=True)
    result["complete"] = True
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
