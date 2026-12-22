"""Confirm actual child revisions, independently of the parent counter."""
import json
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.workbench import execute_command
from tests.muscle_judgment_fixture import training_clock

PRESS = "psa.ex.smith_incline_press"
START = "2026-11-29T18:00:00+08:00"
END = "2026-11-29T18:30:00+08:00"


@pytest.fixture
def observed(tmp_path):
    path = tmp_path / "observed.db"
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        svc.start_session(session_id="2", started_at=START)
        svc.start_session(session_id="other", started_at=START)
        svc.add_exercise("2", PRESS, {}, session_exercise_id="bench")
        svc.add_set("bench", {"notes": "保留"}, set_id="x")
        return path, svc.get_session("2")["child_digest"]


def test_child_scope_addresses_string_uuid_before_legacy_row(observed):
    path, seen = observed
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        assert svc.child_digest("2") == seen == svc.child_digest(1)
        assert svc.child_digest(2) == svc.get_session("other")["child_digest"] != seen


@pytest.mark.parametrize("operation", ["end_session", "delete_session", "update_session"])
@pytest.mark.parametrize("change", ["edit", "append", "delete-undo"])
def test_unseen_child_expires_close_abort_and_delete_without_changing_parent(observed, operation, change):
    path, seen = observed
    with closing(Repository(path)) as repo:
        peer = TrainingService(repo)
        if change == "append":
            peer.add_set("bench", set_id="extra")
        elif change == "edit":
            peer.edit_set("x", {"reps": 11}, base_revision=1)
        else:
            deleted = peer.delete_set("x", base_revision=1)
            peer.undo_event(deleted["event_id"], base_revision=2)
        current = peer.get_session("2")
        assert current["revision"] == 1 and current["child_digest"] != seen
        history = peer.audit_events()

    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        args = dict(session_id="2", base_revision=1, expected_children=seen)
        with pytest.raises(TrainingError, match="变化"):
            if operation == "update_session":
                execute_command(svc, "stale", operation, {**args, "changes": {"session_status": "aborted"}}, {})
            else:
                getattr(svc, operation)(event_id="stale", **args)
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        assert svc.get_session("2") == current and svc.audit_events() == history
        assert not repo.one("SELECT 1 FROM training_effect WHERE event_id='stale'")


@pytest.mark.parametrize("observed_scope", [True, False])
def test_finish_replay_reuses_only_original_defaults(observed, observed_scope):
    path, seen = observed
    options = dict(base_revision=1, event_id="finish", ended_at=END)
    if observed_scope:
        options["expected_children"] = seen
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        saved = svc.end_session("2", **options)
        assert saved["session_status"] == "completed"
        svc.edit_set("x", {"notes": "更正"}, base_revision=1)
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        again = svc.end_session("2", **options)
        assert again.pop("replayed") and again == saved
        with pytest.raises(TrainingError, match="event_id"):
            svc.end_session("2", **{**options, "expected_children": svc.get_session("2")["child_digest"]})
        assert svc.get_set("x")["notes"] == "更正"
        stored = json.loads(repo.one("SELECT payload_json FROM training_event WHERE event_id='finish'")[0])
        assert ("expected_children" in stored) == observed_scope
        assert tuple(repo.one("SELECT identity,revision FROM training_effect WHERE event_id='finish'")) == ("2", 2)


def test_deleted_parent_blocks_condition_edits_and_child_effects(observed):
    path, seen = observed
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        svc.delete_session("2", base_revision=1, expected_children=seen)
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        with pytest.raises(TrainingError, match="删除"):
            svc.update_condition("bench", {"rom_protocol": "full"}, base_revision=1, event_id="late")
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        assert svc.get_set("x")["revision"] == 1 and svc.get_session("2")["deleted_at"]
        assert not repo.one("SELECT 1 FROM training_event WHERE event_id='late'")


def test_replacement_preserves_user_note_and_independent_reason(observed):
    path, _ = observed
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        svc.update_session("2", {"session_status": "paused"}, base_revision=1)
        svc.update_session("2", {"session_status": "in_progress"}, base_revision=2)
        replacement = svc.replace_exercise("bench", PRESS, {"rom_protocol": "full"}, reason="换器械",
                                           base_revision=1, event_id="replace")
        svc.reorder_exercises("2", [replacement["id"], "bench"], base_revision=3)
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        row = svc.get_set("x")
        assert (row["completion_state"], row["notes"]) == ("skipped", "保留")
        first, second = svc.get_session("2")["exercises"]
        assert first["id"] == replacement["id"] == second["replaced_by_instance_id"]
        assert second["replacement_reason"] == "换器械"


def test_month_change_does_not_rebind_template_equipment_or_history(tmp_path):
    path = tmp_path / "conditions.db"

    def plan(machine):
        return [dict(exercise_id=PRESS, condition=dict(equipment_instance_id=machine,
            load_basis="plates_per_side_kg", load_basis_confirmed=True, symmetric_loading=True,
            side="both", settings={"bench": 30}, settings_confirmed=True, rom_protocol="full",
            repetition_semantics="simultaneous"), targets={"sets": [{"reps_min": 8}]})]

    with closing(Repository(path)) as repo, training_clock(END):
        svc = TrainingService(repo)
        for name in ("old", "new"):
            svc.create_equipment(name, "smith", equipment_id=name)
        svc.create_template("合成", plan("old"), template_id="T")
        early = svc.start_session(template_id="T", template_version=1, started_at=START, session_id="A")
        uid = early["sets"][0]["set_uuid"]
        svc.edit_set(uid, {"reps": 8, "load_value": "30.50", "load_unit": "kg", "rir": 0,
                           "completion_state": "completed", "ended_at": END}, base_revision=1)
        svc.end_session("A", ended_at=END)
    with closing(Repository(path)) as repo, training_clock("2026-12-07T18:10:00+08:00"):
        svc = TrainingService(repo)
        svc.update_template("T", "更新", plan("new"), base_revision=1)
        same = svc.start_session(template_id="T", template_version=1, session_id="B")
        other = svc.start_session(template_id="T", template_version=2, session_id="C")
        item, different = same["exercises"][0], other["exercises"][0]
        assert item["condition_key"] == early["exercises"][0]["condition_key"] != different["condition_key"]
        assert svc.last_values(item["id"])["source_set_id"] == uid
        assert svc.last_values(different["id"])["status"] == "insufficient"
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        original = svc.get_session("A")
        row = original["sets"][0]
        assert original["plan_snapshot"]["version"] == original["template_version"] == 1
        assert (row["condition"]["equipment_instance_id"], row["load_value"], row["rir"]) == ("old", "30.50", 0)
        assert (row["planned"]["reps_min"], row["reps"]) == (8, 8)
        assert repo.one("SELECT count(DISTINCT condition_version_id) FROM training_effect WHERE identity=?", (uid,))[0] == 1


@pytest.mark.parametrize("operation", ["end_session", "delete_session"])
def test_child_check_runs_under_write_lock_after_preflight(observed, operation, monkeypatch):
    path, seen = observed
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        mutate = svc._mutate

        def intervene(*args, **kwargs):
            with closing(Repository(path)) as peer:
                TrainingService(peer).update_set_target("x", {"reps_min": 9}, base_revision=1)
            return mutate(*args, **kwargs)

        monkeypatch.setattr(svc, "_mutate", intervene)
        with pytest.raises(TrainingError, match="变化"):
            getattr(svc, operation)("2", base_revision=1, expected_children=seen, event_id="stale")
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        assert svc.get_session("2")["revision"] == 1 and svc.get_set("x")["planned"]["reps_min"] == 9
        assert not repo.one("SELECT 1 FROM training_event WHERE event_id='stale'")


def test_retry_replacement_uses_original_catalog_definition(observed):
    path, _ = observed
    options = dict(reason="器械调整", base_revision=1, event_id="switch")
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        svc.create_exercise("自选卧推", "repetitions", "barbell", "external_total_kg", exercise_id="mine")
        replaced = svc.replace_exercise("bench", "mine", {}, **options)
        svc.update_exercise("mine", {"equipment_type": "smith"}, base_revision=1)
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        assert svc.get_exercise("mine")["definition_version"] == 2
        replay = svc.replace_exercise("bench", "mine", {}, **options)
        assert replay.pop("replayed") and replay == replaced
        assert svc.get_session_exercise(replaced["id"])["definition_version"] == 1
        with pytest.raises(TrainingError, match="event_id"):
            svc.replace_exercise("bench", "mine", {"rom_protocol": "full"}, **options)
