"""Run as python -m tests.reliability.upgrade NEW_DIRECTORY OLD_ROOT..."""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


def manifest(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("BEGIN")
        result = {}
        for table in ("strength_session", "strength_set", "training_event", "training_conflict",
                      "source_revision", "joint_period_report", "training_session_exercise"):
            digest = hashlib.sha256()
            n = 0
            for row in conn.execute(f"SELECT * FROM {table} ORDER BY rowid"):
                digest.update(repr(row).encode())
                n += 1
            result[table] = n, digest.hexdigest()
        assert not list(conn.execute("PRAGMA foreign_key_check"))
        return result


def create(path):
    from healthzip.db.repository import Repository
    from healthzip.training import TrainingService
    from healthzip.workflows.period_report import create_report

    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        sid = svc.start_session("synthetic")["id"]
        ex = svc.add_exercise(sid, "psa.ex.smith_incline_press", {
            "load_basis": "external_total_kg", "load_basis_confirmed": True,
        })
        row = svc.add_set(ex["id"], actual={"completion_state": "completed", "load_value": 60,
                                           "load_unit": "kg", "reps": 8})
        svc.end_session(sid)
        deleted = svc.delete_set(row["id"], base_revision=row["revision"])
        svc.update_condition(ex["id"], {"load_basis": "plates_per_side_kg",
                                        "load_basis_confirmed": True}, base_revision=1)
        svc.undo_event(deleted["event_id"], base_revision=None)
        other = svc.start_session("missing endpoint")["id"]
        ex = svc.add_exercise(other, "psa.ex.smith_incline_press", {})
        row = svc.add_set(ex["id"], actual={"completion_state": "completed", "reps": 7})
        svc.end_session(other)
        row = svc.edit_set(row["id"], {"ended_at": None}, base_revision=row["revision"])
        svc.delete_set(row["id"], base_revision=row["revision"], event_id="missing")
        old = quick(repo)
        repo.update_strength_session(old["session_id"], session_date="2025-10-06", started_at="2025-10-06",
                                     name="legacy", notes="")
        at = datetime.now(timezone.utc)
        report = create_report(repo, {"cutoff_time": at.isoformat(), "timezone": "UTC"},
                               period="month", report_month=at.strftime("%Y-%m"),
                               request_id="original", include_details=True)
        path.with_suffix(".json").write_text(json.dumps(report, sort_keys=True))


def quick(repo):
    return repo.append_strength_set(session_key="quick", session_date="2025-10-05",
                                    client_event_id="legacy-one",
                                    data={"exercise_name": "legacy", "set_date": "2025-10-05",
                                          "weight_kg": 42, "reps": 8})


def interrupt_upgrade(path):
    from unittest.mock import patch

    from healthzip.db.publication import PublicationConnection
    from healthzip.db.repository import Repository
    from healthzip.db.workspace import inspect

    old, facts = inspect(path), manifest(path)
    original = PublicationConnection.execute
    for step in ("ALTER TABLE fact_publication", "CREATE TABLE IF NOT EXISTS training_effect",
                 "INSERT OR IGNORE INTO training_effect", "INSERT OR REPLACE INTO schema_meta(key,value) VALUES('repository_migration_revision'"):
        def inject(db, sql, *args):
            if sql.strip().startswith(step):
                raise sqlite3.OperationalError("synthetic interrupted migration")
            return original(db, sql, *args)

        with patch.object(PublicationConnection, "execute", inject):
            try:
                Repository(path).close()
            except sqlite3.OperationalError as exc:
                assert "synthetic interrupted" in str(exc)
            else:
                raise AssertionError(step)
        assert inspect(path) == old and manifest(path) == facts
        print("unchanged after interruption", old["revision"], step, flush=True)


def upgrade(folder, root):
    from datetime import timedelta
    from unittest.mock import patch

    from healthzip.db import publication
    from healthzip.db.backup import backup_database, restore_database
    from healthzip.db.publication import publication_snapshot
    from healthzip.db.repository import Repository
    from healthzip.db.workspace import inspect
    from healthzip.training import TrainingService
    from healthzip.training.offline import inspect_training
    from healthzip.workflows.period_report import create_report, load_report
    from healthzip.workflows.report_objects import audit_bundle, reconstruct_report
    from tools.reliability_diagnostic import inspect_database

    here = Path(__file__).resolve()
    folder.mkdir()
    path = folder / "old.db"
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(root / "src"), str(root)]))
    subprocess.run([sys.executable, str(here), "create", str(path)], cwd=folder, env=env, check=True)
    before = manifest(path)
    print("before", inspect(path), before, flush=True)
    print("diagnostic", json.dumps(inspect_database(path), ensure_ascii=False), flush=True)
    restored = restore_database(backup_database(path, folder / "backup.db"), folder / "restore.db")
    interrupt_upgrade(path)
    with closing(Repository(path, read_only=True)) as old:
        identities = [r[0] for r in old.rows("SELECT event_id FROM training_event ORDER BY rowid")]
        for identity in identities:
            assert inspect_training(old, {"event_id": identity})["status"] == "applied"
        cutoff = datetime.now(timezone.utc).isoformat()
        publication_snapshot(old, cutoff)
        children = []
        for _ in range(2):
            child = os.fork()
            if not child:
                Repository(path).close()
                os._exit(0)
            children.append(child)
        assert all(os.waitstatus_to_exitcode(os.waitpid(p, 0)[1]) == 0 for p in children)
        assert manifest(path) == before == manifest(restored)
        with closing(Repository(path)) as repo:
            for identity in identities:
                assert inspect_training(old, {"event_id": identity})["result"] == inspect_training(
                    repo, {"event_id": identity})["result"]
            assert manifest(path) == before
            replayed = quick(repo)
            assert replayed["replayed"]
            assert repo.list_strength_sets(replayed["session_id"])[0]["set_date"] == "2025-10-06"
            opaque = list(map(tuple, repo.rows("SELECT * FROM legacy_identity ORDER BY identity")))
            assert len(opaque) == 2
            frozen = json.loads(path.with_suffix(".json").read_text())
            opened = load_report(repo, frozen["report_id"], include_details=True)
            assert json.dumps(opened, sort_keys=True) == json.dumps(frozen, sort_keys=True)
            bundle = audit_bundle(repo, frozen["report_id"])
            assert reconstruct_report(bundle)["markdown"] == frozen["markdown"]
            assert hashlib.sha256(frozen["markdown"].encode()).hexdigest() == hashlib.sha256(
                opened["markdown"].encode()).hexdigest()
            svc = TrainingService(repo)
            endpoint = repo.one("SELECT started_at FROM strength_session WHERE name='missing endpoint'")[0]
            row = svc.undo_event("missing", base_revision=None, repair_time={"ended_at": endpoint})
            assert row["ended_at"] and row["reps"] == 7 and row["deleted_at"] is None
            assert svc.get_session(row["session_id"])["completed_sets"] == 1
            print("recovered", row["set_uuid"], row["ended_at"], flush=True)
            svc.start_session("new")
            assert publication_snapshot(old, cutoff) == publication_snapshot(repo, cutoff)
            now = datetime.now(timezone.utc).isoformat()
            assert publication_snapshot(old, now) == publication_snapshot(repo, now)
            restore_database(backup_database(path, folder/"advanced.db"), folder/"reopened.db")
            future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
            with patch.object(publication, "_clock", return_value=future):
                svc.start_session("fast")
            try:
                svc.start_session("corrected")
            except publication.PublicationPending as exc:
                assert "发布时间待核" in str(exc)
                assert repo.one("SELECT count(*) FROM strength_session WHERE name='corrected'")[0] == 1
            else:
                raise AssertionError("correction reported a publication before the clock recovered")
            for connection in (old, repo):
                try:
                    publication_snapshot(connection, datetime.now(timezone.utc).isoformat())
                except publication.PublicationPending:
                    print("clock alert after migration", connection is old, flush=True)
                else:
                    raise AssertionError("reader failed to flag a clock rollback")
        print("after", inspect(path), flush=True)
    with closing(Repository(folder/"reopened.db")) as repo:
        assert list(map(tuple, repo.rows("SELECT * FROM legacy_identity ORDER BY identity"))) == opaque
        assert quick(repo)["replayed"]
        assert audit_bundle(repo, frozen["report_id"]) == bundle
        updated = create_report(repo, {"cutoff_time": now, "timezone": "UTC"},
            period="month", report_month=frozen["report_month"], request_id="recalculate", include_details=True)
        assert updated["report_id"] != frozen["report_id"]
        print("combination 6", replayed, updated["report_id"], flush=True)
    for target, success in [(path, False), (restored, True)]:
        probe = subprocess.run([sys.executable, "-c",
            "from healthzip.db.repository import Repository; import sys; Repository(sys.argv[1]).close()",
            str(target)], cwd=folder, env=env, capture_output=True)
        assert (probe.returncode == 0) == success
        assert success or b"newer_than_application" in probe.stderr
    print("rollback", inspect(restored), flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "create":
        create(Path(sys.argv[2]))
    else:
        for source in sys.argv[2:]:
            root = Path(source).resolve()
            upgrade(Path(sys.argv[1]).resolve() / root.name, root)
