"""Reassess older attempts against their own physical conditions after a change."""

from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from healthzip.db.repository import Repository
from healthzip.training.current import current_advice
from healthzip.training.service import TrainingService
from tests.integration.test_nonwork_limits_425 import nonwork
from tests.integration.test_option_scope_422 import PLAN, command, issue, seed, send
from tests.integration.test_training_guard_424 import choices, read, record
from tests.integration.test_training_guard_424 import service as service


@pytest.mark.parametrize(
    "case,cleared",
    [
        ("rom", True),
        ("settings", True),
        ("work", True),
        ("different_only", False),
        ("lighter", False),
        ("untied_required", False),
        ("unknown", False),
    ],
)
def test_prior_scope_reassessed_independently(service, case, cleared):
    _, (target,) = seed(service)
    changed = {"rom_protocol": "partial"}
    if case == "settings":
        changed = {"settings": {"position": "narrow"}}
    if case == "unknown":
        changed = {"side": "unknown"}
    prior = {**target, "condition": {**target["condition"], **changed}}
    day = datetime.now(timezone.utc) - timedelta(days=2)
    stop = record(service, prior, "abort", day) if case == "work" else nonwork(service, prior, day)
    if case != "different_only":
        after = day + timedelta(hours=2)
        checked = record(service, prior, "light" if case == "lighter" else "complete", after)
        if case == "untied_required":
            record(service, prior, "complete", after)
    latest = record(service, target, "complete", day + timedelta(hours=4))
    signed = issue(service, target)
    (action,) = signed["actions"]
    history = action["history"]
    assert [r["set_uuid"] for r in history["latest_work_completions"]] == [latest["set_uuid"]]
    assert action["local_applicability"]["candidate_permitted"] is cleared
    assert bool(choices(signed)) is cleared
    assert (
        current_advice(service.repo, target["session_exercise_id"])["local_applicability"][
            "candidate_permitted"
        ]
        is cleared
    )
    if cleared:
        (resolution,) = history["resolved_restrictions"]
        assert (resolution["set_uuid"], resolution["later_set_uuid"]) == (
            stop["set_uuid"],
            checked["set_uuid"],
        )
        assert not history["restriction_records"]
        assert choices(signed)[0]["source_set_id"] == latest["set_uuid"]
    else:
        assert [r["set_uuid"] for r in history["restriction_records"]] == [stop["set_uuid"]]
        assert not history["resolved_restrictions"]
    assert send(service, command(signed))["status"] == ("saved" if cleared else "error")
    read(service, target, {**PLAN, "load_value": 65, "reps_max": 8} if cleared else PLAN)


def test_late_withdrawal_of_prior_scope_evidence_revokes_confirmation(service):
    _, (target,) = seed(service)
    prior = {**target, "condition": {**target["condition"], "rom_protocol": "partial"}}
    day = datetime.now(timezone.utc) - timedelta(days=2)
    stop = nonwork(service, prior, day)
    checked = record(service, prior, "complete", day + timedelta(hours=2))
    record(service, target, "complete", day + timedelta(hours=4))
    signed = issue(service, target)
    assert choices(signed)
    with closing(Repository(service.repo.path)) as repo:
        TrainingService(repo).delete_set(checked["set_uuid"], base_revision=checked["revision"])
    assert send(service, command(signed))["status"] == "error"
    refreshed = issue(service, target)
    assert not choices(refreshed)
    assert stop["set_uuid"] in refreshed["actions"][0]["local_applicability"]["record_refs"]
    read(service, target, PLAN)
