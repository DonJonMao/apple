"""Paired strength-grouping diagnostic on an unchanged identified stress fixture.

This measures only grouping of already decoded records, not report latency.
"""

from __future__ import annotations

import argparse
import cProfile
import hashlib
import importlib.util
import json
import os
import pstats
import sqlite3
import statistics
import tempfile
import time
from contextlib import closing
from pathlib import Path

from healthzip.analytics.body_questions import _strength_rows, _training
from healthzip.db.repository import Repository
from healthzip.science.contracts import canonical_hash, instant


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--baseline-body-questions", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location(
        "healthzip.analytics.grouping_baseline", args.baseline_body_questions)
    baseline = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(baseline)
    with tempfile.TemporaryDirectory(prefix="healthzip-synthetic-grouping-") as folder:
        database = Path(folder) / "synthetic.sqlite3"
        with closing(sqlite3.connect(args.fixture.resolve().as_uri() + "?mode=ro", uri=True)) as source:
            marker = source.execute("SELECT file_sha256 FROM import_batch").fetchall()
            assert marker == [("synthetic-100000",)]
            with closing(sqlite3.connect(database)) as target:
                source.backup(target)
        with closing(Repository(database)) as repo:
            _, sets = _training(repo, instant("2026-11-01T00:00:00+08:00"),
                                instant("2026-11-22T00:00:00+08:00"),
                                "2026-11-22T00:00:00+08:00")
        assert len(sets) == 10_000
        outputs, samples, profiles = {}, {"baseline": [], "current": []}, {}
        for trial in range(5):
            order = ("baseline", "current") if trial % 2 == 0 else ("current", "baseline")
            for label in order:
                function = baseline._strength_rows if label == "baseline" else _strength_rows
                start = time.perf_counter()
                result = function(sets)
                samples[label].append(time.perf_counter() - start)
                outputs[label] = {"rows": len(result), "hash": canonical_hash(result),
                                  "source_references": sum(len(r["source_record_ids"]) for r in result)}
        assert outputs["baseline"] == outputs["current"]
        for label, function in (("baseline", baseline._strength_rows), ("current", _strength_rows)):
            profile = cProfile.Profile()
            profile.runcall(function, sets)
            profiles[label] = [{"file": filename, "line": line, "function": name,
                                "primitive_calls": value[0], "calls": value[1],
                                "self_seconds": value[2], "cumulative_seconds": value[3]}
                               for (filename, line, name), value in pstats.Stats(profile).stats.items()
                               if name in {"daily_identity", "_strength_rows"}]
        root = Path(__file__).resolve().parents[1]
        receipt = {
            "scope": "already_decoded_strength_rows_only_not_report_latency",
            "fixture": str(args.fixture), "synthetic_marker": marker[0][0],
            "input_completed_sets": len(sets), "original_unknown_conditions_preserved": True,
            "unprofiled_pair_count": 5, "samples_seconds": samples,
            "median_seconds": {name: statistics.median(values) for name, values in samples.items()},
            "exact_equal_grouping": True, "outputs": outputs, "profile_diagnostic": profiles,
            "shared_host_load": os.getloadavg(), "os_cache": "retained",
            "concurrent_work": "other product agents and their functional tests may be active",
            "baseline_source": {"commit": "4937b230c48ffe24ac2cfaae92696a6d35e360be",
                                "sha256": hashlib.sha256(args.baseline_body_questions.read_bytes()).hexdigest()},
            "current_source": {"body_questions_sha256": hashlib.sha256(
                (root / "src/healthzip/analytics/body_questions.py").read_bytes()).hexdigest()},
        }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(receipt["median_seconds"]))


if __name__ == "__main__":
    main()
