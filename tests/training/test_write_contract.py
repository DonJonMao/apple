"""Different transports must preserve the same observations under interleaving."""

import ast
import re
from contextlib import closing
from pathlib import Path

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.offline import apply_event_batch
from healthzip.training.offline_basis import observe_deferred


@pytest.fixture
def opened(tmp_path):
    with closing(Repository(tmp_path / "cases.db")) as repo:
        svc = TrainingService(repo)
        sid = svc.start_session()["session_uuid"]
        move = svc.add_exercise(sid, "psa.ex.smith_incline_press", {
            "load_basis": "external_total_kg", "load_basis_confirmed": True,
        })
        yield svc, sid, move["id"]


def submit(svc, via, command, eid, **args):
    if via == "browser":
        request = dict(event_id=eid, operation=command, arguments=args)
        return apply_event_batch(svc.repo, [request])["results"][0]["status"]
    try:
        if via == "outbox":
            svc.queue_event(command, args, event_id=eid)
            return svc.replay_outbox()[0]["status"]
        return getattr(svc, command)(event_id=eid, **args)["status"]
    except TrainingError:
        return "failed"


@pytest.mark.parametrize("via", ["service", "browser", "outbox"])
@pytest.mark.parametrize("revision", [None, True, 1.0, "1", -1, 2**63])
def test_non_integer_or_out_of_range_never_writes_or_opens_conflict(opened, via, revision):
    svc, _, mid = opened
    uid = svc.add_set(mid, {"completion_state": "completed", "reps": 11, "pain_flag": True})["set_uuid"]
    before = svc.get_set(uid), svc.data_version(), svc.audit_events()
    assert submit(svc, via, "edit_set", "bad", set_id=uid, base_revision=revision,
                  changes={"reps": 8, "pain_flag": False}) == "failed"
    assert (svc.get_set(uid), svc.data_version(), svc.audit_events()) == before
    assert not svc.list_conflicts()


@pytest.mark.parametrize("via", ["service", "browser", "outbox"])
@pytest.mark.parametrize("scope", [{}, {"expected_exercise_revision": 1}, {"expected_exercise_revision": True}])
def test_delayed_group_cannot_change_the_meaning_of_40kg(opened, via, scope):
    svc, sid, mid = opened
    args = dict(session_exercise_id=mid, set_id="group", actual={
        "completion_state": "completed", "reps": 8, "load_value": 40, "load_unit": "kg",
    }, **scope)
    if via == "outbox":
        svc.queue_event("add_set", args, event_id="before")
    svc.update_condition(mid, {"load_basis": "plates_per_side_kg", "load_basis_confirmed": True}, base_revision=1)
    before = svc.data_version()
    assert submit(svc, via, "add_set", "before", **args) == "failed"
    assert svc.get_session(sid)["completed_sets"] == 0 and svc.data_version() == before
    args["expected_exercise_revision"] = 2
    args["actual"]["load_value"] = 20
    args["expected_basis"] = observe_deferred(svc, "add_set", args)
    result = submit(svc, "browser", "add_set", "rechecked", **args)
    assert result == "applied"
    assert svc.get_set("group")["load_basis"] == "plates_per_side_kg"
    assert svc.get_session(sid)["completed_sets"] == 1


def test_old_queue_cannot_assume_revision_one_after_database_restore(opened):
    svc, _, mid = opened
    assert submit(svc, "browser", "add_set", "new", session_exercise_id=mid) == "failed"
    # An already accepted old request still gets its exact original receipt.
    row = svc.add_set(mid, set_id="accepted", event_id="previous")
    svc.update_condition(mid, {"load_basis": "plates_per_side_kg", "load_basis_confirmed": True}, base_revision=1)
    assert submit(svc, "browser", "add_set", "previous", session_exercise_id=mid,
                  set_id="accepted") == "applied"
    assert svc.repo.count("strength_set") == 1
    assert svc.get_set("accepted")["revision"] > row["revision"]


@pytest.mark.parametrize("via", ["service", "browser", "outbox"])
def test_parent_revision_alone_never_authorizes_deleting_children(opened, via):
    svc, sid, mid = opened
    old = svc.get_session(sid)
    svc.add_set(mid, {"completion_state": "completed", "reps": 10})
    assert svc.get_session(sid)["revision"] == old["revision"]
    assert submit(svc, via, "delete_session", "missing", session_id=sid,
                  base_revision=old["revision"]) == "failed"
    with pytest.raises(TrainingError):
        svc.delete_session(sid, expected_children=old["child_digest"], base_revision=old["revision"])
    assert svc.get_session(sid)["completed_sets"] == 1


def test_ui_never_writes_training_tables_or_inserts_children_directly():
    # Architectural tripwire for direct SQL and calls into raw insertion
    # helpers. Runtime behavior above covers command validation independently.
    ui = Path(__file__).resolve().parents[2] / "src" / "healthzip" / "ui"
    write = re.compile(r"\b(?:update|(?:insert(?: or \w+)?|replace) into|delete from)\s+"
                       r"(?:training_|strength_|joint_period_report)", re.I)
    paths = list(ui.rglob("*.py"))
    assert paths
    for path in paths:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert not write.search(" ".join(node.value.split())), (path.name, node.lineno)
            if isinstance(node, ast.Attribute):
                assert node.attr not in {"_insert_set", "_insert_exercise"}, (path.name, node.lineno)


@pytest.mark.parametrize("where", ["actual", "planned"])
def test_conversion_cannot_reinterpret_saved_values(opened, where):
    svc, _, mid = opened
    value = {"load_value": 60, "load_unit": "kg", **({"reps": 8} if where == "actual" else {"reps_min": 8})}
    saved = svc.add_set(mid, **{where: value})
    before = svc.get_session_exercise(mid)
    with pytest.raises(TrainingError, match="另建动作"):
        svc.update_condition(mid, {"load_basis": "plates_per_side_kg", "load_basis_confirmed": True},
                             base_revision=1)
    assert svc.get_session_exercise(mid) == before
    assert svc.get_set(saved["id"])["load_basis"] == "external_total_kg"


@pytest.mark.parametrize("extension", ["csv", "json"])
def test_delete_empty_draft_then_change_basis_requires_restore_first(opened, tmp_path, extension):
    from healthzip.training.exchange import export_training, import_training

    svc, _, mid = opened
    row = svc.add_set(mid, set_id="draft")
    deleted = svc.delete_set(row["id"], base_revision=1)
    side = {"load_basis": "plates_per_side_kg", "load_basis_confirmed": True}
    with pytest.raises(TrainingError, match="撤销删除"):
        svc.update_condition(mid, side, base_revision=1)
    svc.undo_event(deleted["event_id"], base_revision=deleted["revision"])
    changed = svc.update_condition(mid, side, base_revision=1)
    assert changed["condition"] == changed["sets"][0]["condition"]
    svc.edit_set("draft", {"completion_state": "completed", "reps": 8, "load_value": 20, "load_unit": "kg"},
                 base_revision=changed["sets"][0]["revision"])
    path = export_training(svc.repo, tmp_path / f"checked.{extension}")
    with closing(Repository(tmp_path / "dest.db")) as db:
        assert import_training(db, path)["new"] == 1
        copied = TrainingService(db).get_set("draft")
        assert copied["condition"] == changed["condition"]
        assert copied["reps"] == 8 and float(copied["load_value"]) == 20
