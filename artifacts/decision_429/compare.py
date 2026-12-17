"""Compare two complete synthetic replays. Do not import or change their generators."""

import json
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path


def read(path):
    return json.loads(path.read_bytes())


def work(directory):
    raw = read(directory / "raw.json")
    by_id = {p["set_uuid"]: p for p in raw}
    assert len(raw) == len(by_id)
    assert all(p["completion_state"] == "completed" and p["set_type"] == "work" for p in raw)
    return by_id


def index(summary):
    return {uid for s in summary["graph"]["scopes"] for r in s["rows"] for uid in r["refs"]}


def audit(before, after):
    name = after.name
    assert read(before / "input.json") == read(after / "input.json"), name
    raw = work(after)
    previous = read(before / "summary.json")
    summary = read(after / "summary.json")
    receipt = read(after / "result.json")
    md = (after / "month.md").read_bytes()
    assert receipt["reopen"] and receipt["sha256"] == sha256(md).hexdigest(), name
    assert all(value.encode() in md for value in summary["brief"].values()), name
    scopes = summary["graph"]["scopes"]
    records = {p["id"]: p for p in summary["records"] if p["phase"] == "in_period"}
    marks = summary["graph"]["marks"]
    directory = {
        uid: (task["exercise_id"], visit["session_id"], visit["session_exercise_id"])
        for s in scopes
        for task in s["progress"]
        for visit in task["rows"]
        for uid in visit["refs"]
    }
    assert raw.keys() == records.keys() == marks.keys() == index(summary) == directory.keys(), name
    assert len(raw) == summary["overview"]["plotted_work_sets"] == receipt["sets"]
    assert len({p["session_id"] for p in raw.values()}) == receipt["sessions"]
    for uid, source in raw.items():
        mark, record = marks[uid], records[uid]
        assert uid.encode() in md
        for key in ("revision", "session_id", "session_exercise_id", "load_unit"):
            assert mark[key] == record[key] == source[key], (name, key)
        assert mark["occurred_at"] == record["occurred_at"] == source["ended_at"]
        assert mark["set_started_at"] == record["set_started_at"] == source["started_at"]
        assert mark["exercise_id"] == record["exercise_id"] == directory[uid][0]
        assert directory[uid][1:] == (source["session_id"], source["session_exercise_id"])
        assert mark["load_basis"] == record["load_basis"]
        weight = source["load_value"]
        assert mark["load_value"] == record["load"] == (None if weight is None else float(weight))
        field, unit = {"repetitions": ("reps", "次"), "s": ("duration_s", "秒")}[record["unit"]]
        assert mark["unit"] == unit and mark["value"] == record["value"] == source[field]
    assert len(raw) == len(work(before))
    return dict(
        case=name,
        sessions=receipt["sessions"],
        sets=len(raw),
        before=len(index(previous)),
        after=len(index(summary)),
        actions=summary["overview"]["exercises"],
        title=scopes[0]["titles"]["month"],
        brief=summary["brief"],
        sha256=receipt["sha256"],
    )


def main(before, after):
    first, last = before / "strength", after / "strength"
    cases = sorted(f.parent for f in last.glob("*/result.json"))
    rows = [audit(first / d.name, d) for d in cases]
    assert (len(rows), sum(r["sessions"] for r in rows), sum(r["sets"] for r in rows)) == (
        40,
        206,
        1093,
    )
    assert {r["case"]: r["before"] for r in rows if r["before"] != r["after"]} == {
        "leg_plus_one": 1,
        "split": 96,
    }
    handoff = read(last / "handoff.json")
    for name, count in (("leg_plus_one", 10), ("split", 33)):
        week = handoff["weeks"][name]
        actual = {
            uid
            for uid, r in work(last / name).items()
            if "2026-11-23" <= r["ended_at"] < "2026-11-30"
        }
        assert (
            actual == set(week["current"])
            and len(actual) == count == week["coverage"]["recorded_work_sets"]
        )
    assert len(handoff["retest"]) == 7 and all(
        r["original_unchanged"] and r["duplicate_copy_replayed"] for r in handoff["retest"].values()
    )
    split = read(last / "split" / "input.json")["history"]
    groups = Counter()
    for day in split:
        groups[day["acts"][0]["ex"]] += sum(len(act["reps"]) for act in day["acts"])
    assert groups == {
        "psa.ex.barbell_bench_press": 40,
        "psa.ex.lat_pulldown": 24,
        "psa.ex.barbell_back_squat": 36,
        "psa.ex.barbell_overhead_press": 32,
    }
    assert len({d["day"] for d in split}) == len(split) == 16
    assert "同一部位的动作方向不同" not in (last / "split_all_free/month.md").read_text()
    checks = []
    for file in sorted((after / "body").glob("*/body.json")):
        s = read(file)["summary"]
        current = {r["id"] for r in s["records"] if r["phase"] == "in_period"}
        assert (
            current
            == index(s)
            == {
                i
                for i, p in s["graph"]["marks"].items()
                if "2026-11-01" <= p["date"] < "2026-12-01"
            }
        )
        assert s["brief"]["body"] in file.with_name("month.md").read_text()
        for series in s["body_review"]["series"]:
            assert series["paired"] == len(series["evidence"])
            for i in series["evidence"]:
                citation = s["evidence"][i]
                assert (
                    citation["metric"] == "main_sleep_minutes"
                    and citation["series_id"] == series["series_id"]
                )
                assert set(citation["refs"]) <= current
        checks.append(dict(case=file.parent.name, sets=len(current), body=s["brief"]["body"]))
    assert len(checks) == 18 and sum(c["sets"] for c in checks) == 264
    print(json.dumps(dict(strength=rows, body=checks), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
