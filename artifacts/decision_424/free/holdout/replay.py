"""Synthetic counterfactuals through TrainingService, report issuance, and W1."""
from contextlib import chdir,closing
from datetime import datetime,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

from healthzip.analytics.body_metrics import analyze_questions
from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.training.daily_history import select_daily_history
from healthzip.workflows.period_report import load_report
from tests.muscle_judgment_fixture import training_clock,MONTH_CUTOFF
from tests.sleep_strength_fixture import import_sleep
from tests.report_fixture_421 import issue

out=Path(sys.argv[1]).resolve()
out.mkdir(exist_ok=True,parents=True)
results={}
bench='psa.ex.barbell_bench_press'
base=[(18,12,60),(21,10,60),(25,8,60)]
def save(name,data):
    (out/name).write_text(json.dumps(data,ensure_ascii=False,indent=2,default=str))

def observe(path,case,exercise,inputs):
    with closing(Repository(path)) as repo:
        svc=TrainingService(repo)
        current=svc.get_exercise(exercise)
        logged=svc.history_as_of(cutoff_time=MONTH_CUTOFF)
        instance={'catalog_id':exercise,'session_id':-1,'definition_version':current['definition_version'],
                  'condition':inputs[0]['condition']}
        history=select_daily_history(svc,instance,cutoff_time=MONTH_CUTOFF)
        questions=analyze_questions(repo,window_start='2026-11-01T00:00:00+08:00',window_end=MONTH_CUTOFF,
                                    cutoff_time=MONTH_CUTOFF,question_ids=['W1'])
        doc,summary=issue(repo,MONTH_CUTOFF)
        (out/(case+'.md')).write_text(doc['markdown'])
        save(case+'.json',dict(inputs=inputs,definition=current,raw=logged,history=history,
             questions=questions,report_id=doc['report_id'],summary=summary))
        rows=sorted((r for r in summary['records'] if r['exercise_id']==exercise),key=lambda r:r['date'])
        results[case]=dict(identity=exercise,definition_version=current['definition_version'],
            readings=[{k:r[k] for k in ('date','load','load_unit','load_basis','value','rir','comparison_eligible')} for r in rows],
            dates=[r['date'] for r in rows],counts=[r['value'] for r in rows],
            latest=[row['reps'] for row in history['records']],names=[r['exercise'] for r in rows],
            revisions=[r['revision'] for r in rows],sleep=sum(r.get('sleep') is not None for r in rows),
            series=[r['series_id'] for r in rows],
            snapshot_labels=[svc.get_session_exercise(r['session_exercise_id'])['definition_snapshot'].get('name_zh') for r in rows],
            states=[item['status'] for item in summary['actions'] if item['exercise_id']==exercise],
            question=questions[0]['observation'],headline=doc['markdown'].splitlines()[10])
        save('outcomes.json',results)
        print(case,results[case]['counts'],results[case]['states'],results[case]['headline'][:130],flush=True)
        return doc['report_id']

def run(case,path):
    exercise={'assisted':'psa.ex.assisted_pull_up','bodyweight':'psa.ex.pull_up',
              'reps_only':'psa.ex.push_up','renamed':'custom.control.press'}.get(case,bench)
    with closing(Repository(path)) as repo:
        svc=TrainingService(repo)
        with training_clock('2026-11-01T12:00:00+08:00'):
            if case=='renamed':
                svc.create_exercise('卧推自定义原名','repetitions','barbell','external_total_kg',exercise_id=exercise)
            definition=svc.get_exercise(exercise)
            kind=definition['equipment_type']
            basis=definition['default_load_basis']
            machine=svc.create_equipment('合成设备',kind,equipment_id='device') if case!='reps_only' else None
            condition={} if case=='reps_only' else dict(equipment_instance_id=machine['id'],load_basis=basis,
                 load_basis_confirmed=True,side='both',repetition_semantics='simultaneous',rom_protocol='full',
                 settings={'grip':'normal'},settings_confirmed=True)
        inputs=[]
        for day,n,load in (base[::-1] if case=='reversed' else base):
            if case=='renamed' and day==25:
                with training_clock('2026-11-24T12:00:00+08:00'):
                    svc.update_exercise(exercise,{'name_zh':'卧推自定义新名'},base_revision=definition['revision'])
            at=datetime.fromisoformat(f'2026-11-{day}T18:00:00+08:00')
            if case in ('bodyweight','reps_only'):load=None
            if case=='assisted':load=15
            if case=='weight_back' and day==21:load=65
            value=dict(completion_state='completed',reps=n)
            if case!='reps_only':value['rir']=2
            if load is not None:value.update(load_value=load,load_unit='kg')
            with training_clock(at) as clock:
                session=svc.start_session(name='独立核对')
                item=svc.add_exercise(session['id'],exercise,condition)
                row=svc.add_set(item['id'],{'completion_state':'draft'})
                clock[0]+=timedelta(minutes=4)
                latest=svc.edit_set(row['set_uuid'],value,base_revision=row['revision'])
                clock[0]+=timedelta(minutes=3)
                svc.end_session(session['id'])
            payload=dict(at=at.isoformat(),exercise=exercise,condition=condition,actual=value)
            if case=='sleep_only':
                payload['sleep']=import_sleep(repo,at,{18:460,21:450,25:410}[day])
            inputs.append(payload)
        if case=='unrelated':
            with training_clock('2026-11-26T10:00:00+08:00'):
                s=svc.start_session(name='无关计时')
                x=svc.add_exercise(s['id'],'psa.ex.plank',{})
                svc.add_set(x['id'],dict(completion_state='completed',duration_s=41))
                svc.end_session(s['id'])
                inputs.append(dict(at='2026-11-26T10:00:00+08:00',exercise='psa.ex.plank',duration_s=41))
    rid=observe(path,case,exercise,inputs)
    if case!='known':return
    with closing(Repository(path)) as repo,training_clock('2026-11-27T11:00:00+08:00'):
        change=TrainingService(repo).edit_set(latest['set_uuid'],{'reps':13},base_revision=latest['revision'])
    inputs.append(dict(revised=change['set_uuid'],reps=13,at='2026-11-27T11:00:00+08:00'))
    rid2=observe(path,'replacement',exercise,inputs)
    with closing(Repository(path)) as repo,training_clock('2026-11-28T11:00:00+08:00'):
        reverted=TrainingService(repo).undo_event(change['event_id'],base_revision=change['revision'])
        assert latest['set_uuid']==reverted['set_uuid'] and latest['ended_at']==reverted['ended_at']
    inputs.append(dict(undo=change['event_id'],at='2026-11-28T11:00:00+08:00'))
    observe(path,'undo',exercise,inputs)
    with closing(Repository(path)) as repo:
        for name,r in [('known',rid),('replacement',rid2)]:
            assert load_report(repo,r)['markdown'].encode()==(out/(name+'.md')).read_bytes()

for case in ['known','reversed','unrelated','sleep_only','weight_back','assisted','bodyweight','reps_only','renamed']:
    with TemporaryDirectory() as d,chdir(d):run(case,Path(d)/'holdout.sqlite3')
for case,result in results.items():
    assert result['counts']==[12,10,13 if case=='replacement' else 8]
    assert result['latest']==result['counts'][-1:]
    assert result['dates']==results['known']['dates']
for case in ['reversed','unrelated','undo','sleep_only','renamed']:
    assert results[case]['readings']==results['known']['readings']
    assert results[case]['states']==results['known']['states']
assert results['sleep_only']['sleep']==3 and not results['known']['sleep']
assert results['undo']['revisions']==[2,2,4] and results['replacement']['revisions']==[2,2,3]
for case in ['known','reversed','unrelated','undo','sleep_only','renamed','assisted','bodyweight']:
    assert '从 12 次回落到 8 次' in results[case]['headline']
assert '从 10 次回升至 13 次' in results['replacement']['headline']
assert '最近 +3 次' in results['replacement']['question'] and '最近 -2 次' in results['undo']['question']
assert results['renamed']['snapshot_labels']==['卧推自定义原名','卧推自定义原名','卧推自定义新名']
assert len(set(results['renamed']['series']))==1
assert all(r['rir'] is None for r in results['reps_only']['readings'])
assert '暂不比较' in results['reps_only']['question']
assert results['renamed']['definition_version']==1
assert [r['load'] for r in results['weight_back']['readings']]==[60,65,60]
a,b,c=results['weight_back']['series']
assert a==c and a!=b and '重量有变化，暂不比较' in results['weight_back']['question']
assert '助力15 kg' in results['assisted']['question'] and '无外加负荷' in results['bodyweight']['question']
assert all(r['load_basis']=='assistance_setting' and r['load']==15 for r in results['assisted']['readings'])
for case in ['reps_only','bodyweight']:
    assert all(r['load'] is None for r in results[case]['readings'])
assert not any(r['comparison_eligible'] for r in results['reps_only']['readings'])
print('All assertions passed.')
