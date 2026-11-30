"""Freeze the independent plateau/step/gap cases before and after a repair."""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import sys
from contextlib import closing
from pathlib import Path

CASES = (
    ("same-level", [13, 13, 13, 13, 13, 13], (), "level"),
    ("first-drop", [13, 13, 13, 13, 13, 12], (), "single_fall"),
    ("one-rise-flat", [10, 10, 10, 11, 11, 11], (), "single_rise"),
    ("strict-fall", [15, 14, 13, 12, 11, 10], (), "falling"),
    ("stepped-fall", [13, 13, 12, 12, 11, 10], (), "stepwise_falling"),
    ("fluctuating", [10, 11, 10, 11, 11, 10], (), "fluctuating"),
    ("missing-weeks", [13, 0, 0, 0, 0, 12], (1, 2, 3, 4), "gapped"),
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--phase", choices=("before", "after"), required=True)
    parser.add_argument("--fixtures", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    source = args.source_root.resolve()
    sys.path.insert(0, str(source))
    sys.path.insert(0, str(source / "src"))
    from healthzip.db.repository import Repository
    from healthzip.science.contracts import canonical_hash
    from healthzip.workflows.period_report import create_report, load_report
    from healthzip.workflows.report_objects import read_multi_period
    from tests.product_refresh_fixture import make_trajectory

    assert Path(inspect.getfile(create_report)).resolve().is_relative_to(source)
    args.output.mkdir(exist_ok=True, parents=True)
    args.fixtures.mkdir(exist_ok=True, parents=True)
    result = {"complete": False, "phase": args.phase, "synthetic_only": True,
        "scope": "normal Repository report service, saved/full reopen and frozen Markdown; browser is separately verified",
        "knowledge": "no available library for these numeric counterexamples; local fallback; no external model",
        "source_root": str(source), "source_hashes": {name: hashlib.sha256((source / name).read_bytes()).hexdigest()
            for name in ("src/healthzip/workflows/multi_period.py", "src/healthzip/workflows/period_report.py",
                "src/healthzip/workflows/report_objects.py")}, "cases": []}
    for period in ("week", "month"):
        for name, values, missing, expected in CASES:
            case = f"{period}-{name}"
            database = args.fixtures / f"{case}.sqlite3"
            identity_path = args.fixtures / f"{case}-before.json"
            if args.phase == "before":
                assert not database.exists(), "never overwrite an existing fixture or receipt"
                fields = make_trajectory(database, values, period=period, body_values=[40 + v for v in values], missing=missing)
            else:
                original = json.loads(identity_path.read_text())
                fields = original["fields"]
            with closing(Repository(database)) as repo:
                if args.phase == "after":
                    previous = load_report(repo, original["report_id"], include_details=True)
                    assert canonical_hash(previous) == original["full_reopen_sha256"]
                    assert hashlib.sha256(previous["markdown"].encode()).hexdigest() == original["markdown_sha256"]
                report = create_report(repo, fields, period=period,
                    knowledge_root=args.fixtures / "unavailable-public-library")
                full = load_report(repo, report["report_id"], include_details=True)
                assert full["markdown"] == report["markdown"]
                multi = read_multi_period(repo, report)
                series = [next(s for s in multi["strength"] if s["position"] == 1),
                    next(s for s in multi["body"] if s["metric"] == "resting_heart_rate_bpm")]
                row = {"case": case, "values": values, "missing_period_indices": list(missing), "period": period,
                    "report_id": report["report_id"], "report_version": report["version"],
                    "fields": fields, "full_reopen_sha256": canonical_hash(full),
                    "markdown_sha256": hashlib.sha256(report["markdown"].encode()).hexdigest(),
                    "markdown_file": f"{case}.md", "findings": multi["findings"],
                    "original_frozen_report_exact": args.phase == "after",
                    "series": [{"kind": s.get("metric", "strength_repetitions"), "expected_after_code": expected,
                        "actual_code": s["trajectory"]["code"], "conclusion": s["summary"],
                        "trajectory": s["trajectory"], "comparison": s["comparison"]} for s in series]}
                if args.phase == "after":
                    assert all(s["trajectory"]["code"] == expected for s in series)
                    if name in {"first-drop", "one-rise-flat", "stepped-fall"}:
                        assert all("逐次" not in s["trajectory"]["summary"] for s in series)
                    assert report["report_id"] != original["report_id"]
                else:
                    identity_path.write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n")
                (args.output / f"{case}.md").write_text(report["markdown"])
                result["cases"].append(row)
                print(case, series[0]["trajectory"]["code"], flush=True)
                (args.output / "receipt.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    result["source_changes"] = [name for name, sha in result["source_hashes"].items()
        if hashlib.sha256((source / name).read_bytes()).hexdigest() != sha]
    assert not result["source_changes"]
    result["complete"] = True
    (args.output / "receipt.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    lines = ["# 平台、分步变化和缺期：实际冻结报告", "", "全部为合成记录；单边 30 kg、首组实际 RIR 2；RHR 采用同形并加 40 bpm 的日值。", "",
        "|报告|输入记录|力量实际结论|日静息心率实际结论|正文|", "|---|---|---|---|---|"]
    for row in result["cases"]:
        lines.append(f"|{row['case']}|{row['values']}；缺期 {row['missing_period_indices']}|{row['series'][0]['conclusion']}|{row['series'][1]['conclusion']}|[实际正文]({row['markdown_file']})|")
    lines += ["", "观测记录、原组、有效/部分日及单位仍可查；不把这些软件反例作为人体效度或处方验证。"]
    (args.output / "comparison.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
