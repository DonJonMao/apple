"""Independent checks from IDs, occurrence times, revisions, completion states, and approved actions."""
from pathlib import Path
import hashlib,json,sys
root=Path(sys.argv[1])
out={}
def read(p,name):
    return json.loads((p/(name+".json")).read_bytes())
for kind in ["stop","recover","resume"]:
    p=root/kind
    r=read(p,"receipt")
    s=read(p,"summary")
    n=read(p,"next_summary")
    state=read(p,"state")
    expected=[8,9,10,0]+([11,12] if kind=="resume" else [11] if kind=="recover" else [0])
    records=r["records"]
    completed=[x for x in records if x["completion_state"]=="completed"]
    frozen={x["set_uuid"]:x for x in records}
    prev,blocked,latest=records[2]["set_uuid"],records[3]["set_uuid"],records[-1]["set_uuid"]
    valid=records[-2]["set_uuid"] if kind=="resume" else prev
    marks=s["graph"]["marks"]
    scope=s["graph"]["scopes"][0]
    checks={}
    checks["raw"]=[x["reps"] for x in records]==expected and all(float(x["load_value"])==60 and x["rir"]==2 and x["revision"]==2 for x in records)
    checks["history"]=all(q["revision"]==frozen[q["uuid"]]["revision"] and q["reps"]==frozen[q["uuid"]]["reps"] and q["completion_state"]==frozen[q["uuid"]]["completion_state"] for q in read(p,"inputs"))
    checks["date"]=[x["started_at"][:10] for x in records]==["2026-11-16","2026-11-21","2026-11-24","2026-11-27"]+(["2026-11-28"] if kind=="resume" else [])+["2026-12-02"]
    checks["released_set_ids"]=all(q["id"] in frozen and q["revision"]==frozen[q["id"]]["revision"] and frozen[q["id"]] in completed and q["value"]==frozen[q["id"]]["reps"] for summary in [s,n] for q in summary["records"])
    checks["frozen"]=all(r[x] for x in ["old_summary_equal","new_summary_equal","frozen_review_equal"])
    checks["downloads"]=all(hashlib.sha256((p/(name+".md")).read_bytes()).hexdigest()==r[d+"_hash"]==r["reopened_"+d] for name,d in [("week","old"),("next","new")])
    checks["events"]={x["entity_id"] for x in r["ledger"] if x["action"]=="edit_set" and x["status"]=="applied"}==set(frozen) and not any(x["action"] in ("update_set_target","apply_session_review_option") for x in r["ledger"])
    checks["original_coverage"]=s["coverage"]["recorded_work_sets"]==1+int(kind=="resume")
    checks["latest_attempt"]=marks.get(blocked,{}).get("revision")==2 and marks[blocked]["status"]=="中止，原因未记录" and marks[blocked]["value"]==0 and not marks[blocked]["comparison_eligible"]
    checks["paired_display"]=any(a["refs"]==[blocked,valid] and a["active"]==(kind!="resume") for a in scope.get("attempts",[]))
    checks["prior_id"]=n["actions"][0]["prior_observation"]["source_id"]==r["old_id"]
    checks["next_coverage"]=n["coverage"]["recorded_work_sets"]==int(kind!="stop")
    if kind!="resume":
        checks["blocked_before_next"]=not state["candidate_permitted"] and not r["candidates"] and blocked in state["record_refs"] and all(v in r["review"] for v in ["11/27","中止","暂停进阶"])
    if kind=="stop":
        text=(p/"next.md").read_text()
        checks["stop_only"]=any(x.get("id")==latest and x.get("revision")==2 and x.get("value")==0 for x in n.get("stopped_sets",[])) and latest in text
        checks["stop_notice"]="没有新记录" not in text and "中止" in n["brief"]["finding"] and "12/2" in n["brief"]["finding"] and "进阶" in n["brief"]["action"]
    else:
        last=n["graph"]["scopes"][0]["rows"][0]["last"]
        if kind=="recover":
            checks["no_join"]=last["delta"] is None and last["refs"]==[latest] and n["actions"][0]["status"]=="incompatible_conditions"
        else:
            checks["restored"]=state["candidate_permitted"] and "暂停进阶" not in r["review"] and "11 次" in r["review"]
            checks["new_segment"]=last["refs"]==[valid,latest] and last["delta"]==1 and n["actions"][0]["status"]=="observed_rise"
    out[kind]={"checks":checks,"failures":[k for k,v in checks.items() if not v],"passed":all(checks.values())}
print(json.dumps(out,ensure_ascii=False,indent=2))
sys.exit(int(any(not d["passed"] for d in out.values())))
