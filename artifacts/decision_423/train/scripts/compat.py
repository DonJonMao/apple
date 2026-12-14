"""Run with separate 4.22 and 4.23 source roots. No existing DB is accepted."""
import gzip
import hashlib
import json
import os
from pathlib import Path
from subprocess import run
import sys
from tempfile import TemporaryDirectory

def normalized(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()

def sha(x):
    return hashlib.sha256(normalized(x)).hexdigest()

def stage(k):
    from fixture import (
        Repository,TrainingService,closing,save_profile,seed,existing_candidates,
        synthetic_authority,save_state,issue,command,send,events,load_review,
    )
    from healthzip.db.repository import REPOSITORY_MIGRATION_REVISION
    from healthzip.training.session_review import review_state
    db=Path("demo.sqlite3")
    old=Path("original.json")
    results=Path("checks.json")
    if k == "restore":
        assert REPOSITORY_MIGRATION_REVISION == 8
        try:
            with closing(Repository(db)):
                raise AssertionError("older reader unexpectedly opened an upgraded store")
        except ValueError as e:
            assert str(e) == "database_schema_newer_than_application"
            out=json.loads(results.read_bytes())
            out["old_reader_of_upgrade"]=str(e)
        with closing(Repository("backup.sqlite3")) as backup:
            ref=json.loads(old.read_bytes())
            frozen=load_review(backup,ref["target"]["session_id"],ref["review"]["review_id"])
            out["restored_hash"]=sha(frozen)
            assert frozen==ref["review"]
        results.write_bytes(normalized(out))
        return
    with closing(Repository(db)) as repo:
        svc=TrainingService(repo)
        def hist():
            return [dict(r) for r in repo.rows("SELECT revision_id,payload_json FROM source_revision WHERE table_name='subjective_log' ORDER BY revision_id")]
        if k=="old":
            assert REPOSITORY_MIGRATION_REVISION == 8
            synthetic_authority(Path(".local/knowledge"),"external_total_kg",actions=["double_progression"])
            save_profile(repo, {"training_goal":"strength"})
            _, (row,)=seed(svc)
            save_state(repo, fatigue=0,pain="denied")
            save_state(repo, pain="reported",pain_muscle="肩",pain_side="right",movement_impact="卧推过程中疼痛，无法完成动作")
            original=issue(svc,row)
            assert existing_candidates(original["actions"]) and not events(svc)
            old.write_bytes(normalized({"review":original,"target":row,"revisions":hist()}))
            return
        assert REPOSITORY_MIGRATION_REVISION == 9
        ref=json.loads(old.read_bytes())
        original,row=ref["review"],ref["target"]
        sid=row["session_id"]
        assert hist()==ref["revisions"] and all(r[0] is None for r in repo.rows("SELECT action_scope_json FROM subjective_log"))
        frozen=load_review(repo,sid,original["review_id"])
        assert frozen==original and not events(svc)
        status=review_state(repo,sid)["status"]
        refused=send(svc,command(original))
        assert refused["status"]=="error" and not events(svc) and svc.get_set(row["set_uuid"])==row
        refusal=[dict(r) for r in repo.rows("SELECT action,result_json FROM training_event WHERE action='reject_session_review_option'")]
        assert len(refusal)==1
        fresh=issue(svc,row)
        assert "卧推过程中疼痛" in fresh["today_reading"]["action"] and "暂停进阶" in fresh["today_reading"]["action"]
        assert not existing_candidates(fresh["actions"],include_plan_checks=True)
        assert hist()==ref["revisions"] and load_review(repo,sid,original["review_id"])==original
        results.write_bytes(normalized({"old_hash":sha(original),"upgraded_hash":sha(frozen),"revision_ledger":sha(hist()),
            "before":original["today_reading"]["action"],"after":fresh["today_reading"]["action"],
            "frozen_status":status,"old_request":refused,"refusal":refusal,"successful_plan_events":events(svc),
            "target_unchanged":svc.get_set(row["set_uuid"])==row,"old":original["schema_version"],"new":fresh["schema_version"]}))
        Path("refreshed.json").write_bytes(normalized(fresh))

if __name__=="__main__":
    if len(sys.argv)==2:
        stage(sys.argv[1])
    else:
        from shutil import copyfile
        base,current,dest=map(lambda x:Path(x).resolve(),sys.argv[1:])
        dest.mkdir(exist_ok=True,parents=True)
        with TemporaryDirectory() as tmp:
            work=Path(tmp)
            for k,root in [("old",base),("upgrade",current),("restore",base)]:
                assert (root/"src/healthzip").exists()
                p=[root/"src",root,root/"tools",root/"tests/training"]
                env={**os.environ,"ROOT":str(root),"PYTHONPATH":os.pathsep.join(map(str,p))}
                run([sys.executable,"-B",str(Path(__file__).resolve()),k],cwd=work,env=env,check=True)
                if k=="old":
                    copyfile(work/"demo.sqlite3",work/"backup.sqlite3")
            for name in ["original.json","refreshed.json"]:
                (dest/(name+".gz")).write_bytes(gzip.compress((work/name).read_bytes()))
            print(json.dumps(json.loads((work/"checks.json").read_bytes()),ensure_ascii=False,indent=2))
