import sys,os,json,traceback
from pathlib import Path
from contextlib import chdir,closing
from tempfile import TemporaryDirectory
from tests.integration.test_option_scope_422 import seed,PLAN,save_state,save_profile,synthetic_authority,TrainingService,Repository,events
from training_option_browser import select
from strength_workbench_browser_check import BrowserCheck,isolated_app
from training_reader_browser import read_issues
from playwright.sync_api import sync_playwright
root=Path(__file__).parent.resolve()
def test(browser,name,prev=False,area='肩',impact='卧推过程中疼痛，无法完成动作',authority=True):
    out=root/name;out.mkdir(exist_ok=True)
    result=dict(prior=prev,synthetic_permission=authority,errors=[])
    with TemporaryDirectory(dir=root) as temp:
        folder=Path(temp);db=folder/'.local/healthzip.sqlite3'
        with chdir(folder),closing(Repository(db)) as repo:
            if authority:synthetic_authority(folder/'.local/knowledge','external_total_kg',actions=['repetition_progression'])
            save_profile(repo,{'training_goal':'strength'})
            svc=TrainingService(repo)
            src,rows=seed(svc,(int(name.split('_')[1]),))
            if prev:save_state(repo,fatigue=0,pain='denied')
            uid=rows[0]['set_uuid']
            inst=rows[0]['session_exercise_id']
            result['previous_input']=dict(reps=src[0]['reps'],kg=src[0]['load_value'],rir=src[0]['rir'])
            result['plan_before']=rows[0]['planned']
        with isolated_app(Path(os.environ['ROOT']),folder) as base:
            context=browser.new_context(viewport={'width':390,'height':844})
            context.route('http**/*',lambda r:r.continue_() if r.request.url.startswith(base+'/') else r.abort())
            page=context.new_page();page.set_default_timeout(7000)
            page.on('pageerror',lambda e:result['errors'].append(str(e)))
            check=BrowserCheck(page,db,out)
            def state(status):
                check.wait(lambda:check.testid('session-review').get_attribute('data-review-status')==status,status)
            try:
                page.goto(base+'/?workspace=strength')
                check.wait(lambda:check.testid('continue-training').is_visible(),'active session')
                check.click('open-session');state('ready')
                check.screenshot('00-before.png')
                result['review_before']=check.testid('today-reading').inner_text()
                result['review_after']=check.testid('today-reading').inner_text()
                check.screenshot('03-after-refresh.png')
                result['shortcut']=check.action('view-review-options').count()
                if result['shortcut']:check.click('view-review-options',inst)
                else:check.click('advice',inst)
                page.wait_for_timeout(250)
                result['detail']=check.frame.locator('#app').inner_text()
                check.screenshot('04-plan.png')
                if check.action('check-option-plan').count():
                    check.click('check-option-plan',uid)
                    check.wait(lambda:check.action('apply-review-option').count()==1, "server plan check")
                    result['checked_without_write']=check.service_read(lambda svc: not events(svc) and svc.get_set(uid)['planned']==result['plan_before'])
                    check.screenshot('04b-checked.png')
                result['buttons']=check.action('apply-review-option').count()
                if result['buttons']:
                    check.click('apply-review-option',uid)
                    result['receipt']=check.frame.locator('#app').get_attribute('data-last-receipt-status')
                    state('stale')
                    page.evaluate("window.scrollTo(0,0)")
                    page.wait_for_timeout(350)
                    result['after']=check.frame.locator('#app').inner_text()
                    check.screenshot('05-adopted.png')
                r=check.service_read(lambda svc:svc.get_set(uid))
                result['plan_after']=r['planned'];result['actual']=[r['load_value'],r['reps'],r['rir']]
                result['events']=check.service_read(events)
                import gzip
                signed=read_issues(db)
                (out/'review.json.gz').write_bytes(gzip.compress(json.dumps(signed,ensure_ascii=False).encode()))
                (out/'review.txt').write_text(signed[-1]['today_reading']['action']+'\n'+signed[-1]['today_reading']['reason']+'\n'+signed[-1]['today_reading']['reassess']+'\n')
                result['receipts']=check.service_read(lambda svc:[dict(x) for x in svc.repo.rows(
                    "SELECT action,status,event_id,recorded_at,entity_id FROM training_event WHERE action LIKE '%session_review_option'")])
                result['adoption']=check.service_read(lambda svc:[json.loads(x["result_json"])["adoption"] for x in svc.repo.rows("SELECT result_json FROM training_event WHERE action='apply_session_review_option' AND status='applied'")])
                print(name,result['shortcut'],result['buttons'],result.get('receipt'),result['events'],result['review_after'][:440],flush=True)
            except Exception as e:
                print(name,repr(e));traceback.print_exc();result['errors'].append(repr(e))
                page.screenshot(path=out/'failure.png')
                (out/'failure.txt').write_text('\n'.join(f.locator('body').inner_text() for f in page.frames))
            finally:
                (out/'receipt.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
                context.close()
cases={'reps_6':dict(prev=True),'reps_10':dict(prev=True)}
with sync_playwright() as api:
    b=api.chromium.launch(executable_path=os.environ['CHROME'],headless=True,args=['--no-sandbox'])
    for name in sys.argv[1:] or cases:test(b,name,**cases[name])
    b.close()
