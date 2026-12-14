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
if sys.argv[2]=='4.23':
    for case in ('affected','unrelated','uncertain'):
        d=ui(case)
        check(case+'关联',d['action_scope'][case])
        if case=='unrelated':
            check(case+'允许',d['plan_after']['load_value']==65 and d['buttons']==1 and '与本动作无关' in d['review_after'])
        else:
            check(case+'拒绝',not d['buttons'] and not d['events'] and '暂停进阶' in d['review_after'])
services=json.loads((out/'service.json').read_text())
assert len(services)==37
for n,d in services.items():
    if n.startswith('pain') and n!='pain_past':
        check(n+'影响未排除',not d['state']['candidate_permitted'] and not d['events'] and not d['visible'])
    if n in ['pain_past','stale_fatigue','sorest','denied_unknown','deny_after_known','RIR_zero','RIR_none','unknown_past','standing_off','one_end_upper','one_end_lower']:
        check(n+'禁止写入',not d['events'] and not any(o[3]=='saved' for o in d['accepted']))
    if n in ['soreness_unknown','upper_arms','deny_same_known','low_fatigue','rest_200']:
        check(n+'正常采纳',d['accepted'][0][:4]==[1,65,8,'saved'] and d['events']==['update_set_target','apply_session_review_option'])
    if n in ['rest_455','many_sources','many_sources_under','multiple_near','multiple_reps5']:
        check(n+'核对流程',d['accepted'][0][3]=='error' and sum(o[3]=='saved' for o in d['accepted'])<=1)
    if d['events']:
        saved=[o for o in d['accepted'] if o[3]=='saved']
        selected=saved[0][0]-1
        changed=d['after_plan'][selected]
        check(n+'写入目标唯一',len(saved)==1 and changed['load_value']==saved[0][1] and changed['reps_min']==changed['reps_max']==saved[0][2])
for n,ok in checks.items():print(n,'PASS' if ok else 'FAIL')
(out/'checks.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2))
assert all(checks.values())
