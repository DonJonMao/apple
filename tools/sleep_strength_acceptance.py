"""Freeze normal synthetic reports and independently recalculate sleep/reps."""
from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import audit_bundle, reconstruct_report
from tests.sleep_strength_fixture import FLAT, SIX, START, make_sleep_strength


def manual_reference(scenario):
    """Literal fixture sequence + independent sorted interpolation, no app math."""
    first = datetime.fromisoformat(START)
    specials = {day: minutes for day, minutes, _ in scenario}
    history = {}
    for index in range(-28, 22):
        day = first + timedelta(days=index)
        history[day.date()] = (specials.get(day.day, 430 + ((index + 28) % 5) * 10)
            if day.month == 11 else 430 + ((index + 28) % 5) * 10)
    expected = []
    for day, minutes, reps in scenario:
        at = first.replace(day=day).date()
        values = sorted(value for date, value in history.items() if at - timedelta(days=28) <= date < at)
        quantiles = []
        for fraction in (0.25, 0.5, 0.75):
            position = (len(values) - 1) * fraction
            floor = int(position)
            quantiles.append(values[floor] + (position - floor) * (values[min(floor + 1, len(values) - 1)] - values[floor]))
        q1, center, q3 = quantiles
        expected.append({"date": at.isoformat(), "sleep_minutes": minutes, "reps": reps,
            "reference_nights": len(values), "Q1": q1, "median": center, "Q3": q3,
            "difference_minutes": minutes - center,
            "classification": "shorter" if minutes < q1 else "longer" if minutes > q3 else "typical"})
    short = [r["reps"] for r in expected if r["classification"] == "shorter"]
    typical = [r["reps"] for r in expected if r["classification"] == "typical"]
    return {"method": "independent_sort_and_linear_interpolation_at_(n-1)p",
        "rows": expected, "shorter_reps": short, "typical_reps": typical,
        "difference_reps": median(short) - median(typical)}


def run(output, knowledge_root, require_mainline=False):
    output.mkdir(parents=True, exist_ok=False)
    workspace = Path(tempfile.mkdtemp(prefix="healthzip-sleep-strength-"))
    records = []
    for name, flat in (("six-session", False), ("three-identical", True)):
        database = workspace / (name + ".sqlite3")
        fields = make_sleep_strength(database, flat=flat)
        manual = manual_reference(FLAT if flat else SIX)
        with closing(Repository(database)) as repo:
            for period in ("week", "month"):
                report = create_report(repo, fields, period=period, knowledge_root=knowledge_root, include_details=True)
                text = report["markdown"]
                (output / f"{name}-{period}.md").write_text(text + "\n")
                assert load_report(repo, report["report_id"], include_details=True) == report
                bundle = audit_bundle(repo, report["report_id"])
                assert reconstruct_report(json.loads(json.dumps(bundle))) == report
                metric = report["multi_period"].get("sleep_strength")
                comparison = (metric.get("value") or {}).get("groups", []) if metric else []
                if require_mainline:
                    group, = comparison
                    assert group["candidate_session_count"] == group["paired_session_count"] == len(manual["rows"])
                    assert group["distinct_sleep_nights"] == len(manual["rows"])
                    assert group["groups"]["shorter"]["reps"] == manual["shorter_reps"]
                    assert group["groups"]["typical"]["reps"] == manual["typical_reps"]
                    assert group["median_difference"] == manual["difference_reps"]
                    for actual, expected in zip(group["rows"], manual["rows"]):
                        assert actual["date"] == expected["date"]
                        assert actual["classification"] == expected["classification"]
                        assert actual["reference"]["quartiles"] == [expected["Q1"], expected["median"], expected["Q3"]]
                        assert actual["reference"]["value"] == expected["median"]
                        assert actual["reference"]["difference_from_median_minutes"] == expected["difference_minutes"]
                    assert group["summary"] in text
                    assert {r["date"] for r in group["counterexamples"]} == ({"2026-11-03", "2026-11-17"} if flat else {"2026-11-17"})
                records.append({"scenario": name, "period": period, "report_id": report["report_id"],
                    "version": report["version"], "window": report["multi_period"]["window"],
                    "manual": manual, "mainline_present": bool(comparison),
                    "comparison": comparison, "current_period": report["multi_period"].get("sleep_strength_current"),
                    "knowledge_receipt": report.get("sleep_strength_evidence", {}),
                    "download_sha256": hashlib.sha256(text.encode()).hexdigest(),
                    "reopen_exact": True, "audit_reconstruction_exact": True,
                    "knowledge_status": {q["id"]: q.get("evidence", {}).get("status") for q in report["questions"]}})
    result = {"synthetic_only": True, "source_root": str(Path.cwd()), "workspace": str(workspace),
        "knowledge_root": str(knowledge_root), "external_model_calls": 0, "independent_validity": "pending",
        "reports": records}
    (output / "receipt.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"output": str(output), "reports": len(records),
        "mainline_present": [r["mainline_present"] for r in records]}, ensure_ascii=False))


def field_locations(output):
    """Record actual report inclusion for every existing imported body field."""
    from healthzip.science.body_catalog import METRIC_CATALOG
    from tests.master_science_fixture import CUTOFF, create_master_science_fixture

    output.mkdir(parents=True, exist_ok=False)
    workspace = Path(tempfile.mkdtemp(prefix="healthzip-all-body-fields-"))
    database = workspace / "synthetic.sqlite3"
    imported = create_master_science_fixture(database)
    with closing(Repository(database)) as repo:
        report = create_report(repo, {"cutoff_time": CUTOFF, "timezone": "Asia/Shanghai"},
            period="month", knowledge_root=workspace / "unconfigured", include_details=True)
    fields = []
    body = report["multi_period"]["body"]
    for identity, spec in METRIC_CATALOG.items():
        series = [row for row in body if row["metric"] == identity]
        fields.append({"metric": identity, "title": spec["title"], "unit": spec["unit"],
            "page_entry": "身体 → 切换主题或指标 → " + spec["theme"] + " → " + spec["title"],
            "aggregation": spec["kind"], "question": spec["workflow"],
            "report_entry": "复盘 → 周月复盘 → 全部轨迹 → " + spec["title"],
            "actual_report_series": [{"series_id": row["series_id"], "source_identity": row["source_identity"],
                "recorded_points": len(row["points"]), "description": row["summary"]} for row in series],
            "source_method_limit": spec["note"],
            "new_sleep_strength_exposure": identity == "sleep_stage",
            "new_training_rule_permission": False,
            "independent_device_or_human_validity": "not_established_by_synthetic_import"})
    absent = [row["metric"] for row in fields if not row["actual_report_series"]]
    assert not absent, absent
    (output / "field-locations.json").write_text(json.dumps({"synthetic_only": True,
        "import": imported, "report_id": report["report_id"], "field_count": len(fields),
        "missing_report_fields": absent, "fields": fields}, ensure_ascii=False, indent=2) + "\n")
    (output / "all-body-fields-month.md").write_text(report["markdown"] + "\n")
    print(json.dumps({"fields": len(fields), "missing": absent, "output": str(output)}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--knowledge-root", type=Path)
    parser.add_argument("--require-mainline", action="store_true")
    parser.add_argument("--field-locations", action="store_true")
    args = parser.parse_args()
    if args.field_locations:
        field_locations(args.output)
    else:
        if args.knowledge_root is None:
            parser.error("--knowledge-root is required for reports")
        run(args.output, args.knowledge_root, args.require_mainline)
