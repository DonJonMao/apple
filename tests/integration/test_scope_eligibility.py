"""An unresolved change affects precisely the descendants of its target."""
from contextlib import closing
from datetime import timedelta

import pytest

from healthzip.analytics.p1 import strength_quality
from healthzip.analytics.workspace_summary import workspace_summary
from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.training.offline import inspect_training
from healthzip.training.sequence_review import compare_work_sets
from healthzip.ui.training_bridge import calendar_sessions
from tests.integration.test_exercise_progress_425 import progress
from tests.muscle_judgment_fixture import BENCH, EQUIPMENT, FLY, INCLINE, _condition, training_clock

DAY = "2026-11-19"
CUT = DAY + "T21:30:00+08:00"
WINDOW = dict(cutoff_time=CUT, window_start=DAY + "T00:00:00+08:00", window_end=CUT)


def add(svc, session, exercise, reps, clock):
    item = svc.add_exercise(session["id"], exercise, _condition(exercise))
    _, _, _, unit, weight = EQUIPMENT[exercise]
    clock[0] += timedelta(minutes=2)
    return svc.add_set(item["id"], {
        "load_value": weight, "load_unit": unit, "reps": reps, "completion_state": "completed",
        "started_at": (clock[0] - timedelta(minutes=1)).isoformat(), "ended_at": clock[0].isoformat(),
        "quality_status": "acceptable", "pain_flag": False, "rir": 1,
    })


@pytest.fixture
def pair(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "data.db")) as repo:
        svc = TrainingService(repo)
        with training_clock("2026-11-12T15:00:00+08:00") as clock:
            for exercise in (BENCH, FLY, INCLINE):
                key, kind, *_ = EQUIPMENT[exercise]
                svc.create_equipment(key, kind, equipment_id=key)
            old = add(svc, svc.start_session("A"), BENCH, 8, clock)
        with training_clock(DAY + "T18:00:00+08:00") as clock:
            current = svc.start_session("B")
            bench = add(svc, current, BENCH, 9, clock)
            fly = add(svc, current, FLY, 10, clock)
        yield svc, old, bench, fly


def dispute(svc, row, kind):
    with training_clock(DAY + "T21:00:00+08:00"):
        if kind == "session":
            sid = row["session_id"]
            stale = svc.get_session(sid)
            with closing(Repository(svc.repo.path)) as other:
                TrainingService(other).update_session(sid, {"notes": "edit"}, base_revision=stale["revision"])
            return svc.delete_session(sid, expected_children=stale["child_digest"], base_revision=stale["revision"])
        if kind == "action":
            mid = row["session_exercise_id"]
            svc.replace_exercise(mid, INCLINE, _condition(INCLINE), reason="switch", base_revision=1)
            return svc.replace_exercise(mid, FLY, _condition(FLY), reason="other", base_revision=1)
        svc.edit_set(row["set_uuid"], {"notes": "edit"}, base_revision=1)
        return svc.delete_set(row["set_uuid"], base_revision=1)


@pytest.mark.parametrize("kind", ["session", "action", "set"])
def test_current_and_frozen_parent_scope(pair, kind):
    svc, old, bench, fly = pair
    result = dispute(svc, bench, kind)
    assert result["status"] == "conflicted"
    expected = {bench["set_uuid"]}
    if kind == "session":
        expected.add(fly["set_uuid"])

    def pending(rows):
        return {r["set_uuid"] for r in rows if r.get("conflicted")}

    assert pending(svc.history_as_of(**WINDOW)) == expected
    assert pending(svc.history_summary_as_of(**WINDOW)) == expected
    session = svc.get_session(bench["session_id"])
    assert pending(session["sets"]) == expected
    assert pending(r for item in session["exercises"] for r in item["sets"]) == expected
    assert pending(inspect_training(svc.repo, {"set_uuid": row["set_uuid"]})["current"]
                   for row in (old, bench, fly)) == expected
    quality = strength_quality(svc.repo, DAY, DAY)
    assert {row["set_uuid"] for row in quality["pending"]} == expected
    assert pending(svc.history_as_of(**{**WINDOW, "cutoff_time": DAY + "T20:30:00+08:00"})) == set()
    with training_clock(DAY + "T22:00:00+08:00"):
        args = dict(choice="keep_current", event_id="resolve")
        svc.resolve_conflict(result["conflict_id"], **args)
        assert svc.resolve_conflict(result["conflict_id"], **args)["replayed"]
    assert not pending(svc.get_session(bench["session_id"])["sets"])
    assert pending(svc.history_summary_as_of(**WINDOW)) == expected


def test_parent_pending_has_no_calendar_or_summary_credit(pair):
    svc, _, bench, _ = pair
    dispute(svc, bench, "session")
    summary = workspace_summary(svc.repo, "力量", cutoff_time=CUT, period="week")["periods"][0]
    assert not summary["facts"]
    assert "待核" in "".join(summary["limitations"])
    current, = (r for r in calendar_sessions(svc, "2026-11") if r["name"] == "B")
    assert current["disputed_sets"] == 2 and current["completed_sets"] == 0


def test_progress_refuses_parent_dispute_after_reopen(pair):
    svc, _, bench, _ = pair
    dispute(svc, bench, "session")
    panel = progress(svc.repo.path)
    words = "".join("".join(m.value.split()) for m in panel.markdown)
    assert "8→9" not in words and "待核" in words


def test_unrelated_instances_do_not_donate_or_suppress_a_bench_set(pair):
    svc, old, bench, fly = pair
    dispute(svc, fly, "set")

    def evidence():
        visits = [svc.get_session_exercise(row["session_exercise_id"])["sets"] for row in (old, bench)]
        return [(p["previous_set_id"], p["current_set_id"], p["reps_change"])
                for p in compare_work_sets(*visits)["comparisons"]]

    expected = [(old["set_uuid"], bench["set_uuid"], 1)]
    assert evidence() == expected
    with training_clock(DAY + "T21:10:00+08:00") as clock:
        session = svc.get_session(bench["session_id"])
        for exercise in (BENCH, INCLINE):
            add(svc, session, exercise, 5, clock)
    assert evidence() == expected


def test_common_dispute_rule_controls_history_phone_and_progress(pair, monkeypatch):
    from healthzip.training import history

    svc, _, bench, _ = pair
    key = bench["set_uuid"]
    monkeypatch.setattr(history, "_disputed", lambda row, *_: row["set_uuid"] == key)
    assert [r["set_uuid"] for r in svc.history_as_of(**WINDOW) if r["conflicted"]] == [key]
    assert inspect_training(svc.repo, {"set_uuid": key})["current"]["conflicted"]
    panel = progress(svc.repo.path)
    assert any("待核" in row.value for row in panel.markdown)


def test_summary_counts_one_work_parent_and_preserves_both_revisions(pair):
    svc, _, bench, fly = pair
    with training_clock(DAY + "T19:00:00+08:00") as clock:
        child = svc.add_set(bench["session_exercise_id"], {
            "reps": 5, "completion_state": "completed", "load_unit": "kg", "load_value": 45,
            "relation_kind": "drop", "relation_group_id": "one", "parent_set_uuid": bench["set_uuid"],
            "ended_at": clock[0].isoformat()})
    summary = workspace_summary(svc.repo, "力量", cutoff_time=CUT, period="week")["periods"][0]
    facts = {x["label"]: x for x in summary["facts"]}
    assert facts["已记录工作组"]["value"] == 2
    assert facts["已完成实际组"]["value"] == 3
    assert facts["已记录工作组"]["source_revisions"] == {
        "strength_set:" + row["set_uuid"]: 1 for row in (bench, fly, child)
    }
    assert summary["strength_daily"][0]["work_sets"] == 2
    assert strength_quality(svc.repo, DAY, DAY)["card"]["facts"][1]["value"] == 2


@pytest.mark.parametrize("stop", ["technical_failure", "symptoms", "technical_limit", "discomfort"])
def test_report_and_comparison_restrict_the_same_historical_stop(pair, stop):
    from healthzip.analytics.work_set_reading import restriction

    _, old, bench, _ = pair
    current = dict(bench, stop_reason=stop)
    assert compare_work_sets([old], [current])["comparisons"][0]["reps_change"] is None
    assert restriction(current)


def test_standalone_reader_pins_the_same_file_after_first_activation(tmp_path, monkeypatch):
    from healthzip.db import workspace

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    path = tmp_path / "reader.sqlite"
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        svc.start_session("visible", session_id="one")
        exercise = svc.add_exercise("one", BENCH, {})
        svc.add_set(exercise["id"], {"reps": 3}, set_id="before")
        workspace.activate(path)
        with closing(Repository(path)) as current:
            TrainingService(current).edit_set("before", {"reps": 4}, base_revision=1)
        assert svc.get_session("one")["sets"][0]["reps"] == 4
        assert svc.get_session_exercise(exercise["id"])["sets"][0]["revision"] == 2
        assert not repo.conn.in_transaction
        with pytest.raises(workspace.WorkspaceError):
            svc.edit_set("before", {"reps": 5}, base_revision=2)
        assert svc.get_set("before")["reps"] == 4
        assert not repo.conn.in_transaction


@pytest.mark.parametrize("kind,valid", [("clean", 2), ("set", 1), ("session", 0), ("deleted", 0)])
def test_retrospective_training_respects_parent_and_dispute_scope(pair, kind, valid):
    from healthzip.analytics.v13 import analyze

    svc, _, bench, fly = pair
    if kind == "deleted":
        session = svc.get_session(bench["session_id"])
        with training_clock(DAY + "T21:00:00+08:00"):
            svc.delete_session(session["id"], base_revision=1, expected_children=session["child_digest"])
    elif kind != "clean":
        assert dispute(svc, bench, kind)["status"] == "conflicted"
    for current in (False, True):
        value = analyze(svc.repo, 1, cutoff_time=CUT, retrospective=current)["metrics"]["STR-01"]
        assert value["valid_n"] == valid
        assert set(value["source_record_ids"]) == {
            "strength_set:" + row["set_uuid"] for row in [fly, bench][:valid]
        }
        assert ("unresolved_input_conflict_excluded" in value["reason_codes"]) == (kind in ("session", "set"))


def test_calendar_aggregates_are_independent_of_physical_set_order(pair):
    svc, _, bench, _ = pair
    dispute(svc, bench, "set")
    trace = []
    svc.conn.set_trace_callback(trace.append)
    try:
        current = calendar_sessions(svc, "2026-11")
    finally:
        svc.conn.set_trace_callback(None)
    svc.conn.execute("PRAGMA reverse_unordered_selects=ON")
    try:
        assert calendar_sessions(svc, "2026-11") == current
    finally:
        svc.conn.execute("PRAGMA reverse_unordered_selects=OFF")
    today, = [row for row in current if row["name"] == "B"]
    assert (today["completed_sets"], today["disputed_sets"]) == (1, 1)
    # The batch computes counts and a canonical child digest. Sorting the
    # wide per-set condition documents a second time scales with the month.
    for query in trace:
        if "FROM strength_set " in query:
            plan = svc.conn.execute("EXPLAIN QUERY PLAN " + query)
            assert all("USE TEMP B-TREE FOR ORDER BY" not in row[-1] for row in plan)
