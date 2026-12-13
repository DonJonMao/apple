"""Run from this directory with patched application, tests and tools available to Python. No real data."""
import gzip,json,os
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from datetime import datetime
from tests.muscle_judgment_fixture import BENCH, CHEST, INCLINE, FLY, _items, training_clock
from tests.integration.test_monthly_followup_handoff import _clock
from tests.sleep_strength_fixture import import_sleep
from tools.weekly_replay import issue
from tests.weekly_fixture import END,ZONE
import pretraining_replay as rpt
base=Path.cwd()
dates=('2026-11-10','2026-11-16','2026-11-21','2026-11-25')
rows={}
def run(db,key,values, *, prep=False,change=None,sleep=None,day=None):
    with closing(rpt.Repository(db)) as repo:
        seed=rpt.seed_judgment_user(repo,publication_dates=dates,bench=values[0],incline=values[1],fly=values[2],incline_last_after=10)
        svc=rpt.TrainingService(repo)
        if prep:
            with patch('healthzip.workflows.period_report.datetime',_clock(END)):
                prior=issue(repo,{'cutoff_time':END,'timezone':ZONE,'selection_context':{}})
                assert prior['markdown']
        if sleep:import_sleep(repo,datetime.fromisoformat('2026-12-05T17:00:00+08:00'),sleep)
        with training_clock('2026-12-05T17:00:00+08:00'):
            session=svc.start_session(template_id=seed['templates'][CHEST])
        if change:
            row=session['exercises'][0]['sets'][0]
            with training_clock('2026-12-05T17:01:00+08:00'):
                svc.update_set_target(row['set_uuid'],{**row['planned'],**change},base_revision=row['revision'])
        rpt._save_state(repo,'2026-12-05T17:05:00+08:00',fatigue=0,pain='denied',muscle='chest')
        return session
from contextlib import chdir
from playwright.sync_api import sync_playwright
from training_reader_browser import BrowserCheck, clocked, isolated_app, picture,read_issues
import sys
for key in list(os.environ):
    if key.startswith('HEALTHZIP_AI_'): del os.environ[key]
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
root=Path(os.environ['ROOT'])
cases=json.loads((base/'probes.json').read_text())
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True,executable_path=sys.argv[1],args=['--no-sandbox'])
    for name in ['plateauFalse', 'plateauTrue', 'turnFalse', 'turnTrue', 'dropFalse', 'below_range', 'above_range', 'in_range', 'steadyTrue']:
        a=cases[name]
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)
            db=folder/'.local/healthzip.sqlite3'
            out=base/'browser'/name
            out.mkdir(exist_ok=True,parents=True)
            with chdir(folder):
                session=run(db,name,a['reps'],prep=a['prior_report'],change=a['changed_plan'],sleep=a['sleep'])
            with isolated_app(root,folder,script=clocked(root,folder)) as url:
                ctx=browser.new_context(viewport={'width':390,'height':844},timezone_id='Asia/Shanghai')
                ctx.route("http**/*",lambda r:r.continue_() if r.request.url.startswith(url+'/') else r.abort())
                page=ctx.new_page()
                check=BrowserCheck(page,db,out)
                page.goto(url+'/?workspace=strength')
                check.wait(lambda:check.testid("continue-training").is_visible(),"active synthetic session")
                check.click("open-session")
                check.wait(lambda:check.testid('session-review').get_attribute('data-review-status')=='ready','local facts')
                s,=read_issues(db)
                assert s['session_id']==session['id']
                display=check.testid('session-review').inner_text()
                (out/'screen.txt').write_text(display)
                pic=picture(check,'review',390)
                result={'real_model_calls':0,'browser':browser.version,'issued':s['today_reading'],'first_plan':s['actions'][0]['original_plan'],'picture':pic}
                (out/'meta.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
                print(name,display[:130],flush=True)
                ctx.close()
    browser.close()
