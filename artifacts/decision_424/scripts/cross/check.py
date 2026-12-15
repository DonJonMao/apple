"""Audit calendar membership, raw identities, frozen originals and within-condition arithmetic."""
from pathlib import Path
import json,sys,gzip,hashlib
result={}
counts={"blind":(4,2),"cross":(2,1),"side":(3,1),"left_only":(2,1),"machines":(4,2),"rack_change":(2,1)}
for name,expected in counts.items():
    p=Path(sys.argv[1])/name
    raw=json.loads((p/"raw.json").read_bytes())
    by_id={r["identity"]:r for r in raw}
    store=json.loads(gzip.decompress((p/"records.json.gz").read_bytes()))
    receipts=json.loads((p/"receipt.json").read_bytes())
    checks={}
    checks["source"]=len(store)==len(raw) and all(
        (r["revision"],r["session_exercise_id"],r["side"],r["reps"],r["condition"]["equipment_instance_id"])==
        (q["revision"],q["instance"],q["side"],q["reps"],q["device"])
        for r,q in zip(store,raw,strict=True))
    checks["committed"]={r["entity_id"] for r in json.loads((p/"events.json").read_bytes()) if r["action"]=="edit_set" and r["status"]=="applied"}==set(by_id)
    diagnostics=[]
    for i,kind in enumerate(["week","month"]):
        def add(key,ok):
            checks[kind+"_"+key]=bool(ok)
        s=json.loads((p/(kind+"-summary.json")).read_bytes())
        freeze=receipts[kind]
        add("reopen",freeze["frozen"] and freeze["id"]==freeze["reopened_id"] and freeze["sha256"]==hashlib.sha256((p/(kind+".md")).read_bytes()).hexdigest())
        add("counts",s["coverage"]["recorded_work_sets"]==expected[i] and s["coverage"]["sessions"]==(2-i))
        scope=s["graph"]["scopes"][0]
        marks=s["graph"]["marks"]
        rows=scope["rows"]
        add("calendar",{j for row in rows for j in row["refs"]}=={r["identity"] for r in raw if r["day"]>=("2027-01-01" if i else "2026-12-28")})
        add("side_and_device",all(len({(by_id[j]["side"],by_id[j]["device"]) for j in row["refs"]})==1 for row in rows))
        add("no_imputation",all(by_id[j]["reps"]==marks[j]["value"] and by_id[j]["revision"]==marks[j]["revision"] for row in rows for j in row["refs"]) and not s.get("stopped_sets"))
        if name in ("cross","blind"):add("unassigned",scope["label"]=="按动作看")
        if i:
            add("month_not_week",all(r["last"]["delta"] is None for r in rows))
        elif name in ("side","machines","blind"):
            add("ambiguous_no_delta",all(r["last"]["delta"] is None for r in rows))
            add("separate_titles",len(rows)==2 and all(r["label"] in scope["titles"]["last"] for r in rows))
            add("own_last_source",all(r["last"]["refs"]==[r["refs"][-1]] for r in rows))
            add("repeat_instance_reason",all(
                ("重复" in r["last"]["reason"] or "实例" in r["last"]["reason"]) and
                "动作换序" not in r["last"]["reason"] for r in rows))
            for row in rows:
                r=row["last"]
                diagnostics.append(dict(label=row["label"],note=r["reason"],comparative_delta=r["delta"],
                  conditions=[[by_id[j][k] for k in ["day","side","device","reps"]] for j in r["refs"]]))
        else:
            latest=rows[0]["last"]
            add("matched_only",latest["delta"]=={"cross":-2,"left_only":3,"rack_change":2}[name] and latest["refs"]==[r["identity"] for r in raw[-2:]])
    result[name]=dict(checks=checks,pass_count=sum(checks.values()),total=len(checks),failures=[k for k,v in checks.items() if not v],excluded_adjacent_sources=diagnostics)
print(json.dumps(result,ensure_ascii=False,indent=2))
sys.exit(int(any(x["failures"] for x in result.values())))
