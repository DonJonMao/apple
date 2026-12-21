"""Mandatory sequences 2 and 4 with two encodings and three independent stores."""

from contextlib import ExitStack, closing
from datetime import datetime, timezone

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.exchange import export_training, import_training, preview_import
from healthzip.training.offline_basis import decision_state

PRESS = "psa.ex.smith_incline_press"
CONDITION = {
    "load_basis_confirmed": True, "equipment_instance_id": "machine", "side": "bilateral",
    "rom_protocol": "full", "repetition_semantics": "full_repetitions", "settings": {"rack": 3},
    "settings_confirmed": True,
}
TOTAL = {**CONDITION, "load_basis": "external_total_kg"}
SIDE = {**CONDITION, "load_basis": "plates_per_side_kg"}
ACTUAL = {"completion_state": "completed", "load_value": "60.00", "load_unit": "kg", "reps": 8}
LEFT = "2026-11-30T23:50:00+08:00"
OLD = "2026-11-30T23:55:00+08:00"
RIGHT = "2026-12-01T00:00:00+08:00"
NEW = "2026-12-01T00:05:00+08:00"
LAST = "2026-12-01T00:10:00+08:00"
CUTOFF = "2099-01-01T00:00:00Z"


@pytest.fixture(params=["json", "csv"])
def stores(tmp_path, request):
    with ExitStack() as stack:
        source, second, third = [
            TrainingService(stack.enter_context(closing(Repository(tmp_path / (label + ".db")))))
            for label in "abc"
        ]
        source.create_equipment("合成", "smith", equipment_id="machine")
        source.start_session("合成", started_at=LEFT, session_id="a")
        source.add_exercise("a", PRESS, TOTAL, session_exercise_id="total")
        source.add_set("total", {**ACTUAL, "ended_at": OLD}, set_id="first")

        def send(svc, label, reverse=False):
            ext = request.param
            if reverse:
                ext = "json" if ext == "csv" else "csv"
            return export_training(svc.repo, tmp_path / f"{label}.{ext}", session_ids=["a"])

        yield source, second, third, send


def facts(svc, **options):
    rows = svc.history_as_of(cutoff_time=options.pop("cutoff_time", CUTOFF), **options)
    result = {row["set_uuid"]: row["reps"] for row in rows}
    assert len(rows) == len(result)
    return result


def test_cross_month_restoration_preserves_two_conventions(stores):
    a, b, c, send = stores
    a.delete_set("first", event_id="delete", base_revision=1)
    assert facts(a) == {}
    a.add_exercise("a", PRESS, SIDE, session_exercise_id="side")
    a.add_set("side", {**ACTUAL, "load_value": "20", "reps": 9, "ended_at": LAST}, set_id="second")
    assert facts(a) == {"second": 9}
    before = datetime.now(timezone.utc).isoformat()
    a.undo_event("delete", base_revision=2)
    assert facts(a) == {"first": 8, "second": 9}
    restored = datetime.now(timezone.utc).isoformat()
    a.edit_set("first", {"ended_at": NEW}, base_revision=3)
    a.update_session("a", {"started_at": RIGHT}, base_revision=1)
    a.end_session("a", ended_at=LAST)
    assert facts(a, cutoff_time=before) == {"second": 9}
    assert facts(a, cutoff_time=restored, window_start=LEFT, window_end=RIGHT) == {"first": 8}
    for i, (src, dst) in enumerate(((a, b), (b, c))):
        path = send(src, str(i), reverse=bool(i))
        plan = preview_import(path, repo=dst.repo)
        assert set(plan["load_bases"]) == {"external_total_kg", "plates_per_side_kg"}
        result = import_training(dst.repo, path, preview=plan)
        assert result["new"] == 2 and not result["invalid"], result
        assert import_training(dst.repo, path)["duplicate"] == 2
    echoed = import_training(a.repo, send(c, "echo"))
    assert echoed["duplicate"] == 2 and not echoed["conflicted"] and not echoed["invalid"], echoed
    assert not a.list_conflicts()
    for svc in a, b, c:
        assert facts(svc, window_start=LEFT, window_end=RIGHT) == {}
        assert facts(svc, window_start=RIGHT, window_end=CUTOFF) == {"first": 8, "second": 9}
        assert svc.get_session("a")["session_date"] == "2026-12-01"
        svc.start_session("练前", session_id="next")
        for key, parent, condition, load, expected_reps, when in (
            ("first", "total", TOTAL, "60.00", 8, NEW),
            ("second", "side", SIDE, "20", 9, LAST),
        ):
            row = svc.get_set(key)
            assert (row["session_exercise_id"], row["load_value"], row["ended_at"]) == (parent, load, when)
            assert row["load_basis"] == row["condition"]["load_basis"] == condition["load_basis"]
            move = svc.add_exercise("next", PRESS, condition)
            draft = svc.last_values(move["id"])
            assert draft["source_set_id"] == key and draft["source_event_time"] == when
            assert draft["suggested_actual"] == {
                "load_unit": "kg", "reps": expected_reps, "load_value": load, "completion_state": "draft",
            }

    # Returning an unchanged snapshot cannot grant the relay permission
    # to overwrite a native set on a subsequent, different file.
    c.edit_set("first", {"reps": 15}, base_revision=1)
    changed = import_training(a.repo, send(c, "changed", reverse=True))
    assert changed["conflicted"] == 1 and not changed["updated"]
    assert a.get_set("first")["reps"] == 8


def test_restored_session_plus_new_set_replays_and_stale_sibling_review(stores):
    a, b, c, send = stores
    a.add_set("total", {**ACTUAL, "reps": 6, "ended_at": NEW}, set_id="sibling")
    start = send(a, "start")
    for service in b, c:
        assert import_training(service.repo, start)["new"] == 2
    a.delete_session("a", base_revision=1, expected_children=a.get_session("a")["child_digest"],
                     event_id="remove")
    tombstone = send(a, "tombstone")
    assert import_training(b.repo, tombstone)["sessions_deleted"] == 1
    assert facts(b) == {}
    a.undo_event("remove", base_revision=2)
    a.add_set("total", {**ACTUAL, "reps": 4, "ended_at": LAST}, set_id="third")
    restored = send(a, "restored", reverse=True)
    receipt = import_training(b.repo, restored)
    assert receipt["sessions_restored"] == receipt["new"] == 1
    assert import_training(b.repo, restored)["duplicate"] == 3
    assert not import_training(b.repo, tombstone)["sessions_deleted"]
    assert facts(b) == {"first": 8, "sibling": 6, "third": 4}
    assert not b.list_conflicts()

    c.edit_set("first", {"reps": 10}, base_revision=1)
    pending = import_training(c.repo, restored)
    assert not pending["new"] and pending["conflicted"], pending
    conflict, = c.list_conflicts()
    key = conflict["id"]
    old = decision_state(c, key)
    assert set(old["affected_children"]) == {"first", "sibling"}
    assert not import_training(c.repo, tombstone)["sessions_deleted"]
    c.edit_set("sibling", {"reps": 7}, base_revision=1)
    assert facts(c) == {"first": 10, "sibling": 7}
    for choice in ("apply_proposed", "keep_current"):
        with pytest.raises(TrainingError):
            c.resolve_conflict(key, choice=choice, expected_revision=old["authoritative"]["revision"],
                               decision_basis=old["decision_basis"])
        assert not decision_state(c, key)["resolved"] and facts(c) == {"first": 10, "sibling": 7}
    fresh = decision_state(c, key)
    assert fresh["decision_basis"] != old["decision_basis"]
    c.resolve_conflict(key, choice="keep_current", expected_revision=fresh["authoritative"]["revision"],
                       decision_basis=fresh["decision_basis"])
    assert not import_training(c.repo, restored)["conflicted"]
    assert facts(c) == {"first": 10, "sibling": 7} and not c.list_conflicts()


@pytest.mark.parametrize("exclude", [None, "mine", "other"])
@pytest.mark.parametrize("direct", [True, False])
def test_parallel_second_sets_require_independent_confirmation(stores, exclude, direct):
    a, b, c, send = stores
    a.conn.backup(b.conn)
    a.add_set("total", {**ACTUAL, "reps": 9, "ended_at": NEW}, set_id="mine")
    b.add_set("total", {**ACTUAL, "reps": 5, "ended_at": NEW}, set_id="other")
    dst = a if direct else c
    if not direct:
        assert import_training(dst.repo, send(a, "a"))["new"] == 2
    path = send(b, "b")
    assert preview_import(path, repo=dst.repo)["plan"][0]["parallel_sets"] == [
        {"session_exercise_id": "total", "set_number": 2, "set_uuids": ["mine", "other"]}
    ]
    result = import_training(dst.repo, path)
    assert result["new"] == 1 and result["conflicted"] == 2, result
    assert not import_training(dst.repo, send(b, "retry", reverse=True))["new"]

    def confirmed():
        return {row["set_uuid"]: row["reps"] for row in dst.history_as_of(cutoff_time=CUTOFF)
                if not row["conflicted"]}

    assert facts(dst) == {"first": 8, "mine": 9, "other": 5}
    assert confirmed() == {"first": 8}
    records = {c["entity_id"]: c["id"] for c in dst.list_conflicts()}
    assert set(records) == {"mine", "other"}
    expected = {"first": 8}
    for uid, reps in [("mine", 9), ("other", 5)]:
        view = decision_state(dst, records[uid])
        assert view["allowed_decisions"] == ["keep_current", "exclude_set"]
        assert {row["set_uuid"] for row in view["related_changes"]} == {"mine", "other"}
        result = dst.resolve_conflict(records[uid], choice="exclude_set" if uid == exclude else "keep_current",
                                      decision_basis=view["decision_basis"])
        if uid != exclude:
            expected[uid] = reps
        else:
            assert result["undo_target"] and dst.get_set(uid)["deleted_at"]
        assert confirmed() == expected
    assert not dst.list_conflicts()
    assert not import_training(dst.repo, path)["new"]
    assert confirmed() == expected and not dst.list_conflicts()


def test_last_snapshot_without_intermediate_session_delete_replays_once(stores):
    a, b, c, send = stores
    start = send(a, "start")
    for target in (b, c):
        assert import_training(target.repo, start)["new"] == 1
    removed = a.delete_session("a", base_revision=1, expected_children=a.get_session("a")["child_digest"])
    deleted = send(a, "deleted", reverse=True)
    assert import_training(c.repo, deleted)["sessions_deleted"] == 1
    a.undo_event(removed["event_id"], base_revision=2)
    a.add_set("total", {**ACTUAL, "reps": 7, "ended_at": NEW}, set_id="added")
    final = send(a, "final")
    for target in (b, c):
        receipt = import_training(target.repo, final)
        assert receipt["new"] == 1 and not receipt["conflicted"] and not receipt["invalid"]
        assert not import_training(target.repo, deleted)["sessions_deleted"]
        assert facts(target) == {"first": 8, "added": 7} and not target.list_conflicts()
