"""Check the independent mobile reading against the delivered candidate's raw evidence."""

import hashlib
import json
from pathlib import Path

after = Path(__file__).parent.parent / "after"


def get(path):
    return json.loads(path.read_text())


def summaries(variant):
    folder = after / "journey" / variant
    sets = get(folder / "records.json")
    records = [rows for date, rows in sorted(sets.items()) if date.startswith("2026-11-")]
    first = [8, 9, 10, 12, 10, 8] if variant == "A" else [8, 9, 10, 11]
    for exercise in ("杠铃平板卧推", "上斜哑铃卧推", "绳索夹胸"):
        for number in (1, 2):
            group = [
                r
                for day in records
                for r in day
                if r["exercise_name"] == exercise and r["set_number"] == number
            ]
            if number == 1:
                expect = [12] * len(first) if exercise == "绳索夹胸" else first
            else:
                expect = [12, 11, 10, 9] if variant == "B" and exercise != "绳索夹胸" else []
            assert [r["reps"] for r in group] == expect
            assert all(r["revision"] == 2 and r["rir"] == 2 for r in group)
    prior = sets["2026-11-25"][0]
    assert prior["rest_actual_s"] is None
    if variant == "A":
        row = get(folder / "actual-0.json")
        uuid, reps = row["set_uuid"], row["reps"]
        assert row["revision"] == 3 and row["rir"] == 2 and float(row["load_value"]) == 60
        assert row["rest_actual_s"] is None
    else:
        report = get(folder / "next.json")
        row = report["actions"][0]["baseline"]
        uuid, reps = row["id"], row["value"]
        assert row["revision"] == 3 and row["rir"] == 2 and row["load"] == 60
        assert row["rest_seconds"] is None
        assert get(folder / "receipt.json")["landing"]["set"] == uuid
    draft = next(r for r in get(folder / "session.json")["sets"] if r["set_uuid"] == uuid)
    assert draft["exercise_name"] == "杠铃平板卧推" and draft["set_number"] == 1
    assert draft["revision"] == 1 and all(draft[k] is None for k in ("reps", "rir", "load_value"))
    plan = draft["planned"]
    assert [plan["load_value"], plan["reps_min"], plan["reps_max"]] == [60, 8, 12]
    assert (prior["reps"], reps) == ((8, 10) if variant == "A" else (11, 12))
    actual = (folder / "next/generated.md").read_bytes()
    assert actual == (folder / "next/history.md").read_bytes()
    assert f"{prior['reps']}→{int(reps)} 次" in actual.decode()
    assert "实际休息均未填" in actual.decode()
    return {
        "groups": sum(map(len, records)),
        "prior": prior["reps"],
        "actual": reps,
        "set": uuid,
        "from_revision": draft["revision"],
        "to_revision": row["revision"],
        "download_sha256": hashlib.sha256(actual).hexdigest(),
    }


data = get(after / "gap_most/live/raw.json")
pairs = [(a, b) for a, b in zip(data, data[1:]) if a["reps"] > b["reps"]]
covered = [(a, b) for a, b in pairs if None not in (a["sleep"], b["sleep"])]
assert len(pairs) == 5 and covered == pairs[:1]
assert [d["sleep"] for d in data] == [450, 405, 405, None, None, None, None]
assert [d["reps"] for d in data] == [8, 10, 9, 8, 7, 6, 5]
print(
    json.dumps(
        {
            "A": summaries("A"),
            "B": summaries("B"),
            "gap_declines": len(pairs),
            "paired": len(covered),
        },
        indent=2,
    )
)
