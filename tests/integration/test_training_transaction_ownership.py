"""The writer, a second connection and the retry receipt must agree."""

import sqlite3
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.training.offline import apply_event_batch
from healthzip.training.offline_basis import observe_deferred


def test_commit_failure_releases_writer_and_same_event_can_retry(tmp_path):
    with (
        closing(Repository(tmp_path / "retry.db")) as repo,
        closing(Repository(repo.path, timeout=0)) as observer,
    ):
        svc = TrainingService(repo)
        session = svc.start_session()
        move = svc.add_exercise(session["id"], "psa.ex.smith_incline_press", {})
        row = svc.add_set(
            move["id"], dict(reps=8, load_unit="kg", load_value=60, completion_state="completed")
        )
        uid = row["set_uuid"]
        event = dict(
            operation="edit_set",
            event_id="correct-reps",
            arguments=dict(set_id=uid, base_revision=row["revision"], changes={"reps": 10}),
        )
        event["arguments"]["expected_basis"] = observe_deferred(svc, "edit_set", event["arguments"])
        version = svc.data_version()

        def reject_commit(op, name, *_):
            if op == sqlite3.SQLITE_TRANSACTION and name == "COMMIT":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        repo.conn.set_authorizer(reject_commit)
        try:
            with pytest.raises(sqlite3.DatabaseError) as failure:
                apply_event_batch(repo, [event])
        finally:
            repo.conn.set_authorizer(None)
        assert failure.value.sqlite_errorcode == sqlite3.SQLITE_AUTH
        assert not repo.conn.in_transaction and svc.data_version() == version
        assert svc.get_set(uid)["reps"] == 8
        assert repo.one("SELECT 1 FROM training_event WHERE event_id=?", (event["event_id"],)) is None
        observer.conn.execute("BEGIN IMMEDIATE")
        observer.conn.rollback()
        successful = apply_event_batch(repo, [event])["results"][0]
        assert successful["status"] == "applied" and not successful["result"].get("replayed")
        assert apply_event_batch(repo, [event])["results"][0]["result"]["replayed"]
        persisted = TrainingService(observer).get_set(uid)
        assert persisted["reps"] == 10 and persisted["revision"] == row["revision"] + 1


def test_outer_abort_rolls_back_first_training_call_and_subsequent_sql(tmp_path):
    with closing(Repository(tmp_path / "outer.db")) as repo:
        svc = TrainingService(repo)
        version = svc.data_version()
        with pytest.raises(KeyboardInterrupt):
            with repo.transaction():
                svc.start_session(event_id="new-session")
                repo.conn.execute("INSERT INTO schema_meta VALUES ('caller_edit','1')")
                raise KeyboardInterrupt
        assert not repo.conn.in_transaction
        assert svc.count_sessions() == 0
        assert not svc.audit_events() and svc.data_version() == version
        assert repo.one("SELECT 1 FROM schema_meta WHERE key='caller_edit'") is None


@pytest.mark.parametrize("cancel", [True, False])
def test_nested_repository_call_never_owns_callers_pending_edits(tmp_path, cancel):
    with (
        closing(Repository(tmp_path / "nested.db")) as repo,
        closing(Repository(repo.path)) as observer,
    ):
        repo.conn.execute("INSERT INTO schema_meta VALUES ('caller_edit','1')")
        try:
            with repo.transaction() as conn:
                conn.execute("INSERT INTO schema_meta VALUES ('inner_edit','2')")
                if cancel:
                    raise KeyboardInterrupt
        except KeyboardInterrupt:
            assert cancel
        assert repo.conn.in_transaction
        assert repo.one("SELECT 1 FROM schema_meta WHERE key='caller_edit'")
        assert bool(repo.one("SELECT 1 FROM schema_meta WHERE key='inner_edit'")) is not cancel
        assert not observer.one("SELECT 1 FROM schema_meta WHERE key IN ('caller_edit','inner_edit')")
        repo.conn.rollback()
