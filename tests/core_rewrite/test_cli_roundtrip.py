"""Exercise the shipped CLI in isolated processes, including its exit status."""

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from tests.training.test_exchange import fixture


def command(home, *args, status=0):
    home.mkdir(exist_ok=True)
    env = dict(HOME=str(home), USERPROFILE=str(home), PATH=os.environ["PATH"],
               TMPDIR=str(home), LANG="C.UTF-8", TZ="Asia/Shanghai",
               PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"))
    result = subprocess.run([sys.executable, "-m", "healthzip", *map(str, args)],
                            capture_output=True, text=True, env=env, cwd=home)
    assert result.returncode == status, (result.stdout, result.stderr)
    return result.stdout


def test_training_exchange_rejects_partial_delivery_then_accepts_original(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    first, second = tmp_path / "source.db", tmp_path / "target.db"
    single = tmp_path / "one.json"
    with closing(Repository(first)) as db:
        session, row = fixture(TrainingService(db))
        sid, uid = session["session_uuid"], row["set_uuid"]
    command(source, "--db-path", first, "training-export", sid, single)
    assert json.loads(single.read_text())["session"]["session_uuid"] == sid
    broken = tmp_path / "bad.json"
    broken.write_bytes(single.read_bytes() + b" ")
    rejected = json.loads(command(target, "--db-path", second, "training-import", broken, status=1))
    assert (rejected["new"], rejected["invalid"]) == (0, 1)
    assert rejected["errors"][0]["session_uuid"] == sid
    with closing(sqlite3.connect(second.as_uri() + "?mode=ro", uri=True)) as db:
        for table in ("strength_session", "strength_set", "training_import_record"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
    preview = json.loads(command(target, "training-import", single, "--preview"))
    assert preview["sample_rows"][0]["set_uuid"] == uid
    imported = json.loads(command(target, "training-import", single, "--confirm-preview", preview["confirm_preview"]))
    assert imported["new"] == 1 and not imported["invalid"]
    csv = tmp_path / "one.csv"
    command(source, "training-export-all", csv, "--session", sid)
    repeated = json.loads(command(target, "training-import", csv))
    assert repeated["duplicate"] == 1 and repeated["new"] == 0
    assert json.loads(command(target, "inventory"))["external"]["strength_set"] == 1
    backup, restored = tmp_path / "copy.db", tmp_path / "restore.db"
    command(target, "backup", backup)
    command(target, "restore", backup, restored)
    for path in second, restored:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            assert db.execute("""SELECT s.session_uuid,x.set_uuid,x.load_value,x.load_unit,x.reps,x.rir,
                x.stop_reason,x.load_basis FROM strength_set x JOIN strength_session s ON s.id=x.session_id
                """).fetchall() == [(sid, uid, "30", "kg", 10, 2, "plan_target", "plates_per_side_kg")]
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
            assert not db.execute("SELECT sequence FROM fact_publication WHERE published_us IS NULL").fetchall()


def test_training_import_reports_pending_conflict_on_each_retry(tmp_path):
    with closing(Repository(tmp_path / "a.db")) as first, closing(Repository(tmp_path / "b.db")) as second:
        src, fork = TrainingService(first), TrainingService(second)
        session, row = fixture(src)
        uid, sid = row["set_uuid"], session["session_uuid"]
        first.conn.backup(second.conn)
        for service, reps in ((src, 11), (fork, 7)):
            service.edit_set(uid, {"reps": reps}, base_revision=row["revision"])
    target, home = tmp_path / "target.db", tmp_path / "receiver"
    for label in ("a", "b"):
        command(tmp_path / label, "--db-path", tmp_path / f"{label}.db",
                "training-export", sid, tmp_path / f"{label}.json")
    accepted = command(home, "--db-path", target, "training-import", tmp_path / "a.json")
    assert json.loads(accepted)["new"] == 1
    for _ in range(2):
        conflict = json.loads(command(home, "training-import", tmp_path / "b.json", status=1))
        assert conflict["conflicted"] == 1 and not conflict["invalid"]
        with closing(sqlite3.connect(target.as_uri() + "?mode=ro", uri=True)) as db:
            assert db.execute("SELECT set_uuid,reps FROM strength_set").fetchall() == [(uid, 11)]
            assert db.execute("SELECT entity_id FROM training_conflict WHERE resolved_by_event_id IS NULL"
                              ).fetchall() == [(uid,)]
