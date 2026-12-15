from tests.muscle_judgment_fixture import BENCH, EQUIPMENT, training_clock, MONTH_CUTOFF,_condition
from tests.report_fixture_421 import issue
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from pathlib import Path
from contextlib import chdir,closing
from tempfile import TemporaryDirectory
from datetime import datetime,timedelta
import json
out=Path(__file__).resolve().parent/'controls';out.mkdir(exist_ok=True)
result={}
for mode in ['bare','basis','equipment','known','protocol','changed','weight']:
 with TemporaryDirectory() as tmp, chdir(tmp), closing(Repository(Path(tmp)/'ctrl.sqlite3')) as repo:
    svc=TrainingService(repo);key,kind,*_=EQUIPMENT[BENCH]
    with training_clock('2026-10-01T12:00:00+08:00'):
        for equip in (key,key+'-alternate'):svc.create_equipment(equip,kind,equipment_id=equip)
    result[mode]={'rows':[]}
    for day,reps in [(18,12),(21,10),(25,8)]:
        t=datetime.fromisoformat(f'2026-11-{day}T18:00:00+08:00')
        with training_clock(t) as clock:
            s=svc.start_session('平板卧推',started_at=t.isoformat())
            cond=_condition(BENCH,alternate=(mode=='changed' and day==25))
            if mode=='bare':cond={}
            if mode=='basis':cond={k:v for k,v in cond.items() if k in ('load_basis','load_basis_confirmed')}
            if mode=='equipment':cond={k:v for k,v in cond.items() if k in ('load_basis','load_basis_confirmed','equipment_instance_id','equipment_type')}
            if mode=='known':cond.pop('reference_protocol')
            a=svc.add_exercise(s['id'],BENCH,cond,populate_sets=False)
            r=svc.add_set(a['id'],dict(set_type='work',completion_state='draft'))
            clock[0]+=timedelta(minutes=4)
            d=svc.edit_set(r['set_uuid'],dict(completion_state='completed',load_value=(65 if mode=='weight' and day==25 else 60),load_unit='kg',reps=reps,rir=2),base_revision=r['revision'])
            result[mode]['rows'].append(dict(day=day,cond=a['condition'],reps=reps,load=d.get('load_value'),set_uuid=d['set_uuid']))
            clock[0]+=timedelta(minutes=4)
            svc.end_session(s['id'])
    doc,summary=issue(repo,MONTH_CUTOFF)
    (out/(mode+'.md')).write_text(doc['markdown'])
    result[mode]['headline']=doc['markdown'].splitlines()[10]
    print(mode, result[mode]['headline'][:98])
(out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str))
