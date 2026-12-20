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
        quick(repo)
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


def upgrade(folder, root):
    from healthzip.db.backup import backup_database, restore_database
    from healthzip.db.publication import publication_snapshot
    from healthzip.db.repository import Repository
    from healthzip.db.workspace import inspect
    from healthzip.training import TrainingService
    from healthzip.workflows.period_report import load_report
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
    with closing(Repository(path, read_only=True)) as old:
        cutoff = datetime.now(timezone.utc).isoformat()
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
            assert manifest(path) == before
            assert quick(repo)["replayed"]
            frozen = json.loads(path.with_suffix(".json").read_text())
            opened = load_report(repo, frozen["report_id"], include_details=True)
            assert json.dumps(opened, sort_keys=True) == json.dumps(frozen, sort_keys=True)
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
        print("after", inspect(path), flush=True)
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
