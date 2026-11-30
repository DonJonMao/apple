"""Exact paired body-stage comparison against the corrected pre-optimization code."""
from __future__ import annotations

import gc
import gzip
import hashlib
import importlib.util
import inspect
import json
import sqlite3
import sys
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from statistics import median
from time import perf_counter

from healthzip.analytics import body_metrics
from healthzip.db.repository import Repository
from healthzip.science.body_catalog import METRIC_CATALOG
from healthzip.science.contracts import instant
from healthzip.workflows import multi_period
from tests.integration.test_multi_period_boundaries import revision
from tests.product_repair_body_fixture import CUTOFF, condition_records

OUT = Path(__file__).resolve().parent
CACHE = Path("/home/sn_maozhifang/.cache/healthzip-product-repair-20261130/body-stage")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def inputs(repo, cutoff, period, zone="Asia/Shanghai"):
    windows = multi_period.calendar_windows(cutoff, zone, period)
    first = instant(windows[0]["start"]) - timedelta(days=2)
    rows = []
    for table in ("health_sample", "body_measurement"):
        rows.extend(body_metrics._rows(repo, table, tuple(METRIC_CATALOG), first, instant(cutoff), cutoff, ()))
    return rows, windows, cutoff


def main():
    CACHE.mkdir(exist_ok=False)
    old_body = load("healthzip.analytics._product_repair_body_before", OUT / "optimization-before/body_metrics.py")
    old_multi = load("healthzip.workflows._product_repair_body_before", OUT / "optimization-before/multi_period.py")
    old_multi._daily_summary = old_body._daily_summary
    old_multi._points = old_body._points
    old_multi.bind_recorded_sleep_intervals = old_body.bind_recorded_sleep_intervals
    old_multi.recorded_sleep_condition = old_body.recorded_sleep_condition
    # Only the targeted body allocation/parsing changes are compared. Other
    # agents' final wording and versions are the same callable on both sides.
    old_multi.describe_trajectory = multi_period.describe_trajectory
    old_multi._period_text = multi_period._period_text
    old_multi.VERSION = multi_period.VERSION
    source_functions = {
        "before_body_facts": inspect.getsource(old_multi.body_facts),
        "after_body_facts": inspect.getsource(multi_period.body_facts),
        "before_points": inspect.getsource(old_body._points),
        "after_points": inspect.getsource(body_metrics._points),
        "before_daily_summary": inspect.getsource(old_body._daily_summary),
        "after_daily_summary": inspect.getsource(body_metrics._daily_summary),
        "shared_trajectory": inspect.getsource(multi_period.describe_trajectory),
        "shared_period_text": inspect.getsource(multi_period._period_text),
    }
    receipt = {"complete": False, "data": "synthetic_only", "scope": "body_facts stage only, no full generation or browser claim",
        "instrumentation": "unprofiled perf_counter, five alternating paired calls after exact warmup; serialization/assertions outside timer",
        "driver_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "function_sha256": {k: hashlib.sha256(v.encode()).hexdigest() for k, v in source_functions.items()},
        "versions_unchanged_by_optimization": {"body_metrics": body_metrics.VERSION, "multi_period": multi_period.VERSION},
        "functional_cases": [], "paired_samples": []}
    with closing(Repository(CACHE / "functional.sqlite3")) as repo:
        condition_records(repo)
        for period in ("week", "month"):
            args = inputs(repo, CUTOFF, period)
            raw_before = fingerprint(args[0])
            a, b = old_multi.body_facts(*args), multi_period.body_facts(*args)
            assert a == b and fingerprint(a) == fingerprint(b)
            assert fingerprint(args[0]) == raw_before
            receipt["functional_cases"].append({"case": "real_three_week_sleep_inside_outside_and_complete_partial", "period": period,
                "all_fields_exact": True, "raw_unchanged": True, "sha256": fingerprint(a)})
    with closing(Repository(CACHE / "dst-estimates.sqlite3")) as repo:
        revision(repo, 1, "sleep_stage", "asleepcore", "2026-11-01T07:00:00-05:00",
            start="2026-10-31T23:00:00-04:00", unit="category")
        revision(repo, 2, "respiratory_rate_bpm", 12, "2026-11-01T01:30:00-04:00")
        revision(repo, 3, "respiratory_rate_bpm", 20, "2026-11-01T07:00:00-05:00")
        revision(repo, 4, "step_count", 100, "2026-11-01T00:00:00-04:00",
            start="2026-10-31T23:50:00-04:00", unit="count")
        for identity, day, value, start in ((5, 29, 450, "2026-10-01"), (6, 30, 450, "2026-10-01"), (7, 31, 455, "2026-10-07")):
            revision(repo, identity, "six_minute_walk_m", value, f"2026-10-{day}T08:00:00-04:00", unit="m",
                metadata={"support_start": start + "T00:00:00-04:00", "support_end": "2026-10-28T00:00:00-04:00",
                    "method": "passive_estimate", "algorithm_version": "synthetic-overlapping-estimate", "published_at": f"2026-10-{day}T08:00:00-04:00"})
        repo.conn.commit()
        for period in ("week", "month"):
            args = inputs(repo, "2026-11-02T12:00:00-05:00", period, "America/New_York")
            a, b = old_multi.body_facts(*args), multi_period.body_facts(*args)
            assert a == b and fingerprint(a) == fingerprint(b)
            receipt["functional_cases"].append({"case": "dst_midnight_allocation_repeated_and_overlapping_estimate_support", "period": period,
                "all_fields_exact": True, "sha256": fingerprint(a)})
    source = Path("/tmp/healthzip-product-benchmark/synthetic-100000.sqlite3")
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original, closing(sqlite3.connect(CACHE / "synthetic-100k.sqlite3")) as copied:
        original.backup(copied)
        assert original.execute("SELECT COUNT(*) FROM health_sample").fetchone()[0] == 100001
        assert original.execute("SELECT COUNT(*) FROM strength_set").fetchone()[0] == 10000
    with closing(Repository(CACHE / "synthetic-100k.sqlite3")) as repo:
        args = inputs(repo, "2026-11-22T00:00:00+08:00", "month")
        input_hash = fingerprint(args[0])
        expected = old_multi.body_facts(*args)
        actual = multi_period.body_facts(*args)
        assert actual == expected and fingerprint(actual) == fingerprint(expected)
        raw = json.dumps(expected, ensure_ascii=False, sort_keys=True).encode()
        with gzip.GzipFile(filename=str(OUT / "body-stage-single-full-output.json.gz"), mode="wb", mtime=0) as archive:
            archive.write(raw)
        receipt["pressure_input"] = {"source": str(source), "source_sha256": source_hash,
            "health_records": 100001, "training_sets": 10000, "selected_body_rows": len(args[0]), "input_sha256": input_hash,
            "same_original_distribution_and_unknown_conditions": True}
        receipt["single_full_output"] = {"path": str(OUT / "body-stage-single-full-output.json.gz"), "sha256_uncompressed": hashlib.sha256(raw).hexdigest(),
            "uncompressed_bytes": len(raw), "all_fields_exact": True, "body_series": len(expected[0]), "episodes": len(expected[1]), "exclusions": len(expected[2])}
        del actual, raw
        gc.collect()
        for i in range(5):
            order = ("before", "after") if i % 2 == 0 else ("after", "before")
            sample = {"pair": i + 1, "order": list(order)}
            for label in order:
                function = old_multi.body_facts if label == "before" else multi_period.body_facts
                started = perf_counter()
                actual = function(*args)
                sample[label + "_seconds"] = perf_counter() - started
                assert actual == expected and fingerprint(actual) == receipt["single_full_output"]["sha256_uncompressed"]
                del actual
                gc.collect()
            receipt["paired_samples"].append(sample)
            (OUT / "body-stage-paired.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
            print(sample, flush=True)
        assert fingerprint(args[0]) == input_hash
    assert hashlib.sha256(source.read_bytes()).hexdigest() == source_hash
    assert inspect.getsource(multi_period.body_facts) == source_functions["after_body_facts"]
    assert inspect.getsource(body_metrics._daily_summary) == source_functions["after_daily_summary"]
    receipt["original_fixture_bytes_unchanged"] = True
    receipt["raw_input_all_fields_unchanged"] = True
    receipt["before_median_seconds"] = median(r["before_seconds"] for r in receipt["paired_samples"])
    receipt["after_median_seconds"] = median(r["after_seconds"] for r in receipt["paired_samples"])
    receipt["complete"] = True
    (OUT / "body-stage-paired.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print("complete", receipt["before_median_seconds"], receipt["after_median_seconds"], flush=True)


if __name__ == "__main__":
    main()
