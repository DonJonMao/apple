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
from healthzip.training.session_review_facts import build_session_review
from healthzip.ui.training_bridge import handle_command
from tests.integration.test_daily_training_page import ordinary_setup


def _numerical_review(repo, instance):
    save_profile(repo, {"training_goal": "strength"})
    saved = issue_review(repo, capture_request(repo, instance["session_id"], request_id="initial"))
    assert saved["status"] == "ready"
    review = saved["review"]
    action = next(item for item in review["actions"] if item["instance_id"] == instance["id"])
    group = action["groups"][0]
    index, option = next((idx, row) for idx, row in enumerate(group["options"])
                         if row["load"] is not None and row["reps"] is not None)
    row = TrainingService(repo).get_set(group["set_uuid"])
    payload = {"session_id": instance["session_id"], "instance_id": instance["id"],
               "review_id": review["review_id"], "plan_revision": review["plan_revision"],
               "base_revision": row["revision"], "group_index": 0, "option_index": index}
    command = {"action": "apply_session_review_option", "id": str(uuid4()), "payload": payload}
    return review, option, row, command


def test_candidate_confirmation_revalidates_review_and_writes_only_the_plan(tmp_path, monkeypatch):
    repo, service, instance, *_ = ordinary_setup(tmp_path, monkeypatch)
    with closing(repo):
        session_id = instance["session_id"]
        other = service.add_exercise(session_id, "psa.ex.barbell_back_squat", {})
        service.add_set(other["id"], planned={"reps_min": 8, "reps_max": 8})
        review, option, row, command = _numerical_review(repo, instance)
        payload = command["payload"]
        original = row["planned"]
        assert original.get("load_value") is None and row["load_value"] is None and row["reps"] is None

        state = {"session_id": review["session_uuid"]}
        wrong = handle_command(repo, {**command, "id": str(uuid4()),
            "payload": {**payload, "instance_id": other["id"]}}, state)
        assert wrong["status"] == "error" and service.get_set(row["set_uuid"])["planned"] == original

        service.add_set(instance["id"], {"set_type": "warmup", "completion_state": "completed", "reps": 5,
            "quality_status": "acceptable", "pain_flag": False, "stop_reason": "plan_target"})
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


@pytest.mark.parametrize(("change", "reason"), [
    ({"pain_flag": True, "stop_reason": "pain"}, "pain_reported"),
    ({"quality_status": "technique_limited"}, "quality_restricted"),
    ({"stop_reason": "technical_limit"}, "stop_reason_restricted"),
    ({"pain_flag": None}, "pain_status_unknown"),
    (None, "relevant_observation_conflicted"),
], ids=["painful-warmup", "quality", "stop-reason", "unknown", "unresolved-conflict"])
def test_warmup_candidate_restrictions_invalidate_old_confirmation(tmp_path, monkeypatch, change, reason):
    repo, service, instance, *_ = ordinary_setup(tmp_path, monkeypatch)
    with closing(repo):
        review, _, target, command = _numerical_review(repo, instance)
        session_id = instance["session_id"]
        warmup = {"set_type": "warmup", "completion_state": "completed", "load_value": 35, "load_unit": "kg",
                  "reps": 5, "quality_status": "acceptable", "pain_flag": False, "stop_reason": "plan_target"}
        benign = service.add_set(instance["id"], warmup)
        assert benign["status"] == "saved"
        assert review_state(repo, session_id)["review"]["review_id"] == review["review_id"]
        pending = capture_request(repo, session_id, request_id="pending", refresh=True)

        def restrict_during_build(build_repo, session, **context):
            facts = build_session_review(build_repo, session, **context)
            with closing(Repository(repo.path)) as connection:
                recorder = TrainingService(connection)
                if change is None:
                    conflict = recorder.edit_set(benign["set_uuid"], {"reps": 4}, base_revision=benign["revision"] - 1)
                    assert conflict["status"] == "conflicted"
                else:
                    assert recorder.add_set(instance["id"], {**warmup, **change})["status"] == "saved"
            return facts

        blocked = issue_review(repo, pending, build=restrict_during_build)
        assert blocked["status"] == "dependencies_changed" and blocked["review"] is None

        view = review_state(repo, session_id)
        assert view["status"] == "stale" and view["previous_review_id"] == review["review_id"]
        assert view["plan_revision"] == review["plan_revision"]
        state = {"session_id": review["session_uuid"]}
        refused = handle_command(repo, command, state)
        assert refused["status"] == "error" and service.get_set(target["set_uuid"])["planned"] == target["planned"]

        refreshed = issue_review(repo, capture_request(repo, session_id, request_id="refreshed", refresh=True))
        assert refreshed["status"] == "ready"
        options = refreshed["review"]["actions"][0]["groups"][0]["options"]
        assert all(option["load"] is None and option["reps"] is None for option in options)
        assert any(reason in option["metric"]["reason_codes"] for option in options)
        assert load_review(repo, session_id, review["review_id"]) == review
        recorded = handle_command(repo, {"action": "save_set", "id": str(uuid4()), "payload": {
            "set_id": target["set_uuid"], "base_revision": target["revision"], "complete": True,
            "changes": {"load_value": 45, "load_unit": "kg", "reps": 8},
        }}, state)
        assert recorded["status"] == "saved" and recorded["data"]["completion_state"] == "completed"


def test_retyped_target_rejects_old_work_option_even_with_latest_revision(tmp_path, monkeypatch):
    repo, service, instance, *_ = ordinary_setup(tmp_path, monkeypatch)
    with closing(repo):
        review, _, target, command = _numerical_review(repo, instance)
        changed = service.edit_set(target["set_uuid"], {"set_type": "warmup"}, base_revision=target["revision"])
        assert changed["set_type"] == "warmup" and changed["planned"] == target["planned"]
        view = review_state(repo, instance["session_id"])
        assert view["status"] == "stale" and view["plan_revision"] != review["plan_revision"]
        command["payload"]["base_revision"] = changed["revision"]
        refused = handle_command(repo, command, {"session_id": review["session_uuid"]})
        assert refused["status"] == "error"
        preserved = service.get_set(target["set_uuid"])
        assert preserved["planned"] == target["planned"] and preserved["revision"] == changed["revision"]

        refreshed = issue_review(repo, capture_request(repo, instance["session_id"], request_id="role-change", refresh=True))
        assert refreshed["status"] == "ready" and refreshed["review"]["actions"][0]["groups"] == []
        assert refreshed["review"]["dependencies"]["authority"]["plan_source"]["event_id"] == changed["event_id"]


def test_unresolved_draft_target_conflict_blocks_only_that_target_on_refresh(tmp_path, monkeypatch):
    repo, service, instance, *_ = ordinary_setup(tmp_path, monkeypatch)
    with closing(repo):
        alternate = service.add_set(instance["id"], planned={"reps_min": 8, "reps_max": 12, "rir": 2})
        review, _, target, command = _numerical_review(repo, instance)
        conflict = service.edit_set(target["set_uuid"], {"set_type": "warmup"}, base_revision=target["revision"] - 1)
        assert conflict["status"] == "conflicted"
        assert review_state(repo, instance["session_id"])["status"] == "stale"
        refused = handle_command(repo, command, {"session_id": review["session_uuid"]})
        assert refused["status"] == "error"
        assert service.get_set(target["set_uuid"])["planned"] == target["planned"]

        refreshed = issue_review(repo, capture_request(repo, instance["session_id"], request_id="conflict", refresh=True))
        assert refreshed["status"] == "ready"
        groups = refreshed["review"]["actions"][0]["groups"]
        assert [group["set_uuid"] for group in groups] == [alternate["set_uuid"]]
        assert any(option["load"] is not None for option in groups[0]["options"])
        service.resolve_conflict(conflict["conflict_id"], choice="keep_current")
        assert review_state(repo, instance["session_id"])["status"] == "stale"
        recovered = issue_review(repo, capture_request(repo, instance["session_id"], request_id="recovered", refresh=True))
        assert [group["set_uuid"] for group in recovered["review"]["actions"][0]["groups"]] == [
            target["set_uuid"], alternate["set_uuid"],
        ]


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
