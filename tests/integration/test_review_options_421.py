"""Use real selectors from the isolated progression-authority fixture."""
from contextlib import closing

import pytest

from healthzip.ai.muscle_judgment import existing_candidates
from healthzip.db.repository import Repository
from healthzip.state_log import save_state
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from healthzip.training.session_review import load_review
from healthzip.ui.training_bridge import _session_review_reading, handle_command
from tests.integration.test_daily_training_page import ordinary_setup
from tests.integration.test_v171_phase3_workbench_review import _numerical_review


@pytest.mark.parametrize(("change", "reason"), [("pain", "状态记录已变化"), ("plan", "计划已修改")])
def test_concurrent_option_refusal_explains_real_change_and_retains_draft(tmp_path, monkeypatch, change, reason):
    repo, svc, instance, *_ = ordinary_setup(tmp_path, monkeypatch)
    with closing(repo):
        row = instance["sets"][0]
        uid = row["set_uuid"]
        svc.edit_set(uid, {"load_value": 45, "load_unit": "kg", "reps": 9, "rir": 0}, base_revision=row["revision"])
        review, _, target, command = _numerical_review(repo, instance)
        command["payload"]["set_id"] = uid
        with closing(Repository(repo.path)) as other:
            if change == "pain":
                save_state(other, muscle="左胸", pain="reported")
            else:
                TrainingService(other).update_set_target(uid, {**target["planned"], "reps_min": 10},
                                                         base_revision=target["revision"])
        expected = svc.get_set(uid)
        response = handle_command(repo, command, {"session_id": review["session_uuid"]})
        assert response["status"] == "error" and reason in response["message"]
        assert "输入已保留" in response["message"]
        assert svc.get_set(uid) == expected and expected["rir"] == 0 and expected["reps"] == 9
        assert load_review(repo, instance["session_id"], review["review_id"]) == review
        stale = _session_review_reading(repo, svc.get_session(instance["session_id"]), {})
        assert stale["status"] == "stale" and not stale["review"]
        assert not any(item["option_selectors"] for item in stale["historical_review"]["actions"])


@pytest.mark.parametrize("case", ["switch_session", "same_name", "warmup", "skipped", "other_work_started", "valid"])
def test_option_is_scoped_to_current_unstarted_instance_and_exact_equipment(tmp_path, monkeypatch, case):
    repo, svc, instance, *_ = ordinary_setup(tmp_path, monkeypatch)
    with closing(repo):
        another_day = svc.start_session("另一场", template_id=svc.get_session(instance["session_id"])["template_id"])
        second = svc.get_session(another_day["id"])["exercises"][0]["sets"][0]
        rack = svc.create_equipment("另一台卧推架", "barbell")
        alternate = svc.add_exercise(instance["session_id"], instance["catalog_id"],
                                     {**instance["condition"], "equipment_instance_id": rack["id"]})
        other = svc.add_set(alternate["id"], planned=instance["sets"][0]["planned"])
        warmup = svc.add_set(instance["id"], {"set_type": "warmup"})
        review, _, target, command = _numerical_review(repo, instance)
        uid = target["set_uuid"]
        assert {c["target_set_uuid"] for c in existing_candidates(review["actions"])} == {uid}
        payload = command["payload"]
        payload["set_id"] = uid
        state = {"session_id": review["session_uuid"]}
        if case == "switch_session":
            state["session_id"] = another_day["session_uuid"]
        elif case == "same_name":
            payload.update(instance_id=alternate["id"], set_id=other["set_uuid"])
        elif case == "warmup":
            payload["set_id"] = warmup["set_uuid"]
        elif case == "skipped":
            svc.edit_set(uid, {"completion_state": "skipped"}, base_revision=target["revision"])
        elif case == "other_work_started":
            svc.edit_set(other["set_uuid"], {"completion_state": "in_progress", "started_at": timestamp()},
                         base_revision=other["revision"])
        before = svc.get_set(uid)
        others = [svc.get_set(row["set_uuid"]) for row in (other, warmup, second)]
        result = handle_command(repo, command, state)
        assert result["status"] == ("saved" if case == "valid" else "error")
        assert others == [svc.get_set(row["set_uuid"]) for row in others]
        current = svc.get_set(uid)
        if case == "valid":
            assert current["planned"] != before["planned"]
            assert current["reps"] is None and current["load_value"] is None
            assert result["data"]["adoption"]["target_set_uuid"] == uid
        else:
            assert current == before
