"""Run from app checkout with src, root and tests/training on PYTHONPATH. Outputs under script directory."""
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import chdir,closing
from datetime import datetime,timedelta
from tests.muscle_judgment_fixture import CHEST,BACK,BENCH,INCLINE,FLY,PULLDOWN,ROW,EQUIPMENT,training_clock,MONTH_CUTOFF,WEEK_CUTOFF
from tests.decision_fixture_421 import plan_items,import_sleep
from healthzip.training.service import TrainingService
from healthzip.db.repository import Repository
from tests.report_fixture_421 import issue
from healthzip.workflows.period_report import load_report
from healthzip.ui.report_graph import graph_html
import json,traceback,sys
out=Path(__file__).resolve().parent
def series(ex,ls,dates=(10,16,21,25),sl=None,load=None,rir=None,flags=None):
    return [dict(day=d,sets={ex:l if isinstance(l,tuple) else (l,)},sleep=sl[i] if sl else None,load=load[i] if load else None,rir=rir[i] if rir else 2,flags=flags[i] if flags else False) for i,(d,l) in enumerate(zip(dates,ls,strict=True))]
def combo(ls,dates=(10,16,21,25),sl=None,ex=(BENCH,INCLINE,FLY)):
    return [dict(day=d,sets={k:(v,) if not isinstance(v,tuple) else v for k,v in zip(ex,l,strict=True) if v is not None},sleep=sl[i] if sl else None) for i,(d,l) in enumerate(zip(dates,ls,strict=True))]
def seed(repo,records):
    svc=TrainingService(repo)
    with training_clock("2026-10-01T12:00:00+08:00"):
        for identity,kind,*_ in EQUIPMENT.values():svc.create_equipment(identity,kind,equipment_id=identity)
    logged=[]
    for d in sorted(records,key=lambda d:(d['day'] if isinstance(d['day'],tuple) else (d['day'],18))):
        day,hour=d['day'] if isinstance(d['day'],tuple) else (d['day'],18)
        start=datetime.fromisoformat(f'2026-11-{day:02d}T{hour:02d}:00:00+08:00')
        if d.get('sleep'):import_sleep(repo,start,d['sleep'])
        target=BACK if any(k in [ROW,PULLDOWN] for k in d['sets']) else CHEST
        with training_clock(start) as clock:
            s=svc.start_session('合成训练',started_at=start.isoformat(),session_goals={'muscle_target_ids':[target]})
            n=0
            for plan in plan_items(tuple(d['sets']),target,'180s'):
                e=plan['exercise_id']
                rows=d['sets'][e]
                plan['targets']['sets']*=len(rows)
                a=svc.add_exercise(s['id'],e,plan['condition'],plan['targets'],populate_sets=False)
                unit,weight=EQUIPMENT[e][-2:]
                for pos,reps in enumerate(rows,1):
                    at=start+timedelta(minutes=3+4*n)
                    clock[0]=at-timedelta(minutes=1)
                    dr=svc.add_set(a['id'],dict(set_type='work',completion_state='draft',reference_set=not n))
                    clock[0]=at+timedelta(seconds=40)
                    data=dict(completion_state='aborted' if reps==0 else 'completed',reps=reps,rir=d.get('rir',2),load_unit=unit,load_value=d.get('load') or weight,started_at=at.isoformat(),ended_at=clock[0].isoformat(),quality_status='acceptable' if not d.get('flags') else 'technique_limited',pain_flag=bool(d.get('flags')))
                    record=svc.edit_set(dr['set_uuid'],data,base_revision=dr['revision'])
                    logged.append(dict(**data,ex=e,set_position=pos,uuid=record["set_uuid"],revision=record["revision"],sleep=d.get("sleep")))
                    n+=1
            clock[0]+=timedelta(minutes=3)
            svc.end_session(s['id'],ended_at=clock[0].isoformat())
    return logged
sl=[450,420,450,450]
cases={
    'two_targets':series(BENCH,[10,8,7,6],sl=sl)+series(PULLDOWN,[6,8,10,12],(11,17,22,26)),
    'back_conflict':combo([((8,12),(9,9)),((9,11),(9,9)),((10,10),(9,9)),((11,8),(9,9))],sl=sl,ex=(PULLDOWN,ROW)),
    'chest_conflict':combo([((8,12),(8,12),12),((9,11),(9,11),12),((10,10),(10,10),12),((11,9),(11,9),12)],sl=sl),
    'two_sessions':series(BENCH,[8,10,12,6],dates=(17,21,(25,8),(25,18))),
    'same_time':series(BENCH,[8,10,12,6],dates=(17,21,(25,8),(25,8))),
    'gap_sleep':series(BENCH,[8,10,9,7],sl=[450,405,405,None]),
    'isolated_sleep':series(BENCH,[8,10,9,7],sl=[450,None,None,410]),
    'lost_position':combo([((9,10),12,11),((10,9),11,11),((11,8),10,11),((12,),9,11)],sl=sl),
    'interrupted':series(BENCH,[8,10,8,11],dates=(18,22,24,27),load=[60,60,65,60],sl=sl),
    'unusable_end':series(BENCH,[8,10,11,5],flags=[False,False,False,True],sl=sl),
    'unusable_middle':series(BENCH,[8,10,5,11],flags=[False,False,True,False],sl=sl),
    'timing_inversion':series(BENCH,[13,12,6,9],dates=(17,21,24,28),sl=sl),
    'equal_rebound':series(PULLDOWN,[12,10,8,12],sl=sl),
    'flat_ending':series(PULLDOWN,[12,10,8,8],sl=sl),
    'rir_drop':series(PULLDOWN,[8,9,10,11],sl=sl,rir=[3,2,1,0]),
    'zero':series(BENCH,[8,9,10,0],sl=sl),
    'zero_latest':series(BENCH,[8,9,10,0],dates=(16,21,24,27),sl=sl),
    'zero_mid':series(BENCH,[8,9,0,10],dates=(16,21,24,27),sl=sl),
    'gap_most':series(BENCH,[8,10,9,8,7,6,5],dates=(2,5,8,12,16,21,25),sl=[450,405,405,None,None,None,None]),
    'rebound_below':series(PULLDOWN,[13,12,7,9],sl=sl),
    'steady_drop':series(ROW,[10,10,10,8],sl=sl),
    'lost_rir':series(BENCH,[8,9,10,11],rir=[2,2,2,None],sl=sl),
    'opposite_scope':series(BENCH,[13,12,6,9],dates=(17,21,24,28),sl=sl)+series(PULLDOWN,[6,8,10,12],(11,17,22,26)), 
    'thin_week':series(BENCH,[12,10,11,8],dates=(1,6,13,25),sl=sl),
    'two_targets_changed':series(BENCH,[10,8,7,6],sl=sl,load=[60,60,60,65])+series(PULLDOWN,[6,8,10,12],(11,17,22,26)),
    'fast_flip':series(ROW,[8,9,10,6,8,11,11],dates=(2,8,14,17,21,24,27)),
    'uneven_trend':series(ROW,[8,10,6,9,9,8,9,10,8,8,7,9,10,11,12],dates=list(range(1,30,2))),
}
def dump(p,x):p.write_text(json.dumps(x,ensure_ascii=False,indent=1,default=str))
def run(k,ls):
    dest=out/k;dest.mkdir(exist_ok=True)
    dump(dest/'case.json',ls)
    with TemporaryDirectory(dir=out) as tmp,chdir(tmp),closing(Repository(Path(tmp)/'db.sqlite')) as repo:
        logged=seed(repo,ls);dump(dest/'raw.json',logged)
        for period,cutoff in [('week',WEEK_CUTOFF),('month',MONTH_CUTOFF)]:
            report,s=issue(repo,cutoff)
            hist=load_report(repo,report['report_id'])
            assert hist['markdown']==report['markdown']
            assert hist['multi_period']['observation_summary'].get('graph')==s.get('graph')
            (dest/f'{period}.md').write_text(report['markdown'])
            dump(dest/f'{period}.json',dict(graph=s.get('graph'),brief=s.get('brief')))
            if not s.get('graph'):
                print(k,period,'no graph',list(s),flush=True);continue
            (dest/f'{period}.html').write_text(graph_html(report,s))
            print(k,period, [(scope['label'],scope['titles'],str(scope.get('brief',''))[:60]) for scope in s['graph']['scopes']],s['brief']['action'][:96],flush=True)
if __name__=='__main__':
    for k in sys.argv[1:] or cases:
        try:run(k,cases[k])
        except Exception as e:print('ERROR',k,e,flush=True);traceback.print_exc()
