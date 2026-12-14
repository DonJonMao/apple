"""4.23 exercises the same service as the workbench against isolated local ledgers."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from healthzip.advice import save_profile
from healthzip.ai.muscle_judgment import existing_candidates
from healthzip.db.repository import Repository
from healthzip.state_log import save_state
from healthzip.training.current import current_advice
from healthzip.training.semantics import TrainingError
from healthzip.training.service import TrainingService
from healthzip.training.session_review import load_review
from healthzip.training.state_scope import visible_answers
from tests.integration.test_option_scope_422 import PLAN, command, events, issue, seed, send
from tests.integration.test_review_candidate_flow import synthetic_authority
from tests.muscle_judgment_fixture import BENCH, training_clock


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "synthetic.sqlite3")) as repo:
        synthetic_authority(tmp_path / ".local/knowledge", "external_total_kg",
                            actions=["double_progression", "repetition_progression"])
        save_profile(repo, {"training_goal": "strength"})
        yield TrainingService(repo)


@pytest.mark.parametrize("area,assignment,permitted", [
    ("shoulders", None, False), ("shoulders", "affected", False),
    ("shoulders", "uncertain", False), ("shoulders", "other", False),
    ("shoulders", "unrelated", True), ("chest", "unrelated", True),
    ("chest", "affected", False), ("三角肌前束", "affected", False)])
def test_later_symptom_transaction_scope_and_history(service, area, assignment, permitted):
    svc = service
    _, (row,) = seed(svc)
    sid, action = row["session_id"], row["session_exercise_id"]
    save_state(svc.repo, fatigue=0, pain="denied")
    old = issue(svc, row)
    assert existing_candidates(old["actions"])
    text = None if assignment == "uncertain" else "卧推过程中疼痛，无法完成动作"
    extra = {}
    if assignment:
        extra["pain_actions"] = {"session_id": sid, assignment: True if assignment in ("other", "uncertain") else [action]}
    with closing(Repository(svc.repo.path)) as other:
        identity = save_state(other, pain="reported", pain_muscle=area, pain_side="right", movement_impact=text, **extra)
    with pytest.raises(TrainingError):
        svc.apply_session_review_option(command(old)["payload"], current_session_id=sid)
    new = issue(svc, row)
    state = new["actions"][0]["local_applicability"]
    assert state == current_advice(svc.repo, action)["local_applicability"]
    assert state["candidate_permitted"] == permitted
    assert f"subjective_log:{identity}" in state["record_refs"]
    assert bool(existing_candidates(new["actions"], include_plan_checks=True)) == permitted
    if not permitted:
        if text:
            assert text in new["today_reading"]["action"]
        assert "暂停进阶" in new["today_reading"]["action"]
        assert send(svc, command(new, plan_checked=True))["status"] == "error"
        assert not events(svc) and svc.get_set(row["set_uuid"]) == row
    else:
        assert send(svc, command(new))["status"] == "saved"
        assert svc.get_set(row["set_uuid"])["planned"]["load_value"] == 65
    assert load_review(svc.repo, sid, old["review_id"]) == old
    assert load_review(svc.repo, sid, new["review_id"]) == new


def test_association_scope_is_not_copied_by_name_or_across_sessions(service):
    svc = service
    _, (row,) = seed(svc)
    sid, uid = row["session_id"], row["session_exercise_id"]
    instance = svc.get_session_exercise(uid)
    next_one = svc.add_exercise(sid, BENCH, instance["condition"])
    other = next_one["id"]
    answers = dict(pain="reported", pain_muscle="肩", pain_side="right", event_id="one",
                   pain_actions=dict(session_id=sid, affected=[other], unrelated=[uid]))
    identity = save_state(svc.repo, **answers)
    assert save_state(svc.repo, **answers) == identity
    with pytest.raises(ValueError, match="event_id_reused"):
        save_state(svc.repo, **{**answers, "pain_actions": dict(session_id=sid, affected=[other])})
    for kwargs in [dict(affected=[uid], unrelated=[uid]), dict(unrelated=[uid], uncertain=True),
                   dict(unrelated=["missing"])]:
        with pytest.raises(ValueError):
            save_state(svc.repo, pain="reported", pain_actions=dict(session_id=sid, **kwargs))
    check, restricted = [a["local_applicability"] for a in issue(svc, row)["actions"]]
    assert check["candidate_permitted"] and restricted["status"] == "restricted"
    assert len(visible_answers(svc.repo, datetime.now(timezone.utc).isoformat())) == 1
    save_state(svc.repo, fatigue=4)
    assert all(not a["local_applicability"]["candidate_permitted"] for a in issue(svc, row)["actions"])
    save_state(svc.repo, fatigue=0)
    day = svc.start_session("另场")
    duplicate = svc.add_exercise(day["id"], BENCH, instance["condition"])
    next_row = svc.add_set(duplicate["id"], planned=PLAN)
    check = issue(svc, next_row)["actions"][0]["local_applicability"]
    assert not check["candidate_permitted"] and check["pending"]


@pytest.mark.parametrize("reason", ["aborted", "technique_limited", "pain"])
def test_latest_attempt_cannot_license_previous_progression(service, reason):
    svc = service
    _, (row,) = seed(svc)
    when = datetime.now(timezone.utc) - timedelta(days=1)
    with training_clock(when) as clock:
        session = svc.start_session("后续尝试")
        item = svc.add_exercise(session["id"], BENCH, svc.get_session_exercise(row["session_exercise_id"])["condition"])
        clock[0] += timedelta(minutes=1)
        barrier = svc.add_set(item["id"], dict(
            completion_state="aborted" if reason == "aborted" else "completed", reps=0 if reason == "aborted" else 12,
            load_value=60, load_unit="kg", rir=2, started_at=when.isoformat(), ended_at=clock[0].isoformat(),
            quality_status="technique_limited" if reason == "technique_limited" else "acceptable",
            pain_flag=reason == "pain", stop_reason="target_rir"))
        svc.end_session(session["id"])
    review = issue(svc, row)
    assert not existing_candidates(review["actions"], include_plan_checks=True)
    assert {"technique_limited": "质量受限", "pain": "不适", "aborted": "中止"}[reason] in review["today_reading"]["action"]
    assert barrier["set_uuid"] in review["actions"][0]["local_applicability"]["record_refs"]


@pytest.mark.parametrize("reps", [6, 10])
def test_repetition_check_requires_a_service_receipt_and_one_target(service, reps):
    svc = service
    _, (row,) = seed(svc, reps=(reps,))
    review = issue(svc, row)
    (choice,) = existing_candidates(review["actions"], include_plan_checks=True)
    assert not existing_candidates(review["actions"])
    cmd = command(review, option=choice["option_index"], checked_plan_candidate_id=choice["id"])
    for extra in ({"plan_checked": True}, {"check_event_id": "forged"}):
        with pytest.raises(TrainingError):
            svc.apply_session_review_option({**cmd["payload"], **extra}, current_session_id=row["session_id"])
    check = send(svc, {**cmd, "id": str(uuid4()), "action": "check_session_review_option"})
    assert check["status"] == "saved" and not events(svc) and svc.get_set(row["set_uuid"]) == row
    cmd["payload"]["check_event_id"] = check["data"]["event_id"]
    saved = send(svc, cmd)
    assert saved["status"] == "saved" and send(svc, cmd)["replayed"]
    after = svc.get_set(row["set_uuid"])
    assert after["planned"] == {**PLAN, "reps_min": 12}
    assert after["reps"] is after["load_value"] is after["rir"] is None
    assert saved["data"]["adoption"]["plan_before"] == PLAN
    assert saved["data"]["adoption"]["plan_checked"]
    assert send(svc, {**cmd, "id": str(uuid4())})["status"] == "error"
    assert events(svc) == ["update_set_target", "apply_session_review_option"]


def test_upgrade_preserves_unknown_old_associations_and_rolls_back_on_failure(tmp_path, monkeypatch):
    from healthzip.db import temporal_schema

    path = tmp_path / "synthetic.sqlite3"
    with closing(Repository(path)) as repo:
        repo.conn.execute("DROP TRIGGER ledger_subjective_log_update")
        repo.conn.execute("DROP TRIGGER ledger_subjective_log_insert")
        repo.conn.execute("ALTER TABLE subjective_log DROP COLUMN action_scope_json")
        temporal_schema._revision_triggers(
            repo.conn, "subjective_log", [r[1] for r in repo.rows("PRAGMA table_info(subjective_log)")])
        repo.conn.execute("UPDATE schema_meta SET value='8' WHERE key='repository_migration_revision'")
        repo.conn.execute("INSERT INTO subjective_log(fingerprint,pain,muscle,movement_impact,observed_at)"
                          " VALUES ('old','reported','shoulders','原话','2020-02-01T00:01:02Z')")
        raw = repo.one("SELECT payload_json FROM source_revision WHERE table_name='subjective_log'")[0]
        repo.conn.commit()
    with monkeypatch.context() as patch:
        def fail(*args):
            raise ValueError("synthetic migration failure")

        patch.setattr(temporal_schema, "_revision_triggers", fail)
        with pytest.raises(ValueError, match="synthetic migration failure"):
            Repository(path)
    import sqlite3

    with closing(sqlite3.connect(path)) as old:
        assert "action_scope_json" not in {r[1] for r in old.execute("PRAGMA table_info(subjective_log)")}
    with closing(Repository(path)) as upgraded:
        assert upgraded.one("SELECT payload_json FROM source_revision WHERE table_name='subjective_log'")[0] == raw
        assert "action_scope_json" not in raw
        assert upgraded.one("SELECT action_scope_json FROM subjective_log")[0] is None
        save_state(upgraded, pain="denied")
        assert "action_scope_json" in upgraded.one(
            "SELECT payload_json FROM source_revision WHERE table_name='subjective_log' ORDER BY revision_id DESC")[0]


@pytest.mark.parametrize("change", ["refresh", "state", "draft", "plan", "candidate"])
def test_plan_check_replay_cannot_authorize_a_distinct_edit(service, change):
    svc = service
    _, (row,) = seed(svc, reps=(10,))
    review = issue(svc, row)
    (choice,) = existing_candidates(review["actions"], include_plan_checks=True)
    payload = command(review, option=choice["option_index"], checked_plan_candidate_id=choice["id"])["payload"]
    sid = row["session_id"]
    check = svc.check_session_review_option(payload, current_session_id=sid)
    if change == "refresh":
        payload["review_id"] = issue(svc, row)["review_id"]
    elif change == "candidate":
        payload["candidate_id"] = "forged"
    else:
        with closing(Repository(svc.repo.path)) as other:
            if change == "state":
                save_state(other, pain="reported", pain_muscle="右肩")
            if change == "draft":
                TrainingService(other).edit_set(row["set_uuid"], {"reps": 6, "rir": 0},
                                                base_revision=row["revision"])
            if change == "plan":
                TrainingService(other).update_set_target(row["set_uuid"], {**PLAN, "rest_seconds": 195},
                                                         base_revision=row["revision"])
    before = svc.get_set(row["set_uuid"])
    with pytest.raises(TrainingError):
        svc.apply_session_review_option({**payload, "check_event_id": check["event_id"]}, current_session_id=sid)
    assert not any(action == "apply_session_review_option" for action in events(svc))
    assert svc.get_set(row["set_uuid"]) == before
    refusal = svc.repo.one("SELECT result_json FROM training_event WHERE action='reject_session_review_option'")
    assert refusal and "rejected" in refusal[0]


def test_draft_edit_keeps_adoption_provenance_until_next_plan_change(service):
    from healthzip.ui.training_bridge import build_snapshot

    _, (row,) = seed(service)
    sid = row["session_id"]

    def read():
        return build_snapshot(service.repo, {"session_id": sid})["session"]["exercises"][0]["sets"][0]

    review = issue(service, row)
    assert send(service, command(review))["status"] == "saved"
    adopted = read()
    assert adopted["adopted_from"] == PLAN
    draft = service.edit_set(row["set_uuid"], {"rir": 0, "reps": 9}, base_revision=adopted["revision"])
    assert read()["adopted_from"] == PLAN
    service.update_set_target(row["set_uuid"], PLAN, base_revision=draft["revision"])
    assert "adopted_from" not in read()


def test_unknown_impact_in_another_region_does_not_restore_old_denial(service):
    _, (row,) = seed(service)
    save_state(service.repo, fatigue=0, pain="denied")
    save_state(service.repo, pain="unknown", pain_muscle="肩", movement_impact="影响还不确定")
    review = issue(service, row)
    assert not existing_candidates(review["actions"], include_plan_checks=True)
    assert review["actions"][0]["local_applicability"]["pending"]
