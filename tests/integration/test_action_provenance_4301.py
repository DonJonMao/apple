"""Next-step links have to support the actual instruction, not an earlier selection."""

import sqlite3
from contextlib import closing

import pytest

from tests.integration.test_highlight_scope_4292 import sign as sign
from tests.muscle_judgment_fixture import BENCH, FLY, INCLINE, ROW


def originals():
    with closing(sqlite3.connect("file:cases.db?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return [dict(r) for r in db.execute(
            "SELECT * FROM strength_set WHERE completion_state='completed' "
            "AND set_type='work' AND deleted_at IS NULL ORDER BY ended_at"
        )]


def checks(summary):
    doc = summary["month_document"]
    return [(p["text"], doc["facts"][p["fact_id"]]) for p in doc["layout"]["action"]
            if p["fact_id"]]


@pytest.mark.parametrize("exercise,load", [(BENCH, 60), (ROW, 7)])
def test_two_visits_link_only_the_recorded_rest(sign, exercise, load):
    s, _, _ = sign([(day, [(exercise, load, [8, 8], 2, rest)])
                    for day, rest in [(3, 180), (10, 240)]])
    raw = originals()
    second = [r for r in raw if r["set_number"] == 2]
    assert len(raw) == 4 and [r["rest_recorded_s"] for r in second] == [180, 240]
    wanted = [r["set_uuid"] for r in second]
    (entry,) = checks(s)
    assert "第 2 组" in entry[0] and "180→240" in entry[0]
    assert entry[1]["refs"] == wanted
    assert s["overview"]["action_refs"] == wanted
    assert s["graph"]["scopes"][0]["action_refs"] == wanted


@pytest.mark.parametrize("aux", [False, True])
def test_condition_windows_stay_separate_even_when_another_lift_drops(sign, aux):
    days = []
    for i, day in enumerate([2, 9, 16, 23]):
        tasks = [(BENCH, 55, [9] * 4, 3 - i, 120 + i * 30)]
        if aux:
            tasks.append((INCLINE, 20, [10, 10, 10 - int(i == 3)]))
        days.append((day, tasks))
    s, _, _ = sign(days)
    raw = originals()
    expected = {}
    for slot in range(2, 5):
        ids = [r["set_uuid"] for r in raw
               if r["exercise_id"] == BENCH and r["set_number"] == slot]
        expected[slot, "180→210"] = ids[-2:]
        expected[slot, "3→2→1→0"] = ids
    entries = checks(s)
    assert len(entries) == len(expected), s["brief"]["action"]
    for (slot, values), ids in expected.items():
        (fact,) = [f for t, f in entries if f"第 {slot} 组" in t and values in t]
        assert fact["subjects"] == [BENCH] and fact["refs"] == ids
    assert set(s["overview"]["action_refs"]) == {i for ids in expected.values() for i in ids}


def test_another_exercise_does_not_take_over_the_only_changed_rest(sign):
    s, _, _ = sign([(d, [(INCLINE, 18, [9, 9, 9], 2, rest), (FLY, 4, [12])])
                    for d, rest in [(4, 135), (12, 210)]])
    raw = originals()
    expected = [[r["set_uuid"] for r in raw
                 if r["exercise_id"] == INCLINE and r["set_number"] == slot] for slot in (2, 3)]
    assert "135→210" in s["brief"]["action"]
    assert sorted(f["refs"] for _, f in checks(s)) == sorted(expected)
