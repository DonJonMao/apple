"""Continue backend evidence after an unrelated report-UI source guard failure.

The original failure is retained. Every other recorded file must be exact,
all 31 actual report outputs are checked, and missing read/audit phases run
against the final source. This never treats the failed full-source gate as green.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tools"))

from followup_report_benchmark import manifest, percentiles, raw_identity, shared_knowledge
from repair_measure_run import processes


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    assert not args.output.exists(), "preserve previous evidence"
    original = json.loads((args.scenario / "receipt.json").read_text())
    before = json.loads((args.scenario / "source-manifest.json").read_text())
    current = manifest()
    changes = [{"path": name, "before_sha256": before[name], "final_sha256": current[name]}
               for name in before if before[name] != current[name]]
    allowed_ui = {"src/healthzip/ui/review_page.py", "src/healthzip/ui/navigation.py"}
    assert changes and {row["path"] for row in changes}.issubset(allowed_ui)
    assert set(before) == set(current)
    assert original["phases"] == [original["phases"][0]]
    assert original["phases"][0]["phase"] == "generation" and original["phases"][0]["exit_code"] == 1
    log = (args.scenario / "generation-command.txt").read_text()
    assert "product source changed during performance run" in log
    generation = json.loads((args.scenario / "generation.json").read_text())
    samples = generation["samples"]
    assert [row["label"] for row in samples] == ["cold", *[f"warm-{n:02}" for n in range(1, 31)]]
    ids = [row["report_id"] for row in samples]
    assert len(set(ids)) == 31
    database = Path(original["workspace"]) / "synthetic.sqlite3"
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as conn:
        for row in samples:
            saved = conn.execute("SELECT payload_json,markdown FROM joint_period_report WHERE report_id=?",
                                 (row["report_id"],)).fetchone()
            payload = json.loads(saved[0])
            assert payload["content_ref"] == row["content_ref"]
            assert payload["reading_ref"] == row["reading_ref"]
            assert len(saved[1].encode()) == row["markdown_utf8_bytes"]
            assert saved[1] and payload["report_id"] == row["report_id"]
        assert len({row["content_ref"] for row in samples}) == 1
        assert raw_identity(conn) == original["before_raw_tables"]
        copied_count = conn.execute("SELECT COUNT(*) FROM joint_period_report").fetchone()[0]
    with closing(sqlite3.connect(Path(original["source"]).resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        exists = conn.execute("SELECT 1 FROM sqlite_master WHERE name='joint_period_report'").fetchone()
        original_count = conn.execute("SELECT COUNT(*) FROM joint_period_report").fetchone()[0] if exists else 0
    assert copied_count - original_count == 31
    knowledge = Path(original["shared_knowledge_root"])
    assert shared_knowledge(knowledge) == original["shared_knowledge_authority_before"]
    args.output.mkdir(parents=True)
    write(args.output / "source-manifest.json", current)
    generation_evidence = {"original_output": str(args.scenario / "generation.json"),
        "original_process_exit_code": 1, "original_full_source_gate": "failed_and_retained",
        "scoped_backend_dependency_gate": "passed", "changed_files": changes,
        "all_other_recorded_files_exact": True, "complete_output_independently_verified": True,
        "new_explicit_report_ids": ids, "immutable_content_refs": 1,
        "cold_count": 1, "warm": percentiles(samples[1:]),
        "cold_seconds": samples[0]["seconds"],
        "cold_stages": samples[0]["stages"],
        "method": "warm calls reuse immutable content but freeze 30 distinct report versions",
        "scope": "backend computations, Markdown, freezing and readers; new UI interaction has independent browser evidence"}
    generation_evidence["resume_driver"] = {"path": str(Path(__file__).resolve()), "sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), "allowed_UI_changes": sorted(allowed_ui), "original_helper_sha256": hashlib.sha256((Path(__file__).resolve().parents[4] / "tools/product_backend_resume.py").read_bytes()).hexdigest()}
    write(args.output / "generation-equivalence.json", generation_evidence)
    receipt = {"complete": False, "fixture": original["fixture"], "workspace": original["workspace"],
        "source": original["source"], "original_scenario": str(args.scenario),
        "generation": generation_evidence, "phases": [], "shared_knowledge_root": str(knowledge),
        "backend_dependency_files_exact": True, "raw_source_tables_unchanged": True,
        "full_source_unchanged_across_all_phases": False, "original_source_gate_failure_retained": True}
    write(args.output / "receipt.json", receipt)
    benchmark = Path(__file__).resolve().parents[4] / "tools/followup_report_benchmark.py"
    for phase in ("read", "audit"):
        command = [sys.executable, str(benchmark), "--worker-phase", phase,
            "--database", str(database), "--knowledge-root", str(knowledge),
            "--output", str(args.output.resolve()), "--cutoff", generation["cutoff"],
            "--period", generation["period"], "--warm", "30", "--concurrent-load",
            "isolated final pytest/browser acceptance may overlap on shared host"]
        started, resources = time.perf_counter(), []
        with (args.output / f"{phase}-command.txt").open("w") as stream:
            process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT, env=os.environ)
            while process.poll() is None:
                rows = list(processes(process.pid).values())
                resources.append({"seconds": time.perf_counter() - started,
                    "rss_kib": sum(row["rss_kib"] for row in rows),
                    "cpu_seconds": sum(row["cpu_seconds"] for row in rows), "host_load": os.getloadavg()})
                time.sleep(.1)
        result = {"phase": phase, "exit_code": process.returncode,
            "wall_seconds": time.perf_counter() - started,
            "peak_tree_rss_kib": max((row["rss_kib"] for row in resources), default=0), "samples": resources}
        write(args.output / f"{phase}-resources.json", result)
        receipt["phases"].append({k: v for k, v in result.items() if k != "samples"})
        write(args.output / "receipt.json", receipt)
        assert process.returncode == 0
        print("completed final-source", phase, flush=True)
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as conn:
        assert raw_identity(conn) == original["before_raw_tables"]
    assert shared_knowledge(knowledge) == original["shared_knowledge_authority_before"]
    assert manifest() == current
    receipt.update(complete=True, source_unchanged_during_continuation=True,
        source_manifest_sha256=hashlib.sha256(json.dumps(current, sort_keys=True).encode()).hexdigest())
    write(args.output / "receipt.json", receipt)


if __name__ == "__main__":
    main()
