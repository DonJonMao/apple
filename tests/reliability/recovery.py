"""Run as python -m tests.reliability.recovery NEW_DIRECTORY. Real clocks except clock_trials."""
import json
import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from healthzip.db import publication, workspace
from healthzip.db.backup import backup_database, restore_database
from healthzip.db.repository import Repository
from healthzip.training import TrainingService


def now():
    return datetime.now(timezone.utc)


def emit(**data):
    print(json.dumps(data, ensure_ascii=False), flush=True)


def crash(path, stage):
    child = os.fork()
    if child == 0:
        try:
            with closing(Repository(path)) as db:
                svc = TrainingService(db)
                commits = []

                def stop(sql):
                    if sql.strip().upper() == "COMMIT":
                        commits.append(sql)
                        if len(commits) == stage:
                            os._exit(70 + stage)

                db.conn.set_trace_callback(stop)
                svc.start_session("crash", event_id="receipt")
                if len(commits) == 2 and stage == 3:
                    os._exit(73)
        finally:
            os._exit(98)
    assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 70 + stage


def exits(folder):
    for stage in (1, 2, 3):
        path = folder / f"primary-{stage}"
        with closing(Repository(path)) as repo:
            TrainingService(repo)
        crash(path, stage)
        backup = backup_database(path, folder / f"backup-{stage}")
        restored = restore_database(backup, folder / f"copy-{stage}")
        for target in (path, restored):
            with closing(Repository(target, read_only=True)) as db:
                raw = db.one("SELECT count(*) FROM training_event")[0]
                assert raw == int(stage != 1)
                try:
                    before = publication.publication_snapshot(db, now().isoformat())["sequence"]
                except publication.PublicationPending:
                    before = "pending"
                assert before == [0, "pending", 1][stage-1]
            with closing(Repository(target)) as db:
                after = publication.publication_snapshot(db, now().isoformat())["sequence"]
                assert after == raw
                responses = [TrainingService(db).start_session("crash", event_id="receipt")
                             for _ in range(3)]
                assert [bool(r.get("replayed")) for r in responses] == [bool(raw), True, True]
                assert db.one("SELECT count(*) FROM training_event")[0] == db.count("strength_session") == 1
                assert db.one("PRAGMA integrity_check")[0] == "ok" and not db.rows("PRAGMA foreign_key_check")
                emit(stage=stage, target=target.name, raw=raw, before=before, after=after,
                     final=responses[-1]["effects"], sessions=1, integrity="ok")


def clock_trials(folder):
    with closing(Repository(folder/"clock")) as db:
        start = now() - timedelta(seconds=10)
        future = start + timedelta(days=1)
        svc = TrainingService(db)
        for i, when in enumerate((start, start, start-timedelta(milliseconds=8), future, now())):
            with patch.object(publication, "_clock", return_value=when.isoformat()):
                try:
                    svc.start_session(str(i), event_id=str(i))
                except publication.PublicationPending as exc:
                    assert i == 4 and "发布时间待核" in str(exc)
                else:
                    assert i != 4
            if i < 3:
                assert publication.publication_snapshot(db, now().isoformat())["sequence"] == i+1
        times = [tuple(row) for row in db.rows("SELECT observed_at,published_us FROM fact_publication ORDER BY sequence")]
        assert times[0][0] == times[1][0] and times[2][0] < times[0][0]
        assert times[4][0] < times[3][0] and times[4][1] is None
        assert times[0][1] + 1 == times[1][1] < times[2][1]
        try:
            publication.publication_snapshot(db, now().isoformat())
        except publication.PublicationPending as exc:
            assert "发布时间待核" in str(exc)
            emit(clock=times, notice=str(exc), saved=db.count("strength_session"))
        else:
            raise AssertionError("clock rollback accepted")

        class Later(datetime):
            @classmethod
            def now(cls, tz=None):
                return (future + timedelta(seconds=5)).astimezone(tz)

        with patch.object(publication, "datetime", Later):
            db.conn.recover_publications()
            assert publication.publication_snapshot(db, future.isoformat())["sequence"] == 4
            assert publication.publication_snapshot(db, Later.now(timezone.utc).isoformat())["sequence"] == 5
        after = [tuple(row) for row in db.rows("SELECT observed_at,published_us FROM fact_publication ORDER BY sequence")]
        assert times[:4] == after[:4] and times[4][0] == after[4][0]
        assert after[4][1] == publication._instant_microseconds(Later.now(timezone.utc)) > times[3][1]
        emit(recovered=after)


def disk(folder):
    with closing(Repository(folder / "space")) as repo:
        svc = TrainingService(repo)
        page = repo.one("PRAGMA page_count")[0]
        repo.conn.execute(f"PRAGMA max_page_count={page}")
        try:
            with repo.transaction(immediate=True):
                svc.start_session("disk", event_id="space")
                repo.conn.execute("CREATE TABLE simulated_pressure AS SELECT zeroblob(524288) AS synthetic")
        except sqlite3.OperationalError as exc:
            assert exc.sqlite_errorcode == sqlite3.SQLITE_FULL, exc
        else:
            raise AssertionError("pressure not injected")
        assert repo.count("strength_session") == 0
        repo.conn.execute(f"PRAGMA max_page_count={page+1024}")
        assert not svc.start_session("disk", event_id="space").get("replayed")
        assert svc.start_session("disk", event_id="space")["replayed"]
        emit(error="SQLITE_FULL", requests=2, final=repo.count("strength_session"))


def main(folder):
    folder.mkdir()
    exits(folder)
    clock_trials(folder)
    disk(folder)
    current = workspace.activate(folder/"bound", create=True)
    backup_database(current["path"], folder/"replacement")
    with patch.object(workspace.os, "replace", side_effect=OSError(28, "ENOSPC")):
        try:
            workspace.activate(folder/"replacement", expected=current["activation_id"])
        except OSError as exc:
            assert exc.errno == 28
        else:
            raise AssertionError("atomic save did not fail")
    assert workspace.active() == current
    workspace.selector().write_bytes(b"{")
    try:
        Repository(current["path"])
    except workspace.WorkspaceError:
        selected = workspace.activate(folder/"replacement", recover=True)
        assert selected["activation_id"] != current["activation_id"]
        with closing(Repository(selected["path"])) as repo:
            TrainingService(repo).start_session("verified")
        emit(selector="recovered", original=current["activation_id"], replacement=selected["activation_id"])
    else:
        raise AssertionError("truncated configuration accepted")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
