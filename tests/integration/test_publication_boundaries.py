"""No implicit trust in a pre-commit clock, a missing receipt or a row count."""
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from healthzip.db import publication
from healthzip.db.backup import backup_database, restore_database
from healthzip.db.publication import PublicationPending, publication_snapshot
from healthzip.db.repository import Repository
from healthzip.db.temporal_schema import latest_visible_source, samples_as_of
from healthzip.importers.incremental import import_json_payload
from healthzip.training.service import TrainingService

FUTURE = "2099-01-01T00:00:00Z"


def now():
    return datetime.now(timezone.utc).isoformat()


def record(repo, value, key="a"):
    body = {"samples": [{"id": key, "date": "2021-02-13T22:40:00Z", "type": "weight_body_mass",
                         "value": value, "unit": "kg"}]}
    return import_json_payload(body, repo, source_name="fixture")


def values(repo, cutoff):
    return [r["normalized_value"] for r in samples_as_of(repo, cutoff)]


def test_identical_cutoff_before_and_after_actual_commit_and_restart(tmp_path, monkeypatch):
    path = tmp_path / "cutoff.db"
    with closing(Repository(path)) as db, closing(Repository(path, read_only=True)) as observer:
        record(db, 80)
        previous = publication_snapshot(observer, FUTURE)
        frozen = []
        finish = db.finish_batch

        def pause(*args, **kwargs):
            at = now()
            assert values(observer, at) == [80]
            assert publication_snapshot(observer, at) == previous
            frozen.append(at)
            return finish(*args, **kwargs)

        monkeypatch.setattr(db, "finish_batch", pause)
        assert record(db, 82).updated == 1
        at, = frozen
        assert values(observer, at) == [80]
        assert latest_visible_source(observer, "health_sample", at)["normalized_value"] == 80
        assert publication_snapshot(observer, at) == previous
        assert values(observer, now()) == [82]
        assert publication_snapshot(observer, now())["sequence"] == previous["sequence"] + 1
        arrived = datetime.fromisoformat(samples_as_of(observer, now())[0]["available_at"])
        assert values(observer, (arrived - timedelta(microseconds=1)).isoformat()) == [80]
        assert values(observer, arrived.astimezone(timezone(timedelta(hours=8))).isoformat()) == [82]
    with closing(Repository(path, read_only=True)) as reader:
        assert values(reader, at) == [80]
        assert values(reader, now()) == [82]


def test_one_sequence_for_mixed_commit_savepoint_and_rollback(tmp_path):
    with closing(Repository(tmp_path / "mixed.db")) as db:
        svc = TrainingService(db)
        with db.transaction():
            svc.start_session(event_id="kept")
            record(db, 82)
            with pytest.raises(InterruptedError), db.transaction():
                record(db, 79, "discarded")
                raise InterruptedError()
            assert not samples_as_of(db, FUTURE)
            with pytest.raises(PublicationPending):
                publication_snapshot(db, FUTURE)
        assert db.one("SELECT count(*) FROM fact_publication")[0] == 1
        assert db.one("SELECT sequence FROM source_publication")[0] == db.one(
            "SELECT sequence FROM training_publication WHERE event_id='kept'")[0]
        assert values(db, now()) == [82]
        with pytest.raises(InterruptedError), db.conn:
            record(db, 88, "cancel")
            raise InterruptedError()
        assert values(db, now()) == [82]
        with db.conn:
            record(db, 85, "second")
        assert values(db, now()) == [82, 85]


def test_pending_receipt_is_not_reported_as_an_empty_history(tmp_path, monkeypatch):
    path = tmp_path / "power-loss.db"
    with closing(Repository(path)) as db, closing(Repository(path, read_only=True)) as other:
        def pause(conn):
            # The facts have committed. An independent connection can already
            # see them in the physical table, but must not invent a cutoff.
            assert other.count("health_sample") == 1
            with pytest.raises(PublicationPending):
                samples_as_of(other, now())
            with pytest.raises(PublicationPending):
                latest_visible_source(other, "health_sample", now())
            raise OSError("simulated power loss")

        with monkeypatch.context() as patch:
            patch.setattr(publication, "_publication_time", pause)
            with pytest.raises(PublicationPending):
                record(db, 81)
        assert not db.conn.in_transaction
        before_recovery = now()
        with pytest.raises(PublicationPending):
            publication_snapshot(other, FUTURE)
        backup_database(path, tmp_path / "backup.db")
    restore_database(tmp_path / "backup.db", tmp_path / "restored.db")
    for target in (path, tmp_path / "restored.db"):
        with closing(Repository(target)) as recovered:
            assert not values(recovered, before_recovery)
            assert values(recovered, now()) == [81]
            assert record(recovered, 81).duplicate == 1
            assert recovered.count("health_sample") == 1
            assert publication_snapshot(recovered, FUTURE)["sequence"] == 1


@pytest.mark.parametrize("ignored", ["source_publication", "fact_publication"])
def test_silently_ignored_receipt_cannot_leave_an_untracked_fact(tmp_path, ignored):
    with closing(Repository(tmp_path / "ignored.db")) as db:
        db.conn.execute(f"CREATE TEMP TRIGGER ignore_insert BEFORE INSERT ON {ignored} "
                        "BEGIN SELECT RAISE(IGNORE); END")
        with pytest.raises(sqlite3.IntegrityError):
            record(db, 80)
        assert db.count("health_sample") == 0
        assert not db.one("SELECT 1 FROM source_revision")
        assert not db.one("SELECT 1 FROM fact_publication")


def test_missing_receipt_is_not_an_implicit_legacy_record(tmp_path):
    path = tmp_path / "bad.db"
    with closing(Repository(path)) as db:
        record(db, 80)
        with db.transaction():
            db.conn.execute("DELETE FROM source_publication")
        assert not values(db, FUTURE)
        with pytest.raises(ValueError, match="missing_publication_membership"):
            backup_database(path, tmp_path / "backup.db")
        db.conn.execute("DROP TRIGGER publish_source")
        db.conn.commit()
    with pytest.raises(ValueError, match="incomplete_publication_schema"):
        Repository(path)
    assert not Path(tmp_path / "backup.db").exists()


def test_regressing_clock_cannot_move_a_second_commit_into_first(tmp_path, monkeypatch):
    with closing(Repository(tmp_path / "clock.db")) as db:
        record(db, 80)
        first = samples_as_of(db, FUTURE)[0]["available_at"]
        monkeypatch.setattr(publication, "_clock", lambda: "2020-01-01T08:00:00+08:00")
        record(db, 82)
        assert values(db, first) == [80]
        assert values(db, FUTURE) == [82]
        with pytest.raises(sqlite3.IntegrityError, match="final"), db.transaction():
            db.conn.execute("UPDATE fact_publication SET published_us=1")


def test_profile_and_context_share_the_callers_publication_and_rollback(tmp_path):
    from healthzip.advice import profile, save_profile
    from healthzip.workflows.storage import context_as_of, save_context, withdraw_context

    with closing(Repository(tmp_path / "declarations.db")) as db, closing(Repository(db.path, read_only=True)) as other:
        with pytest.raises(InterruptedError), db.transaction():
            save_profile(db, {"age": 25})
            save_context(db, {"population": "adults"})
            assert db.conn.in_transaction
            assert profile(other)["revision"] is None
            raise InterruptedError()
        assert not db.one("SELECT 1 FROM workflow_context_revision")
        assert not db.one("SELECT 1 FROM fact_publication")
        with db.transaction():
            save_profile(db, {"age": 27})
            identity = save_context(db, {"population": "adults"})
            at = now()
        assert profile(other, cutoff_time=at)["revision"] is None
        with pytest.raises(ValueError, match="context_not_available"):
            context_as_of(other, identity, at, "prospective")
        assert profile(other, cutoff_time=now())["fields"]["age"] == 27
        with db.transaction():
            withdraw_context(db, identity)
            before_withdrawal = now()
        assert context_as_of(other, identity, before_withdrawal, "prospective")["values"] == {"population": "adults"}
        with pytest.raises(ValueError, match="withdrawn"):
            context_as_of(other, identity, now(), "prospective")


def test_next_writer_can_confirm_predecessor_even_if_its_own_work_rolls_back(tmp_path, monkeypatch):
    """Force a second writer into the gap before the first writer can confirm."""
    path = tmp_path / "between-commits.db"
    with closing(Repository(path)) as first, closing(Repository(path)) as second:
        confirm = publication._confirm
        receipts = []

        def interleave(conn, **options):
            if conn is first.conn:
                assert not conn.in_transaction
                assert second.one("SELECT count(*) FROM fact_publication WHERE published_us IS NULL")[0] == 1
                with pytest.raises(InterruptedError), second.transaction(immediate=True):
                    assert values(second, FUTURE) == [81]
                    receipts.append(second.one("SELECT published_at FROM fact_publication")[0])
                    record(second, 88, "will-not-survive")
                    raise InterruptedError()
                assert values(second, FUTURE) == [81]
            return confirm(conn, **options)

        monkeypatch.setattr(publication, "_confirm", interleave)
        record(first, 81)
        assert values(first, FUTURE) == [81]
        assert receipts == [first.one("SELECT published_at FROM fact_publication")[0]]
        assert first.one("SELECT count(*) FROM fact_publication")[0] == 1


def test_training_only_delta_cannot_hide_other_facts_in_same_commit(tmp_path):
    from healthzip.db.publication import only_training_kind_since
    with closing(Repository(tmp_path / "mixed-delta.db")) as repo:
        service = TrainingService(repo)
        before = publication_snapshot(repo, FUTURE)
        service.start_session(event_id="first")
        after = publication_snapshot(repo, FUTURE)
        assert only_training_kind_since(repo.conn, before, after, "session")
        assert not only_training_kind_since(repo.conn, before, after, "muscle_target_attribution")
        with repo.transaction(immediate=True):
            service.start_session(event_id="second")
            record(repo, 80)
        latest = publication_snapshot(repo, FUTURE)
        assert not only_training_kind_since(repo.conn, before, latest, "session")
        assert not only_training_kind_since(repo.conn, after, latest, "session")
        assert not only_training_kind_since(repo.conn, latest, after, "session")
