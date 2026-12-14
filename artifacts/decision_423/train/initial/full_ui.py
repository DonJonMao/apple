import sys,os,json,traceback
from pathlib import Path
from contextlib import chdir,closing
from tempfile import TemporaryDirectory
from fixture import seed,PLAN,save_state,save_profile,synthetic_authority,TrainingService,Repository,events
from training_option_browser import select
from strength_workbench_browser_check import BrowserCheck,isolated_app
from training_reader_browser import read_issues
from playwright.sync_api import sync_playwright
root=Path(__file__).parent.resolve()
import inspect
assert Path(inspect.getfile(TrainingService)).resolve().is_relative_to(Path(os.environ["ROOT"])/"src"), inspect.getfile(TrainingService)
print(inspect.getfile(TrainingService),flush=True)
def test(browser,name,prev=False,area='肩',impact='卧推过程中疼痛，无法完成动作',authority=True):
    out=root/name;out.mkdir(exist_ok=True)
    result=dict(product=os.environ['HZ_V'],prior='form',preselected=prev,area=area,note=impact,synthetic_permission=authority,errors=[])
    with TemporaryDirectory(dir=root) as temp:
        folder=Path(temp);db=folder/'.local/healthzip.sqlite3'
        with chdir(folder),closing(Repository(db)) as repo:
            if authority:synthetic_authority(folder/'.local/knowledge','external_total_kg',actions=['double_progression'])
            save_profile(repo,{'training_goal':'strength'})
            svc=TrainingService(repo)
            src,rows=seed(svc)
            assert prev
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
                check.action('pre-state').first.click();page.get_by_text("训练前状态（可选）",exact=True).wait_for()
                select(page,"当前总体疲劳","无")
                select(page,'疼痛或不适','明确没有')
                page.get_by_role('button',name='保存当前状态').scroll_into_view_if_needed()
                check.screenshot('00a-prior.png')
                page.get_by_role('button',name='保存当前状态').click()
                page.get_by_text("已保存。", exact=True).wait_for()
                page.get_by_role('button',name='← 返回训练工作台').click();state('stale')
                check.click('refresh-advice');state('ready');page.wait_for_timeout(300)
                check.screenshot('00-before.png')
                result['review_before']=check.testid('today-reading').inner_text()
                check.action('pre-state').first.click();page.get_by_text("训练前状态（可选）",exact=True).wait_for()
                select(page,"当前总体疲劳","无")
                select(page,'疼痛或不适','有');select(page,'不适部位',area);select(page,'不适侧别','右侧')
                f=page.get_by_role('textbox',name='不适对动作的影响',exact=True)
                if impact:f.fill(impact);f.press('Tab');page.wait_for_timeout(650)
                page.get_by_role('button',name='保存当前状态').scroll_into_view_if_needed()
                check.screenshot('01-user-input.png')
                page.get_by_role('button',name='保存当前状态').click()
                page.get_by_text("已保存。", exact=True).wait_for()
                page.get_by_role('button',name='← 返回训练工作台').click();state('stale')
                check.screenshot('02-stale.png')
                result['stored_answers']=check.service_read(lambda svc:[dict(x) for x in svc.repo.rows('SELECT observed_at,fatigue,pain,muscle,side,movement_impact FROM subjective_log')])
                check.click('refresh-advice');state('ready');page.wait_for_timeout(300)
                result['review_after']=check.testid('today-reading').inner_text()
                check.screenshot('03-after-refresh.png')
                result['shortcut']=check.action('view-review-options').count()
                if result['shortcut']:check.click('view-review-options',inst)
                else:check.click('advice',inst)
                page.wait_for_timeout(250)
                result['detail']=check.frame.locator('#app').inner_text()
                result['buttons']=check.action('apply-review-option').count()
                check.screenshot('04-plan.png')
                if result['buttons']:
                    check.click('apply-review-option',uid)
                    result['receipt']=check.frame.locator('#app').get_attribute('data-last-receipt-status')
                    state('stale')
                    check.screenshot('05-adopted.png')
                r=check.service_read(lambda svc:svc.get_set(uid))
                result['plan_after']=r['planned'];result['actual']=[r['load_value'],r['reps'],r['rir']]
                result['events']=check.service_read(events)
                result['adoption']=check.service_read(lambda svc:[json.loads(x["result_json"])["adoption"] for x in svc.repo.rows("SELECT result_json FROM training_event WHERE action='apply_session_review_option' AND status='applied'")])
                print(name,result['shortcut'],result['buttons'],result.get('receipt'),result['events'],result['review_after'][:440],flush=True)
            except Exception as e:
                print(name,repr(e));traceback.print_exc();result['errors'].append(repr(e))
                page.screenshot(path=out/'failure.png')
                (out/'failure.txt').write_text('\n'.join(f.locator('body').inner_text() for f in page.frames))
            finally:
                (out/'receipt.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
                context.close()
cases={'full_ui_'+os.environ['HZ_V']:dict(prev=True)}
with sync_playwright() as api:
    b=api.chromium.launch(executable_path=os.environ['CHROME'],headless=True,args=['--no-sandbox'])
    for name in sys.argv[1:] or cases:test(b,name,**cases[name])
    b.close()
