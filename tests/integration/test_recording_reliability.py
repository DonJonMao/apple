"""Opening snapshots, actual writes and explicit conflict decisions in a private test DB."""

from contextlib import closing
from datetime import timedelta

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.ui.training_bridge import handle_command
from healthzip.ui.training_context import recording_context
from tests import pretraining_fixture_419 as pre
from tests.integration.test_workbench_starts_429 import _command
from tests.muscle_judgment_fixture import BENCH, CHEST, EQUIPMENT, _items, training_clock


def recording_fixture(repo, *, repeated=False):
    """One name, two physically different bars. Manual expected values, keyed by source."""
    svc = TrainingService(repo)
    normal = _items((BENCH,), CHEST)[0]
    other = _items((BENCH,), CHEST, alternate=[BENCH])[0]
    equipment, kind, *_ = EQUIPMENT[BENCH]
    with training_clock("2026-11-01T12:00:00+08:00"):
        svc.create_equipment("甲杠铃", kind, equipment_id=equipment)
        svc.create_equipment("乙杠铃", kind, equipment_id=equipment + "-alternate")
    original = []
    for day, spec, counts in (("11-20", normal, [10, 9]), ("11-26", other, [7])):
        with training_clock("2026-" + day + "T18:00:00+08:00") as clock:
            past = svc.start_session()
            item = svc.add_exercise(past["id"], BENCH, spec["condition"])
            for reps in counts:
                row = svc.add_set(item["id"])
                clock[0] += timedelta(minutes=4)
                original.append(
                    svc.edit_set(
                        row["set_uuid"],
                        dict(
                            completion_state="completed",
                            reps=reps,
                            load_value=60,
                            load_unit="kg",
                            rir=0,
                            quality_status="acceptable",
                            pain_flag=False,
                        ),
                        base_revision=row["revision"],
                    )
                )
            clock[0] += timedelta(minutes=1)
            svc.end_session(past["id"])
    normal["targets"]["sets"] *= 2
    with training_clock(pre.START):
        plan = svc.create_template("合成训练", [normal, other] if repeated else [normal])
        current = svc.start_session(template_id=plan["id"])
    return current, original


@pytest.mark.parametrize("repeated", [False, True])
def test_last_actual_and_comparable_are_scoped_per_instance_and_work_position(
    tmp_path, monkeypatch, repeated
):
    monkeypatch.chdir(tmp_path)
    with closing(Repository("entry.db")) as repo:
        session, (first, second, other) = recording_fixture(repo, repeated=repeated)
        before = repo.rows("SELECT * FROM strength_set ORDER BY rowid")
        review = pre.sign(repo, session)
        context = recording_context(session, review)
        expected = [(first if repeated else other, first), (second, second)]
        if repeated:
            expected.append((other, other))
        targets = [r for i in session["exercises"] for r in i["sets"]]
        for row, (actual, comparable) in zip(targets, expected, strict=True):
            detail = context[row["set_uuid"]]
            for name, source in (("last_actual", actual), ("previous", comparable)):
                projected = detail.get(name)
                assert projected, (name, detail)
                for field in (
                    "set_uuid",
                    "revision",
                    "session_exercise_id",
                    "ended_at",
                    "reps",
                    "rir",
                ):
                    assert projected[field] == source[field]
                assert projected["equipment"] == ("乙杠铃" if source is other else "甲杠铃")
            if actual is not comparable:
                assert "器械" in detail["difference"]
            assert detail["position"] == row["set_number"]
        assert before == repo.rows("SELECT * FROM strength_set ORDER BY rowid")


def conflict(repo):
    svc = TrainingService(repo)
    session = svc.start_session()
    instance = svc.add_exercise(session["id"], BENCH, {})
    blank = svc.add_set(instance["id"])
    remote = svc.edit_set(
        blank["set_uuid"], {"reps": 11, "pain_flag": True}, base_revision=blank["revision"]
    )
    remote = svc.get_set(blank["set_uuid"])
    stale = _command(blank, "save_set", changes={"reps": 7})
    result = handle_command(repo, stale, {})
    assert result["status"] == "conflicted"
    assert handle_command(repo, stale, {})["replayed"]
    assert svc.get_set(blank["set_uuid"]) == remote
    return svc, remote, result["data"]["conflict_id"]


@pytest.mark.parametrize("choice", ["keep_current", "merge_explicit"])
def test_explicit_choice_is_durable_and_bound_to_reviewed_set_revision(
    tmp_path, monkeypatch, choice
):
    monkeypatch.chdir(tmp_path)
    with closing(Repository("choice.db")) as repo:
        svc, remote, cid = conflict(repo)
        decision = _command(
            remote, "keep_current_set" if choice == "keep_current" else "save_set", conflict_id=cid
        )
        if choice == "merge_explicit":
            decision["payload"]["changes"] = {"reps": 7}
        accepted = handle_command(repo, decision, {})
        assert accepted["status"] == "saved", accepted
        assert not svc.list_conflicts()
        assert handle_command(repo, decision, {})["replayed"]
        current = svc.get_set(remote["set_uuid"])
        assert current["reps"] == (11 if choice == "keep_current" else 7)
        assert current["revision"] == remote["revision"] + int(choice == "merge_explicit")
        assert current["pain_flag"] and current["completion_state"] == "draft"


def test_third_edit_and_wrong_instance_cannot_be_implicitly_accepted(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository("wrong.db")) as repo:
        svc, remote, cid = conflict(repo)
        other = svc.add_exercise(remote["session_id"], BENCH, {})
        spare = svc.add_set(other["id"])
        newer = svc.edit_set(remote["set_uuid"], {"reps": 5}, base_revision=remote["revision"])
        newer = svc.get_set(remote["set_uuid"])
        spare = svc.get_set(spare["set_uuid"])
        for row in (spare, remote):
            for action in ("keep_current_set", "save_set"):
                cmd = _command(row, action, conflict_id=cid, changes={"reps": 7})
                assert handle_command(repo, cmd, {})["status"] in ("error", "conflicted")
                assert svc.get_set(spare["set_uuid"]) == spare
                assert svc.get_set(remote["set_uuid"]) == newer
                assert [item["id"] for item in svc.list_conflicts()] == [cid]


def test_fault_after_set_write_rolls_back_and_same_request_can_retry(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository("failure.db")) as repo:
        svc = TrainingService(repo)
        session = svc.start_session()
        instance = svc.add_exercise(session["id"], BENCH, {})
        blank = svc.add_set(instance["id"])
        blank = svc.get_set(blank["set_uuid"])
        cmd = _command(blank, "save_set", complete=True, changes={"reps": 9, "rir": 0})
        before = repo.rows("SELECT * FROM training_event ORDER BY rowid")
        repo.conn.execute("""CREATE TEMP TRIGGER interrupted BEFORE INSERT ON training_event
            WHEN NEW.action='workbench_command' BEGIN SELECT RAISE(ABORT, 'test failure'); END""")
        assert handle_command(repo, cmd, {})["status"] == "error"
        assert repo.rows("SELECT * FROM training_event ORDER BY rowid") == before
        assert svc.get_set(blank["set_uuid"]) == blank
        repo.conn.execute("DROP TRIGGER interrupted")
        assert handle_command(repo, cmd, {})["status"] == "saved"
        assert handle_command(repo, cmd, {})["replayed"]
        result = svc.get_set(blank["set_uuid"])
        assert (result["reps"], result["rir"], result["started_at"]) == (9, 0, None)
        assert result["revision"] == blank["revision"] + 1


@pytest.mark.parametrize("started", [False, True])
def test_quick_save_never_assumes_preceding_work_on_the_basis_of_form_order(
    tmp_path, monkeypatch, started
):
    monkeypatch.chdir(tmp_path)
    with closing(Repository("prior.db")) as repo:
        result = pre.scenario(repo, "rise-plain")
        session, review = result["session"], result["review"]
        row = session["sets"][0]
        with training_clock("2026-12-05T17:20:00+08:00"):
            if started:
                row = handle_command(
                    repo, _command(row, "start_set", started_at="2026-12-05T17:19:00+08:00"), {}
                )["data"]
            changes = {"reps": 13, "load_value": 60, "load_unit": "kg", "rir": 2}
            reply = handle_command(
                repo, _command(row, "save_set", changes=changes, complete=True), {}
            )
            assert reply["status"] == "saved"
        current = TrainingService(repo).get_session(session["id"])
        detail = recording_context(current, review)[row["set_uuid"]]
        assert detail["previous"]["reps"] == 12
        if started:
            assert detail["reps_difference"] == 1
        else:
            assert "reps_difference" not in detail
            assert "开始" in detail["reason"]


@pytest.mark.parametrize("reps", [7, 8])
def test_third_tab_finishing_before_merge_cannot_bypass_review(tmp_path, monkeypatch, reps):
    monkeypatch.chdir(tmp_path)
    with closing(Repository("complete.db")) as repo:
        svc, remote, cid = conflict(repo)
        again = _command(remote, "save_set", complete=True, conflict_id=cid, changes={"reps": 7})
        svc.edit_set(
            remote["set_uuid"],
            {"completion_state": "completed", "reps": reps},
            base_revision=remote["revision"],
        )
        latest = svc.get_set(remote["set_uuid"])
        attempted = handle_command(repo, again, {})
        assert attempted["status"] == "conflicted"
        assert attempted["data"]["conflict_id"] == cid
        assert attempted["data"]["current_revision"] == latest["revision"]
        assert svc.get_set(remote["set_uuid"]) == latest
        assert [item["id"] for item in svc.list_conflicts()] == [cid]
        keep = _command(latest, "keep_current_set", conflict_id=cid)
        assert handle_command(repo, keep, {})["status"] == "saved"
        assert not svc.list_conflicts()
        assert svc.get_set(remote["set_uuid"])["reps"] == reps
