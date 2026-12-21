"""Replay independent intent schedules against an explicitly selected Python source tree."""

from __future__ import annotations

import argparse
import hashlib
import json
import resource
import sqlite3
import statistics
import sys
import time
from collections import Counter, defaultdict
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from bench_inputs import ACTIONS, BASIS, CASES, SLEEP, inputs, verify

from healthzip.analytics.cache import clear
from healthzip.db.backup import backup_database, restore_database
from healthzip.db.repository import Repository
from healthzip.importers.incremental import import_json_payload
from healthzip.training import TrainingService
from healthzip.training.session_review import capture_request, issue_review
from healthzip.ui.training_bridge import build_snapshot
from healthzip.workflows.period_report import REPORT_VERSION, create_report, load_report
from healthzip.workflows.report_catalog import (
    report_finding_links,
    trajectory_detail,
    trajectory_page,
)
from healthzip.workflows.report_objects import audit_bundle, reconstruct_report


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, default=str, sort_keys=True))


class Clock(datetime):
    """Only this process's application clocks move. SQLite transactions remain real."""

    current = datetime.fromisoformat("2026-10-01T08:00:00+08:00")

    @classmethod
    def now(cls, tz=None):
        cls.current += timedelta(microseconds=100)
        return cls.current.astimezone(tz)


@contextmanager
def simulated():
    with ExitStack() as patches:
        for where in (
            "db.publication",
            "training.semantics",
            "importers.incremental",
            "workflows.period_report",
        ):
            patches.enter_context(patch("healthzip." + where + ".datetime", Clock))
        yield


def night(repo, day):
    stop = day.replace(hour=7)
    first = stop - timedelta(minutes=SLEEP[day.day])
    Clock.current = stop + timedelta(minutes=5)
    key = day.date().isoformat()
    data = {
        "id": f"sleep-{key}",
        "type": "HKCategoryTypeIdentifierSleepAnalysis",
        "value": "HKCategoryValueSleepAnalysisAsleep",
        "start": first.isoformat(),
        "end": stop.isoformat(),
        "sourceName": "合成计时器",
        "sourceVersion": "synthetic-1",
        "device": "synthetic-watch",
        "protocol_id": "synthetic-watch-1",
        "event_time_precision": "instant",
        "sleep_episode": {
            "id": f"night-{key}",
            "start": first.isoformat(),
            "end": stop.isoformat(),
            "classification": "main",
            "complete": True,
            "origin": "source_session",
            "declared_at": (stop + timedelta(minutes=1)).isoformat(),
        },
    }
    # The source-revision trigger also asks SQLite for its observation time.
    # Only override that connection's clock during the synthetic import.
    with closing(sqlite3.connect(":memory:")) as helper:

        def local_sql_clock(fmt, value):
            supplied = Clock.now().isoformat() if value == "now" else value
            return helper.execute("SELECT strftime(?,?)", (fmt, supplied)).fetchone()[0]

        repo.conn.create_function("strftime", 2, local_sql_clock)
        result = import_json_payload(
            {"samples": [data]}, repo, source_name="bench", source_kind="canonical"
        )
    assert result.new == 1, result


def add_move(svc, sid, xid, exercise):
    target, kind, _ = ACTIONS[exercise]
    condition = dict(
        equipment_instance_id="bench-" + kind,
        equipment_type=kind,
        load_basis=BASIS[kind],
        load_basis_confirmed=True,
        settings_confirmed=True,
        side="both",
        repetition_semantics="simultaneous",
        rom_protocol="full",
        settings={"angle": 0},
        reference_protocol={
            "protocol_id": "standard",
            "version": "1",
            "reference_policy_id": "first_work_set",
            "effort_protocol": "self_reported_RIR",
            "tempo": "controlled",
            "rest_protocol": "180s",
        },
    )
    goals = {
        "muscle_target_ids": [target],
        "outcome_selections": [
            {
                "domain_id": "local_muscular_endurance",
                "revision": "1",
                "target_source": "user_explicit",
                "effective_from": "2026-10-01T00:00:00+08:00",
            }
        ],
    }
    svc.add_exercise(
        sid,
        "psa.ex." + exercise,
        condition,
        targets=goals,
        populate_sets=False,
        session_exercise_id=xid,
        event_id=xid + "-add",
    )


def populate(db, case, clock, folder):
    sessions, records = inputs(case)
    save(folder / "intent.json", dict(sessions=sessions, records=records))
    Clock.current = datetime.fromisoformat("2026-10-01T08:00:00+08:00")
    with closing(Repository(db)) as repo:
        svc = TrainingService(repo)
        for kind in sorted(BASIS):
            svc.create_equipment(
                "合成 " + kind, kind, equipment_id="bench-" + kind, event_id="make-" + kind
            )
        for sid, start, moves, end in sessions:
            if case == "body":
                night(repo, datetime.fromisoformat(start))
            Clock.current = datetime.fromisoformat(start)
            targets = list(dict.fromkeys(ACTIONS[ex][0] for _, ex, _ in moves))
            with clock.measure("start_session"):
                svc.start_session(
                    sid,
                    session_id=sid,
                    started_at=start,
                    event_id=sid + "-start",
                    session_goals={"muscle_target_ids": targets},
                )
            for xid, exercise, ids in moves:
                with clock.measure("add_exercise"):
                    add_move(svc, sid, xid, exercise)
                for uid in ids:
                    row = records[uid]
                    Clock.current = datetime.fromisoformat(row["ended_at"]) + timedelta(seconds=1)
                    actual = {
                        k: row[k]
                        for k in (
                            "started_at",
                            "ended_at",
                            "reps",
                            "load_value",
                            "load_unit",
                            "rir",
                            "rest_recorded_s",
                            "rest_recorded_method",
                            "quality_status",
                            "pain_flag",
                        )
                        if row[k] is not None
                    }
                    with clock.measure("add_set"):
                        svc.add_set(
                            xid,
                            {**actual, "completion_state": "completed", "set_type": "work"},
                            set_id=uid,
                            event_id=row["event_id"],
                        )
            Clock.current = datetime.fromisoformat(end)
            with clock.measure("end_session"):
                svc.end_session(sid, ended_at=end, event_id=sid + "-end")
        assert svc.count_sessions() == len(sessions)
    return records


class Timings:
    def __init__(self, folder):
        self.folder = folder
        self.raw = defaultdict(list)
        self.sql = {}
        self.sizes = []

    @contextmanager
    def measure(self, tag):
        start = time.perf_counter()
        try:
            yield
        finally:
            self.raw[tag].append(time.perf_counter() - start)

    def save(self):
        measures = {}
        for kind, raw in self.raw.items():
            measures[kind] = dict(
                n=len(raw), median_s=statistics.median(raw), max_s=max(raw), raw_s=raw
            )
            if len(raw) >= 20:
                measures[kind]["p95_s"] = sorted(raw)[(len(raw) * 95 + 99) // 100 - 1]
        result = {
            "version": REPORT_VERSION,
            "executable": sys.executable,
            "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "measures": measures,
            "sql": self.sql,
            "sizes": self.sizes,
        }
        save(self.folder / "timing.json", result)
        print(
            self.folder.name,
            [(k, round(v["median_s"], 5)) for k, v in measures.items()],
            flush=True,
        )


def issue(repo, folder, tag, clock, hot):
    steps = []
    label = "hot" if hot else "cold"
    with clock.measure(label):
        doc = create_report(
            repo,
            {"cutoff_time": "2026-12-01T00:00:00+08:00", "timezone": "Asia/Shanghai"},
            period="month",
            report_month="2026-11",
            knowledge_root=folder / "absent",
            progress=steps.append,
            request_id=tag,
        )
    if hot:
        assert not steps, steps
    return doc


def inspect_links(repo, doc, links, records, clock):
    rid = doc["report_id"]
    with clock.measure("report_home"):
        directory = trajectory_page(repo, rid)
    assert directory["total"] > 0
    checked = set()
    locations = set()
    for link in links.values():
        if link["series_id"] in checked:
            continue
        checked.add(link["series_id"])
        with clock.measure("original_group"):
            result = trajectory_detail(
                repo,
                rid,
                link["series_id"],
                date=link["date"],
                session_id=link["session_id"],
                record_ref=link["record_ref"],
            )
        (item,) = result["items"]
        uid = link["record_ref"]
        assert item["record_ref"] == item["row"]["set_uuid"] == uid
        assert item["row"]["revision"] == records[uid]["revision"]
        assert item["row"]["reps"] == records[uid]["reps"]
        locations.add(uid)
    return sorted(locations)


def review(repo, clock, folder, records):
    svc = TrainingService(repo)
    task = next(iter(records.values()))["exercise_id"].removeprefix("psa.ex.")
    svc.start_session(
        "下一场",
        started_at=Clock.now().isoformat(),
        session_id="next",
        session_goals={"muscle_target_ids": [ACTIONS[task][0]]},
    )
    add_move(svc, "next", "next-action", task)
    svc.add_set(
        "next-action", {"set_type": "work", "completion_state": "draft"}, set_id="next-draft"
    )
    Clock.current += timedelta(minutes=1)
    with clock.measure("before_training"):
        request = capture_request(
            repo, "next", request_id="bench-review", knowledge_root=folder / "absent"
        )
        result = issue_review(repo, request)
    save(folder / "before-training.json", result)
    assert result.get("review_id"), result.get("status")
    assert not svc.get_set("next-draft").get("reps")
    return result["review_id"]


def explain(repo, folder, uid):
    plans = {}
    for name, statement in {
        "set": "SELECT * FROM strength_set WHERE set_uuid=? AND user_id='local'",
        "dispute": "SELECT id FROM training_conflict WHERE user_id='local' AND entity_type='set' "
        "AND entity_id=? AND resolved_by_event_id IS NULL",
        "history": "SELECT event_id FROM training_event WHERE entity_type='set' AND entity_id=? "
        "AND user_id='local' AND status='applied' ORDER BY rowid DESC LIMIT 1",
        "publication": "SELECT sequence FROM fact_publication WHERE published_us<=? AND input_change=1 "
        "ORDER BY published_us DESC LIMIT 1",
    }.items():
        plans[name] = [
            tuple(r) for r in repo.conn.execute("EXPLAIN QUERY PLAN " + statement, (uid,))
        ]
    save(folder / "plans.json", plans)


def run(case, folder, repeat):
    clock = Timings(folder)
    folder.mkdir()
    source = folder / "source.db"
    with simulated():
        records = populate(source, case, clock, folder)
        checks = []
        for i in range(repeat):
            Clock.current = datetime.fromisoformat("2026-12-02T12:00:00+08:00")
            trial = folder / f"trial{i}.db"
            with clock.measure("backup"):
                saved = backup_database(source, folder / f"backup{i}.db")
            with clock.measure("restore"):
                restore_database(saved, trial)
            clear()
            with clock.measure("open"):
                repo = Repository(trial)
            with closing(repo):
                with clock.measure("home"):
                    snap = build_snapshot(repo, {"month": "2026-11", "selected_date": "2026-11-17"})
                assert snap["month"] == "2026-11"
                doc = issue(repo, folder, case + "-cold", clock, False)
                rid = doc["report_id"]
                print(case, i, "issued", rid, flush=True)
                with clock.measure("details"):
                    detail = load_report(repo, rid, include_details=True)
                links = report_finding_links(repo, doc)
                if not i:
                    save(folder / "summary.json", detail["multi_period"]["observation_summary"])
                    save(folder / "raw.json", detail["multi_period"]["raw_training_records"])
                    save(folder / "links.json", links)
                    (folder / "month.md").write_text(doc["markdown"])
                summary = detail["multi_period"]["observation_summary"]
                check, lookup = verify(
                    case,
                    records,
                    summary,
                    detail["multi_period"]["raw_training_records"],
                    links,
                    doc["markdown"],
                )
                check["download_sha256"] = hashlib.sha256(doc["markdown"].encode()).hexdigest()
                if i == 0:
                    check["opened_groups"] = inspect_links(repo, doc, lookup, records, clock)
                check["report_id"] = rid
                checks.append(check)
                for j in range(3):
                    hot = issue(repo, folder, f"{case}-hot-{j}", clock, True)
                    assert hot["content_signature"] == doc["content_signature"]
                    assert hot["report_id"] == rid
                    assert hot["markdown"].encode() == doc["markdown"].encode()
                with clock.measure("audit"):
                    assert reconstruct_report(audit_bundle(repo, rid)) == detail
            with closing(Repository(trial)) as reopened:
                with clock.measure("reopen"):
                    assert load_report(reopened, rid)["markdown"] == doc["markdown"]
                clock.sizes.append(
                    {
                        "db_before": source.stat().st_size,
                        "db_after": trial.stat().st_size,
                        "backup": saved.stat().st_size,
                    }
                )
                if not i:
                    explain(reopened, folder, next(iter(records)))
                    check["review_id"] = review(reopened, clock, folder, records)
                    assert load_report(reopened, rid, include_details=True) == detail
                    queries = Counter()

                    def trace(sql):
                        queries[sql.partition(" ")[0].upper()] += 1

                    reopened.conn.set_trace_callback(trace)
                    build_snapshot(reopened, {"month": "2026-11", "selected_date": "2026-11-17"})
                    clock.sql["home"] = dict(queries)
                    queries.clear()
                    load_report(reopened, rid)
                    clock.sql["reopen"] = dict(queries)
                    reopened.conn.set_trace_callback(None)
                save(folder / "checks.json", checks)
            print(case, trial.stat().st_size, "bytes", flush=True)
    clock.save()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeat", default=1, type=int)
    parser.add_argument("cases", nargs="*")
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    source = Path(sys.modules["healthzip"].__file__).resolve().parent
    assert source == (Path.cwd() / "src/healthzip").resolve()
    save(
        args.output / "environment.json",
        {
            "python": sys.version,
            "source": str(source),
            "sqlite": sqlite3.sqlite_version,
            "repeat": args.repeat,
            "source_digest": {
                p: hashlib.sha256((source / p).read_bytes()).hexdigest()
                for p in (
                    "workflows/period_report.py",
                    "db/publication.py",
                    "training/ledger.py",
                    "training/service.py",
                )
            },
        },
    )
    for case in args.cases or CASES:
        run(case, args.output / case, args.repeat)


if __name__ == "__main__":
    main()
