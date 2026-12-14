"""Simultaneous service commands with separate SQLite connections for each sender and each reader."""
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import chdir, closing
from tempfile import TemporaryDirectory
from threading import Barrier
from pathlib import Path
from uuid import uuid4
from fixture import (PLAN, Repository, TrainingService,command,events,issue,save_profile,save_state,seed,send,synthetic_authority)

def run(mode):
    with TemporaryDirectory() as folder, chdir(folder):
        path=Path("temp.sqlite3")
        with closing(Repository(path)) as repo:
            svc=TrainingService(repo)
            synthetic_authority(Path(".local/knowledge"),"external_total_kg",actions=["double_progression"])
            save_profile(repo,{"training_goal":"strength"})
            _, rows=seed(svc,(6,12),(PLAN,PLAN))
            save_state(repo,fatigue=0,pain="denied")
            signed=issue(svc,rows[0])
            from healthzip.ai.muscle_judgment import existing_candidates
            (choice,)=existing_candidates(signed["actions"])
            assert choice["group_index"]==1 and choice["target_set_uuid"]==rows[1]["set_uuid"]
            req=command(signed,group=1,option=choice["option_index"],candidate_id=choice["id"])
        if mode=="stale":
            with closing(Repository(path)) as repo:
                save_state(repo,pain="reported",pain_muscle="肩",pain_side="right")
        barrier=Barrier(2)
        def submit(cmd):
            with closing(Repository(path)) as repo:
                svc=TrainingService(repo)
                barrier.wait(timeout=10)
                receipt=send(svc,cmd)
                return {k:receipt.get(k) for k in ("id","status","replayed","message")}
        with ThreadPoolExecutor(max_workers=2) as pool:
            calls=list(pool.map(submit,[req,{**req,"id":req["id"] if mode=="same" else str(uuid4())}]))
        with closing(Repository(path)) as repo:
            svc=TrainingService(repo)
            now=[svc.get_set(row["set_uuid"]) for row in rows]
            ledger=events(svc)
            audit=[dict(r) for r in repo.rows("SELECT event_id,action,status,entity_id,result_json FROM training_event WHERE action LIKE '%session_review_option' ORDER BY rowid")]
            assert now[0]==rows[0]
            assert all(v[k] is None for v in now for k in ("load_value","reps","rir"))
            if mode=="stale":
                assert not ledger and len(audit)==2 and all(c["status"]=="error" for c in calls)
                assert now==rows
            else:
                assert ledger==["update_set_target","apply_session_review_option"], calls
                assert now[1]["planned"]=={**PLAN,"load_value":65,"reps_max":8}
                assert now[1]["revision"]==rows[1]["revision"]+1
                if mode=="same":
                    assert all(c["status"]=="saved" for c in calls)
                    assert sum(bool(c["replayed"]) for c in calls)==1
                    assert len(audit)==1
                else:
                    assert sorted(c["status"] for c in calls)==["error","saved"]
                    assert len(audit)==2
            return {"mode":mode,"calls":calls,"successful_plan_events":ledger,"audit":audit,
                    "before":[r["planned"] for r in rows],"after":[r["planned"] for r in now],
                    "actual":[[r["load_value"],r["reps"],r["rir"]] for r in now],"passed":True}

print(json.dumps([run(name) for name in ["same","different","stale"]],ensure_ascii=False,indent=2))
