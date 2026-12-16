"""Extra synthetic browser controls. Run from the selected product checkout."""

import hashlib
import sys
from contextlib import chdir, closing
from pathlib import Path

from artifacts.decision_425.periods import build as f
from healthzip.training.service import TrainingService
from tests.decision_fixture_421 import (
    BACK,
    BENCH,
    CHEST,
    EQUIPMENT,
    PULLDOWN,
    history_session,
    training_clock,
)


def additional(case):
    if case == "opposed":
        return [
            (day, target, {ex: [dict(reps=count, rir=2)]})
            for day, target, ex, count in [
                (16, CHEST, BENCH, 12),
                (17, BACK, PULLDOWN, 7),
                (21, CHEST, BENCH, 10),
                (22, BACK, PULLDOWN, 9),
                (26, CHEST, BENCH, 8),
                (27, BACK, PULLDOWN, 10),
            ]
        ]
    rows = []
    fourth = (
        dict(rir=2, rir_qualifier="at_least")
        if case == "qualified"
        else dict(rpe=8, rpe_scale="rir_rpe10")
    )
    for d, effort in zip(
        [1, 5, 10, 16, 21, 25],
        [dict(rir=0), dict(rir=1), dict(rir=1), fourth, dict(rir=3), dict(rir=3)],
        strict=True,
    ):
        rows.append((d, CHEST, {BENCH: [dict(reps=10, **effort)]}))
    return rows


def generate(dest, name):
    work = dest / name
    work.mkdir(parents=True)
    db = work / ".local/healthzip.sqlite3"
    with chdir(work), closing(f.Repository(db)) as repo:
        if name == "longtie":
            rows = f.cases()[name]
            f.make(repo, rows)
        else:
            rows = additional(name)
            svc = TrainingService(repo)
            with training_clock("2026-10-01T09:30:00+08:00"):
                for key in (BENCH, PULLDOWN):
                    dev, kind, *_ = EQUIPMENT[key]
                    svc.create_equipment(dev, kind, equipment_id=dev)
            for day, target, sets in rows:
                history_session(svc, dict(day=f"2026-11-{day:02d}", sets=sets), target, "180s")
        f.save(work / "input.json", rows)
        raw = f.independently(db)
        f.save(work / "raw.json", raw)
        for kind, cutoff in [("week", f.WEEK_CUTOFF), ("month", f.MONTH_CUTOFF)]:
            if kind == "week" and name != "opposed":
                continue
            doc, summary = f.issue(repo, cutoff)
            data = doc["markdown"].encode()
            f.save(work / (kind + "-summary.json"), summary)
            f.save(
                work / (kind + ".json"),
                dict(
                    report=doc["report_id"],
                    version=doc["version"],
                    cutoff=cutoff,
                    sha256=hashlib.sha256(data).hexdigest(),
                ),
            )
            (work / (kind + ".md")).write_bytes(data)
            assert f.load_report(repo, doc["report_id"])["markdown"].encode() == data
            assert f.independently(db) == raw
            print(
                name, kind, len(raw), [s["titles"] for s in summary["graph"]["scopes"]], flush=True
            )


if __name__ == "__main__":
    for case in sys.argv[2:] or ["opposed", "qualified", "rpe", "longtie"]:
        generate(Path(sys.argv[1]).resolve(), case)
