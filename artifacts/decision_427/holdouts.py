"""Two reserved challenges, plus shifted, renamed, key-reordered controls."""

import sys
from contextlib import chdir, closing
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path

from artifacts.decision_425.periods import build as f
from tests.decision_fixture_421 import history_session
from tests.muscle_judgment_fixture import BACK, PULLDOWN, ROW

SQUAT = "psa.ex.barbell_back_squat"


def submit(repo, dest, cutoff):
    report, summary = f.issue(repo, cutoff)
    period = report["period"]
    md = report["markdown"].encode()
    f.save(
        dest / (period + ".json"),
        dict(
            report=report["report_id"],
            version=report["version"],
            cutoff=cutoff,
            sha256=sha256(md).hexdigest(),
            brief=summary["brief"],
        ),
    )
    f.save(dest / (period + "-summary.json"), summary)
    (dest / (period + ".md")).write_bytes(md)
    assert f.load_report(repo, report["report_id"])["markdown"].encode() == md
    print(dest.name, summary["brief"]["finding"][:200])
    return summary["graph"]["scopes"][0]


def challenge(root, name):
    dest = root / name
    dest.mkdir(parents=True)
    db = dest / ".local/healthzip.sqlite3"
    with chdir(dest), closing(f.Repository(db)) as repo:
        svc = f.TrainingService(repo)
        with f.training_clock("2026-10-01T12:00:00+08:00"):
            for key, kind, *_ in f.EQUIPMENT.values():
                svc.create_equipment(key, kind, equipment_id=key)
        if name == "back":
            data = []
            for day, n in [(9, 10), (17, 9), (26, 7)]:
                data.append(
                    dict(
                        day=f"2026-11-{day:02}",
                        sets={
                            PULLDOWN: [dict(reps=10, rir=1), dict(reps=n, rir=1)],
                            ROW: [dict(reps=8, rir=2)] * 2,
                        },
                    )
                )
                history_session(svc, data[-1], BACK, "180s")
            raw = f.independently(db)
            scope = submit(repo, dest, f.MONTH_CUTOFF)
            if "tables" in scope:
                t = next(t for t in scope["tables"] if t["exercise_id"] == PULLDOWN)
                assert [r["total"] for r in t["rows"]] == [20, 19, 17]
                assert [raw[i]["reps"] for i in scope["action_refs"]] == [9, 7]
        else:
            data = []
            shift = timedelta(days=14 if name == "shifted" else 0)
            task = f.B if name == "renamed" else SQUAT
            for day, vector in [("2026-12-29", [8, 8, 8]), ("2027-01-04", [9, 8, 7])]:
                dt = datetime.fromisoformat(day + "T14:00:00+08:00") + shift
                data.append([dt.isoformat(), task, vector])
                with f.training_clock(dt) as now:
                    sid = svc.start_session("跨年合成", started_at=dt.isoformat())["id"]
                    condition = f._condition(f.B)
                    if name == "shifted":
                        condition = dict(reversed(list(condition.items())))
                    item = svc.add_exercise(
                        sid,
                        task,
                        condition,
                        dict(
                            sets=[
                                dict(
                                    load_value=50,
                                    load_unit="kg",
                                    load_basis="external_total_kg",
                                    reps_min=7,
                                    reps_max=10,
                                )
                            ]
                            * 3
                        ),
                        populate_sets=False,
                    )
                    for n in vector:
                        now[0] += timedelta(minutes=4)
                        actual = dict(
                            completion_state="completed",
                            set_type="work",
                            load_value=50,
                            load_unit="kg",
                            reps=n,
                            rir=1,
                            started_at=(now[0] - timedelta(seconds=38)).isoformat(),
                            ended_at=now[0].isoformat(),
                        )
                        svc.add_set(
                            item["id"],
                            dict(reversed(list(actual.items()))) if name == "shifted" else actual,
                        )
                    now[0] += timedelta(minutes=2)
                    svc.end_session(sid, ended_at=now[0].isoformat())
            raw = f.independently(db)
            scope = submit(repo, dest, (now[0] + timedelta(hours=2)).isoformat())
            if "notes" in scope:
                assert "24 次" in scope["notes"]["last"]
                assert [raw[i]["reps"] for i in scope["action_refs"]] == [8, 7]
        f.save(dest / "input.json", data)
        f.save(dest / "raw.json", raw)
        assert raw == f.independently(db)


if __name__ == "__main__":
    for name in ["back", "squat", "shifted", "renamed"]:
        challenge(Path(sys.argv[1]).resolve(), name)
