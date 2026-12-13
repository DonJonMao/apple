"""Run with current repo's src, tests etc. on PYTHONPATH. Temporary synthetic DB and test-only rule authority."""
from __future__ import annotations
import json
import os
from contextlib import closing, chdir
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from healthzip.advice import save_profile
from healthzip.ai.muscle_judgment import existing_candidates
from healthzip.db.repository import Repository
from healthzip.state_log import save_state
from healthzip.training.current import save_equipment_loads
from healthzip.training.service import TrainingService
from healthzip.training.session_review import capture_request, issue_review
from healthzip.ui.training_bridge import handle_command
from tests.integration.test_review_candidate_flow import synthetic_authority
from tests.muscle_judgment_fixture import BENCH, training_clock

TARGET = {"load_basis": "external_total_kg", "load_value": 60, "load_unit": "kg", "reps_min": 8, "reps_max": 12, "rir": 2}

def seed(repo, folder, old_reps, new_loads, options=True, sore=None, strategy="double_progression", fixed=False):
    svc=TrainingService(repo)
    equipment=svc.create_equipment("测试卧推架","barbell")
    condition = {"equipment_instance_id": equipment["id"], "load_basis": "external_total_kg",
                 "load_basis_confirmed": True, "side": "both", "repetition_semantics": "simultaneous",
                 "rom_protocol": "synthetic-full-range", "settings": {"position": "fixed"},
                 "settings_confirmed": True, "reference_protocol": {"protocol_id": "standard",
                 "version": "1", "reference_policy_id": "first_work_set", "effort_protocol": "self_reported_RIR",
                 "tempo": "controlled", "rest_protocol": "180s"}}
    past = datetime.now(timezone.utc) - timedelta(days=6)
    prev=[]
    with training_clock(past) as clock:
        old=svc.start_session("上次训练")
        instance=svc.add_exercise(old["id"],BENCH,condition)
        for pos,reps in enumerate(old_reps):
            start=past+timedelta(minutes=1+pos*4)
            end=start+timedelta(seconds=40)
            clock[0]=end
            prev.append(svc.add_set(instance["id"],{"completion_state":"completed", "load_value":60,"load_unit":"kg","reps":reps,"rir":2,"quality_status":"acceptable","pain_flag":False,"stop_reason":"target_rir","started_at":start.isoformat(),"ended_at":end.isoformat()}))
        clock[0]=end+timedelta(minutes=2)
        svc.end_session(old["id"])
    save_profile(repo,{"training_goal":"strength"})
    plan=[{**TARGET, "load_value":x,"reps_max":8 if fixed else 12} for x in new_loads]
    template=svc.create_template("卧推",[{"exercise_id":BENCH,"condition":condition,"targets":{"sets":plan}}])
    day=svc.start_session("今天训练",template_id=template["id"])
    inst=svc.get_session(day["id"])["exercises"][0]
    save_equipment_loads(repo,inst["id"],[50,55,60,65,70],load_unit="kg")
    save_state(repo,fatigue=0,pain="denied")
    if sore is not None:
        save_state(repo, muscle="胸",soreness=sore)
    if options:
        synthetic_authority(folder/".local/knowledge","external_total_kg",actions=[strategy])
    return inst,prev

def run(folder, **kwargs):
    with closing(Repository(folder/".local/healthzip.sqlite3")) as repo:
        inst,prev=seed(repo,folder,**kwargs)
        svc=TrainingService(repo)
        review=issue_review(repo,capture_request(repo,inst["session_id"],request_id="initial"))["review"]
        cands=existing_candidates(review["actions"])
        sources=[r["set_uuid"] for r in prev]
        targets=[r["set_uuid"] for r in inst["sets"]]
        menu=[dict(source=sources.index(c["source_set_id"])+1,target=targets.index(c["target_set_uuid"])+1,load=c["load"],reps=c["reps"]) for c in cands]
        action=review["actions"][0]
        check=action["local_applicability"]
        result={"inputs":kwargs,"sources":sources,"targets":targets,"check":{key:check[key] for key in ["status","candidate_permitted","limitations","pending"]},"menu":menu,"today":{k:v for k,v in review.get("today_reading",{}).items() if isinstance(v,str)}}
        if cands:
            c=next((c for c in cands if sources.index(c["source_set_id"])!=targets.index(c["target_set_uuid"])),cands[0])
            uid=c["target_set_uuid"]
            row=svc.get_set(uid)
            command={"action":"apply_session_review_option","id":str(uuid4()),"payload":{"session_id":inst["session_id"],"instance_id":inst["id"],"review_id":review["review_id"],"plan_revision":review["plan_revision"],"base_revision":row["revision"],"group_index":c["group_index"],"option_index":c["option_index"],"set_id":uid}}
            resp=handle_command(repo,command,{"session_id":review["session_uuid"]})
            result["adopt"]={k:resp.get(k) for k in ["status","message"]}
            result["adopt"]["selected"]=c
            result["adopt"]["before"]=[r["planned"] for r in inst["sets"]]
            result["adopt"]["after"]=[svc.get_set(s)["planned"] for s in targets]
        return result

if __name__=="__main__":
    cases={"normal":dict(old_reps=[12],new_loads=[60]),"unlicensed":dict(old_reps=[12,6],new_loads=[60,60],options=False),"first_met_only":dict(old_reps=[12,6],new_loads=[60,60]),"last_met_only":dict(old_reps=[6,12],new_loads=[60,60]),"reduced_load":dict(old_reps=[12],new_loads=[50]),"above_candidate":dict(old_reps=[12],new_loads=[70]),"same_trial":dict(old_reps=[12],new_loads=[65],fixed=True),"sore":dict(old_reps=[12],new_loads=[60],sore=4),"no_upper":dict(old_reps=[6,6],new_loads=[60,60])}
    outputs={}
    for name,kwargs in cases.items():
        with TemporaryDirectory() as tmp, chdir(tmp):
            r=run(Path(tmp),**kwargs)
            outputs[name]=r
            print(name,r["check"],r["menu"],r.get("adopt",{}).get("status"),r["today"].get("action"))
    Path("options.json").write_text(json.dumps(outputs,ensure_ascii=False,indent=2))
