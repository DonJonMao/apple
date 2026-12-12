"""Independent 4.19 comparisons using a real local training history and event clocks."""
from datetime import datetime

from healthzip.training.service import TrainingService
from tests.monthly_report_v3_fixture import (
    BENCH,
    EQUIPMENT,
    FLY,
    INCLINE,
    ORDER,
    _actual_session,
    seed_monthly_v3,
    training_clock,
)
from tests.sleep_strength_fixture import import_sleep
from tests.weekly_fixture import END, ZONE

# Single-variable controls. Each tuple lists actual repetitions on the 16th,
# 21st and 25th respectively. "short" deliberately has just two sessions.
SEQUENCES = {
    "turn": ((8, 10, 8), (8, 10, 8), (12, 12, 12)),
    "drop": ((12, 10, 8), (12, 10, 8), (12, 12, 12)),
    "short": ((10, 8), (10, 8), (12, 12)),
    "rise": ((8, 10, 12), (8, 10, 12), (8, 10, 12)),
    "steady": ((10, 10, 10), (10, 10, 10), (10, 10, 10)),
    "unrelated": ((10, 10, 10), (10, 10, 10), (10, 10, 10)),
    "rebound": ((12, 8, 10), (12, 8, 10), (12, 12, 12)),
    "split": ((12, 10, 8), (8, 10, 8), (8, 10, 12)),
    "within": ((8, 10, 8), (8, 10, 8), (12, 12, 12)),
    "interrupted": ((8, 10, 8), (8, 10, 8), (12, 12, 12)),
}


def seed_week_419(repo, case):
    """Return writer inputs. For selected plans pass week_start='2026-11-23'."""
    if case in {"order_plan", "plan1", "plan12"}:
        inputs = seed_monthly_v3(repo, "M06" if case == "order_plan" else "M01")["analysis"]
        if case == "plan12":
            inputs["cutoff_time"] = "2026-12-12T16:00:00+08:00"
        return inputs
    sequences = SEQUENCES[case]
    service = TrainingService(repo)
    with training_clock("2026-10-01T00:00:00+08:00"):
        for exercise in ORDER:
            name, kind, *_ = EQUIPMENT[exercise]
            service.create_equipment(name, kind, equipment_id=name)
    dates = (23, 24, 25) if case == "within" else (16, 21, 25)
    for i, day in enumerate(dates[-len(sequences[0]):]):
        date = f"2026-11-{day}"
        values = {BENCH: sequences[0][i], INCLINE: sequences[1][i], FLY: sequences[2][i]}
        import_sleep(repo, datetime.fromisoformat(date + "T18:00:00+08:00"), 450)
        row = _actual_session(repo, date, values, ORDER)
        if case == "unrelated" and day == 25:
            with training_clock("2026-11-25T19:00:00+08:00"):
                original = row["records"][BENCH]
                service.edit_set(original["set_uuid"], {"load_value": 65}, base_revision=original["revision"])
        if case == "interrupted" and day == 16:
            with training_clock("2026-11-16T19:00:00+08:00"):
                for key in (BENCH, INCLINE):
                    original = row["records"][key]
                    service.edit_set(original["set_uuid"], {"load_value": EQUIPMENT[key][-1]+5},
                                     base_revision=original["revision"])
    return {"cutoff_time": END, "timezone": ZONE, "selection_context": {}}
