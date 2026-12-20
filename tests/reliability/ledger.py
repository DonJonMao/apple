"""Small executable specification. All IDs here belong to the input world."""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True)
class Set:
    owner: str
    basis: str | None
    actual: datetime
    reps: int
    weight: Decimal
    unit: str = "kg"
    rir: int | None = None
    pain: bool | None = None
    deleted: bool = False
    state: str = "completed"

    def __post_init__(self):
        assert self.actual.utcoffset() is not None and isinstance(self.weight, Decimal)

    @property
    def kilograms(self):
        return self.weight * {"kg": Decimal(1), "lb": Decimal("0.45359237")}[self.unit]


@dataclass(frozen=True)
class Intent:
    key: str
    target: str
    action: str
    base: int
    value: Set | tuple | int | str | None = None
    previous: str | None = None
    generation: int = 1


class Book:
    def __init__(self):
        self.generation = 1
        self.requests = {}
        self.sets = defaultdict(list)
        self.effects = {}
        self.pending = {}
        self.children = {}
        self.successors = {}
        self.phones = defaultdict(dict)
        self.queues = defaultdict(list)
        self.heads = {}
        self.frozen = {}
        self.commits = []
        self.visible = 0

    def backup(self):
        return deepcopy(self)

    def activate(self, copy):
        copy.generation = self.generation + 1
        copy.queues, copy.phones = self.queues, self.phones
        return copy

    def enqueue(self, phone, intent):
        self.queues[phone].append(intent)

    def acknowledge(self, phone, key):
        intent = self.queues[phone][0]
        assert intent.key == key and self.requests[key][1] == "saved"
        self.phones[phone][intent.target] = len(self.sets[intent.target])
        self.queues[phone].pop(0)

    def accept_source(self, source, kind, uid, version, value):
        key = source, kind, uid
        if key in self.heads:
            old, prior = self.heads[key]
            if (old, prior) == (version, value):
                return "duplicate"
            if old is None or version is None or version == old:
                return "review"
            if version < old:
                return "stale"
        self.heads[key] = version, value
        return "accepted"

    def snapshot(self):
        return {uid: versions[-1] for uid, versions in self.sets.items() if versions}

    def freeze(self, report):
        assert self.visible == len(self.commits)
        self.frozen.setdefault(report, (self.visible, self.snapshot(), dict(self.heads)))

    def step(self, request, publish=True):
        k, target, op = request.key, request.target, request.action
        if request.generation != self.generation:
            return "wrong_workspace"
        if k in self.requests:
            original, result = self.requests[k]
            return result if request == original else "rejected"
        if request.previous and self.requests.get(request.previous, (None, None))[1] != "saved":
            return "blocked"
        versions = self.sets[target]
        before = versions[-1] if versions else None
        status = "saved"
        if request.base != len(versions):
            self.pending[k] = request
            status = "conflicted"
        elif op == "keep":
            assert self.pending.pop(request.value).target == target
        else:
            if op == "create":
                assert not before and isinstance(request.value, Set)
                after = request.value
            elif op == "undo":
                original, expected = self.effects[request.value]
                assert before == expected and original is not None
                if original == expected:
                    # Reaffirming a value is evidence of intent but has no inverse.
                    return "rejected"
                after = original
            elif op == "delete":
                assert not before.deleted
                after = replace(before, deleted=True)
            elif op == "edit":
                assert not before.deleted
                after = replace(before, reps=request.value)
            else:
                raise AssertionError(op)
            versions.append(after)
            self.effects[k] = before, after
        self.requests[k] = request, status
        self.commits.append(k)
        if publish:
            self.visible = len(self.commits)
        return status


class World(Book):
    """A scheduled training world. Each action instance belongs to one session."""

    def __init__(self):
        super().__init__()
        self.sessions = {}
        self.moves = {}
        self.latest = {}
        self.order = {}

    def step(self, request, publish=True):
        k, target, op, value = request.key, request.target, request.action, request.value
        if k in self.requests or request.generation != self.generation:
            return super().step(request, publish)
        if op == "start":
            self.sessions[target] = [1, "in_progress"]
            self.order[target] = []
        elif op == "end":
            self.sessions[target] = [request.base + 1, "completed"]
        elif op in {"move", "replace"}:
            parent, basis, old = value
            if old:
                self.moves[old][2] += 1
                self.successors[old] = target
            self.moves[target] = [parent, basis, 1]
            self.order[parent].append(target)
        elif op == "reorder":
            self.order[target] = list(value)
            for m in value:
                self.moves[m][2] += 1
            self.sessions[target][0] += 1
        elif op == "condition":
            if any(row.owner == target for row in self.snapshot().values()):
                return "rejected"
            self.moves[target][1:] = [value, request.base+1]
        else:
            if op == "apply":
                proposal = self.pending.pop(value)
                child = replace(proposal, key=k+"/accepted", base=request.base)
                self.children[k] = child.key
                self.step(child, publish)
            else:
                result = super().step(request, publish)
                if result == "saved" and op != "keep":
                    self.latest[target] = k
                return result
        self.requests[k] = request, "saved"
        self.commits.append(k)
        if publish:
            self.visible = len(self.commits)
        return "saved"

    def expected(self):
        pending = {p.target for p in self.pending.values()}
        return {uid: (len(self.sets[uid]), r.owner, r.basis, r.actual, r.reps,
                      r.weight, r.unit, r.rir, r.pain, r.deleted, uid in pending)
                for uid, r in self.snapshot().items()}


def generate(seed, count):
    from datetime import timedelta
    from random import Random

    rng, world = Random(seed), World()
    choices = ("external_total_kg", "plates_per_side_kg")
    epoch = datetime.fromisoformat("2025-10-01T01:00:00+08:00")
    for i in range(count):
        key = f"s{seed}-e{i}"
        open_sessions = [s for s, (_, state) in world.sessions.items() if state == "in_progress"]
        current = world.snapshot()
        free = [s for s in current if s not in {p.target for p in world.pending.values()}]
        living = [s for s in free if not current[s].deleted]
        reversible = [s for s in free if world.effects[world.latest[s]][0] is not None]
        moves = [m for m, (s, _, _) in world.moves.items() if s in open_sessions and m not in world.successors]
        schedule = ["start"] if not open_sessions else ["move"] * 3
        if moves:
            schedule += ["create"] * 8 + ["replace", "condition", "condition", "reorder"]
            if not world.pending:
                schedule += ["end"]
        if living:
            schedule += ["edit"] * 6 + ["delete"] * 4 + ["conflict"] * 4
        if reversible:
            schedule += ["undo"] * 5
        if world.pending:
            schedule += ["apply", "keep"] * 5
        if world.effects:
            schedule += ["replay", "replay", "collision"]
        if i >= count-1-len(world.pending) and world.pending:
            schedule = ["keep", "apply"]
        op = rng.choice(schedule)
        if op == "start":
            a = Intent(key, "s"+key, op, 0, epoch.isoformat())
        elif op == "end":
            s = rng.choice(open_sessions)
            a = Intent(key, s, op, world.sessions[s][0], (epoch+timedelta(days=2)).isoformat())
        elif op == "reorder":
            s = rng.choice(open_sessions)
            order = list(world.order[s])
            rng.shuffle(order)
            a = Intent(key, s, op, world.sessions[s][0], tuple(order))
        elif op in ("move", "replace"):
            old = rng.choice(moves) if op == "replace" else None
            s = world.moves[old][0] if old else rng.choice(open_sessions)
            a = Intent(key, "m"+key, op, world.moves[old][2] if old else 0, (s, rng.choice(choices), old))
        elif op == "condition":
            m = rng.choice(moves)
            a = Intent(key, m, op, world.moves[m][2], next(b for b in choices if b != world.moves[m][1]))
        elif op == "create":
            m = rng.choice(moves)
            a = Intent(key, "u"+key, op, 0, Set(m, world.moves[m][1], epoch+timedelta(minutes=i+1),
                       rng.randint(4, 18), Decimal(rng.randint(4, 120))/2))
        elif op in ("keep", "apply"):
            conflict = rng.choice(list(world.pending))
            uid = world.pending[conflict].target
            a = Intent(key, uid, op, len(world.sets[uid]), conflict)
        elif op in ("replay", "collision"):
            original = rng.choice([v[0] for k, v in world.requests.items() if k in world.effects and "/" not in k])
            a = original if op == "replay" else Intent(original.key, original.target, "edit", 0, 99)
        else:
            uid = rng.choice(reversible if op == "undo" else living)
            a = Intent(key, uid, "edit" if op == "conflict" else op,
                       0 if op == "conflict" else len(world.sets[uid]),
                       world.latest[uid] if op == "undo" else None if op == "delete" else rng.randint(3, 19))
        outcome = world.step(a)
        yield op, a, outcome, world


def verify_snapshot(book, sample):
    expected = book.expected()
    assert sample["sets"] == expected, ("sets", expected, sample["sets"])
    assert sample["count"] == sum(not r[-2] for r in expected.values()), "history_count"
    assert sample["active"] == sorted(k for k, r in expected.items() if not r[-2]), "history_rows"
    assert sample["generations"] == {book.generation}, "old_generation"
    assert sample["requests"] == {k: status for k, (_, status) in book.requests.items()}, "receipts"
    assert sample["decisions"] == book.children, "undo_targets"
