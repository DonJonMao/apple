"""Reference placements are written independently of the completed muscle list."""
from contextlib import closing
from datetime import datetime, timedelta

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from tests.muscle_judgment_fixture import (
    BACK,
    BENCH,
    CHEST,
    EQUIPMENT,
    MONTH_CUTOFF,
    PULLDOWN,
    _condition,
    _selection,
    training_clock,
)
from tests.report_fixture_421 import issue


@pytest.fixture(autouse=True)
def synthetic_workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


def _visits(repo, history):
    service = TrainingService(repo)
    with training_clock("2026-10-01T13:00:00+08:00"):
        for name in (PULLDOWN, BENCH):
            key, kind, *_ = EQUIPMENT[name]
            service.create_equipment(key, kind, equipment_id=key)
    ledger = []
    for index, tasks in enumerate(history):
        day = datetime.fromisoformat("2026-11-04T16:00:00+08:00") + timedelta(days=index * 6)
        with training_clock(day) as now:
            sid = service.start_session("test", started_at=day.isoformat())["id"]
            for exercise, target, abort, conditions in tasks:
                condition = _condition(exercise)
                condition.update(conditions)
                instance = service.add_exercise(sid, exercise, condition, _selection(target, 1) if target else {},
                                                populate_sets=False)
                now[0] += timedelta(minutes=3)
                started = now[0].isoformat()
                now[0] += timedelta(seconds=42)
                stored = service.add_set(instance["id"], actual={
                    "set_type": "work", "completion_state": "aborted" if abort else "completed",
                    "stop_reason": "pain" if abort else None, "pain_flag": abort,
                    "load_value": 21 if exercise == BENCH else 5, "load_unit": "kg" if exercise == BENCH else "level",
                    "reps": 0 if abort else 9, "rir": 2, "quality_status": "acceptable",
                    "started_at": started, "ended_at": now[0].isoformat()})
                ledger.append((stored["set_uuid"], stored["revision"], target, abort))
            now[0] += timedelta(minutes=1)
            service.end_session(sid, ended_at=now[0].isoformat())
    return ledger


@pytest.mark.parametrize("first,other,target", [
    (False, False, BACK), (True, False, BACK), (True, True, BACK),
    (True, False, None), (False, False, None),
])
def test_safety_target_independent_of_completed_scopes(tmp_path, first, other, target):
    bench = (BENCH, CHEST, False, {})
    stop = (PULLDOWN, target, True, {})
    previous = [bench] + ([(PULLDOWN, BACK, False, {})] if other else [])
    with closing(Repository(tmp_path / "history.db")) as repo:
        ledger = _visits(repo, [previous, [stop, bench] if first else [bench, stop]])
        _, summary = issue(repo, MONTH_CUTOFF)
        expected, = [(u, rev, target) for u, rev, target, aborted in ledger if aborted]
        check, = summary["next_checks"]
        track, = check["tracks"]
        assert check["kind"] == "safety" and len(track["refs"]) == 1
        assert (track["refs"][0], track["revisions"][0], track["target_id"]) == expected
        assert summary["coverage"]["recorded_work_sets"] == len(ledger) - 1
        assert summary["overview"]["action_refs"] == [expected[0]]


@pytest.mark.parametrize("change,pending", [
    ({}, False), ({"effective_bar_mass_kg": 14}, True), ({"effective_bar_mass_kg": None}, True),
    ({"symmetric_loading": False}, True), ({"rom_protocol": "partial"}, True),
    ({"reference_protocol": {**_condition(BENCH)["reference_protocol"], "tempo": "slow"}}, True),
])
def test_pending_attempt_requires_complete_mechanical_evidence(tmp_path, change, pending):
    conditions = dict(load_basis="plates_per_side_kg", symmetric_loading=True, effective_bar_mass_kg=18)
    with closing(Repository(tmp_path / "history.db")) as repo:
        ledger = _visits(repo, [[(BENCH, CHEST, True, conditions)],
                                [(BENCH, CHEST, False, {**conditions, **change})]])
        _, summary = issue(repo, MONTH_CUTOFF)
        assert summary["coverage"]["recorded_work_sets"] == 1
        assert summary["graph"]["marks"][ledger[0][0]]["external_total_kg"] == 60
        assert (summary["next_checks"][0]["kind"] == "safety") == pending
        assert "中止" in summary["brief"]["finding"]
        if pending:
            assert summary["overview"]["action_refs"] == [ledger[0][0]]
