"""Version numbers order one copy, never all files made from a backup."""

import csv
import json
from contextlib import ExitStack, closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.exchange import export_training, import_training
from healthzip.training.offline_basis import decision_state


@pytest.fixture(params=["set", "session"])
def copies(request, tmp_path):
    with ExitStack() as stack:
        a, b, target = [
            TrainingService(stack.enter_context(closing(Repository(tmp_path / f"{n}.db"))))
            for n in "abt"
        ]
        sid = a.start_session()["session_uuid"]
        instance = a.add_exercise(sid, "psa.ex.smith_incline_press", {})
        uid = a.add_set(instance["id"], {"completion_state": "completed", "reps": 8})["set_uuid"]
        a.end_session(sid)
        a.conn.backup(b.conn)

        def edit(src, reps):
            if request.param == "set":
                src.edit_set(
                    uid, {"reps": reps, "pain_flag": reps >= 11},
                    base_revision=src.get_set(uid)["revision"],
                )
            else:
                src.update_session(
                    sid, {"notes": str(reps)}, base_revision=src.get_session(sid)["revision"]
                )

        def value():
            if request.param == "set":
                row = target.get_set(uid)
                assert bool(row["pain_flag"]) == (row["reps"] >= 11)
                return row["reps"]
            return int(target.get_session(sid)["notes"])

        def send(src, fmt="json"):
            receipt = import_training(target.repo, export_training(src.repo, tmp_path / f"x.{fmt}"))
            assert not receipt["invalid"], receipt
            return receipt["conflicted"]

        yield a, b, target, edit, value, send


@pytest.mark.parametrize("decision", ["first", "pending", "keep_current"])
@pytest.mark.parametrize("fmt", ["json", "csv"])
def test_unseen_lower_revision_is_reviewable_even_after_a_higher_proposal(copies, decision, fmt):
    a, b, target, edit, value, send = copies
    if decision != "first":
        edit(a, 11)
        assert not send(a)
    for reps in [7, 6, 5, 4]:
        edit(b, reps)
    assert send(b, fmt) == int(decision != "first")
    if decision == "keep_current":
        target.resolve_conflict(target.list_conflicts()[0]["id"], choice=decision)

    edit(a, 12)
    for suffix in ("csv", "json"):
        assert send(a, suffix) == 1
        assert len(target.list_conflicts()) == 1 + int(decision == "pending")
        assert value() == (4 if decision == "first" else 11)
    if decision == "pending":
        assert send(b) == 1  # The first proposal remains open, including on exact replay.
        return
    target.resolve_conflict(target.list_conflicts()[0]["id"], choice="apply_proposed")
    assert value() == 12
    assert not send(b) and not send(a) and value() == 12
    edit(a, 13)
    assert not send(a, fmt) and value() == 13


@pytest.mark.parametrize("decision", ["none", "pending", "keep_current"])
def test_coincident_values_cannot_rebase_a_fork_or_clear_a_decision(copies, decision):
    a, b, target, edit, value, send = copies
    edit(a, 11)
    assert not send(a)
    edit(b, 7)
    if decision != "none":
        assert send(b, "csv") == 1
        if decision == "keep_current":
            target.resolve_conflict(target.list_conflicts()[0]["id"], choice=decision)

    def ledger():
        return [tuple(row) for row in target.conn.execute(
            "SELECT * FROM training_import_record ORDER BY source_uuid"
        )]

    prior = ledger()
    edit(b, 11)
    assert not send(b) and ledger() == prior
    edit(b, 4)
    assert send(b, "csv") == 1 and value() == 11
    assert len(target.list_conflicts()) == 1 + int(decision == "pending")


def test_true_ancestor_and_return_to_same_value_survive_round_trip(copies, tmp_path):
    a, _, target, edit, value, send = copies
    edit(a, 11)
    assert not send(a, "csv")
    edit(a, 8)
    older = export_training(a.repo, tmp_path / "older.csv")
    edit(a, 11)
    assert not send(a)
    edit(a, 12)
    assert not send(a, "csv") and value() == 12
    replay = import_training(target.repo, older)
    assert not replay["invalid"] and not replay["conflicted"]
    assert not target.list_conflicts() and value() == 12


@pytest.mark.parametrize("operation", ["change", "delete"])
def test_equal_revision_and_value_cannot_hide_an_earlier_fork(copies, operation):
    a, b, target, edit, value, send = copies
    edit(a, 10)
    edit(a, 11)
    edit(b, 7)
    edit(b, 11)
    assert not send(a)
    assert not send(b, "csv") and value() == 11
    if operation == "change":
        edit(b, 4)
    else:
        (session,) = b.list_sessions()
        b.delete_session(
            session["session_uuid"], base_revision=session["revision"],
            expected_children=b.child_digest(session["id"]),
        )
    for fmt in ("csv", "json"):
        assert send(b, fmt) == 1
        assert target.count_sessions() == 1 and value() == 11
        assert len(target.list_conflicts()) == 1


def without_predecessors(path):
    if path.suffix == ".json":
        bundle = json.loads(path.read_text())
        bundle.pop("source_events")
        path.write_text(json.dumps(bundle))
    else:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        for row in rows:
            instance = json.loads(row["instance_json"])
            instance.pop("source_bases")
            row["instance_json"] = json.dumps(instance)
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


@pytest.mark.parametrize("operation", ["reorder", "replace"])
@pytest.mark.parametrize("fmt", ["csv", "json"])
def test_unprovable_instance_change_is_visible_and_rolls_back_the_session(tmp_path, operation, fmt):
    with closing(Repository(tmp_path / "a.db")) as src, closing(Repository(tmp_path / "t.db")) as dst:
        a = TrainingService(src)
        sid = a.start_session()["session_uuid"]
        first, second = [a.add_exercise(sid, "psa.ex.smith_incline_press", {}) for _ in range(2)]
        path = tmp_path / f"input.{fmt}"
        assert not import_training(dst, export_training(src, path))["invalid"]
        a.add_set(first["id"], {"completion_state": "completed", "reps": 10, "pain_flag": True})
        if operation == "reorder":
            a.reorder_exercises(
                sid, [second["id"], first["id"]], base_revision=a.get_session(sid)["revision"]
            )
        else:
            a.replace_exercise(
                second["id"], "psa.ex.smith_incline_press", {}, reason="换器械",
                base_revision=second["revision"],
            )
        a.end_session(sid)
        without_predecessors(export_training(src, path))
        for _ in range(2):
            receipt = import_training(dst, path)
            assert receipt["invalid"] == 1 and not receipt["new"]
            assert "本场未导入" in receipt["errors"][0]["reason"]
            assert not TrainingService(dst).get_session(sid)["sets"]
        target = TrainingService(dst)
        (conflict,) = target.list_conflicts()
        target.resolve_conflict(conflict["id"], choice="apply_proposed")
        assert not target.list_conflicts()
        (actual,) = target.get_session(sid)["sets"]
        assert actual["reps"] == 10 and actual["pain_flag"]
        assert not import_training(dst, path)["new"]


def test_old_receipt_without_parent_history_cannot_authorize_a_convergent_fork(copies):
    a, b, target, edit, value, send = copies
    edit(a, 10)
    edit(a, 11)
    edit(b, 7)
    edit(b, 11)
    assert not send(a)
    # Match the pre-upgrade ledger, which retained events for sets only.
    target.conn.execute(
        "UPDATE training_import_record SET raw_json=json_remove(raw_json,"
        "'$.sync.covered','$.sync.applied_tip','$.sync.tip')"
    )
    target.conn.commit()
    assert not send(a, "csv") and value() == 11
    edit(b, 4)
    assert send(b) == 1 and value() == 11


def test_accepting_one_proposal_does_not_release_another_open_conflict(copies):
    a, b, target, edit, value, send = copies
    edit(a, 11)
    assert not send(a)
    edit(b, 7)
    assert send(b) == 1
    (first,) = target.list_conflicts()
    edit(b, 6)
    assert send(b) == 1
    (second,) = [item for item in target.list_conflicts() if item["id"] != first["id"]]
    stale = decision_state(target, first["id"])
    assert stale["allowed_decisions"] == ["keep_current"]
    with pytest.raises(TrainingError):
        target.resolve_conflict(first["id"], choice="apply_proposed")
    assert value() == 11
    target.resolve_conflict(second["id"], choice="apply_proposed")
    assert value() == 6
    edit(b, 4)
    assert send(b, "csv") == 1 and value() == 6
