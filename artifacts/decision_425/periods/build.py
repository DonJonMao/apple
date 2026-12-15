"""Use a fresh private directory per case. Never connect to the local application database."""

import argparse
import hashlib
import json
import sqlite3
from contextlib import chdir, closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_catalog import report_finding_links
from healthzip.workflows.report_objects import read_multi_period
from tests.muscle_judgment_fixture import BENCH as B
from tests.muscle_judgment_fixture import (
    CHEST,
    EQUIPMENT,
    MONTH_CUTOFF,
    WEEK_CUTOFF,
    _condition,
    _selection,
    import_sleep,
    training_clock,
)
from tests.muscle_judgment_fixture import FLY as F
from tests.muscle_judgment_fixture import INCLINE as I
from tests.report_fixture_421 import issue


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str) + "\n")


def cases():
    items = {}

    def row(d, values, h=18, **kwargs):
        return dict(day=d, hour=h, entries=values, **kwargs)

    def seq(*xs):
        return [row(d, [(B, [v])], h, **opts) for d, v, h, opts in xs]

    early = [(16, 8, 18, {}), (21, 9, 18, {})]
    for k, a, b in [("tie", 5, 13), ("reverse", 13, 5), ("other", 6, 12), ("equal", 8, 8)]:
        items[k] = seq(*early, (25, a, 18, {}), (25, b, 18, {}))
    items["barrier"] = seq(
        (12, 11, 18, {}),
        (16, 8, 18, {}),
        (18, 9, 18, {}),
        (24, 10, 18, {}),
        (25, 5, 18, {}),
        (25, 13, 18, {}),
    )
    items["three"] = items["tie"] + [row(25, [(B, [7])])]
    items["later"] = items["tie"] + [row(28, [(B, [7])])]
    items["later2"] = items["later"] + [row(29, [(B, [6])])]
    items["offset"] = items["tie"][:-1] + [row(25, [(B, [13])], 10, utc=True)]
    items["tieload"] = items["tie"][:-1] + [row(25, [(B, [13])], load=65)]
    items["sleeptie"] = [
        dict(x, sleep=450 - 15 * n) if n < 3 else x for n, x in enumerate(items["tie"])
    ]
    for k, a, b in [("morning", 5, 13), ("evening", 13, 5)]:
        items[k] = seq((25, b, 20, {}), (25, a, 7, {}))
    items["confirm"] = seq((25, 8, 18, {"unknown": True}), (26, 10, 18, {}), (28, 11, 18, {}))
    items["missing"] = seq((25, 8, 18, {}), (26, 10, 18, {}), (28, 11, 18, {"unknown": True}))
    items["repeat"] = seq(
        (24, 7, 18, {}), (25, 8, 18, {"unknown": True}), (26, 10, 18, {}), (28, 11, 18, {})
    )
    for k, orders, reps in [
        ("order", [0, 1, 1], [12, 9, 8]),
        ("forward", [1, 0, 0], [12, 9, 8]),
        ("again", [0, 1, 0, 0], [12, 9, 10, 7]),
        ("steady", [0, 1, 1], [12, 9, 9]),
        ("recover", [0, 1, 1], [12, 9, 11]),
        ("duplicate", [0, 1, 1], [12, 9, 8]),
    ]:
        recs = []
        for d, o, r in zip([16, 21, 25, 28], orders, reps):
            vals = [(I, [r]), (F, [12])][:: (-1 if o else 1)]
            if k == "duplicate":
                vals.append((F, [11]))
            recs.append(row(d, vals))
        items[k] = recs
    for k in (
        "dense",
        "incline",
        "two",
        "short",
        "solo",
        "only",
        "many",
        "moved",
        "split",
        "effort",
        "longtie",
        "mixed",
    ):
        rows = []
        for n, d in enumerate([1, 3, 5, 7, 9, 11, 13, 15, 17, 19, 21, 23, 25]):
            trend = [9, 11, 10, 12, 11, 12, 13, 14, 15, 12, 10, 9, 8][n]
            if k == "many":
                trend = 20 - n
            first = [trend, 12 if n < 12 else 9, 9 if n < 12 else 7]
            incl = [10 + (n > 11), 10, 9 + (n > 10)]
            if k == "incline":
                first[0] = 10
                incl[1] = trend
            if k == "two":
                incl[1] = trend
            if k == "mixed":
                first[1] = 9 + (n == 12)
            vals = [(B, first), (I, incl), (F, [12, 12, 12])]
            if k == "short":
                vals = vals[:1]
            if k == "solo":
                vals = [(B, [trend])]
            if k == "only":
                vals = [(B, first), (I, [10] * 3), (F, [12] * 3)]
            if k == "longtie":
                vals = [(ex, values * 2) for ex, values in vals]
            rows.append(
                row(
                    d,
                    vals,
                    alternate=k == "split" and d == 25,
                    load=65 if k == "moved" and d == 25 else None,
                    rir=1 if k == "effort" and d == 25 else 2,
                )
            )
        if k == "longtie":
            rows.append(row(25, [(B, [13, 9, 7, 8, 7, 7]), (I, [10] * 6), (F, [12] * 6)]))
        items[k] = rows
    return items


def make(repo, rows):
    svc = TrainingService(repo)
    with training_clock("2026-10-01T09:30:00+08:00"):
        for ex in [B, I, F]:
            dev, kind, *_ = EQUIPMENT[ex]
            for key in (dev, dev + "-alternate"):
                svc.create_equipment(key, kind, equipment_id=key)
    ids = []
    for row in rows:
        start = datetime(
            2026,
            11,
            row["day"],
            row["hour"],
            tzinfo=timezone(timedelta(hours=0 if row.get("utc") else 8)),
        )
        if row.get("sleep"):
            import_sleep(repo, start, row["sleep"])
        with training_clock(start) as now:
            s = svc.start_session(
                "周末与晚间合成记录",
                started_at=start.isoformat(),
                session_goals={"muscle_target_ids": [CHEST]},
            )
            for idx, (ex, vals) in enumerate(row["entries"]):
                unknown = row.get("unknown")
                cond = {} if unknown else _condition(ex, row.get("alternate", False) and ex == B)
                _, _, basis, unit, load = EQUIPMENT[ex]
                if row.get("load") and ex == B:
                    load = row["load"]
                targets = (
                    None
                    if unknown
                    else {
                        **_selection(CHEST, 1 if idx == 0 else None),
                        "sets": [
                            dict(
                                load_value=load,
                                load_unit=unit,
                                load_basis=basis,
                                reps_min=8,
                                reps_max=12,
                            )
                        ]
                        * len(vals),
                    }
                )
                entry = svc.add_exercise(s["id"], ex, cond, targets, populate_sets=False)
                for v in vals:
                    now[0] += timedelta(minutes=3)
                    a = svc.add_set(entry["id"], dict(set_type="work", completion_state="draft"))
                    from_time = now[0].isoformat()
                    now[0] += timedelta(seconds=36)
                    r = svc.edit_set(
                        a["set_uuid"],
                        dict(
                            completion_state="completed",
                            reps=v,
                            rir=row.get("rir", 2),
                            load_unit=unit,
                            load_value=load,
                            started_at=from_time,
                            ended_at=now[0].isoformat(),
                            quality_status="acceptable",
                            pain_flag=False,
                        ),
                        base_revision=a["revision"],
                    )
                    ids.append(r["set_uuid"])
            now[0] += timedelta(minutes=1)
            svc.end_session(s["id"], ended_at=now[0].isoformat())
    return ids


def independently(db):
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as c:
        c.row_factory = sqlite3.Row
        return {
            r["set_uuid"]: dict(r)
            for r in c.execute(
                "select set_uuid,revision,reps,load_value,load_unit,ended_at,session_id,session_exercise_id from strength_set"
            )
        }


def batch(out, case, rows):
    out.mkdir(parents=True)
    db = out / ".local/healthzip.sqlite3"
    with chdir(out), closing(Repository(db)) as repo:
        ids = make(repo, rows)
        raw = independently(db)
        assert len(raw) == len(ids) and set(raw) == set(ids)
        save(out / "raw.json", raw)
        for period, cut in [("month", MONTH_CUTOFF), ("week", WEEK_CUTOFF)]:
            if period == "week" and case not in {
                "tie",
                "offset",
                "reverse",
                "later",
                "tieload",
                "morning",
                "evening",
                "confirm",
                "missing",
                "order",
                "sleeptie",
                "barrier",
                "steady",
            }:
                continue
            doc, summary = issue(repo, cut)
            graph = summary["graph"]
            signed = doc["markdown"]
            assert load_report(repo, doc["report_id"])["markdown"] == signed
            assert independently(db) == raw
            for uid, m in graph["marks"].items():
                r = raw[uid]
                assert (r["revision"], r["reps"]) == (m["revision"], m["value"])
            (out / (period + ".md")).write_text(signed)
            links = report_finding_links(repo, doc)
            save(
                out / (period + ".json"),
                dict(
                    report=doc["report_id"],
                    summary=summary,
                    links=links,
                    strength=read_multi_period(repo, doc, fields=("strength",))["strength"],
                    sha256=hashlib.sha256(signed.encode()).hexdigest(),
                ),
            )
            print(
                case,
                period,
                len(raw),
                [s["titles"] for s in graph["scopes"]],
                summary["brief"]["action"],
                flush=True,
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("directory", type=Path)
    p.add_argument("selection", nargs="*")
    a = p.parse_args()
    for k, r in cases().items():
        if a.selection and k not in a.selection:
            continue
        batch(a.directory.resolve() / k, k, r)
