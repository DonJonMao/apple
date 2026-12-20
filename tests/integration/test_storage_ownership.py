"""A new SQL write needs an owner. This runs as part of ordinary pytest."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "healthzip"

# A path grants only the listed targets. Sensitive writes are additionally
# constrained by operation and function below, including schema upgrades.
OWNERS = {
    "db/training_events.py": {"training_event"},
    "training/ledger.py": {"training_conflict", "training_invalidation", "training_outbox"},
    "training/exchange_receipts.py": {"training_import_record"},
    "training/recommendations.py": {"training_recommendation", "training_recommendation_feedback"},
    "workflows/period_report.py": {"joint_period_report"},
    "workflows/actions.py": {"review_action", "review_action_event"},
    "workflows/storage.py": {"workflow_context_revision", "workflow_context_event"},
    "db/publication.py": {"fact_publication"},
    "db/sync_receipts.py": {"sync_event_receipt"},
    "db/sleep_selection.py": {"sleep_main_selection"},
    "advice.py": {"advice_profile_revision"},
    "state_log.py": {"subjective_log"},
    "db/temporal_schema.py": {"source_revision"},
    "db/observation_ledger.py": {"source_revision"},
    "db/source_writes.py": {"health_sample", "workout"},
    "db/repository.py": {"import_batch", "ingest_event", "sync_source", "sync_file", "health_sample", "workout",
                         "strength_session", "strength_set"},
    "training/service.py": {"strength_set", "strength_session", "training_session_exercise"},
    "db/apple_history.py": {"health_sample"},
    "db/apple_workouts.py": {"health_sample", "workout"},
    "training/catalog_import.py": {"training_session_exercise"},
    "training/schema.py": {"strength_set"},
}
PROTECTED = set.union(*OWNERS.values()) | {"body_measurement"}
# Only these owners may choose an SQL target dynamically in the user database.
DYNAMIC = {
    "db/source_writes.py": {"retire_incremental"},
    "db/repository.py": {"insert_external"},
    "training/ledger.py": {"_write_entity", "_invalidate"},
    "db/publication.py": {"migrate_publications"},
    "db/temporal_schema.py": {"migrate_temporal"},
    "db/apple_history.py": {"migrate_apple_history"},
    "db/apple_workouts.py": {"_merge_children", "_flag_legacy_permutations"},
}
RESTRICTED = {
    "training/service.py": {"_insert_set", "_insert_session", "_insert_exercise"},
    "db/training_events.py": {"append_event"},
    "db/apple_history.py": {"migrate_apple_history", "reconcile_pending_weights"},
    "db/apple_workouts.py": {"migrate_apple_workouts"},
    "training/catalog_import.py": {"migrate_catalog"},
    "training/schema.py": {"migrate_training"},
    "workflows/period_report.py": {"publish"},
}
WRITES = re.compile(
    r'\b(INSERT(?:\s+OR\s+\w+)?\s+INTO|REPLACE\s+INTO|UPDATE(?:\s+OR\s+\w+)?|DELETE\s+FROM)'
    r'\s+(?:main\s*\.\s*)?["`\[]?([\w]+|\?)', re.I,
)


def _sql(tree):
    """Inspect constant fragments, including f-strings and literal concatenation."""
    class Inspector(ast.NodeVisitor):
        owner = "<module>"

        def visit_FunctionDef(self, node):
            parent, self.owner = self.owner, node.name
            self.generic_visit(node)
            self.owner = parent

        visit_AsyncFunctionDef = visit_FunctionDef

        def check(self, node, text):
            for match in WRITES.finditer(re.sub(r"/\*.*?\*/|--[^\n]*", " ", text, flags=re.S)):
                op, name = match.groups()
                yield_row = self.owner, node.lineno, op.upper().split()[0], name.lower()
                found.append(yield_row)

        def visit_Constant(self, node):
            if isinstance(node.value, str):
                self.check(node, node.value)

        def visit_JoinedStr(self, node):
            self.check(node, "".join(n.value if isinstance(n, ast.Constant) else "?" for n in node.values))

        def visit_BinOp(self, node):
            if isinstance(node.op, ast.Add) and isinstance(node.left, ast.Constant) and isinstance(node.left.value, str):
                left = node.left.value
                if re.search(r"\b(?:UPDATE|FROM|INTO)\s+$", left, re.I):
                    self.check(node, left + (node.right.value if isinstance(node.right, ast.Constant)
                                            and isinstance(node.right.value, str) else "?"))
                    return
            self.generic_visit(node)

    found = []
    Inspector().visit(tree)
    return found


def violations(path, source):
    for fn, line, op, name in _sql(ast.parse(source)):
        if name == "?":
            # Knowledge releases have their own separate SQLite stores.
            if not path.startswith("knowledge/") and fn not in DYNAMIC.get(path, ()):
                yield path, fn, line, op, name
        elif name in PROTECTED or name.endswith("_publication"):
            allowed = name in OWNERS.get(path, ()) or (name.endswith("_publication") and path == "db/publication.py")
            if path in RESTRICTED and fn not in RESTRICTED[path]:
                allowed = False
            if path in {"training/service.py", "db/training_events.py", "workflows/period_report.py"} and op != "INSERT":
                allowed = False
            if not allowed:
                yield path, fn, line, op, name


def test_private_sql_writes_have_declared_owners():
    failures = []
    for file in [ROOT / "app.py", *sorted(SOURCE.rglob("*.py"))]:
        name = file.relative_to(SOURCE).as_posix() if file != ROOT / "app.py" else "app.py"
        failures.extend(violations(name, file.read_text(encoding="utf-8")))
    assert failures == []


@pytest.mark.parametrize("statement", [
    'db.execute("UPDATE /* bypass */ main.[strength_set] SET reps=10")',
    'db.execute("DELETE FROM " + table)',
    'db.execute(f"INSERT OR IGNORE INTO {table}(id) VALUES (?)")',
    """db.execute('REPLACE INTO "training_import_record" VALUES(1)')""",
    'db.execute("INSERT " "INTO training_event VALUES(1)")',
    'db.execute("UPDATE training_publication SET sequence=NULL")',
])
def test_new_page_cannot_own_a_fact_write(statement):
    assert list(violations("ui/new.py", statement))
