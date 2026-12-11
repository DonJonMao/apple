"""Complete backend calls with compact, individually verified sample evidence.

Each phase has a fresh process. Every generation is saved and checked, but only
the first complete ordinary-reading response is retained as a separate artifact.
No sample retains another reading_view. Audit bundles stay in the home cache.
"""
from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import os
import platform
import resource
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from followup_report_benchmark import (  # noqa: E402
    RAW_TABLES,
    SYNTHETIC,
    percentiles,
    raw_identity,
    shared_knowledge,
    write,
)
from repair_measure_run import processes  # noqa: E402

SMOKE_FIXTURE = "synthetic-product-repair-backend-smoke-20261130"
ENCODING = "stdlib json.dumps(ensure_ascii=False), UTF-8; outside service timers"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, ensure_ascii=False).encode()


def file_signature(path):
    result = {}
    for source in (path, Path(str(path) + "-wal")):
        if source.exists():
            digest = hashlib.sha256()
            with source.open("rb") as stream:
                for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
                    digest.update(block)
            result[source.name] = {"bytes": source.stat().st_size, "sha256": digest.hexdigest()}
    return result


def manifest():
    paths = {ROOT / name for name in ("app.py", "pyproject.toml", "uv.lock", ".streamlit/config.toml")}
    for folder in ("src", "tools", "tests"):
        paths.update(p for p in (ROOT / folder).rglob("*") if p.is_file()
                     and "__pycache__" not in p.parts and p.suffix != ".pyc")
    return {str(p.relative_to(ROOT)): sha(p.read_bytes()) for p in sorted(paths)}


def source_guard(expected=None):
    actual = manifest()
    if expected:
        frozen = json.loads(expected.read_text())
        assert all((ROOT / name).is_file() and sha((ROOT / name).read_bytes()) == value
                   for name, value in frozen.items()), "final frozen source manifest differs"
    return actual


def fixture_identity(path, smoke=False):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        rows = connection.execute("SELECT file_sha256 FROM import_batch").fetchall()
    allowed = SYNTHETIC | ({SMOKE_FIXTURE} if smoke else set())
    assert len(rows) == 1 and rows[0][0] in allowed, "only identified synthetic fixtures are allowed"
    return rows[0][0]


def verify_reading(repo, report, *, expected_id=None):
    """Check actual frozen SQL bytes and every field of the returned reading."""
    identity = report["report_id"]
    assert expected_id is None or identity == expected_id
    saved = repo.one("SELECT payload_json,markdown FROM joint_period_report WHERE report_id=?", (identity,))
    assert saved and saved[1] and saved[1] == report["markdown"]
    payload = json.loads(saved[0])
    stored = repo.one("SELECT payload_json FROM report_content_object WHERE object_id=? AND user_id='local'",
                      (payload["reading_ref"],))
    assert stored, "actual frozen reading object must exist"
    reading = json.loads(stored[0])
    metadata = {key: value for key, value in payload.items()
                if key not in {"storage_format", "content_ref", "reading_ref", "content_decoder"}
                and not (key == "observation_index" and isinstance(value, dict) and not value.get("entries"))}
    assert report == {**reading, **metadata, "markdown": saved[1]}, "returned reading must exactly match frozen SQL content and metadata"
    assert "current" not in report, "ordinary reading must not return full analysis"
    view = report["reading_view"]
    assert view["global_metric_count"] == 77
    response_bytes, view_bytes = encode(report), encode(view)
    facts = {"report_id": identity, "content_ref": payload["content_ref"], "reading_ref": payload["reading_ref"],
        "storage_format": payload["storage_format"], "manifest_utf8_bytes": len(saved[0].encode()),
        "manifest_sha256": sha(saved[0].encode()), "markdown_utf8_bytes": len(saved[1].encode()),
        "markdown_sha256": sha(saved[1].encode()), "reading_response_utf8_bytes": len(response_bytes),
        "reading_response_sha256": sha(response_bytes), "reading_view_utf8_bytes": len(view_bytes),
        "reading_view_sha256": sha(view_bytes), "frozen_reading_object_utf8_bytes": len(stored[0].encode()),
        "frozen_reading_object_sha256": sha(stored[0].encode()), "global_metric_count": 77,
        "all_frozen_reading_fields_exact": True, "all_response_metadata_and_keys_exact": True,
        "current_full_analysis_returned": False,
        "reading_view_version": view.get("version")}
    return facts, response_bytes


def verify_dependencies(repo, frozen):
    from healthzip.analytics.body_metrics import _rows
    from healthzip.science.body_catalog import METRIC_CATALOG
    from healthzip.science.contracts import canonical_hash, instant
    from healthzip.training.service import TrainingService

    multi = frozen["multi_period"]
    bounds = multi["window"]
    service = TrainingService(repo, initialize=False)
    events = service.events_as_of(cutoff_time=bounds["cutoff_time"], window_start=bounds["start"],
                                 window_end=bounds["end"], _replay_only=True)
    training = service.history_as_of(cutoff_time=bounds["cutoff_time"], include_incomplete=True, _events=events)
    assert multi["raw_training_records"] == training
    body = []
    for table in ("health_sample", "body_measurement"):
        body.extend(_rows(repo, table, tuple(METRIC_CATALOG), instant(bounds["start"]) - timedelta(days=2),
                          instant(bounds["end"]), bounds["cutoff_time"], bounds.get("source_filter") or ()))
    assert multi["raw_body_records"] == body
    completed = {r["set_uuid"] for r in training if r.get("completion_state") == "completed"
                 and not r.get("conflicted") and r.get("reps") is not None and r.get("load_value") is not None
                 and instant(bounds["start"]) <= instant(r["ended_at"]) < instant(bounds["end"])}
    grouped = {ref for series in multi["strength"] for point in series["points"] for ref in point["record_refs"]}
    assert grouped == completed
    assert len(frozen["current"]["metrics"]) == 77
    return {"complete": True, "global_metric_count": 77, "exact_frozen_training_vs_asof": True,
        "raw_training_records": len(training), "exact_frozen_body_vs_asof": True, "raw_body_records": len(body),
        "every_completed_repetition_record_in_strength_series": True, "strength_point_refs": len(grouped),
        "source_refs_sha256": canonical_hash(sorted(grouped)), "multi_period_fact_id": multi["fact_id"]}


def generation(args, repo, result, measure, persist):
    from healthzip.workflows.period_report import create_report

    initial = repo.one("SELECT count(*) FROM joint_period_report")[0] if repo.one(
        "SELECT 1 FROM sqlite_master WHERE name='joint_period_report'") else 0
    ids, content_refs, reading_refs = [], set(), set()
    hashes = set()
    fields = {"cutoff_time": args.cutoff, "timezone": "Asia/Shanghai", "selection_context": {}}
    for i in range(args.warm + 1):
        report, sample = measure("cold" if i == 0 else f"warm-{i:02}", lambda progress: create_report(
            repo, fields, period=args.period, knowledge_root=args.knowledge_root, progress=progress), stages=i == 0)
        assert report["cutoff_time"] == args.cutoff and report["report_id"] not in ids
        facts, response = verify_reading(repo, report)
        sample.update(facts)
        ids.append(report["report_id"])
        content_refs.add(facts["content_ref"])
        reading_refs.add(facts["reading_ref"])
        hashes.add(facts["reading_view_sha256"])
        if i == 0:
            (args.output / "first-reading-response.json").write_bytes(response)
            result["first_complete_reading_response"] = {"path": "first-reading-response.json",
                "sha256": sha(response), "bytes": len(response), "report_id": report["report_id"]}
        del response, report
        persist()
    assert repo.one("SELECT count(*) FROM joint_period_report")[0] - initial == len(ids)
    assert len(content_refs) == len(reading_refs) == len(hashes) == 1
    result.update(new_explicit_report_ids=ids, explicit_report_versions=len(ids), immutable_content_refs=1,
                  immutable_reading_refs=1, all_actual_outputs_verified=True)
    result["warm"] = percentiles(result["samples"][1:])
    result["budgets"] = {"cold_le_15s": result["samples"][0]["seconds"] <= 15,
        "warm_30_p95_le_3s": args.warm == 30 and result["warm"]["p95_s"] <= 3}


def reading(args, repo, result, measure, persist):
    from healthzip.workflows.period_report import load_report
    from healthzip.workflows.report_objects import read_question

    generated = json.loads((args.output / "generation.json").read_text())
    assert generated["complete"]
    identity = generated["new_explicit_report_ids"][-1]
    expected = generated["samples"][-1]
    result["report_id"] = identity
    queries = []
    for i in range(args.warm + 1):
        queries.clear()
        repo.conn.set_trace_callback(queries.append)
        report, sample = measure("cold" if i == 0 else f"warm-{i:02}", lambda _: load_report(repo, identity, include_details=False))
        repo.conn.set_trace_callback(None)
        timed_queries = list(queries)
        facts, response = verify_reading(repo, report, expected_id=identity)
        for key in ("reading_response_sha256", "manifest_sha256", "content_ref", "reading_ref",
                    "frozen_reading_object_sha256", "reading_view_sha256", "markdown_sha256"):
            assert facts[key] == expected[key], "frozen reading changed between generation and read: " + key
        sample.update(facts, query_count=len(timed_queries),
            full_analysis_read=any("FROM analysis_run" in q or "FROM workflow_run" in q for q in timed_queries))
        assert not sample["full_analysis_read"]
        if i == 0:
            result["cold_queries"] = timed_queries
        del response
        if i != args.warm:
            del report
        persist()
    result["warm"] = percentiles(result["samples"][1:])
    result["budgets"] = {"cold_le_3s": result["samples"][0]["seconds"] <= 3,
        "warm_30_p95_le_1s": args.warm == 30 and result["warm"]["p95_s"] <= 1}
    question = next(q for q in report["questions"] if q["id"] == "W6")
    queries.clear()
    repo.conn.set_trace_callback(queries.append)
    detail, sample = measure("one-question-W6", lambda _: read_question(repo, question))
    repo.conn.set_trace_callback(None)
    assert detail["id"] == "W6"
    assert not any("FROM analysis_run" in q or "FROM workflow_run" in q for q in queries)
    sample.update(question_id="W6", fact_id=detail.get("fact_id"), queries=list(queries))


def audit(args, repo, result, measure, persist):
    from healthzip.workflows.period_report import load_report
    from healthzip.workflows.report_objects import (
        audit_bundle,
        reconstruct_report,
        reconstruct_workflow,
    )
    from healthzip.workflows.storage import load_run

    generated = json.loads((args.output / "generation.json").read_text())
    identity = generated["new_explicit_report_ids"][-1]
    result["report_id"] = identity
    export_path = args.database.parent / "audit.json"
    def export(progress):
        progress("assemble_frozen_objects")
        bundle = audit_bundle(repo, identity)
        progress("serialize_and_write")
        export_path.write_bytes(encode(bundle))
        return bundle
    bundle, sample = measure("export", export, stages=True)
    sample.update(export_bytes=export_path.stat().st_size,
                  object_counts={k: len(bundle[k]) for k in ("content_objects", "workflow_runs", "analysis_objects")})
    unique = {}
    for label, table, column, field, ids in (
        ("content", "report_content_object", "payload_json", "object_id", list(bundle["content_objects"])),
        ("workflow", "workflow_run", "result_json", "run_id", list(bundle["workflow_runs"])),
        ("analysis", "analysis_run", "result_json", "run_id", list(bundle["analysis_objects"])),
    ):
        unique[label] = repo.one(f"SELECT COALESCE(SUM(length(CAST({column} AS BLOB))),0) FROM {table} "
                                f"WHERE {field} IN (SELECT value FROM json_each(?))", (json.dumps(ids),))[0]
    result["referenced_unique_bytes"] = {**unique, "total": sum(unique.values())}
    del bundle
    def offline(_):
        with export_path.open() as exported:
            return reconstruct_report(json.load(exported))
    restored, _ = measure("offline_reconstruction", offline)
    frozen = load_report(repo, identity, include_details=True)
    assert restored == frozen
    result["offline_reconstruction_exact"] = True
    del restored
    def workflows(_):
        with export_path.open() as exported:
            payload = json.load(exported)
        expected_ids = set(frozen.get("workflow_run_ids", [])) | set(frozen.get("historical_run_ids", []))
        assert set(payload["workflow_runs"]) == expected_ids
        for run_id in sorted(expected_ids):
            assert reconstruct_workflow(payload, run_id) == load_run(repo, run_id)
        return sorted(expected_ids)
    verified, _ = measure("offline_workflow_verification", workflows)
    result["offline_workflow_reconstruction_exact"] = True
    result["offline_workflow_verification"] = {"count": len(verified), "run_ids": verified,
        "scope": "independent actual exported-file reread and reconstruction of all current/historical workflows"}
    current = frozen["current"]
    assert len(current["metrics"]) == 77
    actual = {ref for task in current["strength_tasks"] for ref in task.get("source_record_ids", [])}
    source_rows = repo.rows("SELECT set_uuid,condition_key FROM strength_set WHERE completion_state IN ('completed','aborted','in_progress') "
        "AND deleted_at IS NULL AND julianday(COALESCE(ended_at,started_at))>=julianday(?) "
        "AND julianday(COALESCE(ended_at,started_at))<julianday(?) AND julianday(COALESCE(ended_at,started_at))<=julianday(?) "
        "AND julianday(available_at)<=julianday(?)", (current["window_start"], current["window_end"], current["cutoff_time"], current["cutoff_time"]))
    expected = {"strength_set:" + row[0] for row in source_rows}
    assert actual == expected
    unknown = {"strength_set:" + row[0] for row in source_rows if row[1] is None}
    tasks = [t for t in current["strength_tasks"] if unknown.intersection(t.get("source_record_ids", []))]
    for task in tasks:
        assert task.get("condition_key") is None and not task.get("protocol_complete")
        assert task["source_record_ids"] == ["strength_set:" + task["unknown_condition_record_id"]]
    assert len(tasks) == len(unknown)
    if result["synthetic_fixture"] in {"synthetic-100000", "synthetic-1000000"}:
        assert len(actual) == 10000
    result["integrity"] = {"global_metrics": 77, "task_count": len(current["strength_tasks"]),
        "all_period_source_groups_preserved": len(actual), "unknown_condition_records_kept_separate": len(unknown),
        "source_group_ids_sha256": sha("\n".join(sorted(actual)).encode())}
    result["raw_dependencies"] = verify_dependencies(repo, frozen)
    if result["synthetic_fixture"] in {"synthetic-100000", "synthetic-1000000"}:
        assert result["raw_dependencies"]["strength_point_refs"] == 10000
    write(args.output / "raw-dependencies.json", result["raw_dependencies"])
    result["audit_path"] = str(export_path)
    result["audit_file_signature"] = file_signature(export_path)
    result["audit_contains_public_fulltext_kept_in_cache_not_git"] = True
    persist()


def worker(args):
    from healthzip.analytics.cache import clear
    from healthzip.db.repository import Repository
    from healthzip.workflows.period_report import create_report, load_report

    assert args.database.resolve().is_relative_to(args.cache_root.resolve())
    for function in (Repository, create_report, load_report):
        assert Path(inspect.getfile(function)).resolve().is_relative_to((ROOT / "src").resolve()), "worker imported outside frozen source root"
    assert Path(inspect.getfile(raw_identity)).resolve().is_relative_to((ROOT / "tools").resolve())
    before = source_guard(args.expected_source_manifest)
    result = {"complete": False, "phase": args.worker_phase, "synthetic_fixture": fixture_identity(args.database, args.smoke),
        "source_manifest": args.worker_phase + "-source.json", "source_root": str(ROOT), "expected_commit": args.expected_commit,
        "samples": [], "cutoff": args.cutoff, "period": args.period, "timezone": "Asia/Shanghai", "os_cache": "retained",
        "initial_host_load": os.getloadavg(), "concurrent_load": args.concurrent_load, "smoke_only": args.smoke,
        "hash_encoding": ENCODING, "full_reading_responses_retained": "only generation first response, no per-sample view copies",
        "cold_definition": "fresh worker after imports, Repository init and cache clear; full service call; excludes OS-cache clearing",
        "interface": "backend service; browser transfer, render and click latency measured separately"}
    path = args.output / (args.worker_phase + ".json")
    write(args.output / result["source_manifest"], before)
    def persist():
        write(path, result)
    def measure(label, function, *, stages=False):
        boundaries = []
        started = time.perf_counter()
        def progress(stage):
            boundaries.append({"stage": stage, "elapsed_s": time.perf_counter() - started})
            if stages:
                result["active"] = {"label": label, "stages": boundaries}
                persist()
                print(label, boundaries[-1], flush=True)
        value = function(progress)
        sample = {"label": label, "seconds": time.perf_counter() - started,
                  "process_peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}
        if stages:
            sample["stages"] = boundaries
        result["samples"].append(sample)
        result.pop("active", None)
        print(label, sample["seconds"], flush=True)
        return value, sample
    persist()
    try:
        clear()
        with closing(Repository(args.database)) as repo:
            {"generation": generation, "read": reading, "audit": audit}[args.worker_phase](args, repo, result, measure, persist)
        result["source_changed"] = before != source_guard(args.expected_source_manifest)
        assert not result["source_changed"], "product source changed during performance run"
        result["complete"] = True
    except BaseException as error:
        result["source_changed"] = before != manifest()
        result["error"] = {"type": type(error).__name__, "message": str(error)}
        raise
    finally:
        result["final_host_load"] = os.getloadavg()
        persist()


def controller(args):
    assert not args.output.exists(), "preserve every previous attempt"
    args.output.mkdir(parents=True)
    write(args.output / "receipt.json", {"complete": False, "data": "unopened_synthetic_candidate",
        "smoke_only": args.smoke, "source": str(args.synthetic), "source_root": str(ROOT),
        "expected_commit": args.expected_commit, "phase": "preparing_isolated_fixture",
        "started_at_utc": datetime.now(timezone.utc).isoformat()})
    fixture = fixture_identity(args.synthetic, args.smoke)
    before_source = source_guard(args.expected_source_manifest)
    write(args.output / "source-manifest.json", before_source)
    workspace = Path(tempfile.mkdtemp(prefix="backend-" + args.period + "-", dir=args.cache_root))
    database = workspace / "synthetic.sqlite3"
    original_files = file_signature(args.synthetic)
    with closing(sqlite3.connect(args.synthetic.resolve().as_uri() + "?mode=ro", uri=True)) as source, closing(sqlite3.connect(database)) as target:
        source.backup(target)
    with closing(sqlite3.connect(database)) as conn:
        raw_before = raw_identity(conn)
    assert set(raw_before) == set(RAW_TABLES)
    knowledge = args.shared_knowledge_root.resolve()
    authority = shared_knowledge(knowledge, prepare=True)
    result = {"complete": False, "data": "synthetic_only", "smoke_only": args.smoke, "fixture": fixture,
        "source": str(args.synthetic), "source_root": str(ROOT), "expected_commit": args.expected_commit,
        "workspace": str(workspace), "before_raw_tables": raw_before, "phases": [], "warm_samples_requested": args.warm,
        "original_files_before": original_files, "shared_knowledge_root": str(knowledge), "shared_knowledge_authority_before": authority,
        "platform": platform.platform(), "cpu_count": os.cpu_count(), "memory": Path("/proc/meminfo").read_text().splitlines()[0],
        "concurrent_load": args.concurrent_load, "os_cache_cleared": False, "physical_device": "shared host",
        "remote_model": "not configured", "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "expected_source_manifest": str(args.expected_source_manifest) if args.expected_source_manifest else None}
    write(args.output / "receipt.json", result)
    for phase in ("generation", "read", "audit"):
        command = [sys.executable, str(Path(__file__).resolve()), "--worker-phase", phase, "--database", str(database),
            "--knowledge-root", str(knowledge), "--output", str(args.output.resolve()), "--cutoff", args.cutoff,
            "--period", args.period, "--warm", str(args.warm), "--cache-root", str(args.cache_root),
            "--concurrent-load", args.concurrent_load]
        if args.smoke:
            command.append("--smoke")
        if args.expected_commit:
            command.extend(["--expected-commit", args.expected_commit])
        if args.expected_source_manifest:
            command.extend(["--expected-source-manifest", str(args.expected_source_manifest.resolve())])
        started, resources = time.perf_counter(), []
        with (args.output / (phase + "-command.txt")).open("w") as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                env={**os.environ, "PYTHONPATH": os.pathsep.join(str(ROOT / p) for p in ("src", "tools", "."))})
            while process.poll() is None:
                rows = list(processes(process.pid).values())
                resources.append({"seconds": time.perf_counter() - started, "rss_kib": sum(r["rss_kib"] for r in rows),
                    "cpu_seconds": sum(r["cpu_seconds"] for r in rows), "process_count": len(rows), "host_load": os.getloadavg()})
                time.sleep(.1)
        record = {"phase": phase, "command": command, "exit_code": process.returncode,
            "wall_seconds": time.perf_counter() - started,
            "peak_tree_rss_kib": max((r["rss_kib"] for r in resources), default=0), "samples": resources}
        write(args.output / (phase + "-resources.json"), record)
        result["phases"].append({k: v for k, v in record.items() if k != "samples"})
        result["shared_knowledge_authority_after"] = shared_knowledge(knowledge)
        result["shared_knowledge_authority_unchanged"] = authority == result["shared_knowledge_authority_after"]
        write(args.output / "receipt.json", result)
        assert process.returncode == 0, phase + " failed; original receipt and logs retained"
        assert result["shared_knowledge_authority_unchanged"]
        assert source_guard(args.expected_source_manifest) == before_source
    with closing(sqlite3.connect(database)) as conn:
        result["after_raw_tables"] = raw_identity(conn)
    assert result["after_raw_tables"] == raw_before
    result["original_files_after"] = file_signature(args.synthetic)
    assert result["original_files_after"] == original_files
    assert before_source == source_guard(args.expected_source_manifest)
    result.update(complete=True, raw_source_tables_unchanged=True, original_fixture_files_unchanged=True,
                  source_unchanged_across_all_phases=True, finished_at_utc=datetime.now(timezone.utc).isoformat())
    write(args.output / "receipt.json", result)
    print(json.dumps({"complete": True, "fixture": fixture, "period": args.period, "output": str(args.output), "smoke_only": args.smoke}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic", type=Path)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--knowledge-root", type=Path)
    parser.add_argument("--shared-knowledge-root", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cutoff", default="2026-11-22T00:00:00+08:00")
    parser.add_argument("--period", choices=("week", "month"), default="week")
    parser.add_argument("--warm", type=int, default=30)
    parser.add_argument("--concurrent-load", required=True)
    parser.add_argument("--worker-phase", choices=("generation", "read", "audit"))
    parser.add_argument("--expected-commit")
    parser.add_argument("--expected-source-manifest", type=Path)
    parser.add_argument("--cache-root", type=Path, default=Path.home() / ".cache/healthzip-product-repair-20261130")
    parser.add_argument("--smoke", action="store_true", help="explicit non-acceptance trial; permits fewer than30 warm samples")
    args = parser.parse_args()
    if args.warm < 1 or (not args.smoke and (args.warm != 30 or not args.expected_commit or not args.expected_source_manifest)):
        parser.error("formal run requires warm30 plus final commit and source manifest; use --smoke only for trial")
    args.cache_root.mkdir(parents=True, exist_ok=True)
    os.environ["TMPDIR"] = os.environ["SQLITE_TMPDIR"] = str(args.cache_root.resolve())
    tempfile.tempdir = None
    if args.worker_phase:
        assert args.database and args.knowledge_root
        worker(args)
    else:
        assert args.synthetic and args.shared_knowledge_root
        assert args.shared_knowledge_root.resolve().is_relative_to(args.cache_root.resolve())
        try:
            controller(args)
        except BaseException as error:
            receipt = args.output / "receipt.json"
            if receipt.exists():
                result = json.loads(receipt.read_text())
                result.update(complete=False, controller_error={"type": type(error).__name__, "message": str(error)})
                write(receipt, result)
            raise


if __name__ == "__main__":
    main()
