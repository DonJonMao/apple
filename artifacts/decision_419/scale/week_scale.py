"""Time isolated synthetic November weekly reports and verify every signed download."""

import argparse
import hashlib
import json
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from healthzip.analytics.cache import clear
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period, read_object


def check_week(repo, report, scenario):
    """Cross-check the two denominators and every linked group against the frozen calendar."""
    calendar = report["calendar_facts"]
    prior, current = calendar["periods"][-2:]
    assert current["role"] == "current" and calendar["period"] == report["period"] == "week"
    start = datetime.fromisoformat(report["report_window"]["start"])
    end = datetime.fromisoformat(report["report_window"]["observed_end"])
    assert start.date().isoformat() == report["week_start"]
    training = current["training"]
    expected = set(training["work_set_ids"])
    assert len(expected) == training["work_set_count"] == (213 if scenario == "targets" else 16)
    result = {
        "window": report["report_window"],
        "calendar_work_sets": len(expected),
        "calendar_sessions": training["actual_session_count"],
        "prior_week_work_sets": prior["training"]["work_set_count"],
    }
    if scenario != "targets":
        return result
    summary = read_multi_period(repo, report, fields=("observation_summary",))[
        "observation_summary"
    ]
    points = {p["id"]: p for p in summary["records"]}
    assert (
        len(points)
        == len(summary["records"])
        == report["multi_period"]["observation_summary"]["record_count"]
    )
    in_week = {i for i, p in points.items() if p["phase"] == "in_period"}
    references = set(points) - in_week
    assert expected == in_week and references
    assert summary["coverage"]["recorded_work_sets"] == len(expected)
    assert summary["coverage"]["sessions"] == training["actual_session_count"]
    assert {points[i]["session_id"] for i in in_week} == set(training["actual_session_ids"])
    assert all(start <= datetime.fromisoformat(points[i]["occurred_at"]) < end for i in in_week)
    assert all(datetime.fromisoformat(points[i]["occurred_at"]) < start for i in references)
    linked = {ref for e in summary["evidence"] for ref in e["refs"]}
    assert linked == points.keys()
    scoped = set()
    groups = {}
    for date, ref in calendar["days"].items():
        if not any(p["date"] == date for p in points.values()):
            continue
        day = read_object(repo, ref)
        for session in day["sessions"]:
            for action in session["actions"]:
                for group in action["groups"]:
                    if group["set_type"] == "work" and group["completion_state"] == "completed":
                        uid = group["set_uuid"]
                        groups[uid] = group
                        if action["goals"]["muscle_target_ids"]:
                            scoped.add(uid)
    prior_sets = set(prior["training"]["work_set_ids"])
    assert references.intersection(prior_sets) == prior_sets.intersection(scoped)
    for uid, point in points.items():
        raw = groups[uid]
        assert point["session_id"] == raw["session_id"]
        assert point["session_exercise_id"] == raw["session_exercise_id"]
        assert point["revision"] == raw["revision"] and point["value"] == raw["reps"]
        assert point["source_event_id"] == raw["source_training_event_id"]
        assert (
            point["occurred_at"] == raw["ended_at"] and point["available_at"] == raw["available_at"]
        )
        assert f"原组 {uid} · 修订 {point['revision']}" in report["markdown"]
    return {
        **result,
        "observed_work_sets": len(in_week),
        "comparison_references": len(references),
        "references_in_prior_week": len(references & prior_sets),
        "older_references": len(references - prior_sets),
        "distinct_evidence_links": len(linked),
        "verified_original_revisions": len(points),
    }


def measure(source, out, scenario):
    db = out / (scenario + ".db")
    path = source / (scenario + ".sqlite3")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as src:
        if src.execute("SELECT file_sha256 FROM import_batch").fetchall() != [
            ("synthetic-personal-two-years-27112026",)
        ]:
            raise ValueError("expected_generated_synthetic_fixture")
        with closing(sqlite3.connect(db)) as dest:
            src.backup(dest)
    clear()
    with closing(Repository(db)) as repo:
        cutoff = (
            "2026-12-01T00:00:00+08:00" if scenario == "targets" else "2026-11-22T00:00:00+08:00"
        )
        inputs = {"cutoff_time": cutoff, "timezone": "Asia/Shanghai", "selection_context": {}}
        options = dict(
            period="week",
            week_start="2026-11-23" if scenario == "targets" else "2026-11-16",
            knowledge_root=out / "absent",
        )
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
        audit = check_week(repo, r, scenario)
        receipt = dict(
            audit=audit,
            synthetic_only=True,
            model_requests=0,
            external_knowledge=False,
            timing_scope="service",
            scenario=scenario,
            version=r["version"],
            health=repo.one("SELECT count(*) FROM health_sample")[0],
            sets=repo.one("SELECT count(*) FROM strength_set")[0],
            targets=len(r.get("muscle_judgments", [])),
            records=(r["multi_period"].get("observation_summary") or {}).get("record_count"),
            bytes=len(r["markdown"].encode()),
            sha=hashlib.sha256(r["markdown"].encode()).hexdigest(),
            cold_s=generation[0],
            warm_s=generation[1:],
            hot_generation_p95=sorted(generation[1:])[28],
            reopen_s=reopen,
            hot_reopen_p95=sorted(reopen[1:])[28],
            identical_downloads=True,
        )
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
