"""Distinguish historical reassessment from a restriction observed in this session."""

from datetime import datetime, timedelta, timezone

import pytest

from healthzip.state_log import save_state
from healthzip.training.current import current_advice
from healthzip.training.session_review import load_review
from healthzip.workflows.muscle_judgment_reading import state_reading
from tests.integration.test_option_scope_422 import command, issue, seed, send
from tests.integration.test_training_guard_424 import choices, record
from tests.integration.test_training_guard_424 import service as service


@pytest.mark.parametrize("kind", ["limited", "abort"])
def test_history_pending_is_not_a_current_symptom_and_does_not_unlock_progression(service, kind):
    _, (target,) = seed(service)
    past = datetime.now(timezone.utc) - timedelta(days=3)
    event = record(service, target, kind, past)
    later = record(service, target, "complete", past + timedelta(days=1))
    # The newer set explicitly denies pain but has no verified reason for stopping.
    newer = service.edit_set(
        later["set_uuid"], {"stop_reason": "unknown"}, base_revision=later["revision"]
    )
    save_state(service.repo, fatigue=0, pain="denied", muscle="chest")
    review = issue(service, target)
    (action,) = review["actions"]
    today = review["today_reading"]
    check = action["local_applicability"]
    assert today["state"] == check["status"] == "history_pending"
    assert (
        check == current_advice(service.repo, target["session_exercise_id"])["local_applicability"]
    )
    assert not check["candidate_permitted"] and not choices(review)
    assert send(service, command(review))["status"] == "error"
    (source,) = [c for c in check["checks"] if c["group"] == "recent_attempt"]
    assert source["source_scope"] == "history"
    assert source["record_id"] == event["set_uuid"]
    assert source["observations"]["revision"] == event["revision"]
    assert source["observations"]["work_position"] == 1
    for text in (state_reading(check), today["action"], today["alert"]):
        assert "历史" in text and "停止原因" in text and "先处理不适" not in text
    service.edit_set(
        newer["set_uuid"], {"stop_reason": "target_rir"}, base_revision=newer["revision"]
    )
    refreshed = issue(service, target)
    (resolved,) = refreshed["actions"][0]["history"]["resolved_restrictions"]
    assert resolved["set_uuid"] == event["set_uuid"]
    assert resolved["later_set_uuid"] == later["set_uuid"]
    assert refreshed["actions"][0]["local_applicability"]["candidate_permitted"]
    assert load_review(service.repo, target["session_id"], review["review_id"]) == review


def test_current_reported_pain_keeps_priority_over_historical_review(service):
    _, (target,) = seed(service)
    record(service, target, "limited", datetime.now(timezone.utc) - timedelta(days=2))
    save_state(service.repo, pain="reported", muscle="chest", fatigue=0)
    review = issue(service, target)
    check = review["actions"][0]["local_applicability"]
    assert not check["candidate_permitted"]
    assert review["today_reading"]["state"] == check["status"] == "restricted"
    assert "已记录相关不适" in state_reading(check)
    assert "历史" in review["today_reading"]["action"]
