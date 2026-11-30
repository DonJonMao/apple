"""Generate two real fixed reports with identical RHR 60 -> 64 differences."""
from __future__ import annotations

import hashlib
import json
import tempfile
from contextlib import closing
from pathlib import Path

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report, load_report
from tests.product_refresh_fixture import make_trajectory

folder = Path(tempfile.mkdtemp(prefix="healthzip-body-counterexamples-"))
output = Path("artifacts/product_20261130/reports/body-counterexamples")
output.mkdir(parents=True, exist_ok=True)
knowledge = Path("/home/sn_maozhifang/.cache/healthzip-product-validation-20261130/public-knowledge")
rows = []
for label, values, expected in (
    ("within-old-range", [64, 64, 64, 64, 64, 64, 60, 64], "fluctuating"),
    ("accumulating-rise", [52, 54, 56, 58, 60, 62, 60, 64], "rise_with_fluctuation"),
):
    database = folder / (label + ".sqlite3")
    fields = make_trajectory(database, body_values=values)
    with closing(Repository(database)) as repo:
        report = create_report(repo, fields, period="week", knowledge_root=knowledge, include_details=True)
        heart = next(s for s in report["multi_period"]["body"] if s["metric"] == "resting_heart_rate_bpm")
        assert (heart["comparison"]["previous"], heart["comparison"]["current"], heart["comparison"]["difference"]) == (60, 64, 4)
        assert heart["trajectory"]["code"] == expected
        assert heart["summary"] in report["markdown"]
        assert load_report(repo, report["report_id"], include_details=True) == report
        (output / (label + ".md")).write_text(report["markdown"])
        rows.append({"case": label, "calendar_values": values, "report_id": report["report_id"],
            "difference": 4, "conclusion": heart["summary"], "trajectory": heart["trajectory"],
            "actual_points": heart["points"], "markdown_sha256": hashlib.sha256(report["markdown"].encode()).hexdigest()})
(output / "receipt.json").write_text(json.dumps({"synthetic_only": True, "complete": True,
    "source_algorithm": "calendar-multi-period-1.0", "cases": rows}, ensure_ascii=False, indent=2) + "\n")
lines = ["# 同样静息心率 60 → 64，历史不同", "", "全部为合成日静息心率，同一来源与协议；与普通心率分开。", ""]
for row in rows:
    lines += ["- " + row["conclusion"], "  [实际完整周报](" + row["case"] + ".md)"]
lines += ["", "仅描述这些记录及覆盖，不诊断原因或疾病，也不建立设备个人误差。"]
(output / "comparison.md").write_text("\n".join(lines) + "\n")
print("RHR same difference, distinct full-report trajectories: passed")
