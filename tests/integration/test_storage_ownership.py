"""A new SQL write needs an owner. This runs as part of ordinary pytest."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "healthzip"

# Each entry authorizes one function, verb and target. In particular a page
# cannot acquire write access by moving SQL into a repository helper. "?"
# denotes a dynamic target with an explicit allow-list in the owner itself.
# Keep this reviewable contract independent of the source being checked.
OWNERS = {
    "advice.py": {
        ("save_profile", "INSERT", "advice_profile_revision"),
    },
    "db/apple_history.py": {
        ("migrate_apple_history", "UPDATE", "?"),
        ("migrate_apple_history", "UPDATE", "health_sample"),
        ("reconcile_pending_weights", "UPDATE", "health_sample"),
    },
    "db/apple_workouts.py": {
        ("_flag_legacy_permutations", "UPDATE", "?"),
        ("_merge_children", "UPDATE", "?"),
        ("migrate_apple_workouts", "UPDATE", "health_sample"),
        ("migrate_apple_workouts", "UPDATE", "workout"),
    },
    "db/observation_ledger.py": {
        ("migrate_observation_ledger", "INSERT", "source_revision"),
    },
    "db/publication.py": {
        ("_confirm", "UPDATE", "fact_publication"),
        ("_commit", "UPDATE", "fact_publication"),
        ("migrate_publications", "INSERT", "?"),
        ("migrate_publications", "INSERT", "fact_publication"),
        ("migrate_publications", "UPDATE", "fact_publication"),
    },
    "db/revision16.py": {
        ("condition_version", "INSERT", "training_condition"),
        ("migrate", "INSERT", "training_effect"),
        ("legacy_identity", "INSERT", "legacy_identity"),
    },
    "db/repository.py": {
        ("backfill_activity_metadata", "UPDATE", "activity_summary"),
        ("create_batch", "INSERT", "import_batch"),
        ("create_strength_session", "INSERT", "strength_session"),
        ("finish_batch", "UPDATE", "import_batch"),
        ("get_or_create_sync_source", "INSERT", "sync_source"),
        ("get_or_create_sync_source", "UPDATE", "sync_source"),
        ("insert_activity_summary", "INSERT", "activity_summary"),
        ("insert_cycle_event", "INSERT", "cycle_event"),
        ("insert_external", "INSERT", "?"),
        ("insert_legacy_exchange_set", "INSERT", "strength_set"),
        ("insert_sample", "INSERT", "health_sample"),
        ("insert_strength_set", "INSERT", "strength_set"),
        ("insert_workout", "INSERT", "workout"),
        ("insert_workout_event", "INSERT", "workout_event"),
        ("insert_workout_stat", "INSERT", "workout_statistic"),
        ("record_ingest_event", "INSERT", "ingest_event"),
        ("update_sync_source_status", "UPDATE", "sync_source"),
        ("upsert_sync_file", "INSERT", "sync_file"),
        ("upsert_sync_file", "UPDATE", "sync_file"),
    },
    "db/sleep_selection.py": {
        ("_append", "INSERT", "sleep_main_selection"),
    },
    "db/source_writes.py": {
        ("apply_weight_status", "UPDATE", "health_sample"),
        ("set_apple_interval_status", "UPDATE", "workout"),
        ("observe_legacy_statistic", "UPDATE", "workout_statistic"),
        ("retire_statistic_revisions", "UPDATE", "workout_statistic"),
        ("set_apple_interval_status", "UPDATE", "?"),
        ("retire_incremental", "UPDATE", "?"),
        ("update_apple_workout", "UPDATE", "workout"),
    },
    "db/sync_receipts.py": {
        ("remember", "INSERT", "sync_event_receipt"),
    },
    "db/temporal_schema.py": {
        ("_revision_triggers", "INSERT", "source_revision"),
        ("migrate_temporal", "INSERT", "source_revision"),
        ("migrate_temporal", "UPDATE", "?"),
    },
    "db/training_events.py": {
        ("append_event", "INSERT", "training_event"),
    },
    "state_log.py": {
        ("save_state", "INSERT", "subjective_log"),
    },
    "training/catalog_import.py": {
        ("migrate_catalog", "UPDATE", "training_session_exercise"),
    },
    "training/current.py": {
        ("_link_report", "INSERT", "current_advice_report_link"),
        ("current_advice", "INSERT", "current_training_advice"),
        ("objective_comparison", "INSERT", "training_objective_comparison"),
        ("save_equipment_loads", "INSERT", "training_advice_equipment"),
    },
    "training/exchange_receipts.py": {
        ("_record_decision", "UPDATE", "training_import_record"),
        ("record_legacy", "INSERT", "training_import_record"),
        ("save", "INSERT", "training_import_record"),
    },
    "training/offline.py": {("_receive", "INSERT", "training_outbox")},
    "training/ledger.py": {
        ("_invalidate", "DELETE", "?"),
        ("_invalidate", "INSERT", "training_invalidation"),
        ("_mutate", "INSERT", "training_conflict"),
        ("_write_entity", "UPDATE", "?"),
        ("_record_effects", "INSERT", "training_effect"),
        ("decide", "UPDATE", "training_conflict"),
        ("mark_recomputed", "UPDATE", "training_invalidation"),
        ("queue_event", "INSERT", "training_outbox"),
        ("replay_outbox", "UPDATE", "training_outbox"),
    },
    "training/recommendations.py": {
        ("_mark_recommendations_stale", "UPDATE", "training_recommendation"),
        ("apply", "INSERT", "training_recommendation_feedback"),
        ("record_recommendation", "INSERT", "training_recommendation"),
    },
    "training/schema.py": {
        ("migrate_training", "UPDATE", "strength_set"),
    },
    "training/service.py": {
        ("_insert_equipment", "INSERT", "equipment_instance"),
        ("_insert_exercise", "INSERT", "training_session_exercise"),
        ("_insert_session", "INSERT", "strength_session"),
        ("_insert_set", "INSERT", "strength_set"),
    },
    "workflows/actions.py": {
        ("save_feedback", "INSERT", "review_action_event"),
        ("select_action", "INSERT", "review_action"),
    },
    "workflows/period_report.py": {
        ("publish", "INSERT", "joint_period_report"),
        ("publish", "INSERT", "month_archive"),
        ("_month_receipt", "INSERT", "month_request"),
    },
    "workflows/storage.py": {
        ("_context_event", "INSERT", "workflow_context_event"),
        ("save_context", "INSERT", "workflow_context_revision"),
    },
}
PROTECTED = {item[2] for rules in OWNERS.values() for item in rules} | {"body_measurement"}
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
                words = op.upper().split()
                verb = "REPLACE" if "REPLACE" in words else words[0]
                yield_row = self.owner, node.lineno, verb, name.lower()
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
        if name == "?" and path.startswith("knowledge/"):
            continue  # Separate knowledge store
        if name in PROTECTED or name.endswith("_publication"):
            if (fn, op, name) not in OWNERS.get(path, ()):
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
    'db.execute("UPDATE current_training_advice SET created_at=NULL")',
    'db.execute("DELETE FROM training_advice_equipment")',
    'db.execute("UPDATE equipment_instance SET created_at=NULL")',
])
def test_new_page_cannot_own_a_fact_write(statement):
    assert list(violations("ui/new.py", statement))


@pytest.mark.parametrize(("path", "function", "statement"), [
    ("db/repository.py", "save_page", "UPDATE strength_set SET reps=10"),
    ("training/service.py", "_insert_session", "INSERT INTO strength_set VALUES (1)"),
    ("training/service.py", "_insert_set", "INSERT OR REPLACE INTO strength_set VALUES (1)"),
    ("training/ledger.py", "_write_entity", "DELETE FROM {table}"),
    ("db/publication.py", "commit", "UPDATE training_publication SET sequence=NULL"),
    ("db/sync_receipts.py", "remember", "DELETE FROM sync_event_receipt"),
])
def test_authorized_module_cannot_change_function_verb_or_target(path, function, statement):
    assert list(violations(path, f'def {function}():\n    db.execute(f"{statement}")'))
