"""Time isolated synthetic November reports and verify every signed download."""
import argparse
import hashlib
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from healthzip.analytics.cache import clear
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period


def measure(source, out, scenario):
    db = out / (scenario + ".db")
    path = source / (scenario + ".sqlite3")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as src:
        if src.execute("SELECT file_sha256 FROM import_batch").fetchall() != [("synthetic-personal-two-years-27112026",)]:
            raise ValueError("expected_generated_synthetic_fixture")
        with closing(sqlite3.connect(db)) as dest:
            src.backup(dest)
    clear()
    with closing(Repository(db)) as repo:
        cutoff = "2026-12-01T00:00:00+08:00" if scenario == "targets" else "2026-11-22T00:00:00+08:00"
        inputs = {"cutoff_time": cutoff, "timezone": "Asia/Shanghai", "selection_context": {}}
        options = dict(period="month", report_month="2026-11", knowledge_root=out / "absent")
        generation, reopen, ids = [], [], set()
        for i in range(31):
            start = time.monotonic()
            signed = create_report(repo, inputs, **options)
            generation.append(time.monotonic() - start)
            if i == 0:
                report = signed
            assert signed["markdown"] == report["markdown"] and signed["report_id"] not in ids
            ids.add(signed["report_id"])
        for i in range(31):
            start = time.monotonic()
            r = load_report(repo, report["report_id"])
            reopen.append(time.monotonic() - start)
            assert r["markdown"] == report["markdown"]
        if scenario == "targets":
            s = read_multi_period(repo, r, fields=("observation_summary",))["observation_summary"]
            assert len(s["records"]) == len({p["id"] for p in s["records"]}) == 918
            assert all("原组 " + p["id"] + " · 修订 " + str(p["revision"]) in r["markdown"] for p in s["records"])
        receipt = dict(synthetic_only=True, model_requests=0, external_knowledge=False, timing_scope="service",
            scenario=scenario, version=r["version"], health=repo.one("SELECT count(*) FROM health_sample")[0],
            sets=repo.one("SELECT count(*) FROM strength_set")[0], targets=len(r.get("muscle_judgments", [])),
            records=(r["multi_period"].get("observation_summary") or {}).get("record_count"),
            bytes=len(r["markdown"].encode()), sha=hashlib.sha256(r["markdown"].encode()).hexdigest(),
            cold_s=generation[0], warm_s=generation[1:], hot_generation_p95=sorted(generation[1:])[28],
            reopen_s=reopen, hot_reopen_p95=sorted(reopen[1:])[28], identical_downloads=True)
        print(scenario, receipt["cold_s"], receipt["hot_reopen_p95"], flush=True)
        (out / (scenario + ".json")).write_text(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    for name in ("targets", "personal"):
        measure(args.source, args.out, name)
