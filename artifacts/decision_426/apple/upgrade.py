"""Use a fresh temporary database. The preview path opens SQLite in read-only mode."""

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from browser import make, snapshot

from healthzip.db.repository import Repository
from healthzip.importers.apple_xml import import_apple_zip


def ledger(conn):
    return [
        hashlib.sha256(json.dumps(tuple(r)).encode()).hexdigest()
        for r in conn.execute("SELECT * FROM source_revision ORDER BY revision_id")
    ]


def preview(path):
    from healthzip.db.apple_workouts import migration_impact

    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        assert (
            conn.execute(
                "SELECT value FROM schema_meta WHERE key='repository_migration_revision'"
            ).fetchone()[0]
            == "12"
        )
        info = migration_impact(conn)
        assert conn.total_changes == 0
        return info


def prepare(path):
    assert not path.exists()
    with closing(Repository(path)) as repo:
        assert (
            repo.one("SELECT value FROM schema_meta WHERE key='repository_migration_revision'")[0]
            == "12"
        )
        for step in (1, 2):
            archive = path.with_suffix(".zip")
            make(archive, step)
            assert import_apple_zip(archive, repo).status == "completed"
    original = snapshot(path)
    assert original["day"] == [80] and original["totals"]["workout_count"] == 3
    return original


def verify(path):
    from browser import scope

    from healthzip.analytics.workouts import scoped_workout_inventory
    from healthzip.db.apple_history import pending_weights, resolve_weight
    from healthzip.db.apple_workouts import resolve_energy

    impact = preview(path)
    assert impact == {"workout_groups": [[1, 3]], "weight_groups": [[2, 3]]}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as c:
        original = ledger(c)
        old_at = c.execute("SELECT max(available_at) FROM source_revision").fetchone()[0]
    with patch(
        "healthzip.workflows.storage.migrate_workflows",
        side_effect=RuntimeError("simulated interruption"),
    ):
        try:
            Repository(path)
        except RuntimeError as err:
            assert str(err) == "simulated interruption"
        else:
            raise AssertionError("migration not interrupted")
    assert preview(path) == impact
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as c:
        assert original == ledger(c) and "apple_fields_json" not in [
            r[1] for r in c.execute("pragma table_info(workout)")
        ]
    with closing(Repository(path)) as repo:
        assert (
            repo.one("SELECT value FROM schema_meta WHERE key='repository_migration_revision'")[0]
            == "13"
        )
        current = ledger(repo.conn)
        assert current[: len(original)] == original
        assert len(scoped_workout_inventory(repo, **{**scope, "cutoff_time": old_at})["rows"]) == 3
        baseline = snapshot(path)
        assert (
            baseline["totals"]["workout_count"] == 2
            and baseline["day"] == [78]
            and not baseline["active"]
        )
    with closing(Repository(path)) as repo:
        assert current == ledger(repo.conn)
        (group,) = pending_weights(repo)
        resolve_weight(
            repo, group["token"], next(v["fingerprint"] for v in group["variants"] if v["kg"] == 80)
        )
        rows = scoped_workout_inventory(repo, **scope)["rows"]
        (row,) = [r for r in rows if r["energy_review"]]
        review = row["energy_review"]
        resolve_energy(
            repo,
            row["id"],
            review["token"],
            next(v["key"] for v in review["variants"] if v["kcal"] == 350),
        )
        chosen = snapshot(path)
        assert (
            chosen["day"] == [79]
            and chosen["active"] == [350]
            and chosen["totals"]["energy_kcal"] == 700
        )
        archive = path.with_suffix(".zip")
        assert import_apple_zip(archive, repo).status == "already_imported"
        assert snapshot(path) == chosen

        def explicit_scan():
            for step in (2, 1):
                make(archive, step)
                assert (
                    import_apple_zip(archive, repo, skip_duplicate_file=False).status == "completed"
                )

        explicit_scan()
        # Revision 12 never linked a child statistic to a particular batch.
        # An explicitly supplied source version is new evidence, not proof
        # that it was previously rejected under this exact version.
        ambiguous = snapshot(path)
        assert (
            ambiguous["day"] == [79]
            and not ambiguous["active"]
            and ambiguous["totals"]["energy_kcal"] == 350
        )
        rows = scoped_workout_inventory(repo, **scope)["rows"]
        (row,) = [r for r in rows if r["energy_review"]]
        review = row["energy_review"]
        assert len(review["variants"]) == 2
        assert all(
            v["version"] is None and v["observations"][0]["version"] == "1"
            for v in review["variants"]
        )
        resolve_energy(
            repo,
            row["id"],
            review["token"],
            next(v["key"] for v in review["variants"] if v["kcal"] == 350),
        )
        explicit_scan()
        assert ledger(repo.conn)[: len(original)] == original
    after = snapshot(path)
    assert (
        after["day"] == [79] and after["active"] == [350] and after["totals"]["energy_kcal"] == 700
    )
    return dict(
        impact=impact,
        rollback=True,
        before=original,
        after_reopen=current,
        unchanged_prefix=len(original),
        earlier_cutoff_count=3,
        upgraded=baseline,
        original_zip_again=chosen,
        first_explicit_version=ambiguous,
        repeat_explicit_version=after,
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=["preview", "prepare", "verify"])
    ap.add_argument("path", type=Path)
    args = ap.parse_args()
    print(
        json.dumps(
            dict(preview=preview, prepare=prepare, verify=verify)[args.mode](args.path.resolve()),
            ensure_ascii=False,
            indent=2,
        )
    )
