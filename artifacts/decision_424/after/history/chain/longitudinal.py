"""Three fresh reports on the same synthetic timeline, no external calls."""
from contextlib import chdir,closing
from pathlib import Path
from tempfile import TemporaryDirectory
import json
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from tests.muscle_judgment_fixture import INCLINE,CHEST,training_clock,seed_judgment_user
from tests.report_fixture_421 import issue,WEEK_CUTOFF
from tests.pretraining_fixture_419 import sign
from tests.integration.test_monthly_followup_handoff import _save_state
OUT=Path(__file__).resolve().parent
def run(case,rests,efforts=(2,2,2),values=(10,11,12),publish=True):
    out=OUT/case
    out.mkdir(exist_ok=True)
    with TemporaryDirectory() as t,chdir(t),closing(Repository(Path(t)/'synthetic.db')) as repo:
        svc=TrainingService(repo)
        seed=seed_judgment_user(repo,publication_dates=('2026-11-10','2026-11-16','2026-11-21','2026-11-25'),bench=[11]*4,incline=[13,12,10,8],fly=[10]*4,incline_last_after=10)
        initial,_=issue(repo,WEEK_CUTOFF)
        docs=[initial]
        result=[]
        for i,d in enumerate([5,12,19]):
            day=f'2026-12-{d:02d}'
            with training_clock(day+'T17:00:00+08:00'):
                session=svc.start_session(template_id=seed['templates'][CHEST])
            _save_state(repo,day+'T17:05:00+08:00',fatigue=0,pain='denied',muscle='chest')
            app=sign(repo,session,at=day+'T17:10:00+08:00',request_id=f'sim-{case}-{d}')
            for idx,(load,reps) in enumerate(((60,11),(20,values[i]))):
                row=session['exercises'][idx]['sets'][0]
                minute=13+5*idx
                with training_clock(f'{day}T17:{minute}:40+08:00'):
                    new=svc.edit_set(row['set_uuid'],dict(set_type='work',completion_state='completed',load_value=load,load_unit='kg',reps=reps,rir=(efforts[i] if idx else 2),started_at=f'{day}T17:{minute}:00+08:00',ended_at=f'{day}T17:{minute}:40+08:00',quality_status='acceptable',pain_flag=False,**(dict(rest_recorded_s=rests[i],rest_recorded_method='manual') if idx and rests[i] is not None else {})),base_revision=row['revision'])
            with training_clock(day+'T17:25:00+08:00'):svc.end_session(session['id'],ended_at=day+'T17:25:00+08:00')
            data=dict(day=day,reps=values[i],rest=rests[i],rir=efforts[i],before={k:v for k,v in app['today_reading'].items() if isinstance(v,str)})
            if publish or d==19:
                doc,s=issue(repo,f'2026-12-{d+1:02d}T23:59:59+08:00')
                docs.append(doc)
                x,=[x for x in s['actions'] if x['exercise_id']==INCLINE and x.get('prior_observation')]
                data.update(status=x['status'],question=x,brief=s['brief'])
                (out/(day+'.md')).write_text(doc['markdown'])
                print(case,day,x['status'],x['prior_observation']['baseline']['date'],s['brief']['finding'][:120],s['brief']['action'][:110],flush=True)
            result.append(data)
        from unittest.mock import patch
        from healthzip.workflows.period_report import create_report
        from healthzip.workflows.report_objects import read_multi_period
        from tests.integration.test_monthly_followup_handoff import _clock
        cutoff="2026-12-20T23:59:59+08:00"
        with patch("healthzip.workflows.period_report.datetime", _clock("2026-12-21T00:01:00+08:00")):
            monthly=create_report(repo,dict(cutoff_time=cutoff,timezone="Asia/Shanghai",selection_context={}),period="month",report_month="2026-12",knowledge_root=".local/knowledge")
        docs.append(monthly)
        (out/"month.md").write_text(monthly["markdown"])
        (out/"month.json").write_text(json.dumps(read_multi_period(repo,monthly,fields=("observation_summary",))["observation_summary"]["brief"],ensure_ascii=False,indent=2))
        assert all(load_report(repo,doc['report_id'])['markdown']==doc['markdown'] for doc in docs)
        (out/'timeline.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
        return result
if __name__=='__main__':
    for c,kwargs in {
        'always_blank':dict(rests=(None,)*3),
        'consistently_filled':dict(rests=(185,)*3),
        'fill_then_omit':dict(rests=(185,185,None)),
        'filled_no_intermediate_week':dict(rests=(185,)*3,publish=False),
        'rir_alone':dict(rests=(None,)*3,efforts=(0,0,0)),
        'fall_after_gain':dict(rests=(185,)*3,values=(10,11,9)),
        'fall_after_omit':dict(rests=(185,185,None),values=(10,11,9)),
        'fall_after_omit_no_intermediate_week':dict(rests=(185,185,None),values=(10,11,9),publish=False),
        'fall_after_gain_no_intermediate_week':dict(rests=(185,)*3,values=(10,11,9),publish=False),
        'all_blank_fall':dict(rests=(None,)*3,values=(10,11,9)),
        'rise_then_hold':dict(rests=(185,)*3,values=(10,10,10)),
    }.items():run(c,**kwargs)
