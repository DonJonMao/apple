from contextlib import closing
from uuid import uuid4

import pytest

from healthzip.advice import save_profile
from healthzip.db.repository import Repository
from healthzip.training import current
from healthzip.training.semantics import TrainingError
from healthzip.training.service import TrainingService
from healthzip.training.session_review import (
    capture_request,
    issue_review,
    load_review,
    review_state,
)
from healthzip.ui.training_bridge import handle_command
from tests.integration.test_daily_training_page import ordinary_setup


def test_candidate_confirmation_revalidates_review_and_writes_only_the_plan(tmp_path, monkeypatch):
    repo, service, instance, *_ = ordinary_setup(tmp_path, monkeypatch)
    with closing(repo):
        save_profile(repo, {"training_goal": "strength"})
        session_id = instance["session_id"]
        other = service.add_exercise(session_id, "psa.ex.barbell_back_squat", {})
        service.add_set(other["id"], planned={"reps_min": 8, "reps_max": 8})
        saved = issue_review(repo, capture_request(repo, session_id, request_id="initial"))
        assert saved["status"] == "ready"
        review = saved["review"]
        action = next(item for item in review["actions"] if item["instance_id"] == instance["id"])
        group = action["groups"][0]
        option_index, option = next((idx, row) for idx, row in enumerate(group["options"])
                                    if row["load"] is not None and row["reps"] is not None)
        row = service.get_set(group["set_uuid"])
        original = row["planned"]
        assert original.get("load_value") is None and row["load_value"] is None and row["reps"] is None

        payload = {"session_id": session_id, "instance_id": instance["id"], "review_id": review["review_id"],
                   "plan_revision": review["plan_revision"], "base_revision": row["revision"],
                   "group_index": 0, "option_index": option_index}
        command = {"action": "apply_session_review_option", "id": str(uuid4()), "payload": payload}
        state = {"session_id": review["session_uuid"]}
        wrong = handle_command(repo, {**command, "id": str(uuid4()),
            "payload": {**payload, "instance_id": other["id"]}}, state)
        assert wrong["status"] == "error" and service.get_set(row["set_uuid"])["planned"] == original

        confirmed = handle_command(repo, command, state)
        assert confirmed["status"] == "saved"
        updated = service.get_set(row["set_uuid"])
        assert updated["planned"]["load_value"] == option["load"]
        assert updated["planned"]["reps_min"] == updated["planned"]["reps_max"] == option["reps"]
        assert updated["planned"]["load_unit"] == option["load_unit"]
        assert updated["load_value"] is None and updated["reps"] is None and updated["completion_state"] == "draft"
        assert load_review(repo, session_id, review["review_id"]) == review
        assert review_state(repo, session_id)["status"] == "stale"
        replay = handle_command(repo, command, state)
        assert replay["replayed"] and replay["data"]["revision"] == updated["revision"]

        stale = handle_command(repo, {**command, "id": str(uuid4()),
            "payload": {**payload, "base_revision": updated["revision"]}}, state)
        assert stale["status"] == "error" and "回顾已更新" in stale["message"]
        assert service.get_set(row["set_uuid"])["revision"] == updated["revision"]


def test_legacy_browser_worker_cannot_publish_after_first_work_save(tmp_path, monkeypatch):
    repo, _, instance, *_ = ordinary_setup(tmp_path, monkeypatch)
    with closing(repo):
        target = instance["sets"][0]
        run_workflow = current.run_workflow

        def start_during_legacy_compute(*args, **kwargs):
            result = run_workflow(*args, **kwargs)
            with closing(Repository(repo.path)) as other:
                TrainingService(other).edit_set(target["set_uuid"],
                    {"completion_state": "completed", "load_value": 60, "load_unit": "kg", "reps": 8},
                    base_revision=target["revision"])
            return result

        monkeypatch.setattr(current, "run_workflow", start_during_legacy_compute)
        with pytest.raises(TrainingError, match="本场已开始训练"):
            current.current_advice(repo, instance["id"], workbench_before_start=True)
        assert review_state(repo, instance["session_id"])["status"] == "locked_without_review"
        assert repo.one("SELECT COUNT(*) FROM current_training_advice")[0] == 0
