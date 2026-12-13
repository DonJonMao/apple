"""Run from checkout root using PYTHONPATH=src:.:tools:tests/training python /path/to/verify_ui.py /path/to/chromium."""
from pathlib import Path
from contextlib import closing, chdir
from tempfile import TemporaryDirectory
import sys, os, json
from playwright.sync_api import sync_playwright
from training_reader_browser import (Repository, TrainingService, START, CHECK, training_clock, _save_state,
    seed_judgment_user, _items, BENCH, FLY, INCLINE, CHEST, isolated_app, BrowserCheck, clocked, read_issues, picture)

ROOT = Path.cwd()
OUT = Path(__file__).resolve().parent
DAYS = ('2026-11-16','2026-11-21','2026-11-25')

from datetime import datetime
from tests.weekly_fixture import END,ZONE
from unittest.mock import patch
from tests.integration.test_monthly_followup_handoff import _clock
from tests.sleep_strength_fixture import import_sleep
from weekly_replay import issue,load_report,read_multi_period
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "localhost,127.0.0.1"
sys.path.insert(0,str(OUT.parent))
from plans_holdout.check import prepare as build_plan
plans=json.loads((OUT.parent/'plans_holdout/summary.json').read_text())
store=json.loads((OUT.parent/'rir_holdout/data.json').read_text())
HISTORY={k:v['inputs']['sessions'] for k,v in plans.items() if k in ('base','first','third','two','third_plain','gap')}
HISTORY.update({k:v["reps_each"] for k,v in store.items() if k in ('opposed','bench_up_only','opposed_reverse','turn_up','drop_then_rir')})
def prepare(repo,case):
        if case in plans:
            return build_plan(repo,case,issue=False)['session']
        v=store[case]
        reps,rir,sleep,with_week,target,days=[v[k] for k in ('reps_each','rir','sleep','with_week','plan','days')]
        svc=TrainingService(repo)
        items=_items((BENCH,INCLINE,FLY),CHEST)
        seed=seed_judgment_user(repo,publication_dates=days,bench=reps[0],incline=reps[1],fly=reps[2])
        for item in items:
            item['targets']['sets'][0].update(reps_min=target[0],reps_max=target[1])
        for i,day in enumerate(days):
            if True:
                with training_clock(day+'T20:00:00+08:00'):
                    for j,exercise in enumerate((BENCH,INCLINE,FLY)):
                        x=seed['records'][day][exercise]
                        svc.edit_set(x['set_uuid'],{'rir':rir[j][i]},base_revision=x['revision'])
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
        return session

def exercise_state(db,session):
    with closing(Repository(db)) as repo:
        now=TrainingService(repo).get_session(session['id'])
        return [{'index':i,'exercise':e['catalog_id'],'instance':e['id'],'rows':[
           {k:r.get(k) for k in ('set_uuid','planned','reps','revision','completion_state')} for r in e['sets']]}
                for i,e in enumerate(now['exercises'],1)]

def inspect(browser,case):
    dest=OUT/case
    dest.mkdir(exist_ok=True)
    with TemporaryDirectory() as temp:
        folder=Path(temp)
        db=folder/'.local/healthzip.sqlite3'
        with chdir(folder),closing(Repository(db)) as repo:
            session=prepare(repo,case)
        with isolated_app(ROOT,folder,script=clocked(ROOT,folder)) as base:
            ctx=browser.new_context(viewport={'width':390,'height':844}, timezone_id='Asia/Shanghai')
            ctx.route("http**/*", lambda r: r.continue_() if r.request.url.startswith(base+"/") else r.abort())
            page=ctx.new_page()
            errors=[]
            page.on('pageerror',lambda error:errors.append(str(error)))
            page.set_default_timeout(9000)
            ck=BrowserCheck(page,db,dest)
            try:
                page.goto(base+'/?workspace=strength')
                ck.wait(lambda:ck.testid("continue-training").is_visible(),'active session')
                ck.click('open-session')
                ck.wait(lambda:ck.testid('session-review').get_attribute('data-review-status')=='ready','ready')
                signed,=read_issues(db)
                assert signed['session_id']==session['id']
                screen=picture(ck,'review',390)
                txt=ck.testid('session-review').inner_text()
                (dest/'screen.txt').write_text(txt)
                target=plans[case]['card'] if case in plans else store[case]['signed']['today_reading']
                for part in ('headline','brief','action','body','followup','reassess'):
                    assert signed['today_reading'][part]==target[part],(case,part)
                pre=exercise_state(db,session)
                btn=ck.action('record-next').first
                label=btn.inner_text()
                aria=btn.get_attribute('aria-label')
                aria_snapshot=btn.aria_snapshot()
                sid=btn.get_attribute('data-set-id')
                instance=btn.get_attribute('data-id')
                ck.click('record-next')
                ck.wait(lambda:ck.frame.evaluate('document.activeElement.dataset.set')==sid,'same row focused')
                page.wait_for_timeout(500)
                ck.screenshot("record-390.png")
                (dest/'record.txt').write_text(ck.frame.locator('body').inner_text())
                focused=ck.frame.evaluate('document.activeElement.dataset.set')
                selected=next(e for e in pre if any(r['set_uuid']==focused for r in e['rows']))
                assert selected['instance']==instance
                expected=pre[0]['rows'][0]['set_uuid']
                assert pre[0]['exercise']==BENCH and focused==expected,(pre,focused)
                assert all(cell['completion_state']=='draft' for ex in pre for cell in ex['rows'])
                assert label in aria_snapshot, (label,aria_snapshot)
                post=exercise_state(db,session)
                assert pre==post
                assert not errors
                return dict(dates=DAYS,history_bench_incline_fly=HISTORY[case],questionnaire={'fatigue':0,'pain':'denied','muscle':'chest'},issued=signed['today_reading'],
                       expected_first_workset=expected,screen=screen,visible_text=txt,plan_before=pre,button_text=label,button_aria_label=aria,button_accessibility=aria_snapshot,focused_set=focused,
                       selected_position=selected['index'],selected_exercise=selected['exercise'],plan_after=post,unchanged=pre==post,errors=errors)
            except Exception:
                page.screenshot(path=str(dest/'error.png'))
                (dest/'error.txt').write_text(str(errors)+'\n'.join(f.locator('body').inner_text() for f in page.frames)+(folder/'synthetic-streamlit.log').read_text())
                raise
            finally:ctx.close()

with sync_playwright() as pw:
    br=pw.chromium.launch(executable_path=sys.argv[1],headless=True,args=['--no-sandbox','--disable-dev-shm-usage'])
    results=dict(synthetic=True,real_model_calls=0,check=CHECK,chromium=br.version,cases={})
    for case in HISTORY:
        data=inspect(br,case)
        results['cases'][case]=data
        (OUT/'receipt.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
        print(case,data['selected_position'],data['issued'],data['unchanged'],flush=True)
    br.close()
