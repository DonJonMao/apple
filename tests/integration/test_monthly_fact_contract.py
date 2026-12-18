"""Build expectations from the actual synthetic writes, never from report graph membership."""

import sqlite3
from contextlib import closing

import pytest

from tests.integration.test_highlight_scope_4292 import sign as sign
from tests.muscle_judgment_fixture import BENCH, FLY, INCLINE, PULLDOWN, ROW


def inputs(extra=False, alternative=False):
    exercise, neighbour = (INCLINE, FLY) if alternative else (ROW, PULLDOWN)
    for n, day in enumerate((2, 8, 14, 20) if alternative else (3, 10, 17, 24)):
        reps = [8 + n, 8, 8 - int(n == 3), 8 - min(n, 2)]
        if alternative:
            reps = [a + 2 for a in reps]
        yield (
            day,
            [
                (neighbour, 6, [10, 10, 10 - max(0, n - 1)]),
                (exercise, 20 if alternative else 5, reps, 3 - n, 180 + 60 * n),
            ],
        )
    if extra:
        yield 27, [(BENCH, 55, [7])]


def originals():
    with closing(sqlite3.connect("file:cases.db?mode=ro", uri=True)) as con:
        con.row_factory = sqlite3.Row
        return {
            r["set_uuid"]: dict(r)
            for r in con.execute(
                "SELECT * FROM strength_set WHERE set_type='work' AND completion_state='completed' ORDER BY ended_at"
            )
        }


@pytest.mark.parametrize("extra", [False, True])
@pytest.mark.parametrize("alternative", [False, True])
def test_every_visible_distribution_has_only_its_own_exercise(sign, extra, alternative):
    summary, _, opening = sign(inputs(extra, alternative))
    rows = originals()
    name = INCLINE if alternative else ROW
    task = {k: r for k, r in rows.items() if r["exercise_id"] == name}
    total = sum(r["reps"] for r in task.values()) // 4
    assert len(task) == 16 and len(rows) == 28 + extra
    claims = [
        c for c in summary["brief_claims"] if c["role"] == "finding" and f"{total} 次" in c["text"]
    ]
    assert claims
    for c in claims:
        actual = [k for i in c["evidence"] for k in summary["evidence"][i]["refs"]]
        assert len(actual) == len(set(actual)) == len(task)
        assert set(actual) == task.keys()
    assert opening.count(f"{total} 次") == 1
    doc = summary["month_document"]
    assert "".join(x["text"] for x in doc["layout"]["finding"]) == summary["brief"]["finding"]
    (card,) = [f for f in doc["facts"].values() if f["kind"] == "task" and f["subjects"] == [name]]
    assert card["refs"] == list(task) and card["values"]["totals"] == [total] * 4
    assert card["values"]["vectors"] == [
        day[1][1][2] for day in list(inputs(extra, alternative))[:4]
    ]
    (tail,) = [f for f in doc["facts"].values() if f["kind"] == "decline"]
    assert (
        tail["refs"]
        == [
            k
            for k, r in rows.items()
            if r["exercise_id"] not in {name, BENCH} and r["set_number"] == 3
        ][-3:]
    )
    assert tail["values"]["sequence"] == [10, 9, 8]


def test_unchanged_result_still_has_execution_context(sign):
    days = [(d, [(BENCH, 55, [6] * 3, 3 - i, 90 + 30 * i)]) for i, d in enumerate((1, 7, 19, 27))]
    days[-1][1].append((FLY, 3, [9]))
    s, _, opening = sign(days)
    assert "3→0" in opening and "90→180" in opening
    assert s["brief"]["finding"] in opening


def test_later_auxiliary_reordering_does_not_break_first_task(sign):
    days = []
    for i, d in enumerate((1, 7, 19, 27)):
        others = [(INCLINE, 20, [9, 9]), (FLY, 4, [10, 10])]
        if i >= 2:
            others.reverse()
        days.append((d, [(BENCH, 55 + 2 * i, [7] * 3, 3 - i, 100 + 30 * i), *others]))
    s, _, opening = sign(days)
    assert "55→61 kg" in opening and "3→0" in opening and "100→190" in opening
    assert s["brief"]["finding"] in opening
