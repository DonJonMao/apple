"""Independent special-group copy expectations through real service events."""
from contextlib import closing
from uuid import uuid4

import pytest

from healthzip.db.repository import Repository
from healthzip.training.semantics import TrainingError
from healthzip.training.service import TrainingService
from healthzip.ui.training_bridge import handle_command


def special_session(service):
    source = service.start_session("特殊组 · 胸 A", started_at="2026-11-24T09:00:00+08:00")
    press = service.add_exercise(source["id"], "psa.ex.smith_incline_press", {})
    fly = service.add_exercise(source["id"], "psa.ex.cable_chest_fly", {})
    root = service.add_set(press["id"], {"completion_state": "completed", "load_value": 30,
        "load_unit": "kg", "reps": 10, "rir": 0,
        "ended_at": "2026-11-24T09:10:00+08:00",
        "relation_kind": "superset", "relation_group_id": "source-super-a"})
    child = service.add_set(press["id"], {"completion_state": "completed", "load_value": 25,
        "load_unit": "kg", "reps": 9, "rir": 2, "relation_kind": "drop",
        "ended_at": "2026-11-24T09:11:00+08:00",
        "relation_group_id": "source-drop-a", "parent_set_uuid": root["set_uuid"]})
    service.add_set(press["id"], {"completion_state": "completed", "load_value": 20,
        "load_unit": "kg", "reps": 8, "rir": 4, "rir_qualifier": "at_least",
        "ended_at": "2026-11-24T09:12:00+08:00",
        "relation_kind": "drop", "relation_group_id": "source-drop-a",
        "parent_set_uuid": child["set_uuid"]})
    service.add_set(fly["id"], {"completion_state": "completed", "load_value": 15,
        "load_unit": "kg", "reps": 12, "relation_kind": "superset",
        "ended_at": "2026-11-24T09:13:00+08:00",
        "relation_group_id": "source-super-a", "parent_set_uuid": root["set_uuid"]})
    service.end_session(source["id"], ended_at="2026-11-24T10:00:00+08:00")
    return service.get_session(source["id"])


def check_relations(source, copied):
    source_rows = [r for i in source["exercises"] if not i.get("replaced_by_instance_id")
                   for r in i["sets"] if not r.get("deleted_at")]
    rows = copied["sets"]
    mapping = {r["source_set_uuid"]: r["set_uuid"] for r in copied["plan_snapshot"]["copy_source"]["sets"]}
    actual = {r["set_uuid"]: r for r in rows}
    groups = {}
    for old in source_rows:
        new = actual[mapping[old["set_uuid"]]]
        assert new["relation_kind"] == old["relation_kind"]
        assert new["parent_set_uuid"] == mapping.get(old["parent_set_uuid"])
        if old["relation_group_id"]:
            assert new["relation_group_id"] and new["relation_group_id"] != old["relation_group_id"]
            groups.setdefault(old["relation_group_id"], set()).add(new["relation_group_id"])
        assert new["completion_state"] == "draft" and new["weight_kg"] is None
        assert new["rir"] is None and new["rir_qualifier"] is None
    assert all(len(ids) == 1 for ids in groups.values())
    assert len({next(iter(ids)) for ids in groups.values()}) == len(groups)
    assert copied["completed_sets"] == 0


def test_special_groups_new_internal_ids_forward_parent_and_replay(tmp_path):
    with closing(Repository(tmp_path / "synthetic-relations.sqlite3")) as repo:
        service = TrainingService(repo)
        source = special_session(service)
        # Cross-exercise parent appears later in visible exercise ordering.
        source = service.reorder_exercises(source["id"],
            [i["id"] for i in source["exercises"]][::-1], base_revision=source["revision"])
        original = service.get_session(source["id"])
        request = {"id": str(uuid4()), "action": "copy_session", "payload": {"source_session_id": source["id"]}}
        copied = handle_command(repo, request, {})
        assert copied["status"] == "saved", copied
        check_relations(original, copied["data"])
        assert handle_command(repo, request, {})["data"] == copied["data"]
        assert service.get_session(source["id"]) == original


@pytest.mark.parametrize("parent_change", ["deleted", "replaced"])
def test_legal_missing_parent_keeps_only_visible_arrangements(tmp_path, parent_change):
    with closing(Repository(tmp_path / (parent_change + ".sqlite3"))) as repo:
        service = TrainingService(repo)
        source = special_session(service)
        root = source["exercises"][0]["sets"][0]
        if parent_change == "deleted":
            service.delete_set(root["set_uuid"], base_revision=root["revision"])
        else:
            session = service._session(source["id"])
            service.update_session(source["id"], {"session_status": "in_progress", "ended_at": None}, base_revision=session["revision"])
            original = service.get_session_exercise(root["session_exercise_id"])
            service.replace_exercise(original["id"], "psa.ex.barbell_bench_press", {},
                reason="合成器械替换", base_revision=original["revision"])
        original = service.get_session(source["id"])
        copied = service.copy_session(source["id"], allow_active=True)
        check_relations(original, copied)
        new_ids = {r["set_uuid"] for r in copied["sets"]}
        assert all(not r["parent_set_uuid"] or r["parent_set_uuid"] in new_ids for r in copied["sets"])
        assert copied["plan_snapshot"]["copy_source"]["relation_adjustments"]
        assert service.get_session(source["id"]) == original


def test_relation_mapping_is_atomic_and_safe_after_failed_retry(tmp_path, monkeypatch):
    with closing(Repository(tmp_path / "atomic-relations.sqlite3")) as repo:
        service = TrainingService(repo)
        source = special_session(service)
        original_insert = TrainingService._insert_set
        request = {"id": str(uuid4()), "action": "copy_session", "payload": {"source_session_id": source["id"]}}
        counter = 0
        def failing(self, *args, **kwargs):
            nonlocal counter
            counter += 1
            if counter == 3:
                raise TrainingError("合成半途失败")
            return original_insert(self, *args, **kwargs)
        with monkeypatch.context() as m:
            m.setattr(TrainingService, "_insert_set", failing)
            assert handle_command(repo, request, {})["status"] == "error"
        assert len(service.list_sessions()) == 1
        result = handle_command(repo, request, {})
        assert result["status"] == "saved"
        check_relations(source, result["data"])
        assert handle_command(repo, request, {})["replayed"]


def test_distinct_copy_commands_never_share_relation_or_exercise_identities(tmp_path):
    with closing(Repository(tmp_path / "distinct-copies.sqlite3")) as repo:
        service = TrainingService(repo)
        source = special_session(service)
        first = service.copy_session(source["id"])
        second = service.copy_session(source["id"], allow_active=True)
        check_relations(source, first)
        check_relations(source, second)
        assert not {r["relation_group_id"] for r in first["sets"]} & {
            r["relation_group_id"] for r in second["sets"]}
        assert not {r["set_uuid"] for r in first["sets"]} & {
            r["set_uuid"] for r in second["sets"]}
        assert not {i["id"] for i in first["exercises"]} & {
            i["id"] for i in second["exercises"]}


def test_planned_arrangements_are_remapped_without_making_effort_actual(tmp_path):
    with closing(Repository(tmp_path / "planned-arrangements.sqlite3")) as repo:
        service = TrainingService(repo)
        source = service.start_session("只有计划的特殊组")
        parent_id = str(uuid4())
        parent = service.add_exercise(source["id"], "psa.ex.smith_incline_press", {},
            {"sets": [{"relation_kind": "superset", "relation_group_id": "plan-super"}]},
            populate_sets=False)
        service.add_set(parent["id"], {}, {"relation_kind": "superset",
            "relation_group_id": "plan-super", "rir": 2}, set_id=parent_id)
        target = {"relation_kind": "superset", "relation_group_id": "plan-super",
            "parent_set_uuid": parent_id, "rir": 4}
        service.add_exercise(source["id"], "psa.ex.cable_chest_fly", {}, {"sets": [target]})
        original = service.get_session(source["id"])
        assert all(r["relation_kind"] is None for r in original["sets"])
        copied = service.copy_session(source["id"], allow_active=True)
        first, second = [i["sets"][0] for i in copied["exercises"]]
        assert first["relation_kind"] == second["relation_kind"] == "superset"
        assert first["relation_group_id"] == second["relation_group_id"] != "plan-super"
        assert second["parent_set_uuid"] == first["set_uuid"] != parent_id
        assert second["planned"]["parent_set_uuid"] == first["set_uuid"]
        assert copied["exercises"][1]["planned"]["sets"][0]["parent_set_uuid"] == first["set_uuid"]
        assert [r["planned"]["rir"] for r in (first, second)] == [2, 4]
        assert all(r["rir"] is None and r["completion_state"] == "draft" for r in copied["sets"])
        assert service.get_session(source["id"]) == original
