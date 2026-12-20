"""Independent November inputs and expected physical originals, no application imports."""

from datetime import datetime, timedelta
from decimal import Decimal

CHEST = "muscle.pectoralis_major"
BACK = "muscle.latissimus_dorsi"
LEGS = "group.quadriceps"
SHOULDERS = "muscle.deltoid"
BENCH = "barbell_bench_press"
ACTIONS = {
    BENCH: (CHEST, "barbell", 60),
    "dumbbell_incline_press": (CHEST, "dumbbell", 20),
    "smith_incline_press": (CHEST, "smith", 30),
    "barbell_bent_over_row": (BACK, "barbell", 55),
    "lat_pulldown": (BACK, "cable", 5),
    "seated_cable_row": (BACK, "cable", 4),
    "barbell_back_squat": (LEGS, "barbell", 80),
    "barbell_front_squat": (LEGS, "barbell", 65),
    "smith_squat": (LEGS, "smith", 35),
    "barbell_overhead_press": (SHOULDERS, "barbell", 40),
    "dumbbell_seated_shoulder_press": (SHOULDERS, "dumbbell", 15),
    "dumbbell_lateral_raise": (SHOULDERS, "dumbbell", 8),
}
BASIS = {
    "barbell": "external_total_kg",
    "dumbbell": "per_dumbbell_kg",
    "smith": "plates_per_side_kg",
    "cable": "machine_setting",
}
SPLIT = [list(ACTIONS)[i : i + 3] for i in range(0, 12, 3)]
SLEEP = {3: 420, 10: 450, 17: 420, 24: 450}
CASES = {
    "split": 132,
    "calendar": 204,
    "scale": 966,
    "mixed": 37,
    "body": 12,
    "restriction": 9,
    "normal": 3,
}


def schedule(case):
    if case in ("body", "mixed", "restriction", "normal"):
        for day in list(SLEEP)[: {"restriction": 3, "normal": 1}.get(case, 4)]:
            tasks = [(a, 3) for a in SPLIT[2]] if case == "mixed" else [(BENCH, 3)]
            if case == "mixed" and day == 17:
                tasks.append((BENCH, 1))
            yield day, tasks
        return
    n = {"split": 12, "calendar": 17, "scale": 23}[case]
    for i in range(n):
        exercises = SPLIT[i % 4]
        counts = [4, 4, 3 if case == "split" else 4]
        if case == "scale":
            exercises = SPLIT[i % 2] + SPLIT[2 + i % 2]
            counts = [7] * 6
        yield 1 + i * 27 // (n - 1), list(zip(exercises, counts, strict=True))


def inputs(case):
    sessions = []
    records = {}
    for i, (day, tasks) in enumerate(schedule(case)):
        sid = f"{case}-day-{day:02}"
        start = datetime.fromisoformat(f"2026-11-{day:02}T17:00:00+08:00")
        moves = []
        at = start
        preceding = 0
        for j, (exercise, n) in enumerate(tasks):
            xid = f"{sid}-move-{j}"
            target, kind, weight = ACTIONS[exercise]
            unit = "level" if kind == "cable" else "kg"
            value = Decimal(weight)
            rir = 2
            rest = 180
            if case == "body":
                value = Decimal(("60", "60", "62.5", "62.5")[i])
                rir = (3, 3, 1, 1)[i]
                rest = (180, 180, 240, 240)[i]
            ids = []
            for k in range(n):
                uid = f"{xid}-set-{k + 1}"
                ids.append(uid)
                at += timedelta(seconds=rest if k else 180)
                end = at + timedelta(seconds=36)
                limited = case == "restriction" and day == 10 and k == 1
                reps = (10, 11, 9, 8)[i] if case == "body" else 10 + i % 3 - k % 3
                records[uid] = dict(
                    session_uuid=sid,
                    session_exercise_id=xid,
                    exercise_id="psa.ex." + exercise,
                    event_id=uid + "-complete",
                    revision=1,
                    set_number=k + 1,
                    date=start.date().isoformat(),
                    prior=preceding + k,
                    target=target,
                    started_at=at.isoformat(),
                    ended_at=end.isoformat(),
                    reps=reps,
                    load_value=str(value),
                    load_basis=BASIS[kind],
                    load_unit=unit,
                    rir=rir,
                    rest_recorded_s=rest if k else None,
                    rest_recorded_method="manual" if k else None,
                    quality_status="technique_limited" if limited else "acceptable",
                    pain_flag=False,
                )
                at = end
            preceding += n
            moves.append((xid, exercise, ids))
        sessions.append((sid, start.isoformat(), moves, (at + timedelta(minutes=2)).isoformat()))
    assert len(records) == CASES[case]
    return sessions, records


def expected_pairs(records):
    """Only neighboring work in the identical position, context and load can qualify."""
    seen = {}
    result = set()
    for uid, record in records.items():
        key = (record["exercise_id"], record["set_number"])
        previous = seen.get(key)
        if previous:
            left = records[previous]
            if all(
                left[k] == record[k] for k in ("prior", "load_value", "load_basis", "load_unit")
            ) and (record["quality_status"] == left["quality_status"] == "acceptable"):
                result.add((previous, uid))
        seen[key] = uid
    return result


def verify(case, records, summary, original, links, markdown):
    """Check all set IDs, physical fields, work slots and uncensored date sequences."""
    marks = summary["graph"]["marks"]
    points = {p["id"]: p for p in summary["records"]}
    raws = {r["set_uuid"]: r for r in original}
    assert (
        len(records)
        == len(original)
        == len(summary["records"])
        == summary["coverage"]["recorded_work_sets"]
    )
    assert set(records) == set(marks) == set(points) == set(raws)
    assert summary["coverage"]["sessions"] == len({r["session_uuid"] for r in records.values()})
    for uid, r in records.items():
        for key in (
            "event_id",
            "session_exercise_id",
            "exercise_id",
            "revision",
            "set_number",
            "started_at",
            "ended_at",
            "reps",
            "rir",
            "load_basis",
            "load_unit",
            "rest_recorded_method",
            "rest_recorded_s",
            "quality_status",
            "pain_flag",
        ):
            assert r[key] == raws[uid][key], (uid, key, r[key], raws[uid][key])
        assert Decimal(raws[uid]["load_value"]) == Decimal(r["load_value"])
        for row, load in [(points[uid], "load"), (marks[uid], "load_value")]:
            for key, field in (
                ("event_id", "source_event_id"),
                ("set_number", "set_position"),
                ("prior", "prior_completed_work_sets"),
                ("started_at", "set_started_at"),
                ("ended_at", "occurred_at"),
                ("reps", "value"),
                ("quality_status", "quality"),
                ("rest_recorded_s", "rest_seconds"),
            ):
                assert r[key] == row[field], (uid, key, r[key], row[field])
            for key in (
                "exercise_id",
                "session_exercise_id",
                "revision",
                "load_basis",
                "load_unit",
                "date",
                "rest_recorded_method",
                "rir",
                "pain_flag",
            ):
                assert r[key] == row[key], (uid, key)
            assert Decimal(str(row[load])) == Decimal(r["load_value"])
    scopes = summary["graph"]["scopes"]
    qualified = [
        tuple(edge) for scope in scopes for row in scope["rows"] for edge in row["qualified_edges"]
    ]
    assert len(qualified) == len(set(qualified)) and set(qualified) == expected_pairs(records)
    restricted = {r["ref"] for s in scopes for r in s["restrictions"]}
    assert restricted == {
        k for k, v in records.items() if v["quality_status"] == "technique_limited"
    }
    destinations = {}
    for link in links:
        for point in link.get("observations", ()):
            uid = point["record_ref"]
            destinations[uid] = point
            r = records[uid]
            assert (
                point["date"],
                point["set_position"],
                point["revision"],
                point["source_event_id"],
            ) == (r["date"], r["set_number"], r["revision"], r["event_id"])
    for item in summary["evidence"]:
        assert set(item["refs"]) <= destinations.keys()
    if case == "body":
        assert summary["body_review"]["sample"] == {
            "nights": 4,
            "sessions": 4,
            "comparisons": 2,
            "position_pairs": 6,
        }
        pairs = [p for p in summary["evidence"] if p["role"] == "body"]
        assert {tuple(p["refs"]) for p in pairs} == expected_pairs(records)
        for p in pairs:
            assert p["body_values"] == [420, 450]
            before, after = [records[k] for k in p["refs"]]
            assert p["outcome_values"] == [before["reps"], after["reps"]]
            assert (p["relation"] == "counterexample") == (before["reps"] > after["reps"])
        assert all(word in markdown for word in ("反例", "11/17→11/24", "3→1 次", "180→240 秒"))
    if case == "restriction":
        assert (
            "11/10 第 2 组动作质量受限" in markdown and "11/17 上次（11/10）第 2 组受限" in markdown
        )
        assert next(iter(restricted)) in destinations
    if case == "mixed":
        (bench,) = [r for r in records.values() if r["exercise_id"].endswith(BENCH)]
        assert bench["date"] == "2026-11-17" and bench["prior"] == 9
    return dict(
        groups=len(records),
        links=len(links),
        linked_groups=len(destinations),
        restrictions=sorted(restricted),
        qualified_pairs=len(qualified),
    ), destinations
