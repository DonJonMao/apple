"""Verify the optimized training context against the initial implementation."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import statistics
import time
from contextlib import closing
from pathlib import Path

from healthzip.db.repository import Repository
from healthzip.science.contracts import canonical_hash
from healthzip.training.service import TrainingService
from healthzip.workflows.multi_period import _training_context


def run(database, before_source, output):
    spec = importlib.util.spec_from_file_location("healthzip.workflows._initial_multi_period", before_source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with closing(Repository(database)) as repo:
        assert repo.one("SELECT file_sha256 FROM import_batch")[0] == "synthetic-100000"
        service = TrainingService(repo)
        cutoff = "2026-11-22T00:00:00+08:00"
        events = service.events_as_of(cutoff_time=cutoff, _replay_only=True)
        rows = service.history_as_of(cutoff_time=cutoff, include_incomplete=True, _events=events)
        assert len(rows) == 10000
        samples = []
        for _ in range(5):
            pair, values = {}, []
            for name, function in (("before", module._training_context), ("after", _training_context)):
                started = time.perf_counter()
                value = function(events, rows)
                pair[name + "_seconds"] = time.perf_counter() - started
                values.append(value)
            assert values[0] == values[1]
            pair["exact_output_sha256"] = canonical_hash(values[0])
            pair["record_count"] = len(values[0])
            samples.append(pair)
    result = {"scope": "training_context_stage_only_not_full_report", "synthetic_only": True,
        "initial_profile_stage_cumulative_seconds": 9.945, "initial_profile": "profile-initial/cold-generation.prof",
        "before_source_sha256": hashlib.sha256(before_source.read_bytes()).hexdigest(),
        "after_source_sha256": hashlib.sha256(Path("src/healthzip/workflows/multi_period.py").read_bytes()).hexdigest(),
        "optimization": "parse and sort end instants once, bisect strict-before index and prefix work counts; preserve every prior set reference",
        "samples": samples, "median_before_s": statistics.median(p["before_seconds"] for p in samples),
        "median_after_s": statistics.median(p["after_seconds"] for p in samples),
        "exact_output_equal": True, "os_cache": "retained", "full_report_budget_claim": False}
    output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: result[k] for k in ("median_before_s", "median_after_s", "exact_output_equal")}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--before-source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.database, args.before_source, args.output)
