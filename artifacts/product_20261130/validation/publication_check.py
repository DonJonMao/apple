"""Check the staged synthetic delivery without changing product code or data."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUTPUT = Path(__file__).with_name("publication-scan-final.json")
CODE = "e884f1fc352cbda185859e44d4cff90c240c8e14"
BASELINE = "4937b230c48ffe24ac2cfaae92696a6d35e360be"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT).decode()


def read(path):
    return json.loads((ROOT / path).read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    assert git("branch", "--show-current").strip() == "feat/healthzip-product-redesign"
    assert not git("diff", CODE, "--", "src", "tests", "tools", "app.py", "pyproject.toml", ".streamlit")
    source = read("artifacts/product_20261130/validation/full-final-r5/source-manifest.json")
    assert len(source) == 566
    assert all(sha(ROOT / name) == expected for name, expected in source.items())
    initial = read("artifacts/product_20261130/initial-state.json")
    pdfs = {name: sha(ROOT / name) == expected for name, expected in initial["initial_untracked_file_sha256"].items()}
    assert len(pdfs) == 7 and all(pdfs.values())
    results = read("artifacts/product_20261130/validation/full-final-r5/results.json")
    assert results["counts"] == {"passed": 2655, "failure": 0, "error": 0, "skipped": 0}
    assert results["tests_discovered"] == results["tests_executed"] == 2655
    assert results["source_changes_during_run"] == []
    suite = read("artifacts/product_20261130/performance/backend-final-six/suite.json")
    dependencies = read("artifacts/product_20261130/performance/backend-final-six/raw-dependency-checks.json")
    backend = read("artifacts/product_20261130/performance/backend-final-six/final-results.json")
    assert suite["output_complete"] and dependencies["complete"] and backend["complete"]
    assert len(suite["runs"]) == len(dependencies["scenarios"]) == len(backend["runs"]) == 6
    assert all(c["exact_actual_export_reconstruction"] for c in dependencies["scenarios"])
    browser = read("artifacts/product_redesign_20261130/performance/final-navigation/browser-final-summary.json")
    browser_source = read("artifacts/product_redesign_20261130/performance/final-navigation/source-and-process-audit.json")
    assert browser["complete"] and len(browser["runs"]) == 6
    assert all(r["correctness_complete"] for r in browser["runs"])
    assert all(not r["commit_mismatches"] and r["resource_exit_code"] == 0 for r in browser_source["cases"])
    failed_browser = []
    failed_backend = []
    for row in browser["runs"]:
        for phase, values in row["phases"].items():
            for gate, value in values["budgets"].items():
                if value is False:
                    failed_browser.append([row["scale"], row["period"], phase, gate])
    for row in backend["runs"]:
        assert row["generation"]["warm_n"] == row["reading"]["warm_n"] == 30
        assert row["generation_explicit_versions"] == 31
        for gate, value in row["budgets"].items():
            if value is False:
                failed_backend.append([row["scale"], row["period"], gate])
    assert len(failed_browser) == 6 and len(failed_backend) == 4
    assert read("artifacts/session_copy_20261130/after-r6/browser.json")["completed"]
    assert read("artifacts/product_redesign_20261130/report-browser-r14/browser.json")["status"] == "passed"
    assert read("artifacts/product_redesign_20261130/report-pending-navigation-custom6-r1/receipt.json")["completed"]
    deliverables = {
        "session_copy": ["artifacts/session_copy_20261130/demo.html"],
        "fixed_week_and_month": [f"artifacts/product_20261130/reports/trajectory-final-r4/{p}-progressing.md" for p in ("week", "month")],
        "same_delta_different_trajectory": ["artifacts/product_20261130/reports/trajectory-final-r4/comparison.md"],
        "regression_speed_failed_targets_version": ["docs/product_refresh_delivery.md", "docs/product_backend_performance.md"],
    }
    index = {}
    for record in git("ls-files", "-s", "-z").split("\0"):
        if record:
            metadata, name = record.split("\t", 1)
            mode, blob, stage = metadata.split()
            assert stage == "0"
            index[name] = (mode, blob)
    assert git("rev-parse", "--show-object-format").strip() == "sha1"
    staged = [p for p in git("diff", "--cached", "--name-only", "-z").split("\0") if p]
    entries = []
    allowed = ("artifacts/product_20261130/", "artifacts/product_redesign_20261130/", "artifacts/session_copy_20261130/")
    docs = {"docs/product_refresh_delivery.md", "docs/product_period_report.md", "docs/product_backend_performance.md"}
    for name in staged:
        if (ROOT / name).resolve() == OUTPUT:
            continue
        assert name in docs or name.startswith(allowed), name
        path = ROOT / name
        assert not path.is_symlink() and path.is_file(), name
        assert path.suffix.lower() not in {".db", ".sqlite", ".sqlite3", ".pdf", ".zip", ".pyc"}, name
        data = path.read_bytes()
        assert not data.startswith((b"SQLite format 3", b"%PDF-", b"PK\x03\x04")), name
        assert len(data) < 95 * 1024 * 1024, name
        assert index[name][0] in {"100644", "100755"}, name
        assert hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() == index[name][1], name
        entries.append({"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    for paths in deliverables.values():
        assert all(name in index and (ROOT / name).is_file() for name in paths)
    links = []
    for name in sorted(docs):
        path = ROOT / name
        for target in re.findall(r"\]\(([^)]+)\)", path.read_text()):
            if target.startswith(("http:", "https:", "#", "mailto:")):
                continue
            dest = (path.parent / target.split("#")[0]).resolve()
            if dest == OUTPUT:
                continue  # This receipt is staged immediately after this successful run.
            relative = str(dest.relative_to(ROOT))
            assert dest.exists() and relative in index, (name, target)
            links.append({"document": name, "target": relative})
    pid = 431790
    stat = Path(f"/proc/{pid}/stat").read_text()
    ticks = int(stat[stat.rfind(")") + 2:].split()[19])
    assert ticks == 4619083737
    command = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode()
    listeners = subprocess.check_output(["ss", "-ltnp"]).decode()
    assert any(":8501" in line and f"pid={pid}," in line for line in listeners.splitlines())
    assert "8501" in command and "fileWatcherType none" in command
    archives = read("artifacts/product_20261130/publication-archives.json")
    assert len(archives["files"]) == 12
    for item in archives["files"]:
        assert item["lossless_verified"] and item["archive_path"] in index
        assert item["original_path"] not in index
        assert sha(ROOT / item["original_path"]) == item["sha256_uncompressed"]
        assert sha(ROOT / item["archive_path"]) == item["sha256_archive"]
    receipt = {
        "complete": True,
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "baseline_commit": BASELINE,
        "tested_code_commit": CODE,
        "pre_delivery_head": git("rev-parse", "HEAD").strip(),
        "source_files": len(source), "source_exact": True,
        "regression": results["counts"],
        "deliverables": deliverables,
        "linked_staged_targets": links,
        "backend_complete_scenarios": 6,
        "backend_failed_speed_gates": failed_backend,
        "browser_complete_scenarios": 6,
        "browser_failed_speed_gates": failed_browser,
        "initial_pdf_sha256_preserved": pdfs,
        "live_8501": {"pid": pid, "start_ticks": ticks, "same_pre_task_process": True, "restarted": False, "exact_loaded_source_bytes_verified": False},
        "publication": {"data": "synthetic_only; public source metadata; no private database, literature fulltext or audit export", "lossless_large_json_archives": 12, "staged_files": len(entries), "staged_bytes": sum(e["bytes"] for e in entries), "files": entries, "self_receipt_excluded_from_file_hash_list": True, "historical_log_whitespace_preserved": True},
        "not_validated": ["physical iPhone/Safari/soft keyboard", "ordinary personal hardware performance", "independent expert review", "human validity", "personal prediction error or prescription"],
        "deployment_performed": False,
        "push_policy": "normal fast-forward only; remote commit verified after delivery commit",
    }
    OUTPUT.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"complete": True, "staged_files": len(entries), "source_files": len(source), "backend_failed_speed_gates": len(failed_backend), "browser_failed_speed_gates": len(failed_browser)}))


if __name__ == "__main__":
    main()
