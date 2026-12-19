"""The offline inspector must not repair any input, even a corrupted report."""

import sqlite3
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from tests.integration.test_highlight_scope_4292 import BENCH
from tests.integration.test_highlight_scope_4292 import sign as sign
from tools.reliability_diagnostic import inspect_database


def test_inspect_without_migration_or_repair(tmp_path, sign):
    sign([(2, [(BENCH, 41, [9, 8])])])
    db = tmp_path / "cases.db"
    with closing(Repository(db, read_only=True)) as repo:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            repo.conn.execute("DELETE FROM joint_period_report")
        rid = repo.one("SELECT report_id FROM joint_period_report")[0]
    before = db.read_bytes()
    assert inspect_database(db)["confirmed"]["reports"]["failed_integrity"] == []
    assert before == db.read_bytes()
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("UPDATE joint_period_report SET markdown=markdown || '?'")
        conn.commit()
    damaged = db.read_bytes()
    (row,) = inspect_database(db)["confirmed"]["reports"]["failed_integrity"]
    assert row == dict(report_id=rid, error="ValueError")
    assert db.read_bytes() == damaged != before
