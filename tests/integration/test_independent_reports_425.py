"""Exercise real issuance when the latest result differs from old or adjacent evidence."""

from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.report_catalog import report_finding_links
from tests.decision_fixture_421 import history_session
from tests.integration.test_work_reading_424 import machines, record
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    EQUIPMENT,
    FLY,
    INCLINE,
    MONTH_CUTOFF,
    WEEK_CUTOFF,
    _condition,
    training_clock,
)
from tests.report_fixture_421 import issue


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "independent.db")) as r:
        machines(r)
        with training_clock("2026-10-01T12:00:00+08:00"):
            for exercise in (INCLINE, FLY):
                equip, kind, *_ = EQUIPMENT[exercise]
                TrainingService(r).create_equipment(equip, kind, equipment_id=equip)
        yield r


@pytest.mark.parametrize("other", [60, 65])
def test_parallel_results_can_span_loads_and_never_supply_one_arbitrary_predecessor(repo, other):
    cond = _condition(BENCH)
    for day, reps in [(16, 8), (21, 9)]:
        record(repo, day, reps, condition=cond)
    tied = {record(repo, 25, 5, condition=cond), record(repo, 25, 13, condition=cond, load=other)}
    for cutoff in (MONTH_CUTOFF, WEEK_CUTOFF):
        _, data = issue(repo, cutoff)
        (scope,) = data["graph"]["scopes"]
        assert set(scope["latest_tied_refs"]) == tied
        assert all(not r["last"]["delta"] for r in scope["rows"])
    end = record(repo, 28, 7, condition=cond)
    doc, data = issue(repo, MONTH_CUTOFF)
    (scope,) = data["graph"]["scopes"]
    assert not scope.get("latest_tied_refs")
    (row,) = [r for r in scope["rows"] if end in r["refs"]]
    assert row["last"]["refs"] == [end] and row["last"]["after"] == 7
    assert set(row["break_groups"][end]) == tied | {end}
    assert end not in row["break_refs"]
    if other == 60:
        links = [
            link
            for link in report_finding_links(repo, doc)
            if "同刻记录" in link["statement"]
            and "末次" in link["statement"]
            and not link.get("observation_role")
        ]
        assert links and all(link["record_ref"] == end for link in links)


def test_latest_missing_condition_is_not_a_gain(repo):
    for day, reps in [(25, 8), (26, 10)]:
        record(repo, day, reps, condition=_condition(BENCH))
    record(repo, 28, 11)
    _, data = issue(repo, MONTH_CUTOFF)
    (scope,) = data["graph"]["scopes"]
    title = scope["titles"]["month"]
    assert "11/28 条件未确认" in title and "8→10 次" in title
    assert "增加能否保持" not in data["brief"]["action"]
    assert "确认" in data["brief"]["action"]


def train(repo, day, pairs):
    sets = {ex: [dict(reps=v, rir=2) for v in values] for ex, values in pairs}
    history_session(TrainingService(repo), dict(day=f"2026-11-{day:02}", sets=sets), CHEST, "180s")


@pytest.mark.parametrize("alone", [True, False])
def test_unique_run_even_if_another_set_of_the_same_exercise_improved(repo, alone):
    for i, reps in enumerate([10, 11, 15, 12, 10, 9, 8]):
        items = [(INCLINE, [reps] if alone else [10 + (i == 6), reps, 10])]
        if not alone:
            items += [(BENCH, [10, 12 if i < 6 else 8, 9]), (FLY, [10] * 3)]
        train(repo, i + 1, items)
    _, data = issue(repo, MONTH_CUTOFF)
    (scope,) = data["graph"]["scopes"]
    run = scope["highlight"]
    assert f"上斜哑铃卧推第 {1 if alone else 2} 组连续 4 次回落，15→8 次" in run["title"]
    assert run["total"] == 7
    assert data["brief"]["action"].count("上斜哑铃卧推") == 1
    assert "回升" in data["brief"]["update"] and "未复测" in data["brief"]["update"]


@pytest.mark.parametrize("again,latest", [(False, 8), (True, 7), (False, 11)])
def test_moving_earlier_and_moving_twice_retain_both_sides_of_last_change(repo, again, latest):
    rows = [(16, True, 12), (21, False, 9), (25, False, latest)]
    if again:
        rows = [(16, False, 12), (21, True, 9), (25, False, 10), (28, False, latest)]
    for day, after, reps in rows:
        train(repo, day, [(INCLINE, [reps]), (FLY, [12])][:: -1 if after else 1])
    doc, data = issue(repo, MONTH_CUTOFF)
    order = data["graph"]["scopes"][0]["order"]
    assert "原在绳索夹胸后" in order["title"] and "移到其前" in order["title"]
    assert [data["graph"]["marks"][r]["value"] for r in order["refs"]] == [
        v for _, _, v in rows[-3:]
    ]
    assert "原顺序" in data["brief"]["action"]
    assert "2026-11-21 同一场中" not in doc["markdown"]


@pytest.mark.parametrize("middle", ["equipment", "load", "aborted"])
def test_same_load_return_does_not_bridge_an_intervening_actual_attempt(repo, middle):
    record(repo, 15, 11, condition=_condition(BENCH))
    record(
        repo,
        18,
        7 if middle != "aborted" else 0,
        load=65 if middle == "load" else 60,
        condition=_condition(BENCH, middle == "equipment"),
        reason="pain" if middle == "aborted" else None,
    )
    record(repo, 25, 9, condition=_condition(BENCH))
    doc, summary = issue(repo, MONTH_CUTOFF)
    assert "2026-11-25 同一场中" not in doc["markdown"]
    assert all(not row.get("highlight") for row in summary["graph"]["scopes"])


def test_earlier_rise_is_not_an_end_of_period_recovery_when_time_is_tied(repo):
    for day, reps in [(12, 11), (16, 8), (18, 9), (24, 10), (25, 5), (25, 13)]:
        record(repo, day, reps, condition=_condition(BENCH))
    month, _ = issue(repo, MONTH_CUTOFF)
    assert "这些记录不能解释末段回升" not in month["markdown"]
    _, week = issue(repo, WEEK_CUTOFF)
    assert "同刻" in week["brief"]["finding"] and "到 25 日" not in week["brief"]["finding"]


def test_flat_results_after_swap_show_both_exercises_without_inventing_a_leader(repo):
    for day, after, reps in [(16, False, 12), (21, True, 9), (25, True, 9)]:
        train(repo, day, [(INCLINE, [reps]), (FLY, [12])][:: -1 if after else 1])
    _, data = issue(repo, MONTH_CUTOFF)
    order = data["graph"]["scopes"][0]["order"]
    assert "原在绳索夹胸前" in order["title"] and "9→9 次" in order["title"]
    assert len(set(order["refs"])) == 6
    assert "原顺序" in data["brief"]["action"]
