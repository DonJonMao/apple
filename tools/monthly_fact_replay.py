"""Audit packaged synthetic replays from SQLite, independently of the report selector.

python tools/monthly_fact_replay.py <old-root> <new-root> <receipt.json>
Both roots use directories 40,18,28,45,48,matrix from the reliability package.
"""

import argparse
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

ROW = "psa.ex.seated_cable_row"
PULL = "psa.ex.lat_pulldown"
BENCH = "psa.ex.barbell_bench_press"
FIELDS = (
    "session_id",
    "exercise_id",
    "set_number",
    "revision",
    "started_at",
    "ended_at",
    "reps",
    "duration_s",
    "load_value",
    "load_basis",
    "load_unit",
    "rest_recorded_s",
    "rest_recorded_method",
    "rir",
    "quality_status",
    "pain_flag",
)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def originals(case):
    body = (case / "body.json").exists()
    file = case / ("records.db" if body else ".local/healthzip.sqlite3")
    assert file.is_file()
    with closing(sqlite3.connect(file.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("""SELECT * FROM strength_set WHERE set_type='work'
            AND completion_state='completed' AND set_date LIKE '2026-11-%'
            ORDER BY ended_at,session_id,set_number""").fetchall()
        saved = db.execute("SELECT report_id,markdown FROM joint_period_report").fetchall()
    assert len(saved) == 1 and saved[0]["markdown"].encode() == (case / "month.md").read_bytes()
    if not body:
        data = read(case / "result.json")
        assert data["reopen"] and data["report"] == saved[0]["report_id"]
        assert data["sha256"] == sha256(saved[0]["markdown"].encode()).hexdigest()
        exported = read(case / "raw.json")
        assert len(rows) == len(exported)
        by_id = {r["set_uuid"]: r for r in rows}
        assert all(by_id[r["set_uuid"]][k] == v for r in exported for k, v in r.items())
    return {r["set_uuid"]: dict(r) for r in rows}


def summary(case):
    if (case / "body.json").is_file():
        return read(case / "body.json")["summary"]
    return read(case / "summary.json")


def physical(rows):
    return Counter(tuple(r[k] for k in FIELDS) for r in rows.values())


def check_record(mark, record, r):
    for key, col in (
        ("revision", "revision"),
        ("session_id", "session_id"),
        ("exercise_id", "exercise_id"),
        ("session_exercise_id", "session_exercise_id"),
        ("date", "set_date"),
        ("set_position", "set_number"),
        ("occurred_at", "ended_at"),
        ("set_started_at", "started_at"),
        ("quality", "quality_status"),
        ("pain_flag", "pain_flag"),
        ("rest_seconds", "rest_recorded_s"),
        ("rir", "rir"),
        ("rest_recorded_method", "rest_recorded_method"),
        ("load_unit", "load_unit"),
        ("load_basis", "load_basis"),
    ):
        assert record[key] == mark[key] == r[col], (key, record[key], mark[key], r[col])
    moment = datetime.fromisoformat(r["ended_at"]).astimezone(ZoneInfo("Asia/Shanghai"))
    assert mark["date"] == moment.date().isoformat() and mark["local_time"] == moment.strftime(
        "%H:%M"
    )
    load = r["load_value"]
    assert record["load"] == mark["load_value"] == (None if load is None else float(load))
    assert record["comparison_eligible"] == mark["comparison_eligible"]
    value = r[{"repetitions": "reps", "s": "duration_s", "m": "distance_m"}[record["unit"]]]
    assert record["value"] == mark["value"] == value
    return value


def check_task(fact, rows, values):
    (ex,) = fact["subjects"]
    expected = {u: r for u, r in rows.items() if r["exercise_id"] == ex}
    visits = defaultdict(list)
    for u, r in expected.items():
        visits[r["session_exercise_id"]].append(u)
    originals = [u for ids in visits.values() for u in ids]
    assert originals == fact["refs"], (ex, len(originals), len(fact["refs"]))
    vectors = [[values[u] for u in ids] for ids in visits.values()]
    assert fact["values"]["vectors"] == vectors
    if all(r["reps"] is not None for r in expected.values()):
        assert fact["values"]["totals"] == list(map(sum, vectors))
    return originals


def matrix(case, s, rows):
    doc = s["month_document"]
    expected = [u for u, r in rows.items() if r["exercise_id"] == ROW]
    history = read(case / "input.json")["history"]
    inputs = [a for d in history for a in d["acts"] if a["ex"] == ROW]
    assert len(expected) == 16 and len(inputs) == 4
    for i, r in enumerate(inputs):
        batch = [rows[u] for u in expected[i * 4 : i * 4 + 4]]
        assert [v["reps"] for v in batch] == r["reps"] and sum(r["reps"]) == 32
        assert [v["rir"] for v in batch] == [r["rir"]] * 4
        assert [v["rest_recorded_s"] for v in batch] == [None] + [r["rest"]] * 3
    (key,) = [k for k in doc["directory"] if doc["facts"][k]["subjects"] == [ROW]]
    (part,) = [p for p in doc["layout"]["finding"] if p["fact_id"] == key]
    assert s["brief"]["finding"].count("32 次") == 1
    text = part["text"].replace(" ", "")
    for token in ("32次", "首组8→11", "第3组8→7", "末组8→6", "最近两场持平"):
        assert token in text, (token, text)
    assert ("3→0" in text) == (inputs[-1]["rir"] == 0)
    assert ("180→360" in text) == (inputs[-1]["rest"] == 360)
    assert doc["facts"][key]["refs"] == expected
    slots = [f for f in doc["facts"].values() if f["kind"] == "slot" and f["subjects"] == [ROW]]
    assert len(slots) == 4
    for slot in slots:
        assert slot["refs"] == [
            u for u in expected if rows[u]["set_number"] == slot["values"]["position"]
        ]
    if case.name.startswith("down_"):
        chosen = [u for u, r in rows.items() if r["exercise_id"] == PULL and r["set_number"] == 3][
            -3:
        ]
        (decline,) = [
            f for f in doc["facts"].values() if f["kind"] == "decline" and f["subjects"] == [PULL]
        ]
        assert decline["refs"] == chosen and decline["values"]["sequence"] == [10, 9, 8]
    return [
        (r["set_date"], r["set_number"], r["rir"], r["rest_recorded_s"], r["reps"], r["load_value"])
        for u, r in rows.items()
        if u in expected
    ]


def audit(case, old, group):
    rows = originals(case)
    assert physical(rows) == physical(originals(old))
    s = summary(case)
    doc = s["month_document"]
    graph = s["graph"]
    facts = doc["facts"]
    records = {r["id"]: r for r in s["records"] if r["phase"] == "in_period"}
    assert (
        records.keys()
        == rows.keys()
        == {u for sc in graph["scopes"] for r in sc["rows"] for u in r["refs"]}
    )
    assert len(rows) == s["coverage"]["recorded_work_sets"]
    assert s["overview"]["training_days"] == len({v["set_date"] for v in rows.values()})
    assert s["coverage"]["sessions"] == len({v["session_id"] for v in rows.values()})
    values = {u: check_record(graph["marks"][u], records[u], r) for u, r in rows.items()}
    assert {u for k in doc["directory"] for u in facts[k]["refs"]} == rows.keys()
    for k in doc["directory"]:
        check_task(facts[k], rows, values)
    for f in facts.values():
        ids = f["refs"]
        assert len(ids) == len(set(ids)) and set(ids) <= rows.keys()
        if f["kind"] in ("slot", "decline"):
            assert f["values"]["sequence"] == [values[i] for i in ids]
        if f["kind"] in ("rir", "rest_seconds"):
            field = "rir" if f["kind"] == "rir" else "rest_recorded_s"
            observed = [rows[u][field] for u in ids]
            assert observed == f["values"]["sequence"]
            assert f["values"]["observed"] == [u for u in ids if rows[u][field] is not None]
            assert sum(n is not None for n in observed) == f["values"]["covered"] * len(
                f["values"]["slots"]
            )
    for role, parts in doc["layout"].items():
        text = "".join(p["text"] for p in parts)
        assert s["brief"][role] == text and text in (case / "month.md").read_text()
        assert all(facts[p["fact_id"]]["role"] == role for p in parts if p["fact_id"])
    for claim in s["brief_claims"]:
        expected = facts[claim["fact_id"]]["refs"]
        assert set(expected) == {u for i in claim["evidence"] for u in s["evidence"][i]["refs"]}
    limits = {"leg_plus_one": 37, "split": 132, "split_all_free": 132, "row_cost_split": 136}
    if case.name in limits:
        assert len(rows) == limits[case.name]
    if case.name == "restriction_middle":
        (affected,) = [u for u, r in rows.items() if r["pain_flag"]]
        assert rows[affected]["set_date"] == "2026-11-10" and rows[affected]["set_number"] == 3
        assert sum(r["reps"] for r in rows.values() if r["set_date"] == "2026-11-17") == 24
        third = [u for u, r in rows.items() if r["set_number"] == 3]
        assert [f["refs"] for f in facts.values() if f["kind"] == "event"] == [[affected]]
        assert sorted(f["refs"] for f in facts.values() if f["kind"] == "break") == sorted(
            [third[:2], third[1:3]]
        )
    if case.name in ("same_none_load", "same_switch_load", "same_switch_load_plus"):
        assert all(
            w in s["brief"]["finding"]
            for w in ("60→67.5 kg", "3→0", "180→360", "跨负荷", "仅 1 场")
        )
    if group == "48" and case.name.startswith("steady"):
        patterns = {
            "steady": "均为 2 次",
            "steady_down": "3→0",
            "steady_up": "0→3",
            "steady_rest": "180→360",
        }
        if token := patterns.get(case.name.removesuffix("_fly1")):
            (task,) = [
                i for sc in graph["scopes"] for i in sc["progress"] if i["exercise_id"] == BENCH
            ]
            assert token in task["short_note"]
    return dict(
        sets=len(rows),
        facts=Counter(f["kind"] for f in facts.values()),
        claims=len(s["brief_claims"]),
        finding=s["brief"]["finding"],
        body=s["brief"]["body"],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("before", "after", "receipt"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    cases = {}
    counts = Counter()
    variants = {}
    for group, n in zip(
        ("40", "18", "28", "45", "48", "matrix"), (40, 18, 28, 45, 48, 56), strict=True
    ):
        files = sorted((args.after / group).rglob("month.md"))
        assert len(files) == n
        for f in files:
            case = f.parent
            key = case.relative_to(args.after)
            try:
                row = audit(case, args.before / key, group)
                cases[str(key)] = row
                counts.update(row["facts"])
                if group == "matrix":
                    variants[case.name] = matrix(case, summary(case), originals(case))
            except Exception:
                print("Failed", key)
                raise
    for name, values in variants.items():
        assert values == variants[name[:-1] + "0"]
    totals = dict(
        count=len(cases),
        sets=sum(r["sets"] for r in cases.values()),
        claims=sum(r["claims"] for r in cases.values()),
        facts=counts,
        matrix=len(variants),
    )
    args.receipt.write_text(
        json.dumps(dict(totals=totals, cases=cases), ensure_ascii=False, indent=2)
    )
    print(totals)


if __name__ == "__main__":
    main()
