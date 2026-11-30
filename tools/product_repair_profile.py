"""Profile one full calendar report on an untouched synthetic fixture backup."""

from __future__ import annotations

import argparse
import cProfile
import hashlib
import inspect
import json
import os
import platform
import pstats
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--knowledge-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--period", choices=("week", "month"), required=True)
    args = parser.parse_args()
    source_root = args.source_root.resolve()
    sys.path.insert(0, str(source_root))
    sys.path.insert(0, str(source_root / "src"))
    from healthzip.analytics.cache import clear
    from healthzip.db.repository import Repository
    from healthzip.workflows.period_report import REPORT_VERSION, create_report
    from healthzip.workflows.report_objects import read_multi_period

    assert Path(inspect.getfile(create_report)).resolve().is_relative_to(source_root)
    args.output.mkdir(exist_ok=True, parents=True)
    directory = Path(tempfile.mkdtemp(prefix="profile-", dir="/home/sn_maozhifang/.cache/healthzip-product-repair-20261130"))
    database = directory / "synthetic.sqlite3"
    with closing(sqlite3.connect(args.fixture.resolve().as_uri() + "?mode=ro", uri=True)) as original:
        identity, = original.execute("SELECT file_sha256 FROM import_batch").fetchone()
        assert identity in {"synthetic-100000", "synthetic-1000000", "synthetic-personal-two-years-27112026"}
        with closing(sqlite3.connect(database)) as copy:
            original.backup(copy)
    source_manifest = {str(p.relative_to(source_root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted((source_root / "src").rglob("*")) if p.is_file() and "__pycache__" not in p.parts}
    result = {"complete": False, "diagnostic_only": True, "instrumentation": "cProfile; not performance acceptance or P95",
        "synthetic_fixture": identity, "source_root": str(source_root), "source_manifest": source_manifest,
        "report_version": REPORT_VERSION, "period": args.period, "cutoff": "2026-11-22T00:00:00+08:00",
        "database": str(database), "knowledge_root": str(args.knowledge_root), "os_cache": "retained",
        "host_load_before": os.getloadavg(), "platform": platform.platform(),
        "concurrent_load": "shared host; independent correctness tests and browser validation may overlap", "stages": []}
    output = args.output / "profile.json"

    def save():
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")

    clear()
    with closing(Repository(database)) as repo:
        result["raw_counts_before"] = {t: repo.one(f"SELECT COUNT(*) FROM {t}")[0] for t in
            ("health_sample", "source_revision", "strength_session", "strength_set", "training_event")}
        start = time.perf_counter()

        def progress(stage):
            record = {"stage": stage, "elapsed_s": time.perf_counter() - start}
            result["stages"].append(record)
            save()
            print(json.dumps(record, ensure_ascii=False), flush=True)

        profiler = cProfile.Profile()
        profiler.enable()
        try:
            report = create_report(repo, {"cutoff_time": result["cutoff"], "timezone": "Asia/Shanghai"},
                period=args.period, knowledge_root=args.knowledge_root, progress=progress)
        finally:
            profiler.disable()
            result["profiled_full_service_s"] = time.perf_counter() - start
            profiler.dump_stats(str(args.output / "generation.prof"))
            stats = pstats.Stats(profiler)
            for label, column in (("cumulative", 3), ("self", 2)):
                ranked = sorted(stats.stats.items(), key=lambda p: p[1][column], reverse=True)[:100]
                result[label + "_hotspots"] = [{"file": file, "line": line, "function": name,
                    "primitive_calls": value[0], "calls": value[1], "self_s": value[2], "cumulative_s": value[3]}
                    for (file, line, name), value in ranked]
            save()
        multi = read_multi_period(repo, report)
        result.update(report_id=report["report_id"], markdown_sha256=hashlib.sha256(report["markdown"].encode()).hexdigest(),
            raw_training_records=len(multi["raw_training_records"]), raw_body_records=len(multi["raw_body_records"]),
            global_metric_count=report["reading_view"]["global_metric_count"])
        assert result["global_metric_count"] == 77
        result["raw_counts_after"] = {t: repo.one(f"SELECT COUNT(*) FROM {t}")[0] for t in result["raw_counts_before"]}
        assert result["raw_counts_before"] == result["raw_counts_after"]
    result["source_changes"] = [name for name, sha in source_manifest.items()
        if hashlib.sha256((source_root / name).read_bytes()).hexdigest() != sha]
    assert not result["source_changes"]
    result["complete"] = True
    result["host_load_after"] = os.getloadavg()
    save()
    print(json.dumps({"complete": True, "profiled_full_service_s": result["profiled_full_service_s"]}), flush=True)


if __name__ == "__main__":
    main()
