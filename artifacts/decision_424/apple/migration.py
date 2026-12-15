"""Open a copy of the actual 4.23 I browser database, never the user's default DB."""

import json
import sqlite3
import sys
import tempfile
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from healthzip.analytics.workspaces import analyze_workspace
from healthzip.db.apple_history import pending_weights, resolve_weight
from healthzip.db.repository import Repository
from healthzip.db.temporal_schema import samples_as_of
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.workflows.period_report import load_report

old, target = map(Path, sys.argv[1:3])
expected = json.loads((old / "steps.json").read_text())["steps"][-1]["reports"]
source = old / ".local/healthzip.sqlite3"
assert source.is_file() and len(expected) == 2
result = {}


def copy(path, destination):
    with (
        closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as src,
        closing(sqlite3.connect(destination)) as dst,
    ):
        src.backup(dst)


def check(path, key):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as c:
        rows = c.execute(
            "SELECT report_id, created_at, cast(markdown AS blob),cast(payload_json AS blob) FROM joint_period_report ORDER BY created_at"
        )
        reports = [
            dict(
                id=row[0],
                issued=row[1],
                markdown=sha256(row[2]).hexdigest(),
                payload=sha256(row[3]).hexdigest(),
            )
            for row in rows
        ]
        assert reports == expected
        integrity = c.execute("PRAGMA integrity_check").fetchone()[0]
        assert integrity == "ok"
        marker = c.execute(
            "SELECT value FROM schema_meta WHERE key='repository_migration_revision'"
        ).fetchone()[0]
        state = {
            t: dict(
                c.execute("SELECT record_status,count(*) FROM " + t + " GROUP BY record_status")
            )
            for t in ("health_sample", "workout", "workout_statistic", "workout_event")
        }
        result[key] = dict(
            reports=reports,
            marker=marker,
            state=state,
            integrity=integrity,
            revisions=c.execute("SELECT count(*) FROM source_revision").fetchone()[0],
        )
        return result[key]


with tempfile.TemporaryDirectory() as temp:
    folder = Path(temp)
    backup, live = folder / "untouched.db", folder / "live.db"
    copy(source, backup)
    copy(backup, live)
    original = check(backup, "baseline")
    assert original["marker"] == "9"
    normal = Repository._migrate_schema

    def interrupt(self):
        normal(self)
        raise KeyboardInterrupt("synthetic cancellation")

    with patch.object(Repository, "_migrate_schema", interrupt):
        try:
            Repository(live)
        except KeyboardInterrupt:
            pass
        else:
            raise AssertionError("interruption not exercised")
    assert check(live, "interrupted") == original
    with closing(Repository(live)) as db:
        now = check(live, "upgraded")
        assert now["marker"] == "10"
        assert now["state"]["workout_statistic"]["active"] == 1
        assert now["state"]["workout_event"]["active"] == 2
        for t in ("workout_statistic", "workout_event"):
            assert (
                len(samples_as_of(db, expected[-1]["issued"], t)) == original["state"][t]["active"]
            )
            assert (
                len(
                    samples_as_of(
                        db,
                        "2099-01-01T00:00:00Z",
                        t,
                        window_start="2026-12-10T00:00:00Z",
                        window_end="2026-12-14T00:00:00Z",
                    )
                )
                == now["state"][t]["active"]
            )
        for r in expected:
            for _ in range(2):
                assert (
                    sha256(load_report(db, r["id"])["markdown"].encode()).hexdigest()
                    == r["markdown"]
                )
        old_days = analyze_workspace(
            db, "体重", window_start="2026-12-10T00:00:00Z", cutoff_time=expected[-1]["issued"]
        )["weight"]["daily"]
        result["days_at_old_cutoff"] = [d["kg"] for d in old_days]
        (g,) = pending_weights(db)
        resolve_weight(
            db, g["token"], next(v["fingerprint"] for v in g["variants"] if v["kg"] == 80)
        )
        for _ in range(2):
            assert import_apple_zip(old / "weekend.zip", db, include_cycle=True).status in (
                "completed",
                "already_imported",
            )
        summary = analyze_workspace(
            db,
            "体重",
            window_start="2026-12-11T00:00:00Z",
            window_end="2026-12-14T00:00:00Z",
            cutoff_time="2099-01-01T00:00:00Z",
        )["weight"]["daily"]
        result["current"] = [d["kg"] for d in summary]
        assert sorted(result["current"]) == [74, 79, 81]
    after = check(live, "resolved")
    for _ in range(2):
        with closing(Repository(live)) as db:
            assert db.conn.total_changes == 0
        assert check(live, "reopened") == after
    copy(backup, live)
    assert check(live, "restored") == original
    assert check(source, "original") == original
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print("Migration, rollback, reopening, original reports and backup restoration passed")
