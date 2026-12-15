"""Extract pass/fail and assertion type without storing any local traceback."""

import json
import sys
from collections import Counter
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

import pytest

import healthzip

assert Path(healthzip.__file__).resolve().is_relative_to(Path.cwd() / "src")
phase, test, output = sys.argv[1:]
rows = {}


class Results:
    def pytest_runtest_makereport(self, item, call):
        if call.when == "call":
            rows[item.name] = "passed" if call.excinfo is None else call.excinfo.typename
        else:
            assert call.excinfo is None


with TemporaryDirectory() as work:
    path = Path(work) / "test_apple_revision_visibility_425.py"
    copyfile(test, path)
    rc = pytest.main(["-q", "--tb=no", "-p", "no:cacheprovider", str(path)], plugins=[Results()])
assert len(rows) == 12
assert rc == int(phase == "candidate")
Path(output).write_text(
    json.dumps(dict(phase=phase, results=rows, counts=Counter(rows.values())), indent=2) + "\n"
)
