"""Compare baseline and repaired reports using the same synthetic raw database."""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import audit_bundle, read_multi_period, reconstruct_report
from tests.integration.test_multi_period_boundaries import revision
from tests.product_repair_body_fixture import CUTOFF, SOURCE


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", default="r1")
    args = parser.parse_args()
    out = Path(__file__).parent
    before = json.loads((out / "before.json").read_text())
    cache = Path(before["database"]).parent
    target = cache / ("after-" + args.run_id + ".sqlite3")
    assert not target.exists()
    with closing(sqlite3.connect(Path(before["database"]).as_uri() + "?mode=ro", uri=True)) as original, closing(sqlite3.connect(target)) as copied:
        original.backup(copied)
    receipt = {"data": "synthetic_only", "same_raw_database_via_sqlite_backup": True,
        "database": str(target), "cutoff": CUTOFF, "reports": {}, "old_frozen_reports_exact": []}
    with closing(Repository(target)) as repo:
        initial_rows = [tuple(r) for r in repo.conn.execute("SELECT * FROM source_revision ORDER BY revision_id")]
        for period in ["week", "month"]:
            old = before["reports"][period]
            frozen = load_report(repo, old["report_id"])
            assert hashlib.sha256(frozen["markdown"].encode()).hexdigest() == old["markdown_sha256"]
            assert frozen["markdown"] == (out / ("before-" + period + ".md")).read_text()
            receipt["old_frozen_reports_exact"].append(old["report_id"])
            report = create_report(repo, {"cutoff_time": CUTOFF, "timezone": "Asia/Shanghai"},
                period=period, knowledge_root=cache.parent / "public-knowledge")
            body = read_multi_period(repo, report)["body"]
            respiration = [s for s in body if s["metric"] == "respiratory_rate_bpm"]
            assert sorted([p["value"] for p in s["periods"] if p["value"] is not None] for s in respiration) == ([[12] * 3, [20] * 3] if period == "week" else [[12], [20]])
            rhr = next(s for s in body if s["metric"] == "resting_heart_rate_bpm")
            assert rhr["coverage"]["complete_recorded_days"] == 2 and rhr["coverage"]["partial_recorded_days"] == 1
            assert len(rhr["points"]) == 3 and rhr["periods"][-1]["value"] == 60.5
            assert "2 个完整记录日用于比较，另有 1 个部分日已有记录" in report["markdown"]
            full = load_report(repo, report["report_id"], include_details=True)
            exported = audit_bundle(repo, report["report_id"])
            export_path = cache / ("after-" + args.run_id + "-" + period + "-audit.json")
            export_path.write_text(json.dumps(exported, ensure_ascii=False))
            assert reconstruct_report(json.loads(export_path.read_text())) == full
            (out / ("after-" + args.run_id + "-" + period + ".md")).write_text(report["markdown"])
            receipt["reports"][period] = {"report_id": report["report_id"], "version": report["version"],
                "body": body, "actual_audit_file": str(export_path), "offline_reconstruction_exact": True,
                "markdown_sha256": hashlib.sha256(report["markdown"].encode()).hexdigest()}
            print(period, "repaired two condition streams and explicit2complete1partial; actual offline reconstruction exact", flush=True)
        assert [tuple(r) for r in repo.conn.execute("SELECT * FROM source_revision ORDER BY revision_id")] == initial_rows
        receipt["raw_source_revision_rows_unchanged_by_generation_and_export"] = True
        original_new_reports = {period: load_report(repo, r["report_id"], include_details=True) for period, r in receipt["reports"].items()}
        revision(repo, 1, "sleep_stage", "asleepcore", "2026-11-09T00:30:00+08:00",
            start="2026-11-08T23:00:00+08:00", source=SOURCE, unit="category", available="2026-11-30T01:00:00+08:00")
        repo.conn.commit()
        later = create_report(repo, {"cutoff_time": "2026-11-30T12:00:00+08:00", "timezone": "Asia/Shanghai"},
            period="week", knowledge_root=cache.parent / "public-knowledge")
        new_body = read_multi_period(repo, later)["body"]
        outside = next(s for s in new_body if s["metric"] == "respiratory_rate_bpm" and not s["measurement_condition"]["sleep_overlap"])
        corrected = next(p for p in outside["points"] if "health_sample:2" in p["record_refs"])
        assert corrected["observations"][0]["sleep_episode_ids"] == []
        for period, saved in original_new_reports.items():
            assert load_report(repo, saved["report_id"], include_details=True) == saved
        for period, old in before["reports"].items():
            assert load_report(repo, old["report_id"])["markdown"] == (out / ("before-" + period + ".md")).read_text()
        receipt["later_sleep_revision_changes_only_new_visible_report"] = True
        receipt["later_report_id"] = later["report_id"]
        receipt["all_old_and_new_original_freezes_unchanged_after_correction"] = True
    receipt["complete"] = True
    (out / ("after-" + args.run_id + ".json")).write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print("all baseline and repaired freezes preserved across later actual sleep correction", flush=True)


if __name__ == "__main__":
    main()
