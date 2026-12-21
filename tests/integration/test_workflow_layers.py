"""Calculation has no authority to publish a review or read UI preferences."""
import ast
from pathlib import Path

import pytest


@pytest.mark.parametrize(("module", "forbidden"), [
    ("analytics/core", "workflows"),
    ("analytics/question_context", "workflows"),
    ("workflows/period_report", "ui"),
    ("workflows/reports", "ui"),
])
def test_layer_imports(module, forbidden):
    root = Path(__file__).resolve().parents[2] / "src/healthzip"
    tree = ast.parse((root / (module + ".py")).read_text())
    for function in tree.body:
        if isinstance(function, ast.FunctionDef) and function.name == "all_analysis":
            # Old API can delegate but must not own scheduling, storage or inputs.
            assert isinstance(function.body[-1], ast.Return)
            assert len(function.body) <= 3
            continue
        for node in ast.walk(function):
            if isinstance(node, ast.ImportFrom):
                assert forbidden not in (node.module or "").split(".")
                assert all(alias.name != forbidden for alias in node.names)


def test_workspace_settings_use_one_store(tmp_path):
    from healthzip import preferences
    from healthzip.ui import preferences as widgets

    first, other = tmp_path / "a.db", tmp_path / "b.db"
    widgets.save_preferences(first, cycle_enabled=True)
    assert preferences.cycle_enabled(first)
    assert not preferences.cycle_enabled(other)
    preferences.save_preferences(first, cycle_enabled=False)
    assert widgets.load_preferences(first) == {"cycle_enabled": False}
