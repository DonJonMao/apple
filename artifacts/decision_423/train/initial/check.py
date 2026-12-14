from pathlib import Path
import json,sys
out=Path(sys.argv[1])
checks={}
def check(name,ok):
    checks[name]=bool(ok)
def ui(case):
    d=json.loads((out/case/'receipt.json').read_text())
    if d['errors'] or 'events' not in d: raise ValueError((case,d['errors']))
    check(case+'实际仍空',d['actual']==[None]*3)
    return d
for n in ['full_ui_'+sys.argv[2],'shoulder_prev','shoulder_only','chest_only','deltoid_only','shoulder_nopermit','shoulder_blank']:
    d=ui(n)
    check(n+'当前提示', '无相关不适' not in d['review_after']+d['detail'] and ('不适' in d['review_after']))
    check(n+'写入',not d['buttons'] and not d['events'] and d['plan_after']==d['plan_before'])
    if d['note']:check(n+'原话',d['note'] in d['review_after']+d['detail'])
for n in ['reps_6','reps_10']:
    d=ui(n)
    check(n+'先核对',d.get('checked_without_write') and d['adoption'][0]['plan_checked'])
    check(n+'文字','固定 12 次' in d['detail'] and '多 '+str(12-d['previous_input']['reps'])+' 次' in d['detail'])
    check(n+'采用后','当前计划（已采纳）' in d.get('after','') and '采纳前' in d.get('after',''))
    check(n+'正确写入一次', d['events']==['update_set_target','apply_session_review_option'] and d['plan_after']==dict(d['plan_before'],reps_min=12,reps_max=12))
services=json.loads((out/'service.json').read_text())
assert len(services)==37
for n,d in services.items():
    if n.startswith('pain') and n!='pain_past':
        check(n+'影响未排除',not d['state']['candidate_permitted'] and not d['events'] and not d['visible'])
    if n in ['pain_past','stale_fatigue']:check(n+'禁止写入',not d['events'])
for n,ok in checks.items():print(n,'PASS' if ok else 'FAIL')
(out/'checks.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2))
assert all(checks.values())
