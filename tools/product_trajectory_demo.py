"""Generate readable synthetic reports and same-delta counterexamples."""
from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from contextlib import closing
from pathlib import Path

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import REPORT_SECTIONS, create_report, load_report
from tests.product_refresh_fixture import TRAJECTORIES, make_trajectory


def run(output, knowledge):
    output.mkdir(parents=True, exist_ok=False)
    workspace = Path(tempfile.mkdtemp(prefix="healthzip-product-trajectories-"))
    source = {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in sorted(Path("src").rglob("*")) if p.is_file() and "__pycache__" not in p.parts}
    rows = []
    for period in ("week", "month"):
        for name, values in TRAJECTORIES.items():
            database = workspace / f"{period}-{name}.sqlite3"
            fields = make_trajectory(database, values, period=period)
            with closing(Repository(database)) as repo:
                report = create_report(repo, fields, period=period, knowledge_root=knowledge, include_details=True)
                first = next(s for s in report["multi_period"]["strength"] if s["position"] == 1)
                assert first["comparison"]["difference"] == -1
                assert first["comparison"]["previous"] == 11 and first["comparison"]["current"] == 10
                assert [line[3:] for line in report["markdown"].splitlines() if line.startswith("## ")] == list(REPORT_SECTIONS)
                assert not any(q.get("action_reviews") for q in report["questions"])
                assert repo.one("SELECT COUNT(*) FROM review_action")[0] == 0
                assert load_report(repo, report["report_id"], include_details=True) == report
                (output / f"{period}-{name}.md").write_text(report["markdown"], encoding="utf-8")
                row = {"period": period, "fixture": name, "title": first["title"],
                    "report_id": report["report_id"], "version": report["version"],
                    "comparison_version": report["multi_period"]["version"],
                    "window": report["multi_period"]["window"],
                    "trajectory": first["trajectory"]["code"], "conclusion": first["summary"],
                    "difference": first["comparison"]["difference"],
                    "displayed_periods": [{"start": p["start"], "end": p["end"], "value": p["value"],
                        "session_count": p["session_count"], "records": p["records"]} for p in first["periods"]],
                    "first_group_points": first["points"], "markdown_sha256": hashlib.sha256(report["markdown"].encode()).hexdigest(),
                    "claims": report["current_claim_refs"], "knowledge_status": {q["id"]: q.get("evidence", {}).get("status") for q in report["questions"]}}
                rows.append(row)
    for period in ("week", "month"):
        codes = [r["trajectory"] for r in rows if r["period"] == period]
        assert codes == ["fluctuating", "rise_with_fluctuation", "falling"], codes
    lines = ["# 同样 11 → 10，历史不同，结论不同", "", "全部为合成记录；同一人、同一史密斯、单边片重 30 kg、原首组、实际 RIR 2。", "",
        "周报保留每周真实训练；月报每月有 3 场实际记录（中间一场多 1 次），月值取实际场次分布，不把周名换成月名。", "",
        "|报告|历史|实际结论|正文|", "|---|---|---|---|"]
    labels = {"fluctuating": "反复波动", "progressing": "逐步进步后单次回落", "declining": "持续回落"}
    for row in rows:
        lines.append(f"|{'周报' if row['period'] == 'week' else '月报'}|{labels[row['fixture']]}|{row['conclusion']}|[{row['fixture']}]({row['period']}-{row['fixture']}.md)|")
    lines += ["", "本例验证固定规则对指定合成轨迹的区分；不验证人体效度、个人预测或训练处方。"]
    (output / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (output / "receipt.json").write_text(json.dumps({"synthetic_only": True, "workspace": str(workspace),
        "knowledge_root": str(knowledge), "source_sha256": source, "reports": rows,
        "complete": True, "private_health_data_or_external_model": False}, ensure_ascii=False, indent=2) + "\n")
    assert source == {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(Path("src").rglob("*")) if p.is_file() and "__pycache__" not in p.parts}, "source_changed_during_demo"
    return output / "comparison.md"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--knowledge-root", type=Path, required=True)
    args = parser.parse_args()
    print(run(args.output, args.knowledge_root))
