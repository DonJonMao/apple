"""New controlled cases. Pure synthetic, no remote model."""
import json
from unittest.mock import patch
from pathlib import Path
from contextlib import closing,chdir
from tempfile import TemporaryDirectory
from datetime import datetime
from tests.muscle_judgment_fixture import _items,BENCH,CHEST,INCLINE,FLY,training_clock,seed_judgment_user
from tests.weekly_fixture import END,ZONE
from tests.integration.test_monthly_followup_handoff import _clock,_save_state,CHECK,START
from tests.sleep_strength_fixture import import_sleep
from pretraining_replay import _sign
from weekly_replay import issue,load_report,read_multi_period,Repository
from healthzip.training.service import TrainingService
OUT=Path(__file__).resolve().parent
days=('2026-11-16','2026-11-21','2026-11-25')
def one(case,reps,target=(8,12),sleep=None,rir=(2,2,2),with_week=False):
    with TemporaryDirectory() as tmp,chdir(tmp),closing(Repository(Path(tmp)/'s.db')) as repo:
        svc=TrainingService(repo)
        items=_items((BENCH,INCLINE,FLY),CHEST)
        seed=seed_judgment_user(repo,publication_dates=days,bench=reps,incline=reps,fly=reps)
        for item in items:
            item['targets']['sets'][0].update(reps_min=target[0],reps_max=target[1])
        for i,day in enumerate(days):
            if rir[i]!=2:
                with training_clock(day+'T20:00:00+08:00'):
                    for x in seed['records'][day].values():
                        svc.edit_set(x['set_uuid'],{'rir':rir[i]},base_revision=x['revision'])
        data=dict(days=days,reps_each=reps,plan=target,sleep=sleep,rir=rir,with_week=with_week)
        if with_week:
            with patch('healthzip.workflows.period_report.datetime',_clock(END)):
                r=issue(repo,dict(cutoff_time=END,timezone=ZONE,selection_context={}))
            saved=load_report(repo,r['report_id'])
            assert saved['markdown']==r['markdown']
            s=read_multi_period(repo,saved,fields=('observation_summary',))['observation_summary']
            data.update(week=s['brief'],id=r['report_id'])
            (OUT/(case+'.md')).write_text(r['markdown'])
        if sleep is not None:
            import_sleep(repo,datetime.fromisoformat(START),sleep)
        with training_clock(START):
            temp=svc.create_template('合成计划',items,template_id='cx-plan',template_goals={'muscle_target_ids':[CHEST]})
            session=svc.start_session(template_id=temp['id'])
        _save_state(repo,'2026-12-05T17:05:00+08:00',fatigue=0,pain='denied',muscle='chest')
        data['signed']=_sign(repo,session,CHECK,case,OUT)
        reading=data['signed']['today_reading']
        print(case,reading['headline'],reading['action'],reading['body'],flush=True)
        return data
cases={}
for k,reps,kwargs in [
    ('level_after_drop',(12,6,6),dict(with_week=True)),
    ('level_alone',(6,6,6),dict(with_week=True)),
    ('level_after_drop_unissued',(12,6,6),dict()),
    ('lower_range',(12,6,6),dict(target=(5,7),with_week=True)),
    ('at_floor',(8,8,8),dict(with_week=True)),
    ('at_ceiling',(8,8,8),dict(target=(5,8),with_week=True)),
    ('under_target',(8,8,8),dict(target=(10,12),with_week=True)),
    ('steady_effort',(8,8,8),dict(rir=(3,3,3),with_week=True)),
    ('more_effort',(8,8,8),dict(rir=(3,2,0),with_week=True)),
    ('less_effort',(8,8,8),dict(rir=(0,2,3),with_week=True)),
    ('short_one_min',(12,10,8),dict(sleep=449)),
    ('normal_min',(12,10,8),dict(sleep=450)),
    ('short_many_min',(12,10,8),dict(sleep=225))
]:
    cases[k]=one(k,reps,**kwargs)
    (OUT/'data.json').write_text(json.dumps(cases,ensure_ascii=False,indent=2))
