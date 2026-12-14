"""11/27 interrupted attempt → next service-issued review → next week, using isolated synthetic stores."""
from pathlib import Path
from contextlib import chdir, closing
from tempfile import TemporaryDirectory
from datetime import datetime,timedelta
from unittest.mock import patch
import sys,json,gzip,hashlib
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))
from probe import cases,seed,series
from tests.decision_fixture_421 import plan_items,training_clock,BENCH,CHEST,WEEK_CUTOFF
from tests.report_fixture_421 import issue
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from healthzip.training.service import TrainingService
from healthzip.training.session_review import capture_request,issue_review,load_review
from healthzip.ai.muscle_judgment import existing_candidates
from healthzip.training.current import save_equipment_loads
from tests.integration.test_review_candidate_flow import synthetic_authority
from tests.integration.test_monthly_followup_handoff import _save_state
from healthzip.advice import save_profile
from healthzip.workflows.report_objects import read_multi_period

def write(p,value):
    data=json.dumps(value,ensure_ascii=False,indent=2,default=str).encode()
    p.write_bytes(gzip.compress(data) if p.name.endswith('.gz') else data)

def digest(content):
    return hashlib.sha256(content.encode()).hexdigest()

def path(out,name):
    out=out/name
    out.mkdir(parents=True)
    with TemporaryDirectory() as td, chdir(td), closing(Repository(Path(td)/"trial.sqlite3")) as repo:
        options=cases["zero_latest"]+(series(BENCH,[11],dates=(28,)) if name=="resume" else [])
        raw=seed(repo,options)
        write(out/"inputs.json",raw)
        svc=TrainingService(repo)
        original,summary=issue(repo,WEEK_CUTOFF)
        write(out/"week.json.gz",original)
        write(out/"summary.json",summary)
        (out/"week.md").write_text(original["markdown"])
        start="2026-12-02T17:00:00+08:00"
        when="2026-12-02T17:10:00+08:00"
        synthetic_authority(Path(".local/knowledge"),"external_total_kg",actions=["double_progression","repetition_progression"])
        save_profile(repo,{"training_goal":"strength"})
        with training_clock(start):
            plans=plan_items([BENCH],CHEST,"180s")
            plans[0]["targets"]["sets"][0].update(rir=2,rest_seconds=180)
            template=svc.create_template("复核卧推",plans,template_goals={"muscle_target_ids":[CHEST]})
            session=svc.start_session(template_id=template["id"],started_at=start)
            item=session["exercises"][0]
            save_equipment_loads(repo,item["id"],[50,55,60,65,70],load_unit="kg")
        _save_state(repo,"2026-12-02T17:05:00+08:00",pain="denied",fatigue=0)
        with training_clock(when),patch("healthzip.training.session_review.timestamp",return_value=when):
            request=capture_request(repo,session["id"],request_id="synthetic-next-review")
            signed=issue_review(repo,request)["review"]
            targets=existing_candidates(signed["actions"],include_plan_checks=True)
            write(out/"review.json.gz",signed)
            write(out/"reading.json",signed["today_reading"])
            write(out/"state.json",signed["actions"][0]["local_applicability"])
        started=datetime.fromisoformat("2026-12-02T17:12:00+08:00")
        ended=started+timedelta(seconds=40)
        original_row=item["sets"][0]
        reps=dict(stop=0,recover=11,resume=12)[name]
        with training_clock(ended) as clock:
            current=svc.edit_set(original_row["set_uuid"],{"started_at":started.isoformat(),"ended_at":ended.isoformat(),
                "completion_state":"aborted" if name=="stop" else "completed","reps":reps,"load_unit":"kg","load_value":60,
                "rir":2,"quality_status":"acceptable","pain_flag":False},base_revision=original_row["revision"])
            clock[0]+=timedelta(minutes=5)
            svc.end_session(session["id"],ended_at=clock[0].isoformat())
        write(out/"new_set.json",current)
        later,next_summary=issue(repo,"2026-12-06T23:59:59+08:00")
        write(out/"next.json.gz",later)
        write(out/"next_summary.json",next_summary)
        (out/"next.md").write_text(later["markdown"])
        receipt={"review":signed["today_reading"]["action"],"candidates":targets,"old_id":original["report_id"],"new_id":later["report_id"],
            "signed_review":signed["review_id"],"status":signed["actions"][0]["local_applicability"]["status"],
            "old_hash":digest(original["markdown"]),"new_hash":digest(later["markdown"])}
        write(out/"receipt.json",receipt)
        print(name,receipt["review"],receipt["status"],len(targets),next_summary.get("brief"),flush=True)
        with closing(Repository(repo.path)) as other:
            previous=load_report(other,original["report_id"])
            new=load_report(other,later["report_id"])
            reopened=load_review(other,session["id"],signed["review_id"])
            same=TrainingService(other)
            receipt["reopened_old"]=digest(previous["markdown"])
            receipt["reopened_new"]=digest(new["markdown"])
            receipt["old_summary_equal"]=read_multi_period(other,previous,fields=("observation_summary",))["observation_summary"]==summary
            receipt["new_summary_equal"]=read_multi_period(other,new,fields=("observation_summary",))["observation_summary"]==next_summary
            receipt["frozen_review_equal"]=reopened==signed
            receipt["records"]=[{k:r.get(k) for k in ("set_uuid","revision","set_type","completion_state","load_value","reps","rir","started_at","ended_at","quality_status","pain_flag")} for r in [same.get_set(p['uuid']) for p in raw]+[same.get_set(current['set_uuid'])]]
            receipt["ledger"]=[dict(r) for r in other.rows("SELECT event_id,action,entity_id,status,recorded_at FROM training_event WHERE action IN ('add_set','edit_set','update_session','update_set_target','apply_session_review_option') ORDER BY rowid")]
        write(out/"receipt.json",receipt)

if __name__=="__main__":
    for name in sys.argv[2:] or ("stop","recover","resume"):
        path(Path(sys.argv[1]).resolve(),name)
