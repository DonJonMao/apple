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
    value: Set | int | str | None = None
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
