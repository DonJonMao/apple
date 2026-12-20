"""Hand-authored workload and expectations. No database, clock or product code."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from .ledger import Intent, Set

FIRST = datetime.fromisoformat("2023-12-18T12:00:00+08:00")
TOTAL, MACHINE = "external_total_kg", "machine_setting"
PLAN = (
    ("barbell_bench_press", 60, TOTAL),
    ("smith_incline_press", 20, "plates_per_side_kg"),
    ("cable_chest_fly", 32, MACHINE),
    ("lat_pulldown", 65, MACHINE),
    ("seated_cable_row", 60, MACHINE),
    ("barbell_bent_over_row", 50, TOTAL),
    ("barbell_back_squat", 80, TOTAL),
    ("barbell_romanian_deadlift", 85, TOTAL),
    ("lying_leg_curl", 45, MACHINE),
    ("barbell_overhead_press", 40, TOTAL),
    ("dumbbell_lateral_raise", 8, "per_dumbbell_kg"),
    ("barbell_curl", 24, TOTAL),
)


@dataclass(frozen=True)
class Slot:
    week: int
    day: int
    index: int
    number: int

    @property
    def session(self):
        return f"s{self.week:03}-d{self.day}"

    @property
    def exercise(self):
        return f"{self.session}-x{self.index}"

    @property
    def uid(self):
        return f"{self.exercise}-{self.number}"

    @property
    def start(self):
        return FIRST + timedelta(weeks=self.week, days=(0, 1, 3, 5)[self.day])

    @property
    def end(self):
        return self.start + timedelta(minutes=65)

    @property
    def rack(self):
        return 3 * self.day + self.index

    @property
    def catalog(self):
        return "psa.ex." + PLAN[self.rack][0]

    def condition(self):
        return {
            "load_basis": PLAN[self.rack][2], "load_basis_confirmed": True,
            "settings": {"rack": self.rack}, "settings_confirmed": True, "side": "bilateral",
            "rom_protocol": "consistent", "repetition_semantics": "full_repetitions",
        }

    def steps(self):
        _, base, basis = PLAN[self.rack]
        reps = 10 + self.week % 4 - self.number
        time = self.start + timedelta(minutes=2 + 18 * self.index + 4 * self.number)
        weight = Decimal(base + 2 * (self.week // 5 % 5))
        value = Set(self.exercise, basis, time, reps, weight, rir=2)
        yield Intent(self.uid + "-add", self.uid, "create", 0, value)
        if (self.index, self.number) == (1, 2) and (self.week + self.day) % 3 == 0:
            for version, adjustment in enumerate((1, -1, 2), 1):
                yield Intent(f"{self.uid}-edit{version}", self.uid, "edit", version, reps + adjustment)
        if (self.day, self.index, self.number) == (0, 2, 3) and self.week % 5 == 0:
            yield Intent(self.uid + "-del", self.uid, "delete", 1)
            yield Intent(self.uid + "-putback", self.uid, "undo", 2, self.uid + "-del")


def week_slots(week):
    for day in range(4):
        for index in range(3):
            for number in range(4):
                yield Slot(week, day, index, number)


def cycle(round_number):
    """The starting record was saved once as draft and once as completed."""
    rev = 2 + (round_number - 1) * 6
    prefix = f"round-{round_number}"
    edit = Intent(prefix + "-edit", "cycle", "edit", rev, 9 + round_number % 8)
    yield edit
    yield edit
    previous = edit.key
    for n in (1, 2, 3):
        key = prefix + f"-inverse-{n}"
        yield Intent(key, "cycle", "undo", rev + n, previous)
        previous = key
    yield Intent(prefix + "-delete", "cycle", "delete", rev + 4)
    yield Intent(prefix + "-restore", "cycle", "undo", rev + 5, prefix + "-delete")
