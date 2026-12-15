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
out=Path(sys.argv.pop(1)).resolve();out.mkdir()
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
def test(b,k,records):
    folder=out/k;folder.mkdir(exist_ok=True)
    with TemporaryDirectory() as tmp:
        work=Path(tmp);db=work/'.local/healthzip.sqlite3'
        with chdir(work),closing(Repository(db)) as repo:
            logs=seed(repo,records);(folder/'raw.json').write_text(json.dumps(logs,ensure_ascii=False,indent=2))
            doc=issue(repo,MONTH_CUTOFF)[0];(folder/'month.md').write_text(doc['markdown'])
        with isolated_app(app,work) as base:
            ctx=b.new_context(viewport={'width':390,'height':844},locale='zh-CN',timezone_id='Asia/Shanghai')
            ctx.route('http**/*',lambda rt:rt.continue_() if rt.request.url.startswith(base+'/') else rt.abort())
            p=ctx.new_page()
            for route in ['progress']:
                t=route.split('&')[0];p.goto(base+'/?workspace='+route)
                p.locator('footer.app-footer').wait_for(timeout=20000)
                p.wait_for_timeout(540)
                if t=='strength':
                    frame=p.frame_locator('iframe[title*="healthzip_strength_workbench"]').first
                    text=frame.locator('#app').inner_text(timeout=5000)
                else:text=p.locator('body').inner_text()
                target=p.locator("summary").filter(has_text="原组与修订").last
                target.click()
                uid=logs[-1]["uuid"]
                p.get_by_text(uid,exact=False).first.wait_for()
                text=p.locator('body').inner_text()
                assert uid in text and '修订 '+str(logs[-1]["revision"]) in text
                p.screenshot(path=folder/f'{t}.png')
                p.get_by_role('button',name='打开这场训练',exact=True).last.click()
                frame=p.frame_locator('iframe[title*="healthzip_strength_workbench"]').first
                frame.locator('[data-testid=training-detail]').wait_for(timeout=18000)
                (folder/'opened.txt').write_text(frame.locator('#app').inner_text())
                p.screenshot(path=folder/'opened.png')
                (folder/f'{t}.txt').write_text(text)
                print(k,t,text[:(440 if t=='progress' else 95)].replace('\n',' '),flush=True)
            ctx.close()
cases={'abort':series(BENCH,[8,10,0],dates=(20,24,27)),
       'gap':series(BENCH,[8,10,0,11],dates=(20,24,27,29)),
       'only_abort':series(BENCH,[0],dates=(27,)),
       'mixed_abort':series(BENCH,[(9,8),(10,9),(11,0)],dates=(20,24,27)),
       'limited':series(BENCH,[8,10,12],dates=(20,24,27),flags=(False,False,True))}
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.environ['CHROME'],args=['--no-sandbox'])
 for k in sys.argv[1:] or cases:
    try:test(b,k,cases[k])
    except Exception:raise
 b.close()
