"""Read only existing synthetic downloads and receipts, using no product imports."""
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

browser, replay, output = map(Path, sys.argv[1:4])
initial = sys.argv[4:]==['--initial']
names = "M01 M04 M06 M07 X06 B05 third_target_counterexample same_day_reversal".split()
days = [1,5,10,16,21,25]
bench, incline, fly, pull, row, shoulder = "杠铃平板卧推 上斜哑铃卧推 绳索夹胸 高位下拉 坐姿绳索划船 坐姿哑铃推举".split()
loads = {bench:'合计外重60 kg',incline:'每只20 kg',fly:'第 4 档',pull:'第 5 档',row:'第 4 档',shoulder:'每只15 kg'}
normal = [8,9,10,12,10,8]
facts = {c: {bench:normal, incline:normal, fly:[12]*6} for c in names[:5]}
facts['M04'] = {bench:[8,9,10,10,11,12],incline:[12,11,10,10,9,8],fly:[12]*6}
facts['M06'] = {bench:[9]*6,incline:[12,12,12,12,9,8],fly:[12]*6}
facts['B05'] = {bench:[8,9,10,12],incline:[12,10,9,8],fly:[12]*4,pull:[9,10,10,11],row:[9,10,11,11]}
facts[names[-2]] = {bench:[10,11,12,12,10,8],pull:[10,11,12,12,10,8],shoulder:[8,9,10,10,11,12]}
facts[names[-1]] = {bench:[8,9,10,7]}
sleep = {'M01':[450,450,405,450,450,450],'M04':[450,450,405,450,450,450],
         'M06':[450,450,450,450,405,450],'M07':[], 'X06':[450,450,450,450,405,375], 'B05':[450,450,405,450]}
rhr = [60,60,59,60,68,70]
def js(path):
    return json.loads(path.read_text())
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def expected(c):
    entries = []
    for task, vals in facts[c].items():
        dates = days
        if c=='B05':
            dates = [3,10,17,24] if task in {pull,row} else [2,9,16,23]
        if c==names[-1]: dates = [1,2,3,3]
        for n,(d,reps) in enumerate(zip(dates,vals,strict=True)):
            hour = 8 if c==names[-1] and n<3 else 18
            minute = {bench:3,incline:8,fly:13,pull:3 if c=='B05' else 8,row:8,shoulder:13}[task]
            if c=='M06' and n>=4 and task in {incline,fly}: minute=21-minute
            entries.append((f"2026-11-{d:02d} {hour:02d}:{minute:02d}", task+"／1",loads[task],str(reps),"2"))
    return sorted(entries)

def review(c):
    folder = browser/c
    work = expected(c)
    known = {}
    src = None
    if c in names[:5]:
        src = replay / 'run1' / 'reports' / (c+'.md')
        inp = js(replay / 'run1' / 'inputs' / (c+'.json'))
        assert [x["minutes"] for x in inp["sleep"] if x["training_date"].startswith('2026-11')] == sleep[c]
        training = {day: session["records"] for day,session in inp['sessions'].items()}
    elif c=='B05':
        src = replay / 'bound1' / 'B05.md'
        inp = js(replay / 'bound1' / 'B05-input.json')
        training = inp['records'] | inp['back']
    elif c==names[-2]:
        src = replay / 'cross' / (c+'.md')
        assert [x['value'] for x in js(replay/'cross'/'receipt.json')[c]["body_inputs"]] == rhr
        training = {}
    else:
        training = {}
    for day,session in training.items():
        if not day.startswith('2026-11'): continue
        for original in session.values():
            known[original['set_uuid']] = (original['ended_at'],original['exercise_name'],int(original['reps']),original['revision'])
    body = dict(zip([2,9,16,23] if c=='B05' else days, sleep.get(c,rhr if c==names[-2] else [])))
    out = dict(work_sets=len(work),independent_body_dates=len(body),input_originals=len(known),views={})
    for v in js(folder/'receipt.json')['views']:
        width = v['width']
        file = folder/f"{width}-download.md"
        md=file.read_text()
        assert not v['errors'] and v['model_attempts']==0
        assert file.read_bytes()==(folder/f"{width}-generated-download.md").read_bytes()
        assert v['generated']['id']==v['history']['id']
        a={"sha256":sha(file),"id":v["history"]["id"]}
        for m in ('generated','history'):
            assert v[m]['download']['sha256']==sha(file)
            g=v[m]['geometry']
            boxes=g['boxes']
            for k in ('action','body','finding','safety','update'):
                assert boxes[k]['text'] in md,(c,k)
                if k!='update':
                    assert boxes[k]['visible'] and boxes[k]['bottom']<=g['height'] and boxes[k]['y']>=0
            a[m]={k:round(boxes[k]['bottom'],1) for k in ('action','safety','update')}
        if src:
            assert md.partition('<details>')[0]==src.read_text().partition('<details>')[0], c
            a["independent_replay_full_equal"]=md==src.read_text()
            if md!=src.read_text():
                # Report differences. Compare each non-identical line outside the independent sleep revision hash.
                diffs=[(x,y) for x,y in zip(md.splitlines(),src.read_text().splitlines(),strict=True) if x!=y]
                for x,y in diffs:
                    assert x.startswith('- health_sample:') and '主睡眠手表' in x
                    assert re.sub('修订 [0-9a-f]{64}','修订',x)==re.sub('修订 [0-9a-f]{64}','修订',y)
                a['distinct_sleep_revision_hashes']=len(diffs)
        else:
            assert js(replay/'timeline.json')['cases'][c]['fact_target'][0]['conclusion'] in md
        keyrows = [tuple(line.strip('|').split('|')) for line in md.partition("## 关键记录")[2].partition('<details>')[0].splitlines() if line.startswith('|20')]
        assert work==keyrows,(c,set(work)^set(keyrows))
        refs = re.findall(r'^- (\d+) · (\S+) · 原组 ([\da-f-]+) · 修订 (\d+) ·',md,re.M)
        assert len(refs)==len(work)
        originals={}
        for i,(idx,at,ref,rev) in enumerate(refs,1):
            assert i==int(idx)
            t,ex,_,rep,_=work[i-1]
            assert at[:16].replace('T',' ')==t and ref not in originals
            originals[ref]=(at,ex.removesuffix('／1'),int(rep),int(rev))
        if known: assert originals==known
        drill=v.get('drill',{})
        if not initial:
            assert drill and drill["action"]
        if drill:
            assert {r['ref'] for r in drill['originals']}==set(originals)
            for r in drill["originals"]:
                at,ex,rep,rev=originals[r["ref"]]
                assert (at[:10],at[11:16],ex,rep,rev)==(r["date"],r["time"],r["exercise"],r["value"],r["revision"])
            a['drilled_originals']=len(drill["originals"])
            if c=='M01':
                observed=[(r["date"],r["minutes"],r["value"]) for r in drill["body"]]
                assert observed==[("2026-11-05",450,9),("2026-11-10",405,10)]
                for r in drill["body"]:
                    for revision in r["revisions"]: assert revision["revision_sha256"] in md
            action = drill["action"]
            priority = {incline} if c in {"B05","M04","M06"} else {bench,pull} if c==names[-2] else {bench,incline}
            latest = {uid for uid,(at,task,rep,rev) in originals.items() if task in priority and not any(x[0]>at and x[1]==task for x in originals.values())}
            a["action_opened"]=action
            a["action_default_is_latest_priority"]=action["ref"] in latest
            a["latest_priority_refs"]=sorted(latest)
            if not initial:
                assert action["ref"] in latest
                assert originals[action["ref"]][1:] == (action["exercise"],action["value"],action["revision"])
                assert originals[action["ref"]][0][:16] == action["date"]+"T"+action["time"]
        observed={}
        for src_id, observed_at, arrival in re.findall(r'^- (health_sample:\d+) · [^\n]+? · 观测 (\S+) · 到达 (\S+)$',md,re.M):
            arrival=datetime.fromisoformat(arrival)
            assert datetime.fromisoformat(observed_at.replace("Z","+00:00"))<=arrival
            assert arrival.day in body and arrival.hour<18
            observed[src_id]=arrival.day
        assert sorted(observed.values())==sorted(body)
        if not initial and body:
            pair=drill["default_body"]
            assert len(pair)==2 and pair[-1]["record_ref"]==action["ref"]
            assert pair[0]["exercise"]==pair[1]["exercise"]
            for detail,day in zip(pair,list(body)[-2:],strict=True):
                assert detail["value"]==body[day]
                assert observed[detail["body_refs"][0]]==day
                assert detail["set_position"]==1
                assert detail["metric"]==("resting_heart_rate_bpm" if c==names[-2] else "main_sleep_minutes")
                at,task,rep,rev=originals[detail["record_ref"]]
                assert (at[:10],at[11:16],task,rev)==(detail["date"],detail["local_time"],detail["exercise"],detail["revision"])
            a["default_body"]=pair
        matches=set()
        for text in md.splitlines():
            if " 行 · health_sample:" not in text: continue
            p = re.fullmatch(r'- (.+)第 1 个工作组 · (静息心率|主睡眠)(共同变化|反例|对照) · (\S+) 至 (\S+)，(\d+)→(\d+) · 第 (\d+) → (\d+) 行 · (health_sample:\d+) → (health_sample:\d+)',text)
            task,metric,kind,l,r,u,w,x,y,s,t=p.groups()
            assert metric==('静息心率' if c==names[-2] else '主睡眠')
            before,after=work[int(x)-1],work[int(y)-1]
            assert before[1]==after[1]==task+"／1"
            assert (before[0][:10],after[0][:10])==(l,r)
            assert (observed[s],observed[t])==(int(l[-2:]),int(r[-2:]))
            assert (int(u),int(w))==(body[observed[s]],body[observed[t]])
            weakened=int(before[3])>int(after[3])
            shifted=int(u)<int(w) if c==names[-2] else int(u)>int(w)
            assert kind==("共同变化" if weakened and shifted else "反例" if weakened!=shifted else "对照")
            assert (task,observed[s],observed[t]) not in matches
            matches.add((task,observed[s],observed[t]))
        tasks=set(facts[c])-{pull,row} if c=='B05' else set(facts[c])
        assert matches=={(task,d,e) for task in tasks for d,e in zip(body,list(body)[1:])}
        a["body_pair_rows"]=len(matches)
        out["views"][width]=a
    return out

results={c:review(c) for c in names}
output.write_text(json.dumps(results,ensure_ascii=False,indent=2)+"\n")
for c,r in results.items():
    print(c,r['work_sets'],r['input_originals'],[(w,v["body_pair_rows"],v.get("action_default_is_latest_priority")) for w,v in r['views'].items()])
