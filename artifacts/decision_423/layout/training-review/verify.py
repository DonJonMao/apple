"""Audit original records, without invoking the report engine."""

import json
from pathlib import Path

base = Path(__file__).resolve().parent


def read(name):
    return json.loads((base / name).read_text())


logs = read("records.json")
session = read("session.json")
controls = read("receipt.json")
next_page = read("next.json")
reading = read("reading.json")
prior = read("../../train/before/full_ui_4.22/receipt.json")
all_ids = {}
for i, d in enumerate(["2026-11-10", "2026-11-16", "2026-11-21", "2026-11-25"]):
    records = logs[d]
    assert [p["reps"] for p in records] == [8 + i, 12 - i, 8 + i, 12 - i, 12]
    assert [p["load_value"] for p in records] == ["60", "60", "20", "20", "4"]
    for p in records:
        assert p["rir"] == 2 and p["revision"] == 2
        ref = p["set_uuid"]
        assert ref in (base / "month.md").read_text()
        if i == 3:
            assert ref in (base / "week.md").read_text()
        all_ids[ref] = p
for item in reading["checks"]:
    for m in item.get("records", []):
        raw = all_ids[m["id"]]
        assert (
            raw["revision"] == m["revision"]
            and raw["session_exercise_id"] == m["session_exercise_id"]
        )
        assert raw["reps"] == m["value"]
first, second = sorted(
    (p for p in session["sets"] if p["exercise_id"] == "psa.ex.barbell_bench_press"),
    key=lambda p: p["set_number"],
)
assert [first["set_number"], second["set_number"]] == [1, 2]
assert first["session_exercise_id"] == second["session_exercise_id"]
assert [first[k] for k in ("load_value", "reps", "rir")] == [None] * 3
assert [first["planned"][k] for k in ("load_value", "reps_min", "reps_max")] == [60, 8, 12]
assert controls["landing"]["set"] == first["set_uuid"]
assert controls["next_group"]["set"] == second["set_uuid"]
assert (
    controls["landing"]["instance"]
    == controls["next_group"]["instance"]
    == first["session_exercise_id"]
)
mark = next_page["graph"]["marks"][first["set_uuid"]]
assert [mark[k] for k in ("date", "value", "rir", "revision", "set_position")] == [
    "2026-12-05",
    12,
    2,
    3,
    1,
]
assert first["set_uuid"] in (base / "next.md").read_text()
assert next_page["coverage"]["recorded_work_sets"] == 1
assert [a[2] for a in controls["follow"]] == ["observed_rise"] + ["awaiting_observation"] * 4
assert [p["pain"] for p in prior["stored_answers"] if p["pain"]] == ["denied", "reported"]
assert prior["stored_answers"][-1]["side"] == "right"
assert (
    prior["plan_after"]["load_value"] == 65
    and prior["plan_after"]["reps_min"] == prior["plan_after"]["reps_max"] == 8
)
assert prior["actual"] == [None] * 3
print(
    "PASS",
    len(all_ids),
    "originals verified, written set",
    first["set_uuid"],
    "revision",
    mark["revision"],
    "next draft",
    second["set_uuid"],
)
