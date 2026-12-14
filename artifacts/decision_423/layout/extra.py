"""Four separate histories. Dense follows supplied QA422/inspect_cases.py."""

from datetime import datetime

from healthzip.training.service import TrainingService
from tests.decision_fixture_421 import history_session
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    EQUIPMENT,
    FLY,
    INCLINE,
    import_sleep,
    training_clock,
)

EXTRA = dict(
    dense=("10", "13 场 117 组"),
    seven=("10", "7 场 7 组"),
    five=("04", "两项各首升次降，夹胸持平"),
    equipment=("10", "长中文、同名双器械"),
)


def more(repo, name):
    svc = TrainingService(repo)
    with training_clock("2026-10-01T12:00:00+08:00"):
        for key in [BENCH, INCLINE, FLY]:
            equip, kind, *_ = EQUIPMENT[key]
            svc.create_equipment(equip, kind, equipment_id=equip)
    dates = [2, 5, 9, 12, 16, 18, 20, 23, 25, 26, 28, 29, 30]
    reps = [8, 10, 9, 11, 10, 9, 12, 13, 15, 12, 10, 9, 8]
    sleep = [390 + i * 4 for i in range(13)]
    if name == "seven":
        dates = [2, 5, 8, 12, 16, 21, 25]
        reps = [8, 10, 9, 8, 7, 6, 5]
        sleep = [450, 405, 405, None, None, None, None]
    if name == "five":
        dates = [10, 16, 21, 25]
        sleep = [450, 420, 450, 450]
    for i, day in enumerate(dates):
        date = f"2026-11-{day:02}"
        if sleep[i] is not None:
            import_sleep(repo, datetime.fromisoformat(date + "T18:00:00+08:00"), sleep[i])
        if name == "dense":
            sets = {
                e: [dict(reps=v, rir=1 + j % 2) for j, v in enumerate(nums)]
                for e, nums in [
                    (BENCH, [reps[i], 9 + i % 4, 7 + i % 3]),
                    (INCLINE, [8 + i % 5, 9, 8 - i % 3]),
                    (FLY, [12, 11, 10]),
                ]
            }
        if name == "seven":
            sets = {BENCH: [dict(reps=reps[i], rir=2)]}
        if name == "five":
            sets = {
                e: [dict(reps=8 + i, rir=2), dict(reps=12 - i, rir=2)] for e in [BENCH, INCLINE]
            }
            sets[FLY] = [dict(reps=12, rir=2)]
        history_session(svc, dict(day=date, sets=sets), CHEST, "180s")
