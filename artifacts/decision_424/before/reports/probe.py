"""Reproduce with PYTHONPATH including checkout src, root and tests/training."""

import json
import sys
from contextlib import chdir, closing
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from tests.decision_fixture_421 import (
    BENCH,
    CHEST,
    EQUIPMENT,
    MONTH_CUTOFF,
    WEEK_CUTOFF,
    plan_items,
    training_clock,
)
from tests.report_fixture_421 import issue

FIELDS = {"duration": "duration_s", "distance": "distance_m", "repetitions": "reps"}
NAMES = {"duration": "合成杠铃静止支撑", "distance": "合成负重行走"}
OUT = Path(sys.argv[1]).resolve()
OUT.mkdir(exist_ok=True, parents=True)


def seed(repo, specs):
    svc = TrainingService(repo)
    exercises = {"repetitions": BENCH}
    with training_clock("2026-10-01T12:00:00+08:00"):
        key, kind, basis, unit, load = EQUIPMENT[BENCH]
        svc.create_equipment(key, kind, equipment_id=key)
        for mode, name in NAMES.items():
            exercises[mode] = svc.create_exercise(
                name, mode, kind, basis, side="bilateral"
            )["exercise_id"]
    raw = []
    plan = plan_items((BENCH,), CHEST, "180s")[0]
    for day, modes in specs:
        start = datetime.fromisoformat(f"2026-11-{day:02d}T18:00:00+08:00")
        with training_clock(start) as clock:
            session = svc.start_session(
                "合成训练",
                started_at=start.isoformat(),
                session_goals={"muscle_target_ids": [CHEST]},
            )
            for i, (mode, value, option) in enumerate(modes):
                targets = dict(plan["targets"])
                if mode != "repetitions":
                    targets["sets"] = [
                        dict(
                            load_value=load,
                            load_unit=unit,
                            load_basis=basis,
                            **{FIELDS[mode]: 45},
                        )
                    ]
                inst = svc.add_exercise(
                    session["id"],
                    exercises[mode],
                    plan["condition"],
                    targets,
                    populate_sets=False,
                )
                at = start + timedelta(minutes=3 + 5 * i)
                clock[0] = at - timedelta(minutes=1)
                draft = svc.add_set(
                    inst["id"],
                    {
                        "set_type": "work",
                        "completion_state": "draft",
                        "reference_set": True,
                    },
                )
                clock[0] = at + timedelta(seconds=90)
                fields = {
                    "completion_state": "completed",
                    "load_unit": unit,
                    "load_value": load,
                    "started_at": at.isoformat(),
                    "ended_at": clock[0].isoformat(),
                    "quality_status": "acceptable",
                    "rir": 2,
                    "pain_flag": False,
                }
                fields.update({FIELDS[mode]: value, **option})
                row = svc.edit_set(
                    draft["set_uuid"], fields, base_revision=draft["revision"]
                )
                original = svc.get_set(row["set_uuid"])
                assert original["condition"]["measurement_mode"] == mode
                raw.append(
                    {
                        "mode": mode,
                        **{
                            k: original.get(k)
                            for k in (
                                "set_uuid",
                                "revision",
                                "session_id",
                                "ended_at",
                                "completion_state",
                                "stop_reason",
                                "load_value",
                                "load_unit",
                                "pain_flag",
                                "rir",
                                "rir_qualifier",
                                "reps",
                                "duration_s",
                                "distance_m",
                            )
                        },
                    }
                )
            clock[0] += timedelta(minutes=3)
            svc.end_session(session["id"], ended_at=clock[0].isoformat())
    return raw


def run(name, specs):
    dest = OUT / name
    dest.mkdir(exist_ok=True)
    with (
        TemporaryDirectory() as tmp,
        chdir(tmp),
        closing(Repository(Path(tmp) / "test.sqlite")) as repo,
    ):
        raw = seed(repo, specs)
        dump(dest / "raw.json", raw)
        for period, cutoff in (("week", WEEK_CUTOFF), ("month", MONTH_CUTOFF)):
            doc, summary = issue(repo, cutoff)
            stored = load_report(repo, doc["report_id"], include_details=True)
            assert doc["markdown"] == stored["markdown"]
            assert summary == stored["multi_period"]["observation_summary"]
            (dest / f"{period}.md").write_text(doc["markdown"], encoding="utf-8")
            dump(
                dest / f"{period}.json",
                {
                    "doc": {
                        "report_id": doc["report_id"],
                        "reading_view": {
                            "version": doc.get("reading_view", {}).get("version")
                        },
                    },
                    **{
                        k: summary.get(k)
                        for k in (
                            "brief",
                            "graph",
                            "coverage",
                            "stopped_sets",
                            "period",
                            "window",
                            "last_training_date",
                            "version",
                        )
                    },
                },
            )
            print(name, period, summary["brief"]["finding"], flush=True)


def dump(p, obj):
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def stop(reason):
    return {"completion_state": "aborted", "stop_reason": reason, "rir": None}


def bench(value, **kwargs):
    return ("repetitions", value, kwargs)


CASES = {
    "missing": [
        (21, [bench(9)]),
        (24, [bench(10)]),
        (27, [bench(None, **stop("unknown"))]),
    ],
    "zero": [(21, [bench(9)]), (24, [bench(10)]), (27, [bench(0, **stop("unknown"))])],
    "nonzero": [
        (21, [bench(9)]),
        (24, [bench(10)]),
        (27, [bench(4, **stop("unknown"))]),
    ],
    "reasons": [
        (21, [bench(9)]),
        (24, [bench(10)]),
        (25, [bench(6, **stop("plan_target"))]),
        (26, [bench(7, **stop("target_rir"))]),
        (27, [bench(4, **stop("volitional_failure"))]),
    ],
    "timed": [
        (21, [("duration", 36, {}), ("distance", 35, {})]),
        (24, [("duration", 41, {}), ("distance", 44, {})]),
        (
            27,
            [("duration", 17, stop("technical_limit")), ("distance", 23, stop("pain"))],
        ),
    ],
    "weight": [
        (21, [bench(8)]),
        (24, [bench(10)]),
        (25, [bench(2, **stop("pain"))]),
        (27, [bench(15, load_value=40)]),
    ],
    "interval": [
        (21, [bench(10, rir=3)]),
        (24, [bench(10, rir=2, rir_qualifier="at_least")]),
        (27, [bench(10, rir=1, rir_qualifier="at_least")]),
    ],
}
for name in sys.argv[2:] or CASES:
    run(name, CASES[name])
