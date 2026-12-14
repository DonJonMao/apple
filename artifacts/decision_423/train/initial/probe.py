from tests.integration.test_option_scope_422 import *
from healthzip.ui.training_bridge import _session_review_reading
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
import json,traceback
root=Path(__file__).resolve().parent
def run(name,answers,sets=(12,),plans=None,patch=None,strategies=None,edit=None):
    with TemporaryDirectory(dir=root) as t,chdir(t),closing(Repository(Path(t)/'temp.sqlite3')) as repo:
        svc=TrainingService(repo)
        synthetic_authority(Path(t)/'.local/knowledge','external_total_kg',actions=strategies or ['double_progression'])
        save_profile(repo, {'training_goal':'strength'})
        src,rows=seed(svc,sets,plans or [PLAN]*len(sets))
        for s in answers:save_state(repo,**s)
        if patch:svc.edit_set(src[0]['set_uuid'],patch,base_revision=src[0]['revision'])
        review=issue(svc,rows[0]); act=review['actions'][0]
        view=_session_review_reading(svc.repo,svc.get_session(rows[0]["session_id"]),{})
        cands=existing_candidates(review['actions'],include_plan_checks=True)
        state=act['local_applicability']
        data={'name':name,'inputs':dict(answers=answers,sets=sets,plans=plans,patch=patch,strategies=strategies), 'state':{k:state[k] for k in ['status','action_scopes','candidate_permitted','limitations','pending']},'visible':view['review']['actions'][0]['option_selectors'], 'today':{k:v for k,v in review['today_reading'].items() if isinstance(v,str)},'panels':[(g['label'],g['panel']) for g in review['today_reading']['groups']], 'accepted':[]}
        if edit:save_state(repo,**edit)
        for cand in cands:
            req=command(review,cand['group_index'],cand['option_index'],checked_plan_candidate_id=cand['id'])
            result=send(svc,req)
            data['accepted'].append((cand['group_index']+1,cand['load'],cand['reps'],result.get('status'),result.get('message')))
        data['after_plan']=[svc.get_set(r['set_uuid'])['planned'] for r in rows]
        data['events']=events(svc)
        return data
if __name__=='__main__':
    allcases={}
    a=[dict(fatigue=0,pain='denied')]
    for s in ['肩','肘','胸','左胸','手臂','腕','腹','前臂','下背','右肩','左侧肩','胸大肌','左胸肌','右胸部','三角肌前束']:
        allcases['pain'+s]=dict(answers=[*a,dict(pain='reported',pain_muscle=s,movement_impact='卧推过程中疼痛，无法完成动作')])
    allcases.update({
    'sorest':dict(answers=[*a,dict(soreness=2,soreness_muscle='胸'),dict(soreness=0,soreness_muscle='左胸')]),
    'soreness_unknown':dict(answers=[*a,dict(soreness=0,soreness_muscle='左胸')]),
    'denied_unknown':dict(answers=[dict(fatigue=0,pain='denied',pain_muscle='胸肌')]),
    'upper_arms':dict(answers=[dict(fatigue=0,pain='denied',pain_muscle='背')]),
    'pain_impact':dict(answers=[*a,dict(pain='reported',pain_muscle='背',movement_impact='卧推过程中疼痛，无法完成动作')]),
    'deny_after_known':dict(answers=[dict(pain='reported',pain_muscle='左胸'),*a]),
    'deny_same_known':dict(answers=[dict(pain='reported',pain_muscle='左胸'),dict(pain='denied',pain_muscle='左胸',fatigue=0)]),
    'low_fatigue':dict(answers=[*a,dict(fatigue=2)]),
    'stale_fatigue':dict(answers=a,edit=dict(fatigue=4)),
    'RIR_zero':dict(answers=a,patch={'rir':0}),
    'RIR_none':dict(answers=a,patch={'rir':None}),
    'pain_past':dict(answers=a,patch={'pain_flag':True}),
    'unknown_past':dict(answers=a,patch={'pain_flag':None}),
    'rest_200':dict(answers=a,patch={'rest_recorded_s':200,'rest_recorded_method':'manual'}),
    'rest_455':dict(answers=a,plans=[dict(PLAN,rest_seconds=455)]),
    'many_sources':dict(answers=a,sets=[13,14,8,16],strategies=['double_progression','heavier_lower_reps','repetition_progression']),
    'many_sources_under':dict(answers=a,sets=[6,12,4,13],strategies=['double_progression','heavier_lower_reps','repetition_progression']),
    'multiple_near':dict(answers=a,sets=[8,10,12,14],strategies=['double_progression','heavier_lower_reps','repetition_progression']),
    'multiple_reps5':dict(answers=a,sets=[8,10,12,14,4],strategies=['double_progression','heavier_lower_reps','repetition_progression']),
    'standing_off':dict(answers=[dict(fatigue=0,pain="denied")],plans=[{'reps_max':12,'reps_min':8}]),
    'one_end_upper':dict(answers=a,plans=[{k:v for k,v in PLAN.items() if k!='reps_min'}]),
    'one_end_lower':dict(answers=a,plans=[{k:v for k,v in PLAN.items() if k!='reps_max'}])
    })
    results={}
    for k,ip in allcases.items():
        try:
            y=run(k,**ip);results[k]=y
            print(k,y['state']['status'],len(y['visible']),y['accepted'][:2],y['today'].get('action'))
        except Exception as e:print(k,repr(e));traceback.print_exc()
    (root/'service.json').write_text(json.dumps(results,indent=2,ensure_ascii=False))
