"""Slot expectations are literal creation records, independent of the slot resolver."""

from contextlib import closing
from datetime import timedelta

import pytest

from healthzip.analytics.body_metrics import analyze_questions
from healthzip.analytics.question_context import event_training_context
from healthzip.db.repository import Repository
from healthzip.training.sequence_review import compare_work_sets, review_sequence
from healthzip.training.service import TrainingService
from tests.muscle_judgment_fixture import (
    BENCH,
    EQUIPMENT,
    INCLINE,
    MONTH_CUTOFF,
    _condition,
    training_clock,
)
from tests.science.test_question_context import add_record


@pytest.mark.parametrize("warmups", [(0, 0), (1, 0), (0, 1), (1, 1)])
def test_work_slot_endpoints_match_between_questions_and_order_review(tmp_path, warmups):
    with closing(Repository(tmp_path / "questions.db")) as db:
        service = TrainingService(db)
        with training_clock("2026-09-01T12:00:00+08:00"):
            for exercise in (INCLINE, BENCH):
                key, kind, *_ = EQUIPMENT[exercise]
                service.create_equipment(key, kind, equipment_id=key)
        sessions, ledger = [], []
        for index, day in enumerate(("06", "19")):
            with training_clock(f"2026-11-{day}T17:00:00+08:00") as clock:
                session = service.start_session("order", started_at=clock[0].isoformat())["id"]
                sessions.append(session)
                ledger.append([])
                for exercise in (INCLINE, BENCH):
                    item = service.add_exercise(session, exercise, _condition(exercise), populate_sets=False)
                    plan = [("work", 20, 8)] if exercise == INCLINE else (
                        [("warmup", 17, 3)] * warmups[index] + [("work", 53, n + index) for n in (14, 6)]
                    )
                    for role, kg, reps in plan:
                        clock[0] += timedelta(minutes=3)
                        record = service.add_set(item["id"], actual={
                            "completion_state": "completed", "set_type": role, "load_value": kg,
                            "load_unit": "kg", "reps": reps, "ended_at": clock[0].isoformat(),
                        })
                        if exercise == BENCH and role == "work":
                            ledger[-1].append(record["set_uuid"])
                clock[0] += timedelta(minutes=1)
                service.end_session(session, ended_at=clock[0].isoformat())
            add_record(db, "health_sample", index + 1, f"2026-11-{day}T15:00:00+08:00",
                       canonical_type="menstrual_flow", category_value="light")
        expected = [(a, b, 1) for a, b in zip(*ledger, strict=True)]
        scope = dict(window_start="2026-11-01T00:00:00+08:00", window_end=MONTH_CUTOFF, cutoff_time=MONTH_CUTOFF)
        views = {v["id"]: v for v in analyze_questions(db, question_ids=["W1", "W4", "W8"], **scope)}
        sequence = review_sequence(service, sessions[1], sessions[0], INCLINE, BENCH)
        for pairs in (sequence["comparisons"], [r for r in views["W8"]["rows"]
                                                if r["type"] == "event_set_pair" and float(r["previous_load_value"]) == 53]):
            assert [(p["previous_set_id"], p["current_set_id"], p["reps_change"]) for p in pairs] == expected
            assert [p["set_number"] for p in pairs] == [1, 2]
            assert [p["previous_raw_number"] for p in pairs] == [1 + warmups[0], 2 + warmups[0]]
            assert all(p["previous_revision"] == p["current_revision"] == 1 for p in pairs)
        for view in (views["W1"], views["W4"]):
            groups = [g for g in view["ordinary_training"]["series"] if g["exercise_id"] == BENCH and g["set_type"] == "work"]
            assert [(c["previous_record_id"], c["record_id"], c["same_load_repetitions_change"])
                    for group in groups for c in group["comparisons"]] == expected
        assert [(*r["source_record_ids"], r["difference"]) for r in views["W1"]["rows"]
                if r["type"] == "set_pair" and r["exercise_id"] == BENCH] == expected
        assert analyze_questions(db, question_ids=["W8"], **scope)[0]["fact_id"] == views["W8"]["fact_id"]


def _point(i, n, session, state="completed", role="work"):
    return dict(session_id=session, session_exercise_id=session * 10, exercise_id=BENCH, user_id="local",
                definition_version=1, condition=_condition(BENCH), set_number=n, set_uuid=i, revision=2,
                completion_state=state, set_type=role, load_value=54, load_unit="kg", reps=7,
                ended_at=f"2021-07-0{session}T17:{n:02}:00Z")


@pytest.mark.parametrize("state", ["skipped", "aborted", "draft", "in_progress", "deleted"])
def test_hole_is_not_compressed(state):
    a = [_point("a", 1, 1), _point("b", 2, 1), _point("c", 3, 1)]
    b = [_point("h", 1, 2, role="warmup"), _point("d", 2, 2), _point("e", 3, 2, state), _point("f", 4, 2)]
    if state == "deleted":
        b[2].update(deleted_at="2021-07-03T10:00:00Z", completion_state="completed")
    compared = compare_work_sets(a, b)
    assert [(p["previous_set_id"], p["current_set_id"]) for p in compared["comparisons"]] == [("a", "d"), ("c", "f")]
    assert compared["unmatched_previous"] == ["b"]


def test_event_context_is_stable_and_does_not_pair_duplicate_positions():
    events = [dict(title="记录", source="test", date=f"2021-07-0{d}T16:00:00Z", source_record_ids=[d])
              for d in [1, 3]]
    sessions = [dict(id=d, started_at=f"2021-07-0{d}T17:00:00Z") for d in [1, 3]]
    points = [_point("a", 1, 1), _point("b", 2, 1), _point("c", 1, 3), _point("d", 2, 3),
              {**_point("other", 1, 3), "session_exercise_id": 21}]
    entries = event_training_context(events, sessions, points, "UTC", comparisons=True)
    assert entries == event_training_context(events[::-1], sessions[::-1], points[::-1], "UTC", comparisons=True)
    assert [(p["previous_set_id"], p["current_set_id"]) for p in entries[1]] == [("b", "d")]


@pytest.mark.parametrize("middle", ["aborted", "skipped", "draft"])
def test_w8_keeps_a_wholly_unfinished_middle_exercise_as_a_break(tmp_path, middle):
    with closing(Repository(tmp_path / "middle.db")) as db:
        service = TrainingService(db)
        with training_clock("2026-09-01T12:00:00+08:00"):
            key, kind, *_ = EQUIPMENT[BENCH]
            service.create_equipment(key, kind, equipment_id=key)
        ledger = []
        for i, state in enumerate(("completed", middle, "completed")):
            day = f"2026-11-{4 + 5*i:02d}"
            with training_clock(day + "T18:00:00+08:00") as clock:
                session = service.start_session(day)
                exercise = service.add_exercise(session["id"], BENCH, _condition(BENCH), populate_sets=False)
                clock[0] += timedelta(minutes=2)
                data = {} if state == "draft" else {"completion_state": state, "set_type": "work"}
                if state in {"completed", "aborted"}:
                    data.update(load_value=50, load_unit="kg", reps=7 + i if state == "completed" else 0,
                                ended_at=clock[0].isoformat(), stop_reason="pain" if state == "aborted" else None)
                saved = service.add_set(exercise["id"], actual=data)
                ledger.append(saved["set_uuid"])
                clock[0] += timedelta(minutes=1)
                if state != "draft":
                    service.end_session(session["id"], ended_at=clock[0].isoformat())
            add_record(db, "health_sample", i + 1, day + "T15:00:00+08:00",
                       canonical_type="menstrual_flow", category_value="light")
        question, = analyze_questions(db, question_ids=["W8"], window_start="2026-11-01T00:00:00+08:00",
                                      window_end=MONTH_CUTOFF, cutoff_time=MONTH_CUTOFF)
        assert not any(r["type"] == "event_set_pair" for r in question["rows"])
        links = [r for r in question["rows"] if r["type"] == "event_training"]
        assert [len(r["actual_sets"]) for r in links] == [1, 0, 1]
        interruption, = links[1]["incomplete_work_sets"]
        assert (interruption["set_id"], interruption["completion_state"]) == (ledger[1], middle)
