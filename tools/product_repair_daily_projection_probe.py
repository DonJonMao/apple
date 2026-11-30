"""Read-only size comparison using an actual frozen synthetic pressure report.

Only existing frozen day statistics are projected. This is a serialization/size
diagnostic, not a new generation or a latency acceptance measurement.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from time import perf_counter

from healthzip.science.body_catalog import METRIC_CATALOG
from healthzip.workflows.report_objects import READING_VERSION, compact_multi_period


def run(database, output, report_id=None):
    output.parent.mkdir(parents=True, exist_ok=True)
    started = perf_counter()
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as connection:
        if report_id:
            row = connection.execute("SELECT report_id,payload_json,markdown FROM joint_period_report WHERE report_id=?", (report_id,)).fetchone()
        else:
            row = connection.execute("SELECT report_id,payload_json,markdown FROM joint_period_report ORDER BY created_at DESC LIMIT 1").fetchone()
        manifest = json.loads(row[1])
        original_json = connection.execute("SELECT payload_json FROM report_content_object WHERE object_id=?", (manifest["reading_ref"],)).fetchone()[0]
        original = json.loads(original_json)
        multi = original["multi_period"]
        reference = original["multi_period_details_ref"]["$frozen_object"]
        # SQLite parses the frozen object; Python never restores its 878 MB raw
        # graph. Remove only non-estimate raw point arrays, retaining day facts.
        paths = [f"$[{index}].points" for index, series in enumerate(multi["body"])
            if METRIC_CATALOG[series["metric"]]["kind"] != "estimate"]
        statement = "SELECT json_remove(json_extract(payload_json,'$.body')," + ",".join("?" for _ in paths) + ") FROM report_content_object WHERE object_id=?"
        bodies = json.loads(connection.execute(statement, (*paths, reference)).fetchone()[0])
        new_body = []
        details = []
        for old, series in zip(multi["body"], bodies):
            assert old["series_id"] == series["series_id"]
            count = len(old["points"])
            if series["kind"] != "estimate":
                # The projection only needs the count, never these discarded
                # values. All actual daily values came from the frozen periods.
                series["points"] = [None] * count
            preview = compact_multi_period({"body": [series], "fact_id": multi["fact_id"]})["body"][0]
            details.append({"metric": old["metric"], "series_id": old["series_id"],
                "raw_point_count": count, "reading_point_count": len(preview["points"]),
                "before_point_bytes": len(json.dumps(old["points"], ensure_ascii=False).encode()),
                "after_point_bytes": len(json.dumps(preview["points"], ensure_ascii=False).encode()),
                "retained_sample_or_fragment_n": sum(point.get("n", 0) for point in preview["points"]),
                "projection": preview["point_projection"]})
            new_body.append(preview)
        projected = {**multi, "body": new_body}
        candidate = {**original, "multi_period": projected,
            "reading_view": {**original["reading_view"], "version": READING_VERSION, "multi_period": projected}}
        before_bytes = len(original_json.encode())
        after_bytes = len(json.dumps(candidate, ensure_ascii=False).encode())
        assert connection.execute("SELECT payload_json FROM report_content_object WHERE object_id=?", (manifest["reading_ref"],)).fetchone()[0] == original_json
    receipt = {"synthetic_only": True, "database_access": "sqlite mode=ro; no Repository/migration/writes",
        "database": str(database), "original_report_id": row[0], "original_report_version": manifest["version"],
        "reading_version": READING_VERSION, "original_reading_bytes": before_bytes,
        "projected_reading_bytes": after_bytes, "reduction_percent": (1-after_bytes/before_bytes)*100,
        "markdown_bytes_unchanged": len(row[2].encode()), "original_frozen_reading_exact": True,
        "body_series": details, "elapsed_diagnostic_seconds": perf_counter()-started,
        "scope": "actual frozen pressure report, same full facts/day statistics; projection size only, not generation latency or final browser response"}
    output.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: receipt[key] for key in ("original_reading_bytes", "projected_reading_bytes", "reduction_percent")}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report-id")
    args = parser.parse_args()
    run(args.database, args.output, args.report_id)
