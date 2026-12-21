"""Feedback corrections, their source lineage and sparse client edits."""

import json
from contextlib import ExitStack, closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.training.exchange import export_training, import_training, preview_import
from healthzip.training.offline_basis import decision_state


@pytest.fixture(params=["csv", "json"])
def transfer(tmp_path, request):
    with ExitStack() as stack:
        source, copy, clean = [
            TrainingService(stack.enter_context(closing(Repository(tmp_path / f"{name}.db"))))
            for name in ("src", "copy", "clean")
        ]
        source.start_session("Push", session_id="day")
        source.end_session("day", feedback={"survey": {"first": 4}, "notes": "end"}, notes="daily")

        def send(target=copy, fmt=request.param):
            path = export_training(source.repo, tmp_path / f"export.{fmt}")
            result = import_training(target.repo, path, preview=preview_import(path, repo=target.repo))
            assert not result["invalid"], result
            return result["conflicted"]

        yield source, copy, clean, send


def _change(svc, **fields):
    return svc.update_session("day", fields, base_revision=svc.get_session("day")["revision"])


def _sync(svc):
    raw, = svc.repo.one("SELECT raw_json FROM training_import_record WHERE source_uuid='session:day'")
    return json.loads(raw)["sync"]


def test_undo_retracts_only_new_answers_across_encodings(transfer):
    src, dst, clean, send = transfer
    edit = _change(src, feedback={"survey": {"wrong": 1}, "extra": False})
    assert not send(fmt="json")
    src.undo_event(edit["event_id"], base_revision=edit["revision"])
    assert not send() and not send(clean)
    expected = {"survey": {"first": 4}, "notes": "end"}
    assert [s.get_session("day")["feedback"] for s in (src, dst, clean)] == [expected] * 3
    assert _sync(dst)["applied_revision"] == 4
    _change(dst, feedback={"survey": {"local": None}})
    before = dst.get_session("day")
    assert not send() and dst.get_session("day") == before


def test_multiple_merges_use_last_source_not_last_local_revision(transfer):
    src, dst, _, send = transfer
    assert not send()
    _change(dst, notes="local", feedback={"survey": {"local": False}})
    _change(src, feedback={"survey": {"first": 0}, "notes": ""})
    assert not send()
    _change(src, name="Push II", feedback={"survey": {"more": None}})
    assert not send()
    current = dst.get_session("day")
    assert current["notes"] == "local" and current["name"] == "Push II"
    assert current["feedback"] == {"notes": "", "survey": {"first": 0, "local": False, "more": None}}
    _change(src, notes="remote")
    assert send() == 1
    assert dst.get_session("day")["notes"] == "local"


@pytest.mark.parametrize("choice", ["keep_current", "apply_proposed"])
def test_parent_retraction_over_local_child_needs_explicit_choice(transfer, choice):
    src, dst, _, send = transfer
    edit = _change(src, feedback={"added": {"wrong": "x"}})
    assert not send()
    _change(dst, feedback={"added": {"local": "y"}, "unrelated": True})
    before = dst.get_session("day")
    src.undo_event(edit["event_id"], base_revision=edit["revision"])
    assert send() == send() == 1
    assert _sync(dst)["applied_revision"] == 3
    assert dst.get_session("day")["feedback"] == before["feedback"]
    (proposal,) = dst.list_conflicts()
    preview = decision_state(dst, proposal["id"])
    target = {"notes": "end", "survey": {"first": 4}, "unrelated": True}
    assert preview["candidate"]["feedback"] == target
    assert preview["differences"]["feedback"] == [before["feedback"], target]
    dst.resolve_conflict(proposal["id"], choice=choice, decision_basis=preview["decision_basis"])
    assert not send() and not dst.list_conflicts()
    assert _sync(dst)["applied_revision"] == (4 if choice == "apply_proposed" else 3)
    expected = target if choice == "apply_proposed" else before["feedback"]
    assert dst.get_session("day")["feedback"] == expected


def test_matching_independent_edits_leave_revision_alone(transfer):
    src, dst, _, send = transfer
    assert not send()
    for svc in (src, dst):
        _change(svc, feedback={"survey": {"first": None}})
    before = dst.get_session("day")
    assert not send()
    assert dst.get_session("day") == before
    assert _sync(dst)["applied_revision"] == 3


def test_false_and_zero_are_distinct_in_snapshots(transfer):
    src, dst, _, send = transfer
    _change(src, feedback={"survey": {"first": False}})
    assert not send()
    _change(src, feedback={"survey": {"first": 0}})
    assert not send()
    value = dst.get_session("day")["feedback"]["survey"]["first"]
    assert type(value) is int and value == 0


def test_unsealed_legacy_payload_cannot_retract_feedback(transfer, tmp_path):
    src, dst, _, send = transfer
    edit = _change(src, feedback={"new": 1})
    assert not send()
    src.undo_event(edit["event_id"], base_revision=edit["revision"])
    path = export_training(src.repo, tmp_path / "old.json")
    data = json.loads(path.read_text())
    data["schema_version"] = "1.3.0"
    data.pop("manifest")
    path.write_text(json.dumps(data))
    assert import_training(dst.repo, path)["conflicted"] == 1
    (pending,) = dst.list_conflicts()
    assert decision_state(dst, pending["id"])["candidate"]["feedback"]["new"] == 1
    dst.resolve_conflict(pending["id"], choice="apply_proposed")
    assert dst.get_session("day")["feedback"]["new"] == 1


def test_explicit_empty_feedback_and_unanswered_session_differ(transfer):
    src, dst, clean, send = transfer
    src.start_session("Other", session_id="empty")
    assert not send()
    assert dst.get_session("empty")["feedback"] is None
    src.end_session("empty", feedback={})
    assert not send() and not send(clean)
    for service in src, dst, clean:
        row = service.get_session("empty")
        assert row["feedback"] == {} and row["feedback_json"] == "{}"
