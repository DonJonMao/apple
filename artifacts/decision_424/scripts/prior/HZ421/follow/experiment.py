"""Use HealthZIP 4.21 services on isolated, synthetic data only. No model calls."""
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import chdir, closing
import json
from healthzip.training.service import TrainingService
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from tests.muscle_judgment_fixture import BENCH, INCLINE, FLY, CHEST, training_clock, seed_judgment_user
from tests.report_fixture_421 import issue, NEXT, WEEK_CUTOFF
from tests.pretraining_fixture_419 import sign
from tests.integration.test_monthly_followup_handoff import _save_state
OUT=Path(__file__).resolve().parent
days=('2026-11-10','2026-11-16','2026-11-21','2026-11-25')
def rest_data(value,method='manual'):
    if value is None:return {}
    return dict(rest_recorded_s=value,rest_recorded_method=method)
def run(case,prev=None,today=None,method='manual',rir=2,front=(60,11),rise=(10,)):
    with TemporaryDirectory() as t,chdir(t),closing(Repository(Path(t)/'fake.db')) as repo:
        svc=TrainingService(repo)
        seed=seed_judgment_user(repo,publication_dates=days,bench=[8,9,10,11],incline=[13,12,10,8],fly=[10]*4,incline_last_after=10)
        baseline=seed['records'][days[-1]][INCLINE]
        if prev is not None:
            with training_clock('2026-11-25T21:00:00+08:00'):
                baseline=svc.edit_set(baseline['set_uuid'],rest_data(prev),base_revision=baseline['revision'])
        prior,prev_s=issue(repo,WEEK_CUTOFF)
        seen=[baseline]
        for day,actual in zip(('2026-12-01','2026-12-03','2026-12-05')[-len(rise):],rise,strict=True):
            with training_clock(day+'T17:00:00+08:00') as clock:
                session=svc.start_session(template_id=seed['templates'][CHEST])
            for idx,(load,reps) in enumerate((front,(20,actual))):
                row=session['exercises'][idx]['sets'][0]
                minute=13+5*idx
                with training_clock(f'{day}T17:{minute}:40+08:00'):
                    new=svc.edit_set(row['set_uuid'],dict(set_type='work',completion_state='completed',
                            load_value=load,load_unit='kg',reps=reps,rir=(rir if idx else 2),
                            started_at=f'{day}T17:{minute}:00+08:00',ended_at=f'{day}T17:{minute}:40+08:00',
                            quality_status='acceptable',pain_flag=False,**(rest_data(today,method) if idx else {})),base_revision=row['revision'])
                if idx==1:seen.append(new)
            with training_clock(day+'T17:25:00+08:00'):
                svc.end_session(session['id'],ended_at=day+'T17:25:00+08:00')
        doc,s=issue(repo,NEXT)
        focus=[x for x in s['actions'] if x['exercise_id']==INCLINE and x.get('prior_observation')]
        assert len(focus)==1
        with training_clock('2026-12-08T17:00:00+08:00'):
            current=svc.start_session(template_id=seed['templates'][CHEST])
        _save_state(repo,'2026-12-08T17:05:00+08:00',fatigue=0,pain='denied',muscle='chest')
        r=sign(repo,current,at='2026-12-08T17:10:00+08:00',request_id=case)
        assert all(load_report(repo,f['report_id'])['markdown']==f['markdown'] for f in (prior,doc))
        data=dict(data=dict(previous_rest=prev,new_rest=today,new_method=method if today is not None else None,new_rir=rir,first_lift=front,incline=rise),week=s['brief'],followup=focus[0],actuals=[{k:p.get(k) for k in ['set_uuid','started_at','load_value','reps','rir','rest_recorded_s','rest_recorded_method','revision']} for p in seen],pre=r['today_reading'],reopened=True)
        (OUT/(case+'.md')).write_text(doc['markdown'])
        (OUT/(case+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2))
        print(case,focus[0]['status'],s['brief']['action'],r['today_reading']['action'],flush=True)
        return {k:data[k] for k in ['data','week','actuals']}|dict(status=focus[0]['status'],next={k:v for k,v in data['pre'].items() if isinstance(v,str)})
if __name__=='__main__':
    configs={'blank':{},'now180':dict(today=180),'now185':dict(today=185),'before180':dict(prev=180),'both180':dict(prev=180,today=180),'changed185':dict(prev=180,today=185),'same_value_different_method':dict(prev=180,today=180,method='timer'),'rir_and_rest':dict(today=185,rir=0),'rir_only':dict(rir=0),'front65':dict(front=(65,11)),'front50':dict(front=(50,6)),'rebound_lost':dict(rise=(10,8)),'rebound_held':dict(rise=(10,10)),'rebound_again':dict(rise=(10,8,10))}
    result={k:run(k,**v) for k,v in configs.items()}
    (OUT/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
