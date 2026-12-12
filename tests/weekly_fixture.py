"""Synthetic receipts shared by the product writer and actual Streamlit checks."""
from datetime import datetime

from healthzip.training.service import TrainingService
from tests.monthly_report_v3_fixture import (
    BENCH,
    EQUIPMENT,
    _actual_session,
    seed_monthly_v3,
    training_clock,
)
from tests.muscle_judgment_fixture import BACK, PULLDOWN, _session
from tests.sleep_strength_fixture import import_sleep

END = "2026-11-29T23:59:59+08:00"
PREVIOUS = "2026-11-22T23:59:59+08:00"
ZONE = "Asia/Shanghai"


def seed_week(repo, case="W02"):
    cutoff = {"W01": "2026-11-25T19:00:00+08:00", "W03": PREVIOUS,
              "W07": "2026-11-30T08:00:00+08:00", "W08": "2026-12-06T23:59:59+08:00"}.get(case, END)
    service = TrainingService(repo)
    seed = {}
    if case not in {"W09", "W10", "body"}:
        source = {"W04": "M04", "W05": "M06", "W11": "M08", "W12": "M07", "flat": "M09"}.get(case, "M01")
        seed = seed_monthly_v3(repo, source, with_plan=False)
    if case in {"W06", "W10"}:
        exercise = BENCH if case == "W10" else PULLDOWN
        with training_clock("2026-10-01T00:00:00+08:00"):
            name, kind, *_ = EQUIPMENT[exercise]
            service.create_equipment(name, kind, equipment_id=name)
        if case == "W10":
            _actual_session(repo, "2026-11-25", {BENCH: 8}, (BENCH,))
        else:
            for day, reps in [(20, 9), (26, 10)]:
                _session(repo, f"2026-11-{day}", {PULLDOWN: reps}, order=(PULLDOWN,),
                         target=BACK, representative=PULLDOWN)
    if case == "body":
        import_sleep(repo, datetime.fromisoformat("2026-11-25T18:00:00+08:00"), 450)
    if case == "load":
        row = seed["sessions"]["2026-11-21"]["records"][BENCH]
        with training_clock(PREVIOUS):
            service.edit_set(row["set_uuid"], {"load_value": 65}, base_revision=row["revision"])
    return {"cutoff_time": cutoff, "timezone": ZONE, "selection_context": {}}
