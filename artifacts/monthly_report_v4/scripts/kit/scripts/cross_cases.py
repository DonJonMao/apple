"""Replay the 12 multibody cases on synthetic data. No model transport."""

import hashlib
import json
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report
from tests.integration.test_monthly_multibody_scope import CUTOFF, SCENARIOS, _seed

root = Path(sys.argv[1])
root.mkdir()
results = {}
for scenario in SCENARIOS:
    with (
        TemporaryDirectory() as folder,
        closing(Repository(Path(folder) / "test.db")) as repo,
    ):
        seeded = _seed(repo, scenario)
        report = create_report(
            repo,
            seeded["analysis"],
            period="month",
            report_month="2026-11",
            knowledge_root=Path(folder) / "none",
        )
        md = report["markdown"]
        assert md == load_report(repo, report["report_id"])["markdown"]
        (root / (scenario + ".md")).write_text(md, encoding="utf-8")
        expected = []
        wanted = {
            v
            for k, s in seeded["sessions"].items()
            if k.startswith("2026-11")
            for v in s["originals"].values()
        }
        records = TrainingService(repo).history_as_of(
            cutoff_time=CUTOFF, include_incomplete=True
        )
        for item in records:
            if item.get("set_uuid") not in wanted:
                continue
            name = item["exercise_name"]
            when = item["started_at"][:10]
            basis = {
                "external_total_kg": "合计外重",
                "machine_setting": "器械刻度",
                "per_dumbbell_kg": "每只",
            }[item["load_basis"]]
            amount = (
                basis + format(float(item["load_value"]), "g") + " " + item["load_unit"]
            )
            expected.append(
                f"|{when}|{name}／{item['set_number']}|{amount}|{item['reps']}|{item['rir']:g}|"
            )
        actual = [
            row
            for row in md.partition("## 关键记录")[2]
            .partition("<details>")[0]
            .splitlines()
            if row.startswith("|20")
        ]
        assert len(wanted) == len(expected) and Counter(expected) == Counter(actual), (
            scenario,
            expected,
            actual,
        )
        overall = report["multi_period"]["observation_summary"]["overall_review"]
        results[scenario] = {
            "rows": len(expected),
            "expected_rows": expected,
            "sha256": hashlib.sha256(md.encode()).hexdigest(),
            "same_on_reload": True,
            "status": overall["status"],
            "priority": overall["priority"],
            "pair_count": len(overall["pairs"]),
            "reading": overall["reading"],
            "body_inputs": seeded["body"],
        }
        print(scenario, len(expected), overall["status"])
(root / "receipt.json").write_text(
    json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
)
