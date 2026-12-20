"""Mutate one observation at a time, after the independent model has run."""
import ast
import sys
from copy import deepcopy
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from .ledger import Intent, Set, World, verify_snapshot
from .trial import Adapter


def test_independent_models():
    here = Path(__file__).parent
    for path in [here / name for name in ("ledger.py", "body_book.py", "calendar_model.py", "bench_inputs.py",
                                           "../source_model.py")]:
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [node.module] if isinstance(node, ast.ImportFrom) else [n.name for n in node.names]
                for name in names:
                    if getattr(node, "level", 0) == 1 and name == "ledger":
                        continue  # Independently traversed above.
                    root = name.split(".")[0]
                    assert root in sys.stdlib_module_names and root not in {"sqlite3", "_sqlite3"}, path


def sample(adapter):
    db = adapter.repo
    svc = adapter.svc
    by_event = {v: k for k, v in adapter.events.items()}
    by_move = {v: k for k, v in adapter.moves.items()}
    raw = svc.audit_events()
    history = svc.history_as_of(cutoff_time="2099-01-01T00:00:00Z")
    pending = {r["entity_id"] for r in svc.list_conflicts()}
    requests, decisions, generations = {}, {}, set()
    for event in raw:
        if event["entity_type"] not in {"set", "session", "session_exercise", "conflict"}:
            continue
        result = event["result"]
        key = event["event_id"]
        requests[by_event.get(key, key)] = result["status"]
        if result.get("resolution"):
            decisions[key] = by_event[result["undo_target"]]
        generations.add(int(result["activation_id"] == db.activation_id))
    facts = {r["set_uuid"]: (r["revision"], by_move[r["session_exercise_id"]], r["load_basis"],
             datetime.fromisoformat(r["ended_at"]), r["reps"], Decimal(str(r["load_value"])),
             r["load_unit"], r["rir"], r["pain_flag"], r["deleted_at"] is not None, r["set_uuid"] in pending)
             for r in db.rows("SELECT * FROM strength_set")}
    return dict(sets=facts, active=sorted(r["set_uuid"] for r in history),
                count=svc.get_session("test")["completed_sets"], requests=requests, decisions=decisions,
                generations=generations)


@pytest.fixture(scope="module")
def pair(tmp_path_factory):
    book = World()
    at = datetime.fromisoformat("2026-10-01T03:00:00+08:00")
    row = Set("chest", "external_total_kg", at, 8, Decimal(60))
    operations = [
        Intent("a", "test", "start", 0, at.isoformat()),
        Intent("b", "chest", "move", 0, ("test", row.basis, None)),
        Intent("c", "one", "create", 0, row), Intent("d", "two", "create", 0, row),
        Intent("e", "two", "delete", 1), Intent("f", "one", "edit", 0, 9),
        Intent("g", "one", "apply", 1, "f"), Intent("h", "one", "edit", 0, 10),
    ]
    for intent in operations:
        book.step(intent)
    adapter = Adapter(tmp_path_factory.mktemp("isolated") / "verify.db")
    try:
        for intent in operations:
            response = adapter.send(intent)
            if response["status"] == "conflicted":
                adapter.conflict[intent.key] = response["conflict_id"]
        observation = sample(adapter)
        verify_snapshot(book, observation)
        return book, observation
    finally:
        adapter.repo.close()


@pytest.mark.parametrize("change", [
    "1_basis", "2_conflict", "3_undo", "4_generation", "5_deleted", "6_rejected",
    "6_duplicate", "7_rir", "7_pain", "10_count",
])
def test_alarm(pair, change):
    book, original = pair
    observed = deepcopy(original)
    cells = {"1_basis": (2, "plates_per_side_kg"), "2_conflict": (-1, False),
             "7_rir": (7, 0), "7_pain": (8, False)}
    if change in cells:
        row = list(observed["sets"]["one"])
        col, value = cells[change]
        row[col] = value
        observed["sets"]["one"] = tuple(row)
    elif change == "3_undo":
        observed["decisions"]["g"] = "g"
    elif change == "4_generation":
        observed["generations"].add(0)
    elif change == "5_deleted":
        observed["active"].append("two")
    elif change == "6_rejected":
        observed["requests"]["c"] = "rejected"
    elif change == "6_duplicate":
        observed["sets"]["three"] = observed["sets"]["one"]
    elif change == "10_count":
        observed["count"] += 1
    assert observed != original
    with pytest.raises(AssertionError):
        verify_snapshot(book, observed)
