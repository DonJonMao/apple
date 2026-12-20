"""Run with PYTHONPATH=src python tests/source_upgrade_trial.py /path/to/revision15-root."""
from __future__ import annotations

import hashlib
import json
import os
import runpy
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from healthzip.db.apple_intervals import pending_intervals, resolve_interval
from healthzip.db.repository import Repository
from healthzip.db.temporal_schema import samples_as_of
from healthzip.importers.diagnostic import diagnose


def checksum(conn):
    rows = list(conn.execute("SELECT * FROM source_revision ORDER BY revision_id"))
    return len(rows), hashlib.sha256(json.dumps(list(map(tuple, rows))).encode()).hexdigest()


def run(old_root: Path, db: Path):
    script = """
import runpy, sys
from contextlib import closing
from pathlib import Path
from healthzip.db.repository import Repository
fixtures = runpy.run_path(sys.argv[1])
with closing(Repository(Path(sys.argv[2]))) as repo:
    assert repo.one("SELECT value FROM schema_meta WHERE key='repository_migration_revision'")[0] == '15'
    for version, minutes, energy in [(1, 50, 450), (2, 40, 350)]:
        fixtures['upload'](repo, version, minutes, energy, heart=110 + version)
    assert fixtures['totals'](repo)['workout_count'] == 2
"""
    path = Path(__file__).resolve().parent / "integration/test_apple_intervals.py"
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(map(str, (old_root / "src", old_root))))
    subprocess.run([sys.executable, "-c", script, str(path), str(db)],
                   cwd=db.parent, env=env, check=True)
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        evidence = checksum(conn)
        overlaps = diagnose(conn)["needs_review"]["workout_intervals"]
        assert overlaps == [[1, 2]] and not conn.total_changes
    with closing(Repository(db)) as repo:
        assert checksum(repo.conn) == evidence
        review, = pending_intervals(repo)
        assert not samples_as_of(repo, "2099-01-01T00:00:00Z", "workout")
        # Only the longer original extends past midnight. The short version
        # must still disqualify it before the user has resolved the conflict.
        assert not samples_as_of(repo, "2099-01-01T00:00:00Z", "workout",
                                 window_start="2025-04-01T00:00:00+08:00",
                                 window_end="2025-04-02T00:00:00+08:00")
        chosen, = [r["id"] for r in review["rows"] if r["energy_value"] == 350]
        resolve_interval(repo, review["token"], chosen)
    with closing(Repository(db)) as repo:
        cutoff = "2099-01-01T00:00:00Z"
        actual, = samples_as_of(repo, cutoff, "workout")
        statistics = samples_as_of(repo, cutoff, "workout_statistic")
        assert actual["duration_seconds"] == 2400 and len(statistics) == 2
        assert {s["sum_value"] or s["average_value"] for s in statistics} == {345, 112}
        stamp = repo.one("SELECT max(published_at) FROM fact_publication")[0]
        upload = runpy.run_path(str(path))["upload"]
        for v, pulse in [(2, 112), (3, 113), (2, 112)]:
            receipt = upload(repo, v, 40, 350, heart=pulse)
            assert receipt.category_counts["new_children"]["statistics"] == int(v == 3)
        current = samples_as_of(repo, cutoff, "workout_statistic")
        assert len(current) == 2 and {s["sum_value"] or s["average_value"] for s in current} == {345, 113}
        assert statistics == samples_as_of(repo, stamp, "workout_statistic")
        assert repo.one("SELECT count(*) FROM workout_statistic")[0] == 5
        print(json.dumps(dict(previous=statistics, current=current), default=str))
        assert not list(pending_intervals(repo))
        print(json.dumps(dict(before=evidence, diagnostic=overlaps, after=checksum(repo.conn),
                              chosen=chosen, duration=actual["duration_seconds"], energy=actual["energy_value"])))


if __name__ == "__main__":
    with TemporaryDirectory() as temporary:
        run(Path(sys.argv[1]).resolve(), Path(temporary) / "old.db")
