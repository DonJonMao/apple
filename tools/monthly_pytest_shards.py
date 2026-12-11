"""Collect and verify the full suite in twelve isolated, file-preserving shards.

The full node inventory, actual start/finish node IDs, outcomes, exit codes and
source snapshots are retained. This tool never installs packages or deletes an
existing output directory. Run only after performance measurements finish.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import subprocess
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path


def now():
    return datetime.now(timezone.utc).isoformat()


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def snapshot(root):
    files = {}
    for folder in ("src", "tests", "tools"):
        for path in sorted((root / folder).rglob("*")):
            if not path.is_file() or any(part in {"__pycache__", ".pytest_cache"} for part in path.parts) or path.suffix == ".pyc":
                continue
            files[str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
    for name in ("app.py", "pyproject.toml", ".streamlit/config.toml",
                 "tools/monthly_pytest_shards.py", "tools/monthly_pytest_shard_plugin.py"):
        path = root / name
        if path.is_file():
            files[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    encoded = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    return {"at": now(), "sha256": hashlib.sha256(encoded).hexdigest(), "files": files}


def partition(nodeids, workers):
    """Greedy node-count balance; a test file always stays in one process."""
    groups = defaultdict(list)
    for nodeid in nodeids:
        groups[nodeid.split("::", 1)[0]].append(nodeid)
    shards = [{"index": index, "files": [], "nodeids": []} for index in range(workers)]
    for filename, members in sorted(groups.items(), key=lambda pair: (-len(pair[1]), pair[0])):
        selected = min(shards, key=lambda row: (len(row["nodeids"]), row["index"]))
        selected["files"].append(filename)
        selected["nodeids"].extend(members)
    return shards


def coverage(expected, receipts):
    actual = [node for receipt in receipts for node in receipt.get("executed_nodeids", [])]
    finished = [node for receipt in receipts for node in receipt.get("finished_nodeids", [])]
    counts = Counter(actual)
    collection = [node for receipt in receipts for node in receipt.get("collected_nodeids", [])]
    collection_counts = Counter(collection)
    return {"expected_count": len(expected), "executed_count": len(actual), "finished_count": len(finished),
            "missing_nodeids": sorted(set(expected) - counts.keys()),
            "unexpected_nodeids": sorted(counts.keys() - set(expected)),
            "duplicate_execution_nodeids": sorted(node for node, n in counts.items() if n != 1),
            "collection_missing_nodeids": sorted(set(expected) - collection_counts.keys()),
            "collection_unexpected_nodeids": sorted(collection_counts.keys() - set(expected)),
            "duplicate_collection_nodeids": sorted(node for node, n in collection_counts.items() if n != 1),
            "unfinished_nodeids": sorted((Counter(actual) - Counter(finished)).elements()),
            "duplicate_finish_nodeids": sorted(node for node, n in Counter(finished).items() if n != 1),
            "exact_identity_match": Counter(expected) == Counter(actual) == Counter(finished) == Counter(collection)}


def environment(root, folder):
    task_tmp = folder / "tmp"
    task_tmp.mkdir()
    env = {key: value for key, value in os.environ.items() if not key.startswith("HEALTHZIP_AI_")}
    env.update(TMPDIR=str(task_tmp), SQLITE_TMPDIR=str(task_tmp),
               HEALTHZIP_PYTEST_RECEIPT=str(folder / "nodes.json"),
               PYTHONPATH=os.pathsep.join((str(root / "src"), str(root), str(root / "tools"))))
    return env


def pytest_command(python, folder, root):
    return [str(python), "-m", "pytest", "-q", "-p", "tools.monthly_pytest_shard_plugin",
            "-o", "cache_dir=" + str(folder / "pytest-cache"),
            "--basetemp", str(folder / "pytest-base"), "--rootdir", str(root)]


def collect(root, output, python):
    folder = output / "collection"
    folder.mkdir()
    env = environment(root, folder)
    command = pytest_command(python, folder, root) + ["--collect-only"]
    started = now()
    with (folder / "pytest.log").open("w", encoding="utf-8") as log:
        result = subprocess.run(command, cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT, check=False)
    receipt = json.loads((folder / "nodes.json").read_text()) if (folder / "nodes.json").exists() else {}
    return {"command": command, "started_at": started, "finished_at": now(), "returncode": result.returncode,
            "receipt": receipt, "log": "collection/pytest.log"}


def source_status(root, output, before):
    after = snapshot(root)
    write(output / "source-after.json", after)
    changed = sorted(name for name in before["files"].keys() | after["files"].keys()
                     if before["files"].get(name) != after["files"].get(name))
    return {"code_unchanged": not changed, "changed_code_files": changed,
            "source_before_sha256": before["sha256"], "source_after_sha256": after["sha256"]}


def run(root, output, python, shards):
    processes = []
    try:
        for shard in shards:
            folder = output / f"worker-{shard['index']:02}"
            folder.mkdir()
            write(folder / "assigned.json", shard)
            env = environment(root, folder)
            command = pytest_command(python, folder, root) + ["--junitxml", str(folder / "junit.xml"), *shard["nodeids"]]
            log = (folder / "pytest.log").open("w", encoding="utf-8")
            process = subprocess.Popen(command, cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT)
            record = {"index": shard["index"], "pid": process.pid, "started_at": now(),
                      "assigned_nodes": len(shard["nodeids"]), "assigned_files": len(shard["files"]),
                      "finished_at": None, "returncode": None}
            processes.append((process, log, folder, record))
            write(output / "live-workers.json", [item[3] for item in processes])
        previous = 0.0
        while any(process.poll() is None for process, _, _, _ in processes):
            for process, _, _, record in processes:
                if process.poll() is not None and record["returncode"] is None:
                    record.update(returncode=process.returncode, finished_at=now())
            write(output / "live-workers.json", [item[3] for item in processes])
            if time.monotonic() - previous > 30:
                active = [record["index"] for process, _, _, record in processes if process.poll() is None]
                print(json.dumps({"at": now(), "active_workers": active}), flush=True)
                previous = time.monotonic()
            time.sleep(.25)
        results = []
        for process, log, folder, record in processes:
            log.close()
            record.update(returncode=process.wait(), finished_at=record["finished_at"] or now())
            path = folder / "nodes.json"
            record["receipt_present"] = path.is_file()
            record["receipt"] = json.loads(path.read_text()) if path.is_file() else {}
            record["log"] = str((folder / "pytest.log").relative_to(output))
            record["junit"] = str((folder / "junit.xml").relative_to(output))
            write(folder / "process.json", {key: value for key, value in record.items() if key != "receipt"})
            results.append(record)
        return results
    finally:
        for process, _, _, _ in processes:
            if process.poll() is None:
                process.send_signal(signal.SIGINT)
        for process, log, _, _ in processes:
            if process.poll() is None:
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    process.wait(timeout=10)
            log.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--collect-plan-only", action="store_true", help="Collect and freeze the assignment without executing tests")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("workers must be positive")
    root, output = args.root.resolve(), args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    python = root / ".venv/bin/python"
    if not python.is_file():
        raise FileNotFoundError("The repository's existing .venv Python is required")
    before = snapshot(root)
    write(output / "source-before.json", before)
    result = {"version": "monthly-pytest-shards-1", "started_at": now(), "finished_at": None,
              "root": str(root), "python": str(python), "requested_workers": args.workers,
              "host_load_before": os.getloadavg(), "model_environment_removed": True,
              "balancing": "greedy by collected-node count, whole files preserved", "all_passed": False}
    write(output / "summary.json", result)
    collected = collect(root, output, python)
    result["collection"] = {key: value for key, value in collected.items() if key != "receipt"}
    expected = collected["receipt"].get("collected_nodeids", [])
    write(output / "all-nodeids.json", expected)
    if collected["returncode"] != 0 or not expected or len(expected) != len(set(expected)):
        result.update(finished_at=now(), failure="global_collection_failed_empty_or_duplicate_nodeids",
                      **source_status(root, output, before))
        write(output / "summary.json", result)
        raise SystemExit(1)
    shards = [shard for shard in partition(expected, args.workers) if shard["nodeids"]]
    result["actual_workers"] = len(shards)
    write(output / "assignment.json", shards)
    if args.collect_plan_only:
        result.update(finished_at=now(), collected_nodes=len(expected), status="collection_plan_only_tests_not_executed",
                      **source_status(root, output, before))
        write(output / "summary.json", result)
        return
    try:
        results = run(root, output, python, shards)
    except BaseException as exc:
        result.update(finished_at=now(), failure=type(exc).__name__,
                      **source_status(root, output, before))
        write(output / "summary.json", result)
        raise
    receipts = [item["receipt"] for item in results]
    identity = coverage(expected, receipts)
    source = source_status(root, output, before)
    outcomes = Counter(value for receipt in receipts for value in receipt.get("node_outcomes", {}).values())
    phase_reports = [report for receipt in receipts for rows in receipt.get("reports", {}).values() for report in rows]
    collection_reports = collected["receipt"].get("collection_reports", [])
    collection_reports += [row for receipt in receipts for row in receipt.get("collection_reports", [])]
    ok = (identity["exact_identity_match"] and source["code_unchanged"] and all(item["returncode"] == 0 for item in results)
          and all(receipt.get("finished_at") and receipt.get("exitstatus") == 0 for receipt in receipts)
          and not outcomes.get("failed") and not outcomes.get("incomplete"))
    result.update(finished_at=now(), worker_results=[{key: value for key, value in item.items() if key != "receipt"} for item in results],
                  coverage=identity, outcome_counts=dict(outcomes), collection_reports=collection_reports,
                  xfailed_phase_reports=sum(bool(row.get("wasxfail")) and row["outcome"] == "skipped" for row in phase_reports),
                  xpassed_phase_reports=sum(bool(row.get("wasxfail")) and row["outcome"] == "passed" for row in phase_reports),
                  **source, host_load_after=os.getloadavg(),
                  verification_ok=ok, all_passed=ok and outcomes.get("passed", 0) == len(expected) and not collection_reports)
    write(output / "summary.json", result)
    print(json.dumps({key: result[key] for key in ("outcome_counts", "verification_ok", "all_passed", "code_unchanged")}))
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
