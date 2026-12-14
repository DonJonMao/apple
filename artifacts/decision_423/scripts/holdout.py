"""Check unseen trajectories against original signed training events. Paths must be new."""
from probe import (TemporaryDirectory,chdir,closing,Repository,Path,seed,series,combo,ROW,PULLDOWN,INCLINE,BENCH,issue,load_report,dump,sys,MONTH_CUTOFF,WEEK_CUTOFF)
dest=Path(sys.argv[1]).resolve()
dest.mkdir(parents=True)
cases={
    "split":combo([((11,6),(6,15)),((10,8),(9,12)),((9,9),(10,12)),((7,12),(14,9))],dates=(6,14,20,29),ex=(ROW,PULLDOWN)),
    "full":series(INCLINE,[12,10,7,5],(4,13,19,26),sl=[500,470,460,435]),
    "removed":series(INCLINE,[12,10,7,5],(4,13,19,26),sl=[500,470,None,435]),
    "break":series(ROW,[8,9,10,0,11],(3,11,(23,7),(23,20),28)),
    "isolated":combo([(7,9),(7,10),(8,11),(10,0)],dates=(4,16,21,27),ex=(INCLINE,BENCH)),
    "mixed":combo([(9,7),(10,7),(11,8),(0,10)],dates=(3,17,22,26),ex=(BENCH,INCLINE)),
}
for k,inputs in cases.items():
    out=dest/k;out.mkdir()
    with TemporaryDirectory() as temp,chdir(temp),closing(Repository(Path(temp)/'test.db')) as repo:
        raw=seed(repo,inputs)
        dump(out/'raw.json',raw)
        doc,s=issue(repo,MONTH_CUTOFF if k in ('full','removed') else WEEK_CUTOFF)
        g=s["graph"];scope=g["scopes"][0]
        dump(out/'graph.json',g)
        (out/'report.md').write_text(doc['markdown'])
        assert load_report(repo,doc["report_id"])["markdown"]==doc["markdown"]
        rows={(r["exercise_id"],r["position"]):r for r in scope["rows"]}
        if k=="split":
            expected={(ROW,1):-2,(ROW,2):3,(PULLDOWN,1):4,(PULLDOWN,2):-3}
            for key,delta in expected.items():
                a,b=[i for i in raw if (i["ex"],i["set_position"])==key][-2:]
                r=rows[key]["last"]
                assert r["delta"]==b["reps"]-a["reps"]==delta and r["refs"]==[a["uuid"],b["uuid"]]
        if k in ("full","removed"):
            row=rows[INCLINE,1]
            pairs=[[a["uuid"],b["uuid"]] for a,b in zip(raw,raw[1:]) if a["sleep"] and b["sleep"] and b["reps"]<a["reps"]]
            assert row["pairs"]==pairs and row["coverage"]["falls"]==3
            assert row["coverage"]["paired_falls"]==len(pairs)==(3 if k=="full" else 1)
            assert len(g["sleep"])==(4 if k=="full" else 3)
        if k=="break":
            assert rows[ROW,1]['last']['delta'] is None
            stop=raw[-2]["uuid"]
            assert g['marks'][stop]['local_time'].startswith("20:")
            assert scope['attempts'][0]['active'] is False and stop in scope["attempts"][0]["refs"]
            assert [raw[i]["uuid"] for i in [2,4]]==rows[ROW,1]["refs"]
        if k=="isolated":
            assert rows[INCLINE,1]["last"]["delta"]==2
            assert scope['attempts'][0]['refs'][0]==raw[-1]["uuid"] and scope["attempts"][0]["active"]
        if k=="mixed":
            assert rows[INCLINE,1]["last"]["delta"] is None and '组数变化' in rows[INCLINE,1]['last']['reason']
            assert scope['attempts'][0]['refs'][0]==raw[-2]["uuid"] and scope["attempts"][0]["active"]
        print(k,"PASS",scope["titles"],flush=True)
