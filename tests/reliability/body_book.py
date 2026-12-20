"""Hand-specified report inputs and endpoints, independent of storage and report code."""
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5

ZONE = timezone(timedelta(hours=8))
BASIS = "plates_per_side_kg"
LIFT = "psa.ex.smith_incline_press"
DEVICE = "synthetic-smith"
WEIGHT = Decimal("30")


def at(month, day, hour=18, minute=0):
    return datetime(2026, month, day, hour, minute, tzinfo=ZONE)


def key(day, position):
    return str(uuid5(NAMESPACE_URL, f"https://example.invalid/bench/{day.date()}/{position}"))


@dataclass(frozen=True)
class Set:
    uid: str
    session: datetime
    start: datetime
    reps: int
    revision: int = 1
    deleted: bool = False


@dataclass(frozen=True)
class Sample:
    name: str
    start: datetime
    end: datetime
    bpm: int | None = None
    precision: str = "instant"


def night(end, minutes, precision="instant"):
    return Sample(f"night-{end.date()}", end - timedelta(minutes=minutes), end, precision=precision)


def pulse(at, bpm):
    return Sample(f"pulse-{at.date()}", at, at, bpm)


def delayed_samples():
    items = []
    for i in range(61):
        end = at(10, 1, 7) + timedelta(days=i)
        items.append(night(end, 360 + 50 * (i % 3)))
        if i % 4:
            items.append(pulse(end, 65 + i % 6))
    return items


class Book:
    def __init__(self):
        self.history = {}
        self.samples = {}
        self.issues = {}

    def session(self, start, reps):
        rows = []
        for pos in (1, 2, 3):
            uid = key(start, pos)
            assert uid not in self.history
            row = Set(uid, start, start + timedelta(minutes=3 * pos - 1), reps)
            self.history[uid] = [row]
            rows.append(row)
        return rows

    def change(self, uid, **fields):
        previous = self.history[uid][-1]
        self.history[uid].append(replace(previous, revision=previous.revision + 1, **fields))
        return previous.revision

    def receive(self, samples, stamp):
        for sample in samples:
            assert sample.name not in self.samples
            self.samples[sample.name] = sample, stamp

    def freeze(self, name, stamp):
        assert name not in self.issues
        self.issues[name] = stamp, {k: h[-1] for k, h in self.history.items() if not h[-1].deleted}, dict(self.samples)
        return self.issues[name]


# No interpolation across Nov 11 (ended exactly 24 h earlier), 17 (late),
# 23 (missing) or 29 (unknown time precision). 14 closes at the upper bound.
BOUNDARIES = {
    # training day: (observed minutes, already known, repetitions)
    2: (420, True, 8), 5: (300, True, 12), 8: (420, True, 8),
    11: (None, None, 9), 14: (420, True, 8), 17: (300, False, 11),
    20: (300, True, 6), 23: (None, None, 7), 26: (420, True, 10),
    29: (None, None, 10),
}
EDGES = [(2, 5), (5, 8)]
BPM = {2: 61, 5: 63, 8: 67, 11: 70, 17: 65, 20: 69, 26: 64}
HEART_EDGES = [(2, 5), (5, 8), (8, 11), (17, 20)]


def sleep_schedule():
    """Sorted receipt/recording intents. Plain datetimes are the clock inputs."""
    for i in range(28, 0, -1):
        end = at(11, 2, 7) - timedelta(days=i)
        yield end + timedelta(minutes=5), [night(end, 420)]
    for day, (minutes, known, reps) in BOUNDARIES.items():
        start = at(11, day)
        if day == 11:
            yield at(11, 10, 19), [night(at(11, 10), 420)]
        if day in BPM:
            yield at(11, day, 8), [pulse(at(11, day, 7), BPM[day])]
        if day == 29:
            yield at(11, day, 12), [night(at(11, day, 7), 420, "day")]
        elif known:
            end = start if day == 14 else at(11, day, 7)
            arrival = start if day == 14 else at(11, day, 9)
            yield arrival, [night(end, minutes)]
        yield start, reps
        if known is False:
            yield at(11, day, 22), [night(at(11, day, 7), minutes)]


def expected_edges(days, position):
    return [(key(at(11, start), position), key(at(11, end), position)) for start, end in days]


def expected_followup():
    return {key(at(10, 23), pos): [
        (key(at(11, d), pos), 1, 12 + j)
        for j, d in enumerate((2, 9, 16, 23))
    ] for pos in (1, 2, 3)}


def check_edges(observed, joint):
    """Each endpoint carries an original set, its own sensor sample and the visible revision."""
    expected = {}
    for position in (1, 2, 3):
        for metric, edges, prefix in (("main_sleep_minutes", EDGES, "night"),
                                      ("resting_heart_rate_bpm", HEART_EDGES, "pulse")):
            for a, b in edges:
                refs = (key(at(11, a), position), key(at(11, b), position))
                expected[metric, refs] = [
                    (1, BOUNDARIES[d][2], f"{prefix}-{at(11, d).date()}", 1,
                     BPM[d] if prefix == "pulse" else BOUNDARIES[d][0], at(11, d, 8 if prefix == "pulse" else 9))
                    for d in (a, b)
                ]
    assert observed == expected, (observed, expected)
    wanted = {edge for p in (1, 2, 3) for edge in expected_edges(EDGES, p)}
    assert set(joint) == wanted and len(joint) == len(wanted)


def check_nights(observed):
    assert len(observed) == len(BOUNDARIES) * 3
    for position in (1, 2, 3):
        for d, (minutes, known, reps) in BOUNDARIES.items():
            assert observed[key(at(11, d), position)] == (minutes, known, reps)


def check_prior(observed):
    wanted = {uid: ("october-stage", "observed_rise", rows) for uid, rows in expected_followup().items()}
    assert observed == wanted, (observed, wanted)


def check_run(observed, minutes):
    assert observed == [(at(11, 1, 21), at(11, 1, 21) + timedelta(minutes=minutes), minutes * 60)]


def check_document(old, candidate):
    assert candidate == old
