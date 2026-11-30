"""Run the frozen backend tool: three scales in parallel, week then month each."""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CACHE = Path("/home/sn_maozhifang/.cache/healthzip-product-repair-20261130")
SOURCE = CACHE / "final-095e23e"
COMMIT = "095e23ef54f9457190ec5ca9310b556171b7ba88"
MANIFEST = ROOT / "artifacts/product_repair_20261130/validation/reading4/source-manifest.json"
OUTPUT = ROOT / "artifacts/product_repair_20261130/performance/backend-reading4"
PUBLIC = CACHE / "public-knowledge"
FIXTURES = {
    "personal": Path("/tmp/healthzip-repair-personal/synthetic-two-year.sqlite3"),
    "100k": Path("/tmp/healthzip-product-benchmark/synthetic-100000.sqlite3"),
    "1m": Path("/tmp/healthzip-product-benchmark/synthetic-1000000.sqlite3"),
}


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def public_copy(scale):
    target = CACHE / ("backend-reading4-knowledge-" + scale)
    target.mkdir()
    receipt = {"data": "public_knowledge_only", "source": str(PUBLIC), "target": str(target),
        "method": "SQLite backup from mode=ro; per-scale copies avoid concurrent knowledge writers", "databases": []}
    for filename, table in (("sources.sqlite3", "source"), ("theories.sqlite3", "theory")):
        with closing(sqlite3.connect((PUBLIC / filename).as_uri() + "?mode=ro", uri=True)) as original, closing(sqlite3.connect(target / filename)) as copied:
            before = original.execute("SELECT * FROM knowledge_authority_revision").fetchall()
            original.backup(copied)
            assert before == copied.execute("SELECT * FROM knowledge_authority_revision").fetchall()
            assert before == original.execute("SELECT * FROM knowledge_authority_revision").fetchall()
            count = original.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]
            assert count == copied.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]
            receipt["databases"].append({"name": filename, "authority": before, "table": table, "rows": count})
    receipt["authority_exact_and_source_unchanged"] = True
    write(OUTPUT / (scale + "-knowledge-copy.json"), receipt)
    return target


def main():
    assert not OUTPUT.exists(), "keep all previous attempts"
    OUTPUT.mkdir()
    suite = {"output_complete": False, "data": "synthetic_only", "code_commit": COMMIT,
        "source_root": str(SOURCE), "expected_source_manifest": str(MANIFEST),
        "driver_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "started_at_utc": datetime.now(timezone.utc).isoformat(), "cutoff": "2026-11-22T00:00:00+08:00",
        "parallelism": "three scales concurrent, week then month within each; full pytest and actual browser may overlap on shared host",
        "runs": []}
    write(OUTPUT / "suite.json", suite)
    knowledge = {scale: public_copy(scale) for scale in FIXTURES}
    lock = threading.Lock()
    def run_scale(scale):
        for period in ("week", "month"):
            folder = OUTPUT / (scale + "-" + period)
            command = [sys.executable, str(SOURCE / "tools/product_repair_backend_benchmark.py"),
                "--synthetic", str(FIXTURES[scale]), "--shared-knowledge-root", str(knowledge[scale]),
                "--expected-commit", COMMIT, "--expected-source-manifest", str(MANIFEST),
                "--output", str(folder), "--cutoff", suite["cutoff"], "--period", period, "--warm", "30",
                "--cache-root", str(CACHE), "--concurrent-load", suite["parallelism"]]
            print(f"START {scale} {period}", flush=True)
            entry = {"scale": scale, "period": period, "output": str(folder.relative_to(ROOT)),
                "command": command, "status": "running"}
            with lock:
                suite["runs"].append(entry)
                write(OUTPUT / "suite.json", suite)
            environment = {**os.environ, "TMPDIR": str(CACHE), "SQLITE_TMPDIR": str(CACHE),
                "PYTHONPATH": os.pathsep.join((str(SOURCE / "src"), str(SOURCE)))}
            with (OUTPUT / (scale + "-" + period + "-controller.txt")).open("w") as log:
                process = subprocess.Popen(command, cwd=ROOT, env=environment, stdout=log, stderr=log)
                with lock:
                    entry["controller_pid"] = process.pid
                    write(OUTPUT / "suite.json", suite)
                code = process.wait()
            with lock:
                entry.update(exit_code=code, status="complete" if code == 0 else "failed")
                if code == 0:
                    receipt = json.loads((folder / "receipt.json").read_text())
                    assert receipt["complete"] and receipt["source_unchanged_across_all_phases"]
                write(OUTPUT / "suite.json", suite)
            print(f"END {scale} {period} {code}", flush=True)
            assert code == 0, "retain failed run before proceeding: " + scale + " " + period
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        futures = {executor.submit(run_scale, scale): scale for scale in FIXTURES}
        errors = []
        for future in concurrent.futures.as_completed(futures):
            try:
                future.result()
            except BaseException as error:
                errors.append({"scale": futures[future], "type": type(error).__name__, "message": str(error)})
        if errors:
            suite["errors"] = errors
            write(OUTPUT / "suite.json", suite)
            raise RuntimeError(errors)
    assert len(suite["runs"]) == 6 and all(r["exit_code"] == 0 for r in suite["runs"])
    suite.update(output_complete=True, finished_at_utc=datetime.now(timezone.utc).isoformat())
    write(OUTPUT / "suite.json", suite)
    print("ALL SIX BACKEND SCENARIOS COMPLETE", flush=True)


if __name__ == "__main__":
    main()
