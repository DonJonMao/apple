"""One synthetic workout pattern with only the explicit declarations varied."""
from datetime import datetime, timedelta

from healthzip.training.service import TrainingService
from tests.monthly_report_v3_fixture import condition
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    EQUIPMENT,
    INCLINE,
    _selection,
    training_clock,
)
from tests.weekly_fixture import END, ZONE


def seed_ordinary(repo, case="ordinary"):
    service = TrainingService(repo)
    mode = case.removeprefix("attrib-")
    days = ("2026-11-16", "2026-11-21", "2026-11-25")
    if mode == "partial":
        days = ("2026-11-16", "2026-11-24", "2026-11-28")
    actions = (BENCH, INCLINE) if mode in {"mixed", "alternate"} else (BENCH,)
    with training_clock("2026-10-01T00:00:00+08:00"):
        for exercise in actions:
            name, kind, *_ = EQUIPMENT[exercise]
            service.create_equipment(name, kind, equipment_id=name)
    actuals = []
    for i, day in enumerate(days):
        if (mode == "single" and i < 2) or (mode == "history" and i == 2):
            continue
        started = datetime.fromisoformat(day + "T17:00:00+08:00")
        with training_clock(started) as clock:
            session = service.start_session(
                "普通训练", started_at=started.isoformat(),
                session_goals={"muscle_target_ids": [CHEST]} if mode == "session" else {},
                event_id="session-" + day)
            for pos, exercise in enumerate(actions):
                goals = {}
                if (mode == "partial" and i == 2) or mode in {"exercise", "warmup"} or (mode == "mixed" and exercise == BENCH):
                    goals = _selection(CHEST, 1)
                if mode == "category":
                    goals = _selection(CHEST, 1)
                    del goals["muscle_target_ids"]
                setup = condition(exercise) if mode != "free" else {}
                if mode == "no_protocol":
                    setup.pop("reference_protocol")
                action = service.add_exercise(session["id"], exercise, setup, goals, populate_sets=False,
                                              event_id=f"add-{day}-{pos}")
                _, _, basis, unit, load = EQUIPMENT[exercise]
                if mode == "warmup" and i:
                    clock[0] = started + timedelta(minutes=2)
                    service.add_set(action["id"], {
                        "set_type": "warmup", "completion_state": "completed", "reps": 5,
                        "load_value": 20, "load_unit": "kg", "started_at": started.isoformat(),
                        "ended_at": clock[0].isoformat()}, event_id="warm-" + day)
                for ordinal in range(2 if mode == "two_positions" else 1):
                    suffix = "-second" if ordinal else ""
                    began = started + timedelta(minutes=4 + pos * 5 + ordinal * 4)
                    clock[0] = began - timedelta(minutes=1)
                    draft = service.add_set(action["id"], {"set_type": "work", "completion_state": "draft"},
                                            event_id=f"draft-{day}-{pos}{suffix}")
                    clock[0] = began + timedelta(seconds=45)
                    value = (12, 10, 8)[i] if exercise == BENCH else (7, 9, 11)[i]
                    if mode == "two_positions":
                        value = 11 if ordinal == 0 else 10-i
                    row = service.edit_set(draft["set_uuid"], {
                        "set_type": "work", "completion_state": "completed", "started_at": began.isoformat(),
                        "ended_at": clock[0].isoformat(), "load_value": load, "load_unit": unit,
                        "reps": value, "rir": 2, "quality_status": "acceptable", "pain_flag": False},
                        base_revision=draft["revision"], event_id=f"done-{day}-{pos}{suffix}")
                    actuals.append(dict(day=day, exercise=exercise, reps=value, load=load, unit=unit,
                                        id=row["set_uuid"], revision=row["revision"], event_id=f"done-{day}-{pos}{suffix}",
                                        occurred_at=clock[0].isoformat(), session=session["id"], instance=action["id"],
                                        declared=goals, condition=setup))
            clock[0] = started + timedelta(minutes=20)
            service.end_session(session["id"], ended_at=clock[0].isoformat(), event_id="end-" + day)
    return dict(cutoff_time=END, timezone=ZONE, selection_context={}), actuals
