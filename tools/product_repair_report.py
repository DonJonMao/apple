"""Repeatable, synthetic-only before/after frozen report reading evidence."""
from __future__ import annotations

import argparse
import json
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from healthzip.db.repository import Repository
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report


def make_clue(path):
    from tests.product_refresh_fixture import CONDITION, EXERCISE
    from tests.synthetic_arrival import publication_at

    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        initial = "2026-11-01T00:00:00+08:00"
        with publication_at(initial), patch("healthzip.training.service.timestamp", lambda value=None: timestamp(value or initial)):
            svc.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
            svc.create_equipment("合成拉索", "cable", equipment_id="synthetic-cable")
        condition = {**CONDITION, "equipment_instance_id": "synthetic-cable", "load_basis": "machine_setting"}
        for day, count, reps in ((7, 2, 10), (14, 4, 8), (21, 6, 10), (28, 8, 8)):
            at = datetime.fromisoformat(f"2026-11-{day:02d}T17:00:00+08:00")
            recorded = (at + timedelta(hours=1)).isoformat()
            with publication_at(recorded), patch("healthzip.training.service.timestamp", lambda value=None: timestamp(value or recorded)):
                session = svc.start_session("合成联合观察", started_at=at.isoformat())
                for exercise, cond, n, value in ((EXERCISE, CONDITION, count, 10), ("psa.ex.cable_chest_fly", condition, 1, reps)):
                    instance = svc.add_exercise(session["id"], exercise, cond)
                    for i in range(n):
                        start = at + timedelta(minutes=(45 if n == 1 else 2 + i * 4))
                        svc.add_set(instance["id"], {"completion_state": "completed", "set_type": "work", "load_value": 30 if n > 1 else 15,
                            "load_unit": "kg", "reps": value, "rir": 2, "rir_qualifier": "exact", "started_at": start.isoformat(),
                            "ended_at": (start + timedelta(seconds=30)).isoformat()})
                svc.end_session(session["id"], ended_at=(at + timedelta(minutes=55)).isoformat())
    return {"cutoff_time": "2026-11-29T23:00:00+08:00", "timezone": "Asia/Shanghai"}


def run(stage, workspace, output, knowledge):
    from tests.product_refresh_fixture import make_trajectory

    workspace.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = workspace / "manifest.json"
    if stage == "before":
        if manifest_path.exists():
            raise ValueError("before_workspace_already_exists")
        scenarios = {}
        for period in ("week", "month"):
            path = workspace / (period + ".sqlite3")
            fields = make_trajectory(path, period=period)
            scenarios[period] = {"database": str(path), "fields": fields, "period": period}
        scenarios["clue"] = {"database": str(workspace / "clue.sqlite3"), "fields": make_clue(workspace / "clue.sqlite3"), "period": "week"}
    else:
        scenarios = json.loads(manifest_path.read_text())["scenarios"]
    receipt = {"synthetic_only": True, "stage": stage, "scenarios": scenarios, "knowledge_root": str(knowledge), "results": {}}
    for name, case in scenarios.items():
        with closing(Repository(case["database"])) as repo:
            if stage == "after":
                old = load_report(repo, case["before_id"])
                assert old["markdown"] == (output.parent / "before" / (name + ".md")).read_text()
            report = create_report(repo, case["fields"], period=case["period"], knowledge_root=knowledge, include_details=True)
            reopened = load_report(repo, report["report_id"], include_details=True)
            assert reopened["markdown"] == report["markdown"]
            (output / (name + ".md")).write_text(report["markdown"])
            multi = report["multi_period"]
            receipt["results"][name] = {"report_id": report["report_id"], "version": report["version"], "algorithm": multi["version"],
                "findings": multi["findings"], "focus": multi["focus"], "focus_fact": multi.get("focus_fact"),
                "clues": multi["context"]["clues"], "reopened_exact": True, "old_frozen_exact": stage == "after",
                "knowledge_signature": report.get("knowledge_signature"), "input_revision": report.get("input_revision"),
                "same_input_revision_as_before": report.get("input_revision") == old.get("input_revision") if stage == "after" else None,
                "body_coverage": [{"title": s["title"], "coverage": s.get("coverage")} for s in multi["body"]]}
            if stage == "before":
                case["before_id"] = report["report_id"]
    (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    if stage == "before":
        manifest_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
    print(json.dumps({"stage": stage, "reports": len(scenarios), "output": str(output)}, ensure_ascii=False))


if __name__ == "__main__":
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=("before", "after"))
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--knowledge", type=Path, required=True)
    args = parser.parse_args()
    run(args.stage, args.workspace, args.output, args.knowledge)
