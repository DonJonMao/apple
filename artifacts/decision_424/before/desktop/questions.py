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
from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import isolated_app
import os
app=Path(os.environ['ROOT']).resolve()
from healthzip.analytics.body_metrics import analyze_questions
from monthly_report_v3_browser import wrapper
cases={'differ':combo([(8,12,12),(9,11,12),(10,10,12),(11,9,12)]),'pain':series(BENCH,[8,9,10,12],flags=(0,0,0,1)),'abort':series(BENCH,[8,9,10,0]),'rebound':series(BENCH,[12,10,8,10])}
out=out/'questions';out.mkdir(exist_ok=True)
with TemporaryDirectory() as tmp:
 for i,(key,rows) in enumerate(cases.items()):
    w=Path(tmp)/key;w.mkdir()
    with chdir(w),closing(Repository(w/'.local/healthzip.sqlite3')) as repo:
        logs=seed(repo,rows)
        q=analyze_questions(repo,window_start="2026-11-01T00:00:00+08:00",window_end=MONTH_CUTOFF,cutoff_time=MONTH_CUTOFF,question_ids=['W1','W2','W4'])
        (out/(key+'.json')).write_text(json.dumps(dict(raw=logs,questions=q),ensure_ascii=False,indent=2,default=str))
        print(key,[(x['id'],x['observation'][:58],x['support'],x['counterevidence']) for x in q],flush=True)
 w=Path(tmp)/'differ'
 with isolated_app(app,w,script=wrapper(w,cutoff=MONTH_CUTOFF)) as base,sync_playwright() as pw:
    b=pw.chromium.launch(executable_path=os.environ['CHROME'],args=['--no-sandbox'])
    ctx=b.new_context(viewport=dict(width=1440,height=900),locale='zh-CN',timezone_id='Asia/Shanghai')
    ctx.route('http**/*',lambda r:r.continue_() if r.request.url.startswith(base+'/') else r.abort())
    p=ctx.new_page();p.set_default_timeout(9000)
    p.goto(base+'/?workspace=review')
    p.locator('footer.app-footer').wait_for(timeout=26000)
    for label in ['问题分析','本月']:
        p.get_by_role("radio",name=label,exact=True).first.locator('xpath=ancestor::label[1]').click();p.wait_for_timeout(1000)
        p.get_by_test_id('stStatusWidget').wait_for(state='hidden',timeout=16000)
    p.wait_for_timeout(410);p.screenshot(path=out/'differ.png')
    (out/'differ.txt').write_text(p.locator('body').inner_text())
    b.close()
