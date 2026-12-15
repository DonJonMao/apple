"""Retain only test identities and outcomes. Keep the workstation log outside the evidence."""

import json
import sys
from pathlib import Path

import pytest

tests = [
    *sorted(str(p) for p in Path("tests/integration").glob("test_apple*py")),
    "tests/integration/test_workout_workspace.py",
    "tests/integration/test_repository_open_concurrency.py",
    "tests/science/test_alternate_observations.py",
    "tests/integration/test_v171_workout_source_review.py",
    "tests/integration/test_v171_activity_progress.py",
    "tests/integration/test_import_and_analysis.py",
]
out = Path(sys.argv[1])
assert not out.exists()
rows = {}
collected = []


class Receipts:
    def pytest_collection_finish(self, session):
        collected.extend(item.nodeid for item in session.items)

    def pytest_runtest_logreport(self, report):
        if report.when == "call":
            assert report.nodeid not in rows
            rows[report.nodeid] = report.outcome


rc = pytest.main(["-q", "-p", "no:cacheprovider", *tests], plugins=[Receipts()])
assert rc == 0
assert len(collected) == len(rows) == 81 and set(collected) == set(rows)
assert set(rows.values()) == {"passed"}
out.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
