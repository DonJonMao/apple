"""Two physical backups sharing UUIDs and counters must stay independent."""
from contextlib import closing
from copy import deepcopy

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.training.offline import apply_event_batch, browser_bootstrap
from healthzip.training.offline_basis import observe_deferred

BENCH = "psa.ex.smith_incline_press"
TOTAL = {"load_basis": "external_total_kg", "load_basis_confirmed": True}
SIDE = {"load_basis": "plates_per_side_kg", "load_basis_confirmed": True}


@pytest.fixture()
def copies(tmp_path):
    with closing(Repository(tmp_path / "a.db")) as a, closing(Repository(tmp_path / "b.db")) as b:
        source = TrainingService(a)
        source.start_session(session_id="s")
        source.add_exercise("s", BENCH, TOTAL, session_exercise_id="x")
        source.add_set("x", {"reps": 7}, set_id="r")
        a.conn.backup(b.conn)
        yield source, TrainingService(b)


def send(svc, op, args, eid="pending"):
    event = {"event_id": eid, "operation": op, "arguments": args}
    return apply_event_batch(svc.repo, [event])["results"][0]


def cached(svc):
    session = browser_bootstrap(svc.repo)["sessions"][0]
    move = session["exercises"][0]
    return {
        "origin": session["offline_origin"],
        "exercise": move["offline_basis"],
        "record": move["sets"][0]["offline_basis"],
    }


@pytest.mark.parametrize("transport", ["browser", "outbox"])
def test_same_number_and_different_load_basis(copies, transport):
    a, b = copies
    a.update_condition("x", {**TOTAL, "rom_protocol": "full"}, base_revision=1)
    b.update_condition("x", SIDE, base_revision=1)
    assert a.get_session_exercise("x")["revision"] == b.get_session_exercise("x")["revision"] == 2
    args = dict(session_exercise_id="x", expected_exercise_revision=2, set_id="draft",
                actual={"reps": 8, "load_value": 40, "load_unit": "kg"})
    if transport == "browser":
        basis = cached(a)
        del basis["record"]
        args["expected_basis"] = basis
    else:
        a.queue_event("add_set", args, event_id="pending")
        # Restore the serialized request verbatim on the divergent copy.
        args = a.list_outbox()[0]["arguments"]
        b.queue_event("add_set", args, event_id="pending")
    before = b.data_version(), b.audit_events()
    for _ in range(2):
        result = send(b, "add_set", args) if transport == "browser" else b.replay_outbox()[0]
        assert result["status"] == "failed" and "重量口径" in result["error"]
        assert b.repo.count("strength_set") == 1
        assert (b.data_version(), b.audit_events()) == before
    # A rejected transport attempt does not burn an ID on the correct copy.
    first = send(a, "add_set", args)
    assert first["status"] == "applied"
    assert send(a, "add_set", args)["result"]["replayed"]
    assert a.get_set("draft")["load_basis"] == "external_total_kg"


@pytest.mark.parametrize("op", ["edit_set", "delete_set", "delete_session"])
def test_same_revision_different_reps_prevents_overwrite_or_deletion(copies, op):
    a, b = copies
    a.edit_set("r", {"reps": 8}, base_revision=1)
    b.edit_set("r", {"reps": 12, "pain_flag": True}, base_revision=1)
    args = dict(set_id="r", base_revision=2)
    if op == "edit_set":
        args["changes"] = {"reps": 10, "pain_flag": False}
    if op == "delete_session":
        args = dict(session_id="s", base_revision=1, expected_children=a.get_session("s")["child_digest"])
    args["expected_basis"] = observe_deferred(a, op, args)
    before = b.get_session("s"), b.audit_events()
    assert send(b, op, args)["status"] == "failed"
    assert (b.get_session("s"), b.audit_events()) == before
    assert send(a, op, args)["status"] == "applied"


def test_same_revision_different_proposals_need_a_fresh_decision(copies):
    a, b = copies
    for svc, reps in [(a, 9), (b, 11)]:
        svc.edit_set("r", {"reps": 8}, base_revision=1)
        conflict = svc.edit_set("r", {"reps": reps}, base_revision=1, event_id="same")
    args = dict(conflict_id=conflict["conflict_id"], expected_revision=2, choice="apply_proposed")
    args["expected_basis"] = observe_deferred(a, "resolve_conflict", args)
    refusal = send(b, "resolve_conflict", args)
    assert refusal["status"] == "failed"
    assert refusal["proposed"]["reps"] == 11
    assert b.get_set("r")["reps"] == 8 and b.list_conflicts()
    args["expected_basis"] = {"decision": refusal["decision_basis"]}
    assert send(b, "resolve_conflict", args, "reviewed")["status"] == "applied"
    assert b.get_set("r")["reps"] == 11


def test_old_pending_edit_cannot_be_rebased_but_applied_receipt_replays(copies):
    a, _ = copies
    args = dict(set_id="r", base_revision=1, changes={"reps": 12})
    assert send(a, "edit_set", args)["status"] == "failed"
    a.edit_set(event_id="pending", **args)
    a.edit_set("r", {"reps": 13}, base_revision=2)
    repeated = send(a, "edit_set", args)
    assert repeated["result"]["replayed"] and repeated["result"]["reps"] == 12
    assert a.get_set("r")["reps"] == 13
    assert repeated["result"]["offline_basis"] != cached(a)["record"]
    assert send(a, "edit_set", {**args, "changes": {"reps": 6}})["status"] == "failed"


def test_outbox_duplicate_enqueue_does_not_rebase(copies):
    a, _ = copies
    args = dict(set_id="r", base_revision=1, changes={"reps": 10})
    a.queue_event("edit_set", args, event_id="one")
    first = deepcopy(a.list_outbox()[0]["arguments"])
    a.edit_set("r", {"reps": 12}, base_revision=1)
    a.queue_event("edit_set", args, event_id="one")
    assert a.list_outbox()[0]["arguments"] == first
    assert a.replay_outbox()[0]["status"] == "conflicted"
    assert a.get_set("r")["reps"] == 12


def test_local_outbox_builds_and_edits_whole_session_before_first_delivery(tmp_path):
    path = tmp_path / "queue.db"
    commands = [
        ("start_session", dict(session_id="s")),
        ("add_exercise", dict(session_id="s", exercise_id=BENCH, condition=TOTAL, session_exercise_id="x")),
        ("add_set", dict(session_exercise_id="x", expected_exercise_revision=1, set_id="r")),
        ("edit_set", dict(set_id="r", base_revision=1, changes={"reps": 8})),
        ("edit_set", dict(set_id="r", base_revision=2, changes={"reps": 9})),
        ("delete_set", dict(set_id="r", base_revision=3)),
        ("undo_event", dict(original_event_id="5", base_revision=4)),
        ("edit_set", dict(set_id="r", base_revision=5, changes={"rir": 1})),
        ("update_session", dict(session_id="s", base_revision=1, changes={"notes": "A"})),
    ]
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        for i, (op, args) in enumerate(commands):
            svc.queue_event(op, args, event_id=str(i))
        assert repo.count("strength_session") == 0
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        results = svc.replay_outbox()
        assert [r["status"] for r in results] == ["applied"] * len(commands), results
        assert svc.replay_outbox() == []
        assert svc.get_set("r")["revision"] == 6 and svc.get_set("r")["reps"] == 9
        assert svc.get_set("r")["rir"] == 1
        assert not svc.get_set("r")["deleted_at"] and svc.get_session("s")["notes"] == "A"


def test_a_lower_counter_on_an_unseen_fork_is_not_a_known_ancestor(copies):
    a, b = copies
    a.edit_set("r", {"reps": 8}, base_revision=1)
    b.edit_set("r", {"reps": 10}, base_revision=1)
    b.edit_set("r", {"reps": 11}, base_revision=2)
    args = dict(set_id="r", base_revision=2, changes={"reps": 9}, expected_basis=cached(a))
    assert send(b, "edit_set", args)["status"] == "failed"
    assert not b.list_conflicts() and b.get_set("r")["reps"] == 11
    a.edit_set("r", {"reps": 11}, base_revision=2)
    assert send(a, "edit_set", args)["status"] == "conflicted"
    assert a.list_conflicts()[0]["proposed"]["reps"] == 9


def test_an_independent_append_can_still_be_followed_by_a_valid_edit(copies):
    a, b = copies
    args = dict(set_id="r", base_revision=1, changes={"reps": 10}, expected_basis=cached(a))
    b.add_set("x", {"reps": 11}, set_id="another")
    receipt = send(b, "edit_set", args)
    assert receipt["status"] == "applied"
    assert receipt["result"]["offline_basis"] == cached(b)["record"]
    assert b.get_set("another")["reps"] == 11


def test_pinned_template_keeps_its_own_immutable_version(copies):
    a, _ = copies
    template = a.create_template("A", [{"exercise_id": BENCH}])
    cached_template = browser_bootstrap(a.repo)["templates"][0]
    a.update_template(template["id"], "B", [{"exercise_id": BENCH}], base_revision=1)
    args = dict(template_id=template["id"], template_version=1, session_id="new",
                expected_basis={"template": cached_template["offline_basis"]})
    result = send(a, "start_session", args)
    assert result["status"] == "applied"
    assert a.get_session("new")["name"] == "A"
