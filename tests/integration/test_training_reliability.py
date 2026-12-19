"""Exercise the recording protocol against explicit input clocks and raw SQL."""

from contextlib import closing
from datetime import datetime
from itertools import permutations
from uuid import uuid4

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.ui.training_bridge import build_snapshot, handle_command
from tests import pretraining_fixture_419 as pre
from tests.integration.test_workbench_starts_429 import _command
from tests.muscle_judgment_fixture import BENCH, training_clock


@pytest.fixture()
def service(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository("synthetic.db")) as repo:
        yield TrainingService(repo)


def at(minute):
    return f"2026-07-04T08:{minute:02d}:00+08:00"


def send(svc, action, **kwargs):
    return handle_command(svc.repo, {"id": str(uuid4()), "action": action, "payload": kwargs}, {})


@pytest.mark.parametrize("order", list(permutations(range(3))))
@pytest.mark.parametrize("intervals,expected", [
    ([(1, 2), (1, 3), (4, 5)], None),
    ([(1, 6), (2, 3), (4, 5)], None),
    ([(1, 2), (None, 4), (4, 5)], 0),
    ([(0, 1), (2, 3), (4, 5)], 60),
])
def test_interval_order_and_manual_rest(service, order, intervals, expected):
    with training_clock(at(8)):
        session = service.start_session(started_at=at(0))
        item = service.add_exercise(session["id"], BENCH, {})
        for index in order:
            start, end = intervals[index]
            service.add_set(item["id"], {
                "set_number": index + 1, "completion_state": "completed",
                "started_at": at(start) if start is not None else None, "ended_at": at(end),
                "reps": 8, "rest_recorded_s": 55, "rest_recorded_method": "manual",
            }, set_id=f"group-{index}")
        last = service.get_set("group-2")
        assert last["rest_actual_s"] == expected
        assert last["rest_recorded_s"] == 55 and last["rest_recorded_method"] == "manual"
        assert last["rest_derivation"]["previous_set_uuid"] == ("group-1" if expected is not None else None)
        assert last["rest_derivation"]["reason"] == (
            "derived_from_adjacent_endpoints" if expected is not None else "overlapping_endpoints"
        )


@pytest.mark.parametrize("choice", ["keep_current", "apply_proposed"])
def test_competing_edit_refreshes_history_and_workbench_without_signing_again(service, choice):
    session = pre.scenario(service.repo, "rise-plain")["session"]
    row = session["sets"][0]
    uid = row["set_uuid"]
    with training_clock("2026-12-05T17:20:00+08:00") as clock:
        cmd = _command(row, "start_set", started_at="2026-12-05T17:19:00+08:00")
        assert handle_command(service.repo, cmd, {})["status"] == "saved"
        row = service.get_set(uid)
        done = service.edit_set(uid, {"reps": 13, "load_value": 60, "load_unit": "kg",
                                      "rir": 2, "completion_state": "completed"},
                                base_revision=row["revision"])

        def inspect():
            snap = build_snapshot(service.repo, {"session_id": session["session_uuid"]})
            ctx = snap["session_review"]["set_context"][uid]
            live = next(s for s in snap["session"]["exercises"][0]["sets"] if s["set_uuid"] == uid)
            history = next(s for s in service.history_as_of(cutoff_time=clock[0].isoformat()) if s["set_uuid"] == uid)
            assert live["reps"] == history["reps"]
            assert bool(live.get("conflicted")) == history["conflicted"]
            return history, ctx

        assert inspect()[1]["reps_difference"] == 1
        service.edit_set(uid, {"rir": 1}, base_revision=done["revision"])
        version = service.data_version()
        clock[0] = datetime.fromisoformat("2026-12-05T17:21:00+08:00")
        conflict = service.edit_set(uid, {"reps": 7, "stop_reason": "pain"}, base_revision=done["revision"])
        assert conflict["status"] == "conflicted"
        assert version != service.data_version()
        version = service.data_version()
        fact, ctx = inspect()
        assert fact["conflicted"] and fact["reps"] == 13 and fact["stop_reason"] != "pain"
        assert "reps_difference" not in ctx and "冲突" in ctx["reason"]
        clock[0] = datetime.fromisoformat("2026-12-05T17:22:00+08:00")
        service.resolve_conflict(conflict["conflict_id"], choice=choice)
        assert version != service.data_version()
        fact, ctx = inspect()
        assert not fact["conflicted"]
        if choice == "keep_current":
            assert fact["reps"] == 13 and ctx["reps_difference"] == 1
        else:
            assert fact["reps"] == 7 and fact["stop_reason"] == "pain"
            assert "reps_difference" not in ctx
