"""Independent calendar and instance checks using service entry points only."""
from datetime import datetime,timedelta
from contextlib import chdir,closing
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
import hashlib,json,gzip,sys
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report,load_report
from tests.integration.test_monthly_followup_handoff import _clock
from tests.muscle_judgment_fixture import _condition,_selection,training_clock,BACK,CHEST,BENCH

cross="psa.ex.barbell_back_squat"
single="psa.ex.single_arm_dumbbell_row"
days=["2026-12-20","2026-12-24","2026-12-30","2027-01-02"]
cases={
 "blind":(cross,None,85,[("rack-c","both",[3,5,8,7]),("rack-d","both",[11,12,12,13])]),
 "cross":(cross,None,70,[("rack","both",[6,9,10,8])]),
 "side":(single,BACK,17,[("bell","left",[8,10,11,13]),("bell","right",[14,12,10,None])]),
 "left_only":(single,BACK,17,[("bell","right",[16,12,None,None]),("bell","left",[None,None,9,12])]),
 "rack_change":(BENCH,CHEST,65,[("rack-a","both",[10,11,None,None]),("rack-b","both",[None,None,7,9])]),
 "machines":(BENCH,CHEST,65,[("rack-a","both",[6,7,9,12]),("rack-b","both",[14,13,11,10])]),
}
def dump(p,data):
    raw=json.dumps(data,ensure_ascii=False,indent=2,default=str).encode()
    p.write_bytes(gzip.compress(raw) if p.name.endswith(".gz") else raw)

def make(repo,name):
    ex,target,load,series=cases[name]
    svc=TrainingService(repo)
    typ="dumbbell" if ex==single else "barbell"
    with training_clock("2026-12-01T10:00:00+08:00"):
        for k in sorted({row[0] for row in series}):
            svc.create_equipment(k,typ,equipment_id=k)
    raw=[]
    dates=["2026-12-15","2026-12-22","2026-12-29","2027-01-03"] if name=="blind" else days
    for index,day in enumerate(dates):
        start=datetime.fromisoformat(day+"T18:00:00+08:00")
        with training_clock(start) as clock:
            session=svc.start_session("跨年合成史",started_at=start.isoformat(),
                session_goals={"muscle_target_ids":[target]} if target else None)
            for pos,(device,side,sequence) in enumerate(series):
                reps=sequence[index]
                if reps is None:continue
                base={**_condition(BENCH),"equipment_type":typ,"equipment_instance_id":device,"side":side}
                if ex==single:
                    base.update(load_basis="single_implement_kg",repetition_semantics="per_side",settings={"support":"inclined"})
                if ex==cross:
                    base["settings"]={"stance":"standard"}
                plan=_selection(target,1 if not pos else None) if target else {}
                plan["sets"]=[dict(load_basis=base["load_basis"],load_value=load,load_unit="kg",reps_min=8,reps_max=12,rir=2)]
                item=svc.add_exercise(session["id"],ex,base,plan,populate_sets=False)
                at=start+timedelta(minutes=4+pos*4)
                clock[0]=at-timedelta(minutes=1)
                draft=svc.add_set(item["id"],dict(set_type="work",completion_state="draft",reference_set=pos==0))
                clock[0]=at+timedelta(seconds=40)
                r=svc.edit_set(draft["set_uuid"],dict(completion_state="completed",reps=reps,rir=2,load_unit="kg",load_value=load,
                    quality_status="acceptable",pain_flag=False,started_at=at.isoformat(),ended_at=clock[0].isoformat()),base_revision=draft["revision"])
                raw.append(dict(day=day,identity=r["set_uuid"],revision=r["revision"],exercise=ex,session=session["id"],
                    instance=item["id"],device=device,side=side,load=load,reps=reps,goal=target,ended=r["ended_at"]))
            clock[0]+=timedelta(minutes=5)
            svc.end_session(session["id"],ended_at=clock[0].isoformat())
    return raw

def run(folder,name):
    out=folder/name
    out.mkdir(parents=True)
    with TemporaryDirectory() as tmp,chdir(tmp),closing(Repository(Path(tmp)/"demo.sqlite3")) as repo:
        raw=make(repo,name)
        dump(out/"raw.json",raw)
        cut="2027-01-03T23:59:59+08:00"
        all_reports=[]
        for kind in ("week","month"):
            with patch("healthzip.workflows.period_report.datetime",_clock(cut)):
                doc=create_report(repo,dict(cutoff_time=cut,timezone="Asia/Shanghai",selection_context={}),
                    period=kind,report_month="2027-01" if kind=="month" else None,include_details=True)
            all_reports.append(doc)
            (out/(kind+".md")).write_text(doc["markdown"])
            dump(out/(kind+".json.gz"),doc)
            s=doc["multi_period"]["observation_summary"]
            dump(out/(kind+"-summary.json"),s)
            print(name,kind,s.get("coverage"),s["brief"]["finding"][:370],flush=True)
            for scope in (s.get("graph") or {}).get("scopes",[]):
                print(scope.get("label"),scope.get("titles"))
                for row in scope["rows"]:
                    print(row["label"],row["last"],flush=True)
        results={}
        with closing(Repository(repo.path)) as other:
            svc=TrainingService(other)
            history=[svc.get_set(r["identity"]) for r in raw]
            dump(out/"records.json.gz",history)
            dump(out/"events.json",[dict(r) for r in other.rows("SELECT event_id,action,entity_id,status,recorded_at FROM training_event ORDER BY rowid")])
            for doc in all_reports:
                r=load_report(other,doc["report_id"],include_details=True)
                results[doc["period"]]={"id":doc["report_id"],"reopened_id":r["report_id"],"sha256":hashlib.sha256(r["markdown"].encode()).hexdigest(),
                    "frozen":r["markdown"]==doc["markdown"] and r["multi_period"]["observation_summary"]==doc["multi_period"]["observation_summary"]}
        dump(out/"receipt.json",results)

if __name__=="__main__":
    for k in sys.argv[2:] or cases:run(Path(sys.argv[1]).resolve(),k)
