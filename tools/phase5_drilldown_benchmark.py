"""Measure two frozen report drilldowns on independent copies of the Phase 5 Apple ZIP fixture."""

import argparse
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from statistics import median, quantiles
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
ROUTES = {
    "pending_workouts": ("activity", {"duplicate-watch": "跑步", "duplicate-app": "跑步"}),
    "classified_records": ("body", {"deep": "睡眠事件、时长与分期", "stood": "站立小时"}),
}
READ_TABLES = ("joint_period_report", "analysis_run", "report_content_object")


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def counts(repo):
    return {table: repo.one(f"SELECT count(*) FROM {table}")[0] for table in READ_TABLES}


def seed(folder):
    from healthzip.db.repository import Repository
    from healthzip.workflows.period_report import create_report
    from tests.training.phase5_report_fixture import (
        BODY_DAY,
        CUTOFF,
        DUPLICATE_DAY,
        ZONE,
        import_fixture,
    )

    apple_zip = folder / "synthetic.zip"
    hints = {}
    with closing(Repository(folder / "synthetic.sqlite3")) as repo:
        import_fixture(repo, apple_zip)
        for route, day, table in (("pending_workouts", DUPLICATE_DAY, "workout"),
                                  ("classified_records", BODY_DAY, "health_sample")):
            report = create_report(repo, {"cutoff_time": CUTOFF, "timezone": ZONE}, period="day",
                                   report_date=day, knowledge_root=folder / "test-knowledge")
            candidates = ROUTES[route][1]
            records = {row["source_record_id"]: {"ref": f"{table}:{row['id']}", "revision": row["revision_id"],
                                                "source_name": row["source_name"]}
                       for row in repo.rows(f"SELECT t.id, t.source_record_id, t.source_name, r.revision_id FROM {table} t "
                                            "JOIN source_revision r ON r.record_id=t.id AND r.table_name=?", (table,))
                       if row["source_record_id"] in candidates}
            assert set(records) == candidates.keys()
            hints[route] = {"date": day, "report_id": report["report_id"], "run_id": report["analysis_run_id"],
                            "expected_sources": records}
    write_json(folder / "seed.json", {"cutoff": CUTOFF, "timezone": ZONE, "reports": hints,
                                       "zip_sha256": hashlib.sha256(apple_zip.read_bytes()).hexdigest()})


def route_reader(repo, route, hints):
    from healthzip.workflows.report_catalog import trajectory_detail, trajectory_page

    kind, targets = ROUTES[route]
    report_id = hints["report_id"]

    def read():
        catalogue = trajectory_page(repo, report_id, kind=kind)
        originals = []
        for source_id, title in targets.items():
            tracks = [track for track in catalogue["items"] if track["label"].startswith(title)]
            if not tracks:
                continue
            assert len(tracks) == 1
            ref = hints["expected_sources"][source_id]["ref"]
            detail = trajectory_detail(repo, report_id, tracks[0]["series_id"], date=hints["date"], record_ref=ref)
            assert detail["total"] == len(detail["items"]) == 1
            item = detail["items"][0]
            originals.append((tracks[0]["series_id"], detail["series"], item))
        return catalogue["total"], originals

    return read


class TextOutput:
    def __init__(self):
        self.lines = []

    def write(self, text):
        self.lines.append(text)

    caption = write


def checked_originals(route, expected, originals, zone):
    from healthzip.ui import phase4_report

    proof = {}
    for series_id, series, item in originals:
        row = item["row"]
        source_id = row["source_record_id"]
        source = expected[source_id]
        assert item["record_ref"] == source["ref"]
        assert row["source_revision_id"] == source["revision"]
        assert row["source_name"] == source["source_name"]
        visible = TextOutput()
        if route == "pending_workouts":
            fields = ("start_utc", "end_utc", "distance_m", "duration_seconds", "count_exclusion_reason")
            assert row["distance_m"] == 5000 and row["duration_seconds"] == 1800 and row["count_exclusion_reason"]
            with patch.object(phase4_report, "st", visible):
                phase4_report._activity_record(row, zone, series, item["point"])
        else:
            fields = ("event_start", "event_end", "category_value", "raw_value", "normalized_value")
            assert row["category_value"] == row["raw_value"] and row["normalized_value"] is None
            with patch.object(phase4_report, "st", visible):
                phase4_report._body_record(row, zone, series["title"])
        proof[source_id] = {"series_id": series_id, **source, "date": item["date"],
                            **{field: row[field] for field in fields}, "text": visible.lines}
    return proof


def reading_counts(repo, read):
    statements = []
    returned = Counter()
    one = repo.one

    def counted_one(sql, args=()):
        result = one(sql, args)
        table = re.search(r"\bFROM\s+(\w+)", sql, flags=re.IGNORECASE).group(1)
        returned[table] += int(result is not None)
        return result

    repo.conn.set_trace_callback(statements.append)
    try:
        with patch.object(repo, "one", counted_one):
            result = read()
    finally:
        repo.conn.set_trace_callback(None)
    assert len(statements) == sum(returned.values())
    assert all(sql.lstrip().upper().startswith("SELECT ") for sql in statements)
    return result, {"select_statements": len(statements), "sqlite_rows_returned_by_table": dict(returned)}


def measure(folder, route, warm):
    from healthzip.db.repository import Repository
    from healthzip.training.ontology import muscle_target_registry, outcome_domain_registry

    # Warm static registries before timing. The first request uses a new SQLite connection.
    muscle_target_registry()
    outcome_domain_registry()
    seed_data = json.loads((folder / "seed.json").read_text(encoding="utf-8"))
    hints = seed_data["reports"][route]
    load_before = os.getloadavg()
    with closing(Repository(folder / "synthetic.sqlite3")) as repo:
        repo.conn.execute("PRAGMA query_only=ON")
        with closing(Repository(folder / "synthetic.sqlite3")) as control:
            before = counts(control)
        read = route_reader(repo, route, hints)
        samples = []
        expected_result = None
        for index in range(warm + 1):
            start = perf_counter_ns()
            result = read()
            samples.append((perf_counter_ns() - start) / 1_000_000)
            if index == 0:
                expected_result = result
            else:
                assert result == expected_result
        result, queries = reading_counts(repo, read)
        assert result == expected_result
        assert repo.conn.total_changes == 0
        after = counts(repo)
        assert before == after
    catalogue_count, originals = result
    proof = checked_originals(route, hints["expected_sources"], originals, seed_data["timezone"])
    write_json(folder / f"{route}.json", {"input": hints, "cutoff": seed_data["cutoff"], "timezone": seed_data["timezone"],
        "zip_sha256": seed_data["zip_sha256"], "completed_at_utc": datetime.now(timezone.utc).isoformat(),
        "load_average_start": load_before, "load_average_end": os.getloadavg(), "catalogue_total": catalogue_count,
        "returned_originals": len(proof), "originals": proof, "before_counts": before,
        "after_counts": after, "new_rows": {table: after[table] - before[table] for table in before},
        "read_counts": queries, "cold_ms": samples[0], "warm_ms": samples[1:], "warm_median_ms": median(samples[1:]),
        "warm_p95_ms": quantiles(samples[1:], n=100, method="inclusive")[94]})


def worker(checkout, folder, action, warm):
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(map(str, (checkout / "src", ROOT)))}
    subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", action,
                    "--folder", str(folder), "--warm", str(warm)], cwd=folder, env=env, check=True)


def compare(baseline, candidate):
    old_body, new_body = (version["routes"]["classified_records"] for version in (baseline, candidate))
    old_workouts, new_workouts = (version["routes"]["pending_workouts"] for version in (baseline, candidate))
    assert old_body["returned_originals"] == new_body["returned_originals"] == 2
    assert old_workouts["catalogue_total"] == old_workouts["returned_originals"] == 0
    assert new_workouts["catalogue_total"] == 1 and new_workouts["returned_originals"] == 2
    assert old_workouts["input"]["expected_sources"] == new_workouts["input"]["expected_sources"]
    for name, label in (("deep", "深睡"), ("stood", "站立达标")):
        old, new = (record["originals"][name] for record in (old_body, new_body))
        assert {key: value for key, value in old.items() if key != "text"} == {
            key: value for key, value in new.items() if key != "text"}
        assert "读数未记录" in old["text"][0] and label in new["text"][0]
        assert f"原始类别 {new['category_value']}" in new["text"]
    for original in new_workouts["originals"].values():
        assert "疑似重复 · 次数待核对" in original["text"]
        assert "开始时间 2026-11-07 09:00" in original["text"] and "结束时间 2026-11-07 09:30" in original["text"]
    comparisons = {}
    for route in ROUTES:
        old, new = (version["routes"][route] for version in (baseline, candidate))
        assert (old["cutoff"], old["timezone"], old["zip_sha256"]) == (new["cutoff"], new["timezone"], new["zip_sha256"])
        comparisons[route] = {key: new[key] - old[key] for key in ("cold_ms", "warm_median_ms", "warm_p95_ms")}
    return comparisons


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--warm", type=int, default=30)
    parser.add_argument("--worker", choices=("seed", *ROUTES), help=argparse.SUPPRESS)
    parser.add_argument("--folder", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        if args.worker == "seed":
            seed(args.folder)
        else:
            measure(args.folder, args.worker, args.warm)
        return
    if not (args.baseline and args.candidate and args.output and args.warm >= 30):
        parser.error("Provide --baseline, --candidate, --output, and at least 30 warm samples")
    versions = {}
    with TemporaryDirectory(prefix="phase5-drilldown-") as temporary:
        for name, path in (("baseline", args.baseline), ("candidate", args.candidate)):
            checkout = path.resolve()
            revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, text=True).strip()
            product_changes = subprocess.check_output(["git", "status", "--porcelain", "--", "src"],
                                                      cwd=checkout, text=True)
            if product_changes:
                parser.error(f"Product source differs from the recorded commit in {checkout}")
            folder = Path(temporary) / name
            folder.mkdir()
            worker(checkout, folder, "seed", args.warm)
            for route in ROUTES:
                worker(checkout, folder, route, args.warm)
            versions[name] = {"revision": revision, "routes": {
                route: json.loads((folder / f"{route}.json").read_text(encoding="utf-8")) for route in ROUTES}}
    diff = compare(versions["baseline"], versions["candidate"])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_json(args.output, {"environment": {"platform": platform.platform(), "python": platform.python_version(),
        "logical_cpus_visible": len(os.sched_getaffinity(0)), "synthetic_only": True,
        "load": "serial workers; no injected parallel load; shared host load averages recorded",
        "cold": "first target request in a new process and Repository connection; warmed registries and retained OS cache",
        "warm": "same connection and request; inclusive p95; 30 or more samples per version and route",
        "boundary": "one filtered trajectory_page and one exact trajectory_detail per available target; repository setup, SQL tracing, formatting, network and browser excluded",
        "workout_baseline": "the catalogue was empty and no detail existed to time; the timings compare different results",
        "classifications": "frozen identity, revision, source and raw values match; the baseline card mislabels both values as missing",
        "budget": "no established budget for these added routes"}, **versions, "candidate_minus_baseline_ms": diff})


if __name__ == "__main__":
    main()
