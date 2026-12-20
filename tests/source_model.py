"""Independent, ordered-by-version health source specification. Standard library only."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
from random import Random


@dataclass(frozen=True)
class Input:
    source: str
    key: str
    kind: str
    month: int
    version: int
    value: Decimal | None

    @property
    def subject(self):
        return self.source, self.kind, self.key

    def packet(self):
        day = f"{2022 + self.month // 12}-{1 + self.month % 12:02d}-16"
        row = dict(id=self.key, sync_version=self.version)
        if self.value is None:
            return "deleted", dict(row, kind=self.kind)
        start = day + "T06:00:00+08:00"
        if self.kind == "sample":
            return "samples", dict(row, type="weight_body_mass", value=int(self.value),
                                   unit="kg", date=start)
        return "workouts", dict(row, name="Run", energy=int(self.value), energyUnit="kcal",
                                start=start, end=day + "T07:00:00+08:00")


def deliveries(seed):
    rng = Random(seed)
    # Printable names collide by design. Only the tuple identifies an object.
    for source, prefix in (("phone", "b:"), ("phone:b", "")):
        history = []
        for m in range(36):
            for kind in ("sample", "workout"):
                for version in range(1, 10):
                    delete = version in {3, 6} or version == 9 and ((m % 4 == 0) == bool(prefix))
                    value = 80 + m % 4 + version % 3 if kind == "sample" else 400 + 10 * (version % 4)
                    history.append(Input(source, prefix + str(m), kind, m, version,
                                         None if delete else Decimal(value)))
        history += rng.choices(history, k=300)
        rng.shuffle(history)
        for i in range(0, len(history), 55):
            batch = defaultdict(list)
            for item in history[i:i+55]:
                batch[item.packet()[0]].append(item)
            yield source, {k: [item.packet()[1] for item in v] for k, v in batch.items()}, [
                item for k in ("workouts", "samples", "deleted") for item in batch[k]
            ]


class SourceBook:
    def __init__(self):
        self.accepted = defaultdict(list)
        self.results = Counter()

    def advance(self, batch):
        for item in batch:
            history = self.accepted[item.subject]
            before = history[-1] if history else None
            if before and before.version >= item.version:
                self.results["duplicate" if before.version == item.version else "stale"] += 1
                continue
            active = before is not None and before.value is not None
            if item.value is None:
                self.results["deleted" if active else "duplicate"] += 1
            else:
                self.results["updated" if active else "new"] += 1
            history.append(item)

    def snapshot(self):
        heads = [history[-1] for history in self.accepted.values()]
        return sorted((h.source, h.kind, h.source + ":" + h.key, h.value, h.version)
                      for h in heads if h.value is not None)
