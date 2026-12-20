"""Exercise durable service receipts separately from browser-side presentation."""
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.training.offline import apply_event_batch, browser_bootstrap
from healthzip.training.offline_basis import observe_deferred
from healthzip.training.semantics import TrainingError


@pytest.fixture
def svc(tmp_path):
    with closing(Repository(tmp_path/"receiver.sqlite3")) as repo:
        yield TrainingService(repo)


def event(key, operation, **args):
    return {"event_id": key, "operation": operation, "arguments": args}


def record(svc):
    session = svc.start_session(started_at="2026-11-18T17:00:00+08:00")
    item = svc.add_exercise(session["id"], "psa.ex.smith_incline_press",
                            {"load_basis": "plates_per_side_kg", "load_basis_confirmed": True})
    row = svc.add_set(item["id"], {"load_value": "30.25", "load_unit": "kg", "reps": 10, "rir": 2,
                              "completion_state": "completed", "ended_at": "2026-11-18T17:04:00+08:00"})
    return session, item, row


@pytest.mark.parametrize(("choice", "expected"), [("keep_current",9),("apply_proposed",8)])
def test_decision_receipt_and_restart(svc,choice,expected):
    session,_,row=record(svc)
    key=row["set_uuid"]
    svc.edit_set(key, {"reps":9},base_revision=1)
    bad=svc.edit_set(key, {"reps":8},base_revision=1)
    for index in range(31):
        svc.start_session(started_at=f"2026-12-{index+1:02d}T17:00:00+08:00")
    assert session["session_uuid"] not in [s["session_uuid"] for s in browser_bootstrap(svc.repo)["sessions"]]
    request=event("decision","resolve_conflict",choice=choice,conflict_id=bad["conflict_id"],expected_revision=2)
    request["arguments"]["expected_basis"]=observe_deferred(svc,"resolve_conflict",request["arguments"])
    answer=apply_event_batch(svc.repo,[request])["results"][0]
    assert answer["status"]=="applied"
    accepted=answer["result"]
    assert accepted["set_uuid"]==key and accepted["reps"]==expected and accepted["ended_at"]==row["ended_at"]
    with closing(Repository(svc.repo.path)) as repo:
        other=TrainingService(repo)
        fresh=other.edit_set(key,{"rir":1},base_revision=accepted["revision"])
        total=len(other.audit_events())
        retry=apply_event_batch(repo,[request])["results"][0]
        assert retry["result"]=={**accepted,"replayed":True}
        assert retry["authoritative"]["rir"]==1
        request["arguments"]["choice"]="keep_current" if choice=="apply_proposed" else "apply_proposed"
        refused=apply_event_batch(repo,[request])["results"][0]
        assert refused["status"]=="failed" and "event_id" in refused["error"]
        assert other.get_set(key)["reps"]==expected and other.get_set(key)["revision"]==fresh["revision"]
        assert len(other.audit_events())==total and not other.list_conflicts()


def test_choice_changed_concurrently_requires_another_review(svc):
    _,_,row=record(svc)
    key=row["set_uuid"]
    svc.edit_set(key, {"reps":9},base_revision=1)
    conflict=svc.edit_set(key, {"reps":8},base_revision=1)
    svc.edit_set(key, {"reps":11},base_revision=2)
    submitted=event("stale","resolve_conflict",choice="apply_proposed",
                    conflict_id=conflict["conflict_id"],expected_revision=2)
    refused=apply_event_batch(svc.repo,[submitted])["results"][0]
    assert refused["status"]=="failed" and refused["authoritative"]["reps"]==11
    assert len(svc.list_conflicts())==1 and svc.get_set(key)["reps"]==11


def test_old_end_and_sparse_nested_feedback(svc):
    s,_,_=record(svc)
    args={"feedback":{"notes":"原文","survey":{"quality":4,"fatigue":1}},"notes":"训练名下备注",
        "session_rpe":7,"rpe_scale":"Foster_modified_CR10","rpe_collected_at":"2026-11-18T17:46:00+08:00",
        "duration_seconds":2700,"duration_protocol":"reported","ended_at":"2026-11-18T17:45:00+08:00"}
    done=svc.end_session(s["id"],event_id="ended",**args)
    assert svc.end_session(s["id"],event_id="ended",**args)["replayed"]
    with pytest.raises(TrainingError):
        svc.end_session(s["id"],event_id="ended",**{**args,"session_rpe":6})
    with pytest.raises(TrainingError):
        svc.end_session(s["id"],event_id="old-client",feedback={"notes":"旧页面重复结束"},base_revision=2)
    change=event("update","update_session",session_id=s["id"],base_revision=2,
                 changes={"feedback":{"notes":"补记","survey":{"fatigue":0}}})
    change["arguments"]["expected_basis"]=observe_deferred(svc,"update_session",change["arguments"])
    applied=apply_event_batch(svc.repo,[change])["results"][0]["result"]
    for key in ("started_at","ended_at","duration_seconds","duration_protocol","session_rpe","session_rpe_scale",
                "session_rpe_collected_at","session_status","notes"):
        assert done[key]==applied[key]
    assert applied["feedback"]=={"notes":"补记","survey":{"quality":4,"fatigue":0}}
    assert apply_event_batch(svc.repo,[change])["results"][0]["result"]["replayed"]
    assert svc.get_session(s["id"])["revision"]==3
    assert sum(e["payload"].get("session_status")=="completed" for e in svc.audit_events())==1


def test_closed_group_cannot_reopen_or_poison_independent_session(svc):
    s,a,row=record(svc)
    svc.end_session(s["id"])
    old=event("blocked","add_set",session_exercise_id=a["id"],set_id="late")
    follow=event("dependent","edit_set",set_id=row["set_uuid"],base_revision=1,changes={"reps":8})
    valid=event("next","start_session",session_id="B")
    batch=apply_event_batch(svc.repo,[old,follow,valid])
    assert [(r["event_id"],r["status"]) for r in batch["results"]]==[("blocked","failed"),("next","applied")]
    assert svc.get_set(row["set_uuid"])["reps"]==10
    assert svc.count_sessions()==2 and svc.get_session("B")["session_status"]=="in_progress"
    old["arguments"]["allow_completed_session"]=True
    assert apply_event_batch(svc.repo,[old])["results"][0]["status"]=="failed"
    assert svc.repo.count("strength_set")==1
