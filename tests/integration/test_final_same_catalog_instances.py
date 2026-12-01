"""Selected-instance facts stay separate from same-action restriction inputs."""
import json

import pytest

from healthzip.advice import build_advice_context
from healthzip.training.current import current_advice
from healthzip.training.service import TrainingService
from healthzip.ui.training_bridge import build_snapshot
from tests.integration.test_current_training_flow import finish, fixture


def numeric_options(advice):
    return [[{key: option.get(key) for key in ("strategy", "load", "load_unit", "reps", "rir")}
        for option in group["options"]] for group in advice["groups"]]


@pytest.mark.parametrize("other_equipment", [False, True], ids=["same-apparatus", "different-apparatus"])
def test_same_catalog_b_has_its_own_started_records_and_immutable_issued_versions(tmp_path, monkeypatch, other_equipment):
    repo, svc, a, first, _ = fixture(tmp_path, monkeypatch)
    try:
        condition = a["condition"]
        if other_equipment:
            svc.create_equipment("另一台同名器械", "smith", equipment_id="synthetic-second-smith")
            condition = {**condition, "equipment_instance_id": "synthetic-second-smith"}
        b = svc.add_exercise(a["session_id"], a["catalog_id"], condition)
        target = svc.add_set(b["id"], planned={"reps_min": 8, "reps_max": 12, "rir": 2})
        initial = current_advice(repo, b["id"])
        initial_bytes = repo.one("SELECT payload_json FROM current_training_advice WHERE advice_id=?", (initial["advice_id"],))[0]
        a_actual = finish(svc, first, load=30, reps=11)
        selected = current_advice(repo, b["id"])
        assert selected["selected_exercise_phase"] == "before_first_recorded_set"
        assert selected["issuance_phase"] == "in_training_update"
        assert selected["issuance_started_record_ids"] == []
        assert selected["issuance_session_started_record_ids"] == [first["set_uuid"]]
        assert selected["selected_instance_observations"] == []
        assert selected["observation_scope"]["selected_instance_id"] == b["id"]
        assert selected["observation_scope"]["same_action_restriction_record_ids"] == [first["set_uuid"]]
        assert "当前这次" in selected["issuance_context_text"] and "尚未开始" in selected["issuance_context_text"]
        assert numeric_options(selected) == numeric_options(initial)
        if not other_equipment:
            heavier = next(o for g in selected["groups"] for o in g["options"] if o["strategy"] == "heavier_lower_reps")
            assert (heavier["load"], heavier["reps"], heavier["rir"]) == (34, 8, 2)
        context = build_advice_context(repo, a["session_id"], b["id"], None, [], None,
            cutoff_time=selected["issued_at"], generation_origin="automatic_training")
        assert context["context"]["current_session_observations"] == []
        snapshot = build_snapshot(repo, {"session_id": a["session_id"], "advice": {**selected, "instance_id": b["id"]}})
        assert snapshot["advice"]["observation_scope"] == selected["observation_scope"]
        finished_b = finish(svc, target)
        remaining = svc.add_set(b["id"], planned={"reps_min": 8, "reps_max": 12, "rir": 2})
        updated = current_advice(repo, b["id"])
        assert updated["issuance_started_record_ids"] == [target["set_uuid"]]
        assert {r["set_uuid"] for r in updated["selected_instance_observations"]} == {target["set_uuid"]}
        assert set(updated["issuance_session_started_record_ids"]) == {first["set_uuid"], target["set_uuid"]}
        assert all(r["session_exercise_id"] == b["id"] for r in updated["selected_instance_observations"])
        assert [g["set_uuid"] for g in updated["groups"]] == [remaining["set_uuid"]]
        saved_selected = json.dumps(selected, sort_keys=True)
        svc.edit_set(a_actual["id"], {"reps": 99}, base_revision=a_actual["revision"])
        svc.delete_set(finished_b["id"], base_revision=finished_b["revision"])
        after_delete = current_advice(repo, b["id"])
        assert after_delete["issuance_started_record_ids"] == []
        assert after_delete["selected_exercise_phase"] == "before_first_recorded_set"
        assert json.dumps(json.loads(repo.one("SELECT payload_json FROM current_training_advice WHERE advice_id=?", (selected["advice_id"],))[0]), sort_keys=True) == saved_selected
        assert repo.one("SELECT payload_json FROM current_training_advice WHERE advice_id=?", (initial["advice_id"],))[0] == initial_bytes
    finally:
        repo.close()


def test_same_catalog_pain_still_restricts_options_without_becoming_b_performance(tmp_path, monkeypatch):
    repo, svc, a, first, _ = fixture(tmp_path, monkeypatch)
    try:
        b = svc.add_exercise(a["session_id"], a["catalog_id"], a["condition"])
        svc.add_set(b["id"], planned={"reps_min": 8, "reps_max": 12, "rir": 2})
        actual = finish(svc, first)
        svc.edit_set(actual["id"], {"pain_flag": True, "stop_reason": "pain"}, base_revision=actual["revision"])
        selected = current_advice(repo, b["id"])
        assert selected["issuance_started_record_ids"] == []
        assert selected["selected_instance_observations"] == []
        assert selected["observation_scope"]["same_action_restriction_record_ids"] == [first["set_uuid"]]
        for group in selected["groups"]:
            for option in group["options"]:
                check = option["metric"]["candidate_applicability"]
                assert first["set_uuid"] in check["current_session_record_ids"]
                assert "pain_reported" in check["reason_codes"]
                assert option["load"] is None
    finally:
        repo.close()


def test_legacy_observation_without_instance_identity_is_not_assigned_to_b(tmp_path, monkeypatch):
    repo, svc, a, first, _ = fixture(tmp_path, monkeypatch)
    try:
        finish(svc, first)
        b = svc.add_exercise(a["session_id"], a["catalog_id"], a["condition"])
        svc.add_set(b["id"], planned={"reps_min": 8, "reps_max": 12, "rir": 2})
        original = TrainingService.history_as_of

        def legacy_rows(service, **kwargs):
            return [{**row, "session_exercise_id": None} if row.get("set_uuid") == first["set_uuid"] else row
                for row in original(service, **kwargs)]

        # This legacy read boundary retains known session/catalog identity while
        # supplying no instance identity; neither name nor load can restore it.
        monkeypatch.setattr(TrainingService, "history_as_of", legacy_rows)
        result = current_advice(repo, b["id"])
        assert result["issuance_phase"] == "in_training_update"
        assert result["selected_exercise_phase"] == "unknown_instance_assignment"
        assert "实例归属未知" in result["issuance_context_text"]
        assert "首组尚未开始" not in result["issuance_context_text"]
        assert result["selected_instance_observations"] == []
        assert result["observation_scope"]["unassigned_same_action_record_ids"] == [first["set_uuid"]]
        assert result["observation_scope"]["same_action_restriction_record_ids"] == [first["set_uuid"]]
    finally:
        repo.close()
