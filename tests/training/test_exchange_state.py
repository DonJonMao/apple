"""Synthetic source and target databases. The expected ledger only sees input order."""

import json
from contextlib import closing
from itertools import permutations

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.exchange import export_training, import_training


@pytest.fixture()
def ledger(tmp_path):
    with closing(Repository(tmp_path / "source.db")) as src:
        svc = TrainingService(src)
        session = svc.start_session()
        move = svc.add_exercise(session["id"], "psa.ex.smith_incline_press", {})
        row = svc.add_set(move["id"], {"completion_state": "completed", "reps": 8})
        svc.end_session(session["id"])

        def export(index, fmt="json"):
            return export_training(src, tmp_path / f"revision{index}.{fmt}")

        yield svc, session["session_uuid"], row["set_uuid"], export, tmp_path / "target.db"


def mapping(repo, uid):
    return repo.one("SELECT * FROM training_import_record WHERE source_uuid=?", (uid,))


@pytest.mark.parametrize("order", list(permutations(range(3))))
@pytest.mark.parametrize("formats", [("json", "csv"), ("csv", "json")])
def test_revision_order_restart_and_retry(ledger, order, formats):
    src, sid, uid, export, path = ledger
    expected = (8, 6, 8)
    files = []
    for i, reps in enumerate(expected):
        if i:
            src.edit_set(uid, {"reps": reps}, base_revision=i)
        files.append([export(i, fmt) for fmt in formats])

    seen = -1
    for i in order:
        seen = max(seen, i)
        for retry, file in enumerate(files[i]):
            with closing(Repository(path)) as repo:
                before = repo.one("SELECT count(*) FROM training_event")[0]
                receipt = import_training(repo, file)
                assert receipt["invalid"] == receipt["conflicted"] == 0, receipt
                if retry:
                    assert receipt["duplicate"] == 1 and repo.one("SELECT count(*) FROM training_event")[0] == before
                dst = TrainingService(repo)
                assert mapping(repo, uid)["source_revision"] == seen + 1
                assert dst.get_set(uid)["reps"] == expected[seen]
                assert [r["reps"] for r in dst.history_as_of(cutoff_time="2099-01-01T00:00:00Z")] == [expected[seen]]
                assert dst.get_session(sid)["completed_sets"] == 1


@pytest.mark.parametrize("choice", ["keep_current", "apply_proposed"])
def test_pending_highest_source_blocks_older_even_after_restart(ledger, choice):
    src, sid, uid, export, path = ledger
    with closing(Repository(path)) as repo:
        dst = TrainingService(repo)
        import_training(repo, export(1))
        dst.edit_set(uid, {"reps": 11}, base_revision=1)
        src.edit_set(uid, {"reps": 7}, base_revision=1)
        second = export(2)
        src.edit_set(uid, {"reps": 8}, base_revision=2)
        third = export(3)
        assert import_training(repo, third)["conflicted"] == 1
        assert mapping(repo, uid)["source_revision"] == 3
        assert json.loads(mapping(repo, uid)["raw_json"])["sync"]["applied_revision"] == 1
        import_training(repo, second)
        assert len(dst.list_conflicts()) == 1
        assert dst.get_set(uid)["reps"] == 11
        dst.resolve_conflict(dst.list_conflicts()[0]["id"], choice=choice)
    with closing(Repository(path)) as repo:
        dst = TrainingService(repo)
        for file in (third, second, third):
            assert import_training(repo, file)["conflicted"] == 0
            assert dst.get_set(uid)["reps"] == (8 if choice == "apply_proposed" else 11)
        progress = json.loads(mapping(repo, uid)["raw_json"])["sync"]
        assert progress["applied_revision"] == (3 if choice == "apply_proposed" else 1)
        src.edit_set(uid, {"reps": 10}, base_revision=3)
        assert import_training(repo, export(4))["conflicted"] == int(choice == "keep_current")


@pytest.mark.parametrize("fmt", ["json", "csv"])
@pytest.mark.parametrize("edited", [False, True])
def test_session_delete_restore_redelete_with_children(ledger, fmt, edited):
    src, sid, uid, export, path = ledger
    with closing(Repository(path)) as repo:
        dst = TrainingService(repo)
        import_training(repo, export(0, fmt))
        if edited:
            dst.edit_set(uid, {"reps": 11}, base_revision=1)
        deletion = src.delete_session(sid, base_revision=src.get_session(sid)["revision"],
                                      expected_children=src.get_session(sid)["child_digest"])
        tombstone = export(1, fmt)
        result = import_training(repo, tombstone)
        assert result["invalid"] == result["deleted"] == 0
        assert result["sessions_deleted"] == int(not edited)
        assert result["conflicted"] == int(edited)
        assert dst.count_sessions() == int(edited)
        if edited:
            conflict, = dst.list_conflicts()
            assert uid in conflict["proposed"]["divergent_children"]
            dst.resolve_conflict(conflict["id"], choice="keep_current")
        assert not import_training(repo, tombstone)["conflicted"]
        src.undo_event(deletion["event_id"], base_revision=deletion["revision"])
        restored = import_training(repo, export(2, fmt))
        assert restored["sessions_restored"] == int(not edited)
        assert dst.count_sessions() == 1
        assert [r["reps"] for r in dst.history_as_of(cutoff_time="2099-01-01T00:00:00Z")] == [11 if edited else 8]
        assert not import_training(repo, tombstone)["sessions_deleted"]
        src.delete_session(sid, base_revision=src.get_session(sid)["revision"],
                                      expected_children=src.get_session(sid)["child_digest"])
        again = import_training(repo, export(3, fmt))
        assert again["sessions_deleted"] == int(not edited)
        assert again["conflicted"] == int(edited)


def test_transaction_failure_between_receipt_and_parent_write(ledger, monkeypatch):
    src, sid, uid, export, path = ledger
    with closing(Repository(path)) as repo:
        file = export(1)
        with monkeypatch.context() as m:
            def fail(*args, **kwargs):
                raise TrainingError("injected after row write")

            m.setattr(TrainingService, "update_session", fail)
            assert import_training(repo, file)["invalid"] == 1
            assert repo.one("SELECT count(*) FROM training_import_record")[0] == repo.count("strength_set") == 0
        assert import_training(repo, file)["new"] == 1
        assert import_training(repo, file)["duplicate"] == 1


def test_parallel_source_forks_same_revision(ledger, tmp_path):
    src, sid, uid, export, path = ledger
    with closing(Repository(path)) as repo, closing(Repository(tmp_path / "fork.db")) as fork:
        src.conn.backup(fork.conn)
        src.edit_set(uid, {"reps": 9}, base_revision=1)
        TrainingService(fork).edit_set(uid, {"reps": 11}, base_revision=1)
        assert import_training(repo, export(1))["new"] == 1
        divergent = export_training(fork, tmp_path / "fork.csv")
        assert import_training(repo, divergent)["conflicted"] == 1
        assert TrainingService(repo).get_set(uid)["reps"] == 9


def test_diagnostic_readonly_and_untracked_local_children(ledger):
    from healthzip.training.diagnostic import diagnose

    src, sid, uid, export, path = ledger
    with closing(Repository(path)) as repo:
        dst = TrainingService(repo)
        import_training(repo, export(1))
        deleted = src.delete_session(sid, base_revision=src.get_session(sid)["revision"],
                                      expected_children=src.get_session(sid)["child_digest"])
        dst.edit_set(uid, {"reps": 12}, base_revision=1)
        assert import_training(repo, export(2))["conflicted"] == 1
        conflict, = dst.list_conflicts()
        dst.resolve_conflict(conflict["id"], choice="apply_proposed")
        assert dst.count_sessions() == 0
        with closing(Repository(path)) as check:
            check.conn.execute("PRAGMA query_only=ON")
            findings = diagnose(check.conn)
            assert findings["review"]["hidden_children"][0]["set_uuid"] == uid
            assert [v["source_uuid"] for v in findings["review"]["source_divergence"]] == [uid]
            assert findings["confirmed"]["open_conflicts"] == []
        src.undo_event(deleted["event_id"], base_revision=deleted["revision"])
        assert import_training(repo, export(3))["sessions_restored"] == 1
        assert dst.get_session(sid)["sets"][0]["reps"] == 12


@pytest.mark.parametrize("order", list(permutations(range(3))))
@pytest.mark.parametrize("edited", [False, True])
def test_recomputed_neighbour_is_not_an_independent_source_edit(tmp_path, order, edited):
    def at(minute):
        return f"2026-09-14T11:{minute:02d}:00+08:00"

    with closing(Repository(tmp_path / "a.db")) as source, closing(Repository(tmp_path / "b.db")) as target:
        src = TrainingService(source)
        dst = TrainingService(target)
        sid = src.start_session(started_at=at(0))["session_uuid"]
        instance = src.add_exercise(sid, "psa.ex.smith_incline_press", {})
        for number, i in enumerate(order, 1):
            src.add_set(instance["id"], {
                "set_number": number, "reps": 8, "started_at": at(i * 4 + 1), "ended_at": at(i * 4 + 2),
                "completion_state": "completed",
            }, set_id=f"row{i}")
        closed = src.end_session(sid, ended_at=at(16))
        first = import_training(target, export_training(source, tmp_path / "first.csv"))
        assert first["new"] == 3 and dst.get_set("row1")["rest_actual_s"] == 180
        if edited:
            dst.edit_set("row1", {"reps": 10}, base_revision=dst.get_set("row1")["revision"])
        src.edit_set("row0", {"ended_at": at(3)}, base_revision=src.get_set("row0")["revision"])
        second = import_training(target, export_training(source, tmp_path / "update.json"))
        assert second["invalid"] == 0 and second["conflicted"] == int(edited), second
        assert dst.get_set("row1")["rest_actual_s"] == 120
        assert dst.get_set("row1")["reps"] == (10 if edited else 8)
        src.delete_session(sid, base_revision=closed["revision"],
                           expected_children=src.get_session(sid)["child_digest"])
        final = import_training(target, export_training(source, tmp_path / "deletion.csv"))
        assert final["invalid"] == 0 and final["sessions_deleted"] == int(not edited), final
        assert dst.count_sessions() == int(edited)


def test_deciding_an_import_must_review_intervening_local_edits(ledger):
    src, _, uid, export, path = ledger
    with closing(Repository(path)) as repo:
        dst = TrainingService(repo)
        import_training(repo, export(1))
        dst.edit_set(uid, {"reps": 10}, base_revision=1)
        src.edit_set(uid, {"reps": 7}, base_revision=1)
        assert import_training(repo, export(2))["conflicted"] == 1
        conflict, = dst.list_conflicts()
        latest = dst.edit_set(uid, {"reps": 12}, base_revision=2)
        with pytest.raises(TrainingError):
            dst.resolve_conflict(conflict["id"], choice="apply_proposed")
        assert dst.get_set(uid)["reps"] == 12
        dst.resolve_conflict(conflict["id"], choice="apply_proposed", expected_revision=latest["revision"])
        assert dst.get_set(uid)["reps"] == 7
