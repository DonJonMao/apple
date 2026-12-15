"""The free picker can transfer an explicitly chosen condition, never an actual."""
from contextlib import closing
from uuid import uuid4

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.ui.training_bridge import build_snapshot, handle_command


@pytest.fixture
def phone(tmp_path):
    with closing(Repository(tmp_path/"synthetic.sqlite3")) as repo:
        state = {}
        def command(action, **p):
            return handle_command(repo, {"id": str(uuid4()), "action": action, "payload": p}, state)
        def start(exercise):
            s = command("start_session")["data"]
            result = command("add_exercises", session_id=s["id"], base_revision=s["revision"],
                             exercises=[{"exercise_id":exercise,"defer_conditions":True}])
            assert result["status"]=="saved"
            return build_snapshot(repo,state)["session"]["exercises"][0]
        yield TrainingService(repo), start, command


def request(item):
    return {"instance_id":item["id"], "base_revision":item["revision"],
            "set_revisions":{r["set_uuid"]:r["revision"] for r in item["sets"]}}


@pytest.mark.parametrize(("exercise","valid","invalid"),[
    ("psa.ex.barbell_bench_press","external_total_kg","per_dumbbell_kg"),
    ("psa.ex.assisted_pull_up","assistance_setting","external_total_kg"),
    ("psa.ex.plank","bodyweight_no_external","machine_setting"),
    ("psa.ex.farmer_carry","per_dumbbell_kg","assistance_setting"),
])
def test_unknown_basis_is_optional_and_checked_at_write(phone,exercise,valid,invalid):
    service,start,send=phone
    instance=start(exercise)
    options=instance["free_recording"]
    assert not options["sources"] and valid in options["basis"] and invalid not in options["basis"]
    assert instance["condition"]["load_basis"]=="unknown"
    args=request(instance)
    assert send("record_conditions",mode="edit",changes={"load_basis":invalid},
                **args)["status"]=="error"
    assert service.get_session_exercise(instance["id"])["revision"]==1
    selected=send("record_conditions",mode="edit",changes={"load_basis":valid},**args)["data"]
    assert selected["condition"]["load_basis"]==valid
    assert selected["sets"][0]["load_value"] is None and not selected["condition"]["condition_key"]


def test_two_identically_named_dumbbells_cross_year_side_choice_and_stale_input(phone):
    svc,start,send=phone
    exercise="psa.ex.single_arm_dumbbell_row"
    previous=[]
    for i,side in enumerate(("left","right")):
        s=svc.start_session(started_at=f"2024-12-31T1{i}:00:00+08:00")
        machine=svc.create_equipment("同名哑铃","dumbbell")
        item=svc.add_exercise(s["id"],exercise,{"side":side,"load_basis":"single_implement_kg",
            "load_basis_confirmed":True,"equipment_instance_id":machine["id"],
            "settings_confirmed":True,"settings":{"grip":"neutral"},"rom_protocol":"full",
            "repetition_semantics":"per_limb"})
        row=svc.add_set(item["id"],{"completion_state":"completed","reps":10+i,"rir":None,
            "load_value":"12.5","load_unit":"kg","ended_at":f"2024-12-31T1{i}:03:00+08:00"})
        previous.append(row)
        svc.end_session(s["id"],ended_at=f"2024-12-31T1{i}:04:00+08:00")
    instance=start(exercise)
    sources=instance["free_recording"]["sources"]
    assert len(sources)==2 and all(s["reusable"] for s in sources)
    assert sources[0]["equipment"]!=sources[1]["equipment"]
    assert sources[0]["editable"]["side"]=="right" and sources[1]["editable"]["side"]=="left"
    args=request(instance)
    left,right=previous
    with closing(Repository(svc.repo.path)) as other:
        TrainingService(other).edit_set(right["set_uuid"],{"reps":9},base_revision=right["revision"])
    stale=send("record_conditions",mode="reuse",source=right["set_uuid"],
               source_revision=right["revision"],**args)
    assert stale["status"]=="error"
    assert svc.get_session_exercise(instance["id"])["condition"]["load_basis"]=="unknown"
    accepted=send("record_conditions",mode="reuse",source=left["set_uuid"],
                  source_revision=left["revision"],**args)["data"]
    blank=accepted["sets"][0]
    assert blank["condition"]["side"]=="left" and blank["condition_key"]==left["condition_key"]
    assert blank["reps"] is None and blank["load_value"] is None and blank["planned"]=={}
    assert blank["rir"] is None and blank["completion_state"]=="draft"
    svc.edit_set(blank["set_uuid"],{"completion_state":"completed","reps":5},base_revision=blank["revision"])
    changed=svc.get_session_exercise(instance["id"])
    refused=send("record_conditions",mode="edit",changes={"side":"right"},**request(changed))
    assert refused["status"]=="error"
    assert svc.get_set(blank["set_uuid"])["condition"]["side"]=="left"


def test_concurrent_draft_does_not_get_a_new_condition_or_new_machine(phone):
    svc,start,send=phone
    instance=start("psa.ex.barbell_bench_press")
    row=instance["sets"][0]
    with closing(Repository(svc.repo.path)) as other:
        TrainingService(other).edit_set(row["set_uuid"],{"reps":0},base_revision=row["revision"])
    result=send("record_conditions",mode="edit",changes={
        "load_basis":"external_total_kg","new_equipment":"不应写入"},**request(instance))
    assert result["status"]=="error" and not svc.list_equipment()
    assert svc.get_set(row["set_uuid"])["reps"]==0
