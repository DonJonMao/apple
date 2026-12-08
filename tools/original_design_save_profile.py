"""Isolated cold report-save profiling. SQLite write timing excludes byte accounting."""

import argparse
import cProfile
import hashlib
import json
import pstats
import sqlite3
import subprocess
import sys
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--synthetic", type=Path, required=True)
    parser.add_argument("--knowledge-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cutoff", default="2026-11-22T00:00:00+08:00")
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    sys.path.insert(0, str(args.source_root.resolve() / "src"))
    from healthzip.db.repository import Repository
    from healthzip.workflows.period_report import create_report

    db = args.output / "synthetic.sqlite3"
    knowledge = args.output / "knowledge"
    knowledge.mkdir()
    connection = sqlite3.connect

    def backup(origin, target):
        with (
            closing(
                connection(origin.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
            ) as old,
            closing(connection(target)) as new,
        ):
            old.backup(new)
            new.execute("PRAGMA journal_mode=DELETE")

    with closing(
        connection(args.synthetic.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    ) as source:
        marker = source.execute("select file_sha256 from import_batch").fetchall()
        assert marker in ([("synthetic-100000",)], [("synthetic-1000000",)])
    backup(args.synthetic, db)
    for name in ("sources.sqlite3", "theories.sqlite3"):
        backup(args.knowledge_root / name, knowledge / name)

    queries = defaultdict(lambda: {"calls": 0, "seconds": 0.0, "utf8_payload_bytes": 0})
    events = []
    profiler = cProfile.Profile()
    recording = False
    accounting = 0.0

    class MeasuredConnection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            nonlocal accounting
            if not recording:
                return super().execute(sql, parameters)
            if sql.startswith("INSERT OR IGNORE INTO report_content_object"):
                name = "frozen:" + parameters[2]
                payload = parameters[3]
            elif sql.startswith("INSERT INTO joint_period_report"):
                name = "publish:report"
                payload = parameters[3] + parameters[4]
            elif sql.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                name = "other:write"
                payload = ""
            elif sql.startswith("BEGIN"):
                name = "begin"
                payload = ""
            else:
                return super().execute(sql, parameters)
            begin = perf_counter()
            result = super().execute(sql, parameters)
            elapsed = perf_counter() - begin
            row = queries[name]
            row["calls"] += 1
            row["seconds"] += elapsed
            acc = perf_counter()
            row["utf8_payload_bytes"] += len(payload.encode())
            accounting += perf_counter() - acc
            return result

        def commit(self):
            if not recording:
                return super().commit()
            begin = perf_counter()
            result = super().commit()
            row = queries["commit"]
            row["calls"] += 1
            row["seconds"] += perf_counter() - begin
            return result

    def measured_open(path, *positional, **kwargs):
        if str(path) == str(db):
            kwargs["factory"] = MeasuredConnection
        return connection(path, *positional, **kwargs)

    sqlite3.connect = measured_open
    begin = perf_counter()
    started = datetime.now(timezone.utc).isoformat()

    def progress(stage):
        nonlocal recording
        elapsed = perf_counter() - begin
        events.append({"stage": stage, "elapsed_s": elapsed})
        print(f"{elapsed:.3f}s {stage}", flush=True)
        if stage == "保存冻结版本":
            recording = True
            profiler.enable()

    with closing(Repository(db)) as repo:
        try:
            result = create_report(
                repo,
                {"cutoff_time": args.cutoff, "timezone": "Asia/Shanghai"},
                period="month",
                knowledge_root=knowledge,
                progress=progress,
                request_id="original-design-r8-cold-profile",
            )
        finally:
            profiler.disable()
            recording = False
        wall = perf_counter() - begin
        size = {
            r[0]: {"objects": r[1], "max_bytes": r[2], "total_bytes": r[3]}
            for r in repo.conn.execute(
                "select kind,count(*),max(length(cast(payload_json as blob))),sum(length(cast(payload_json as blob))) from report_content_object group by kind"
            )
        }
        ledger = {
            t: repo.conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            for t in (
                "joint_period_report",
                "analysis_run",
                "workflow_run",
                "report_content_object",
            )
        }
    stats = pstats.Stats(profiler).stats
    ordered = sorted(stats.items(), key=lambda entry: -entry[1][2])
    interesting = []
    for (name, line, function), (primitive, calls, self_s, cumulative, _) in ordered:
        if (
            len(interesting) < 25
            or any(
                word in name
                for word in (
                    "report_multi_storage",
                    "report_objects",
                    "json/",
                    "period_report.py",
                    "analysis_run",
                )
            )
            or "hashlib" in function
            or "execute" in function
            or "commit" in function
        ):
            interesting.append(
                {
                    "path": str(Path(name)) if not Path(name).is_absolute() else Path(name).name,
                    "line": line,
                    "function": function,
                    "calls": calls,
                    "self_s": self_s,
                    "cumulative_s": cumulative,
                }
            )
    info = {
        "synthetic_only": True,
        "fixture_label": marker[0][0],
        "cutoff": args.cutoff,
        "period": "month",
        "commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=args.source_root, text=True
        ).strip(),
        "started_at_utc": started,
        "elapsed_profiled_s": wall,
        "stages": events,
        "sqlite_write_timings": queries,
        "profiled_byte_accounting_s": accounting,
        "profile_top_functions": interesting,
        "stored_objects_by_kind": size,
        "ledger": ledger,
        "markdown_sha256": hashlib.sha256(result["markdown"].encode()).hexdigest(),
        "report_id": result["report_id"],
        "note": "Single diagnostic using cProfile only from save boundary; never a budget result.",
    }
    (args.output / "save-profile.json").write_text(
        json.dumps(info, indent=2, ensure_ascii=False) + "\n"
    )
    print(
        json.dumps({"wall_s": wall, "save_s": wall - events[-1]["elapsed_s"], "ledger": ledger}),
        flush=True,
    )


if __name__ == "__main__":
    main()
