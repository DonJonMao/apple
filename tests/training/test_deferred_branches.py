"""Independent client order and predecessor side effects, including restart and retry."""
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.offline import apply_event_batch
from healthzip.training.offline_basis import decision_state, observe_deferred, session_with_basis
from healthzip.training.positions import work_positions


def at(minute):
    return f"2026-01-01T10:{minute:02}:00+08:00"


def actual(reps, start):
    return dict(completion_state="completed", reps=reps, load_value=60, load_unit="kg",
                started_at=at(start), ended_at=at(start + 1))


@pytest.fixture
def service(tmp_path):
    with closing(Repository(tmp_path / "synthetic.db")) as repo:
        svc = TrainingService(repo)
        svc.start_session("Chest", session_id="s", started_at=at(0))
        svc.add_exercise("s", "psa.ex.smith_incline_press",
                         {"load_basis": "external_total_kg", "load_basis_confirmed": True},
                         session_exercise_id="x")
        svc.add_set("x", actual(7, 1), set_id="r")
        yield svc


def packet(identity, basis, **values):
    return {"operation": "add_set", "event_id": "add-" + identity,
            "arguments": dict(session_exercise_id="x", set_id=identity, expected_exercise_revision=1,
                              expected_basis=basis, actual=values)}


def send(svc, device, request):
    return apply_event_batch(svc.repo, [request], device_id=device)["results"][0]


def upload(svc, order):
    basis = observe_deferred(svc, "add_set", {"session_exercise_id": "x"})
    assert basis["append"] == ["r", 1]
    for device in order:
        event = packet(device, basis, **actual(10 if device == "A" else 8, 4))
        assert send(svc, device, event)["status"] == "applied"
        assert send(svc, device, event)["result"]["replayed"]
    return {c["entity_id"]: c["id"] for c in svc.list_conflicts()}


@pytest.mark.parametrize("order", ["AB", "BA", "ABC", "CBA"])
def test_unordered_appends_require_an_explicit_order(service, order):
    s = service
    ids = upload(s, order)
    assert set(ids) == set(order) and len(s.list_conflicts()) == len(order)
    assert work_positions(s.get_session("s")["sets"]) == {"r": 1}
    with pytest.raises(TrainingError):
        s.end_session("s", base_revision=1, ended_at=at(9))
    stale = decision_state(s, ids["B"])["decision_basis"]
    with pytest.raises(TrainingError):
        s.resolve_conflict(ids["A"], choice="keep_current")
    for uid in sorted(order):
        preview = decision_state(s, ids[uid])
        if uid != "A":
            assert "keep_current" not in preview["allowed_decisions"]
            with pytest.raises(TrainingError):
                s.resolve_conflict(ids[uid], choice="place_last", decision_basis=stale)
        s.resolve_conflict(ids[uid], choice="keep_current" if uid == "A" else "place_last",
                           decision_basis=preview["decision_basis"])
    s.end_session("s", base_revision=1, ended_at=at(9))
    assert not s.list_conflicts()
    assert work_positions(s.get_session("s")["sets"]) == {k: i + 1 for i, k in enumerate("r" + "".join(sorted(order)))}


def test_choose_order_in_desktop_review(service):
    from streamlit.testing.v1 import AppTest

    ids = upload(service, "BA")
    app = AppTest.from_string(f"""
from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.ui.training_page import _conflicts
from contextlib import closing
with closing(Repository({str(service.repo.path)!r})) as db:
    _conflicts(TrainingService(db))
""", default_timeout=30).run()
    for uid, choice in (("B", "place_last"), ("A", "keep_current")):
        key = f"{ids[uid]}_{service.get_set(uid)['revision']}"
        app.selectbox(key="conflict_choice_" + key).select(choice).run()
        app.button(key="conflict_resolve_" + key).click().run()
        assert not app.exception
    assert not service.list_conflicts()
    assert [(r["set_uuid"], r["set_number"]) for r in service.get_session("s")["sets"]] == [
        ("r", 1), ("A", 2), ("B", 3)]


@pytest.mark.parametrize("external", [False, True])
def test_superseded_edit_still_owns_neighbour_rest_but_not_external_edit(service, external):
    s = service
    s.add_set("x", actual(8, 4), set_id="b")
    assert s.get_set("b")["rest_actual_s"] == 120
    for i, changes in enumerate([{"ended_at": at(3)}, {"notes": "later"}], start=1):
        s.queue_event("edit_set", dict(set_id="r", changes=changes, base_revision=i), event_id=f"edit{i}")
    s.queue_event("end_session", dict(session_id="s", base_revision=1, ended_at=at(9)), event_id="end")
    s.queue_event("update_session", dict(session_id="s", base_revision=2, changes={"notes": "ok"}), event_id="note")
    if external:
        s.edit_set("b", {"reps": 10}, base_revision=1)
    with closing(Repository(s.repo.path)) as repo:
        service = TrainingService(repo)
        service.replay_outbox()
        service.replay_outbox()
        assert s.get_set("b")["rest_actual_s"] == 60
        if external:
            assert s.get_session("s")["session_status"] == "in_progress"
            assert s.get_set("b")["reps"] == 10 and s.list_outbox()[3]["attempts"] == 0
        else:
            assert s.get_session("s")["session_status"] == "completed"
            assert s.get_session("s")["notes"] == "ok"


@pytest.mark.parametrize("external", [False, True])
def test_phone_finish_after_delete_requires_exact_child_revision(service, external):
    s = service
    s.add_set("x", actual(8, 4), set_id="b")
    before = session_with_basis(s, s.get_session("s"))
    inventory = {"x:x": before["exercises"][0]["offline_basis"], "r:r": {"after": "delete"},
                 "r:b": before["sets"][1]["offline_basis"]}
    args = dict(set_id="r", base_revision=1)
    args["expected_basis"] = observe_deferred(s, "delete_set", args)
    delete = dict(operation="delete_set", event_id="delete", arguments=args)
    close = dict(operation="end_session", event_id="end", previous_event_id="delete",
                 arguments=dict(session_id="s", base_revision=1, ended_at=at(9),
                                expected_basis={"session": before["offline_basis"], "inventory": inventory}))
    assert send(s, "phone", delete)["status"] == "applied"
    if external:
        s.edit_set("b", {"notes": "desktop"}, base_revision=2)
    for _ in range(2):
        assert send(s, "phone", close)["status"] == ("failed" if external else "applied")
    assert s.get_session("s")["session_status"] == ("in_progress" if external else "completed")


def test_old_queue_with_known_predecessor_or_ambiguous_append(service):
    s = service
    s.add_exercise("s", "psa.ex.smith_incline_press", {}, session_exercise_id="new")
    old = observe_deferred(s, "add_set", {"session_exercise_id": "new"})
    del old["append"]
    for index, uid in enumerate("ABC"):
        request = packet(uid, old, reps=8, completion_state="completed")
        request["arguments"]["session_exercise_id"] = "new"
        if index:
            request["previous_event_id"] = f"add-{chr(ord(uid) - 1)}"
        assert send(s, "old", request)["status"] == "applied"
        assert send(s, "old", request)["result"]["replayed"]
        assert s.get_set(uid)["set_number"] == index + 1
        assert not s.list_conflicts()
    unknown = packet("D", old, reps=8, completion_state="completed")
    unknown["arguments"]["session_exercise_id"] = "new"
    assert send(s, "other", unknown)["status"] == "applied"
    assert send(s, "other", unknown)["result"]["replayed"]
    assert {c["entity_id"] for c in s.list_conflicts()} == {"C", "D"}
    assert len(s.get_session_exercise("new")["sets"]) == 4


@pytest.mark.parametrize("choice", ["place_last", "exclude_set"])
def test_undo_reopens_occupied_slot(service, choice):
    s = service
    ids = upload(s, "AB")
    for uid, action in [("A", "keep_current"), ("B", choice)]:
        result = s.resolve_conflict(ids[uid], choice=action, decision_basis=decision_state(s, ids[uid])["decision_basis"])
    assert not s.list_conflicts()
    s.undo_event(result["undo_target"], base_revision=s.get_set("B")["revision"])
    assert {c["entity_id"] for c in s.list_conflicts()} == {"A", "B"}
    assert work_positions(s.get_session("s")["sets"]) == {"r": 1}


def test_new_queue_uses_durable_predecessor_even_for_generated_ids(service):
    s = service
    for i in range(2):
        args = dict(session_exercise_id="x", expected_exercise_revision=1, actual=actual(10 - i, 4 + 2 * i))
        s.queue_event("add_set", args, event_id=f"add{i}")
    s.queue_event("end_session", dict(session_id="s", base_revision=1, ended_at=at(9)), event_id="end")
    outcomes = s.replay_outbox()
    assert [r["status"] for r in outcomes] == ["applied"] * 3, outcomes
    assert not s.list_conflicts()
    assert [(r["reps"], r["set_number"]) for r in s.get_session("s")["sets"]] == [(7, 1), (10, 2), (9, 3)]


def test_unrelated_pending_edits_do_not_release_the_occupied_slot(service):
    s = service
    ids = upload(s, "AB")
    rev = s.get_set("A")["revision"]
    assert s.edit_set("A", {"notes": "one"}, base_revision=rev)["status"] == "saved"
    assert s.edit_set("A", {"notes": "two"}, base_revision=rev)["status"] == "conflicted"
    s.resolve_conflict(ids["A"], choice="keep_current", decision_basis=decision_state(s, ids["A"])["decision_basis"])
    assert len(s.list_conflicts()) == 2
    assert "keep_current" not in decision_state(s, ids["B"])["allowed_decisions"]


@pytest.mark.parametrize("operation", ["add", "copy"])
@pytest.mark.parametrize("order", ["desktop-first", "phone-first"])
def test_same_displayed_slot_is_disputed_across_desktop_and_phone(service, operation, order):
    from healthzip.ui.training_bridge import _session, handle_command

    svc = service
    move = _session(svc, "s")["exercises"][0]
    payload = dict(instance_id="x", base_revision=move["revision"], append_anchor=move["append_anchor"])
    if operation == "copy":
        payload.update(copy_from_set_id="r", source_revision=1)
    command = dict(id="draft", action="add_set", payload=payload)
    phone = packet("phone", observe_deferred(svc, "add_set", {"session_exercise_id": "x"}), **actual(9, 4))
    assert move["append_anchor"] == phone["arguments"]["expected_basis"]["append"] == ["r", 1]
    if order == "phone-first":
        assert send(svc, "phone", phone)["status"] == "applied"
    result = handle_command(svc.repo, command, {"session_id": "s"})
    assert result["status"] == "saved"
    uid = result["data"]["set_uuid"]
    if order == "desktop-first":
        assert send(svc, "phone", phone)["status"] == "applied"
    assert handle_command(svc.repo, command, {"session_id": "s"})["replayed"]
    assert send(svc, "phone", phone)["result"]["replayed"]
    assert {c["entity_id"] for c in svc.list_conflicts()} == {"phone", uid}
    assert len(svc.get_session("s")["sets"]) == 3
    assert work_positions(svc.get_session("s")["sets"]) == {"r": 1}
    with pytest.raises(TrainingError):
        svc.end_session("s", ended_at=at(9), base_revision=1)


def test_desktop_fresh_append_after_mobile_preserves_rows(service):
    from healthzip.ui.training_bridge import _session, handle_command

    svc = service
    phone = packet("phone", observe_deferred(svc, "add_set", {"session_exercise_id": "x"}), **actual(9, 4))
    assert send(svc, "phone", phone)["status"] == "applied"
    move = _session(svc, "s")["exercises"][0]
    command = dict(id="next", action="add_set", payload=dict(
        instance_id="x", base_revision=move["revision"], append_anchor=move["append_anchor"]))
    result = handle_command(svc.repo, command, {"session_id": "s"})
    assert result["data"]["set_number"] == 3
    assert not svc.list_conflicts()


@pytest.mark.parametrize("mobile", [False, True])
@pytest.mark.parametrize("intervening", ["none", "manual", "other_device"])
def test_neighbour_rest_revisions_bind_to_their_own_queue(service, mobile, intervening):
    svc = service
    svc.add_set("x", actual(8, 4), set_id="b")
    assert svc.get_set("b")["rest_actual_s"] == 120
    operations = [("delete_set", "delete", dict(set_id="r", base_revision=1)),
                  ("undo_event", "undo", dict(original_event_id="delete", base_revision=2)),
                  ("edit_set", "edit", dict(set_id="b", base_revision=1, changes={"reps": 9}))]
    basis = observe_deferred(svc, "delete_set", operations[0][2])
    edit = observe_deferred(svc, "edit_set", operations[-1][2])
    packets = [dict(operation=op, event_id=eid, arguments=dict(args, expected_basis=observed))
               for (op, eid, args), observed in zip(operations, [basis, {**basis, "record": {"after": "delete"}}, edit])]
    if mobile:
        for request in packets[:2]:
            assert send(svc, "A", request)["status"] == "applied"
    else:
        for op, eid, args in operations[:2]:
            svc.queue_event(op, args, event_id=eid)
        if intervening != "other_device":
            svc.queue_event(operations[-1][0], operations[-1][2], event_id="edit")
        if intervening == "manual":
            svc.edit_set("b", {"notes": "independent"}, base_revision=1)
        svc.replay_outbox()
    if intervening == "manual" and mobile:
        svc.edit_set("b", {"notes": "independent"}, base_revision=3)
    if mobile or intervening == "other_device":
        device = "B" if intervening == "other_device" else "A"
        response = send(svc, device, packets[-1])
        assert response["status"] == ("applied" if intervening == "none" else "conflicted")
        with closing(Repository(svc.repo.path)) as reopened:
            assert send(TrainingService(reopened), device, packets[-1])["result"]["replayed"]
    row = svc.get_set("b")
    assert row["reps"] == (9 if intervening == "none" else 8)
    assert row["rest_actual_s"] == 120
    assert bool(svc.list_conflicts()) == (intervening != "none")
    if intervening == "manual":
        assert row["notes"] == "independent"


def test_retained_predecessor_after_rest_rebase_and_desktop_correction(service):
    svc = service
    svc.add_set("x", actual(8, 4), set_id="b")
    seen = observe_deferred(svc, "edit_set", {"set_id": "b"})
    delete = dict(set_id="r", base_revision=1)
    delete["expected_basis"] = observe_deferred(svc, "delete_set", delete)
    first = dict(set_id="b", base_revision=1, changes={"reps": 9}, expected_basis=seen)
    later = dict(set_id="b", base_revision=2, changes={"reps": 10},
                 expected_basis={**seen, "record": {"after": "first"}})
    queue = [dict(operation="delete_set", event_id="delete", arguments=delete),
             dict(operation="edit_set", event_id="first", arguments=first),
             dict(operation="edit_set", event_id="later", arguments=later, previous_event_id="first")]
    for event in queue[:2]:
        assert send(svc, "phone", event)["status"] == "applied"
    assert svc.get_set("b")["revision"] == 3
    svc.edit_set("b", {"reps": 13}, base_revision=3)
    assert send(svc, "phone", queue[-1])["status"] == "conflicted"
    for request in reversed(queue):
        assert send(svc, "phone", request)["result"]["replayed"]
    conflict, = svc.list_conflicts()
    assert conflict["base_revision"] == 3 and conflict["proposed"]["reps"] == 10
    assert svc.get_set("b")["reps"] == 13
