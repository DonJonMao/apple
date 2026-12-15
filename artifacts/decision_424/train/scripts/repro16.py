"""One isolated new database per journey. Click generation, read immutable reports, record, finish, reopen."""
import sys, json, traceback, os
from pathlib import Path
from datetime import datetime
from contextlib import closing, chdir
from tempfile import TemporaryDirectory
from copy import deepcopy
from playwright.sync_api import sync_playwright
import monthly_report_v3_browser as web
from tests.decision_fixture_421 import (inputs, history_session, import_sleep, training_clock, BENCH, INCLINE, FLY,
     EQUIPMENT, WEEK_CUTOFF, MONTH_CUTOFF, START, _save_state)
from tests.integration.test_monthly_followup_handoff import CHECK
from healthzip.training.service import TrainingService
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from flow_420_browser import clock_app, state, week
from flow_422_browser import workout, inputs as fields, NEXT
from record_navigation_browser import landing, expected, write
from training_reader_browser import read_issues
from strength_workbench_browser_check import BrowserCheck, isolated_app
from decision_replay_419 import save_report, screen
from training_option_browser import select
# The service, questionnaire observation, and SQLite availability trigger must
# share one simulated business clock. Do not alter application decision logic.
QUESTIONNAIRE_CLOCK = """
import sqlite3
from healthzip import state_log
state_log.datetime = Clock
if not hasattr(state_log, "_unclocked_save_state"):
    state_log._unclocked_save_state = state_log.save_state
def clocked_save_state(repo, *args, **kwargs):
    instant = now()
    clock = sqlite3.connect(":memory:")
    def stamp(fmt, value):
        return clock.execute("SELECT strftime(?,?)", (fmt, instant if value == "now" else value)).fetchone()[0]
    repo.conn.create_function("strftime", 2, stamp)
    try:
        return state_log._unclocked_save_state(repo, *args, **kwargs)
    finally:
        repo.conn.create_function("strftime", 2, None)
        clock.close()
state_log.save_state = clocked_save_state
"""
ROOT=Path(os.environ["ROOT"])
OUT=Path(sys.argv[1]).resolve()
def history(repo,kind):
    i=inputs('A')
    if kind!='A':
        i['history']=[dict(day='2026-11-'+str(day),sleep=duration,sets={
            e:[dict(reps=x,rir=2) for x in (pair if e!=FLY else [12])] for e in [BENCH,INCLINE,FLY]})
            for day,duration,pair in zip([10,16,21,25],[450,420,450,450],[(8,12),(9,11),(10,10),(11,9)],strict=True)]
        for plan in i['plan'][:2]:
            if kind=='weight':
                plan['targets']['sets'][0]['load_value']=65 if plan['exercise_id']==BENCH else 20
            plan['targets']['sets']*=2
    svc=TrainingService(repo)
    with training_clock('2026-10-01T12:00:00+08:00'):
        for identity,kind,*_ in EQUIPMENT.values():svc.create_equipment(identity,kind,equipment_id=identity)
    records={}
    for x in i["history"]:
        if x["sleep"]:import_sleep(repo,datetime.fromisoformat(x["day"]+"T18:00:00+08:00"),x["sleep"])
        records[x["day"]]=history_session(svc,x,i["target"],i["history_rest"])
    return dict(inputs=i,records=records,reports={})
def begin(repo,data):
    i=data['inputs'];svc=TrainingService(repo)
    import_sleep(repo,datetime.fromisoformat(START),425)
    with training_clock(START):
        plan=svc.create_template('本次安排',deepcopy(i['plan']),template_goals={'muscle_target_ids':[i['target']]})
        data['session']=svc.start_session(template_id=plan['id'])
    _save_state(repo,'2026-12-05T17:05:00+08:00',**i['state'])
def panel(p,ctrl,refs,out,name):
    ctrl.focus();p.keyboard.press('Enter')
    dialog=p.locator('dialog[open]');dialog.wait_for()
    actual=dialog.locator('[data-ref]').evaluate_all('els=>els.map(e=>[e.dataset.ref,Number(e.dataset.revision)])')
    assert sorted(actual)==sorted(refs),(actual,refs)
    p.screenshot(path=out/(name+'.png'))
    (out/(name+'.txt')).write_text(dialog.inner_text())
    p.keyboard.press("Escape");dialog.wait_for(state="hidden")
    assert ctrl.evaluate("e=>e===document.activeElement")
    return actual
def publish(check,base,folder,data,kind,result):
    p,db,out=check.page,check.database,check.output
    for period,cut in [('week',WEEK_CUTOFF),('month',MONTH_CUTOFF)]:
        (folder/'instant.txt').write_text(cut)
        d=out/period;d.mkdir()
        p.goto(base+'/?workspace=review&report_mode='+period)
        p.get_by_role('button',name=('生成当前周期复盘' if period=='week' else '生成 2026-11 月报'),exact=True).click()
        article=p.locator('.hz-decisions[data-hz-report-id]');article.wait_for(timeout=90000)
        rid=article.get_attribute('data-hz-report-id')
        web.settled(p);screen(p,d,"generated")
        with closing(Repository(db)) as repo:
            report=data['reports'][period]=load_report(repo,rid)
            proof=save_report(repo,report,d)
        assert report['period']==period and datetime.fromisoformat(report['cutoff_time'])==datetime.fromisoformat(cut)
        frozen=web.ledger(db)
        rec=result[period]={'id':rid,'initial':article.inner_text(),'before':frozen}
        def originals(days,ex=None):
            return [[r['set_uuid'],r['revision']] for day in days for r in data["records"]["2026-11-"+str(day)] if not ex or r['condition']['exercise_id']==ex]
        if period=='week':
            if kind=='A':
                rec["last"]=panel(p,p.locator('.hz-week-row').nth(1),originals([21,25],INCLINE),d,'last')
            p.locator('.hz-toggle button').nth(1).click()
            rec['aligned']=article.inner_text()
            p.screenshot(path=d/'aligned.png')
            if kind=='A':
                rec['aligned_refs']=panel(p,p.locator('.hz-week-row').nth(1),originals([16,21,25],INCLINE),d,'aligned-sets')
                assert '少 2 次' in rec['initial'] and '低 3 次' in rec['aligned']
        elif kind=='A':
            p.locator('[data-date="2026-11-10"]').click()
            rec['day']=article.inner_text()
            rec['counterexample']=panel(p,p.locator('.hz-pair'),originals(['05',10]),d,'counter')
            assert ('405' in rec['day'] or '6:45' in rec['day']) and '9 次' in rec['day'] and '405' in (d/'counter.txt').read_text()
            if p.locator('.hz-back-month').count():p.locator('.hz-back-month').click()
            assert '夹胸持平' in article.inner_text()
        rec['download']=web.download_report(p,report["markdown"],d/'download.md')
        assert rec['download']['sha256']==proof['sha256'] and frozen==web.ledger(db)
        (out/(period+'.md')).write_text(report['markdown'])
        assert p.locator('[data-hz-review-model-calls]').get_attribute('data-hz-review-model-calls')=='0'
def b_flow(check,base,folder,data,result,kind):
    p,db,out=check.page,check.database,check.output
    p.goto(base+'/?workspace=strength')
    check.wait(lambda:check.testid('continue-training').is_visible(),'active')
    check.click('open-session')
    def status(key):
        check.wait(lambda:check.testid('session-review').get_attribute('data-review-status')==key,key)
    status('ready')
    (review,)=read_issues(db)
    write(out/'reading.json',review['today_reading'])
    result['initial']=check.testid('session-review').inner_text()
    (out/'reading.txt').write_text(result['initial'])
    check.screenshot('review-390.png')
    if kind in {'affected','unrelated'}:
        check.action('pre-state').first.click()
        select(p,'当前总体疲劳','无');select(p,'疼痛或不适','有');select(p,'不适部位','肩');select(p,'不适侧别','右侧')
        label='已确认不受影响的动作（可选）' if kind=='unrelated' else '本场哪些动作受影响（可选）'
        ctrl=p.get_by_role('combobox',name=label,exact=True)
        ctrl.wait_for()
        if ctrl.count():
            ctrl.click();p.get_by_role('option').filter(has_text='第 1 项').first.click();p.keyboard.press("Escape")
        p.wait_for_timeout(650);web.settled(p)
        (folder/"instant.txt").write_text("2026-12-05T17:11:00+08:00")
        p.screenshot(path=out/"answers.png")
        p.get_by_role("button",name="保存当前状态").click()
        p.get_by_text("已保存。",exact=True).wait_for()
        (folder/"instant.txt").write_text("2026-12-05T17:12:00+08:00")
        p.get_by_role('button',name='← 返回训练工作台').click();status('stale')
        check.click('refresh-advice');status('ready')
        result['review_after']=check.testid('session-review').inner_text()
        check.screenshot('refreshed.png')
        with closing(Repository(db)) as repo:
            answers=[dict(r) for r in repo.rows("SELECT * FROM subjective_log ORDER BY id")]
            versions=[dict(r) for r in repo.rows("SELECT * FROM source_revision WHERE table_name='subjective_log' ORDER BY revision_id")]
        write(out/"states.json",answers)
        write(out/"ledger.json",versions)
        reviews=read_issues(db)
        current=reviews[-1]
        result["state"]=state_after=current["actions"][0]["local_applicability"]
        result["updated_action"]=current["today_reading"]["action"]
        result["other_state"]=current["actions"][1]["local_applicability"]
        result["cutoff"]=current["cutoff_time"]
        result["checks"]["old_review_immutable"]=reviews[0]==review and current["review_id"]!=review["review_id"]
        pain=[r for r in answers if r["pain"]]
        assert [r["pain"] for r in pain]==["denied","reported"]
        answer=pain[-1]
        version=next(r for r in versions if str(r["record_id"])==str(answer["id"]))
        first=data["session"]["exercises"][0]["id"]
        link=json.loads(answer["action_scope_json"])
        result["checks"]["body_scope"]=(answer["muscle"],answer["side"])==("shoulders","right")
        result["checks"]["instance"]=link[kind]==[first] and link["session_id"]==data["session"]["id"] and state_after["instance_id"]==first
        result["checks"]["available_before_review"]=datetime.fromisoformat(review["cutoff_time"]) < datetime.fromisoformat(answer["observed_at"]) <= datetime.fromisoformat(version["available_at"]) <= datetime.fromisoformat(current["cutoff_time"])
        result["checks"]["updated_revision"]=any(r.get("source_revision_id")==version["revision_id"] and r.get("scope_status")==kind for r in state_after["observations"])
        check.click("advice",first)
        p.wait_for_timeout(300)
        result["first_detail"]=check.frame.locator("#app").inner_text()
        check.screenshot("updated-first.png")
        result["checks"]["second_unconfirmed"]=not result["other_state"]["candidate_permitted"] and bool(result["other_state"]["pending"])
        if kind=="affected":
            result["checks"]["limited"]=not state_after["candidate_permitted"] and "暂停进阶" in result["review_after"] and "自评无相关不适" not in result["review_after"]
        else:
            result["checks"]["unrelated"]=state_after["candidate_permitted"] and "与此动作无关" in result["first_detail"] and "上斜哑铃卧推" in result["updated_action"] and "暂停进阶" in result["updated_action"]
        assert all(result["checks"].values()), result["checks"]
        return
    initial=result['before']=state(db)
    exp=expected(data['session'],1,1);uid=exp['set']
    result['landing']=landing(check,'record-next','record',exp,result['checks'])
    assert all(not v for v in fields(check,uid).values())
    check.fill_row(uid,load='65' if kind=='weight' else '60',quantity='12',rir='2')
    check.screenshot('draft.png')
    if kind=='weight':
        p.reload();check.wait(lambda:check.row(uid).is_visible(),'draft')
        result['draft']=fields(check,uid)
        assert result['draft']['load_value']=='65' and state(db)==initial
        return
    (folder/'instant.txt').write_text('2026-12-05T17:14:40+08:00')
    check.click('complete-set',uid);status('locked')
    from flow_421_browser import save_time
    save_time(check,{'start':'2026-12-05T17:14:00+08:00','rest':None},'start',uid)
    result['next_group']=landing(check,'record-next','second',expected(data['session'],1,2),result['checks'])
    second=expected(data['session'],1,2)['set']
    assert all(not v for v in fields(check,second).values())
    (folder/'instant.txt').write_text('2026-12-05T17:25:00+08:00')
    check.click('open-finish');check.click('confirm-end')
    check.wait(lambda:check.testid('training-detail').is_visible())
    check.screenshot('finished.png')
    after=result['finished']=state(db)
    assert {k for k,v in after['sets'].items() if initial['sets'].get(k)!=v}=={uid}
    check.click('home')
    r=week(check,base,folder,out/'next',NEXT)['observation_summary']
    write(out/'next.json',r)
    result['follow']=[(a['exercise_id'],a['set_position'],a['status']) for a in r['actions']]
    assert [p['id'] for p in r['records'] if p['date']=='2026-12-05']==[uid]
    assert any(a['set_position']==2 and a['status']=='awaiting_observation' for a in r['actions'])
def run(browser,kind):
    out=OUT/kind;out.mkdir(parents=True)
    result=dict(checks={},screens={},errors=[],console=[],remote=[],kind=kind)
    with TemporaryDirectory() as td,chdir(td):
        folder=Path(td);db=folder/'.local/healthzip.sqlite3'
        with closing(Repository(db)) as repo:data=history(repo,kind)
        for k in ['inputs','records']:write(out/(k+'.json'),data[k])
        script=clock_app(ROOT,folder)
        script.write_text(script.read_text().replace("st.session_state.setdefault('review_period','本周')",""))
        if kind in {"affected","unrelated"}:
            script.write_text(script.read_text().replace("import runpy,importlib",QUESTIONNAIRE_CLOCK+"\nimport runpy,importlib"))
        with isolated_app(ROOT,folder,script=script) as base:
            ctx,p,errors=web.connect_page(browser,base,width=390)
            result['errors']=errors;p.set_default_timeout(15000)
            check=BrowserCheck(p,db,out)
            try:
                publish(check,base,folder,data,kind,result)
                with closing(Repository(db)) as repo:begin(repo,data)
                (folder/'instant.txt').write_text(CHECK)
                write(out/'session.json',data['session'])
                if kind=='A':workout(check,base,folder,data,result)
                else:b_flow(check,base,folder,data,result,kind)
                with closing(Repository(db)) as repo:
                    for k,report in data['reports'].items():
                        assert load_report(repo,report['report_id'])['markdown'].encode()==(out/k/'download.md').read_bytes()
                assert not errors and all(result['checks'].values()),result
                if (target:=os.getenv('ARCHIVE_FOLLOWUP')) and kind=="A":
                    from decision_compat_419 import snapshot
                    sealed=Path(target)
                    assert not sealed.exists()
                    web.copy_database(db,sealed)
                    write(out/"next"/"receipt.json",dict(workout=json.loads((out/"next"/"receipt.json").read_text()),end=snapshot(db)))
                result['completed']=True
                print(kind,'ok',flush=True)
            except Exception:
                p.screenshot(path=out/'error.png');(out/'error.txt').write_text(p.locator('body').inner_text())
                raise
            finally:
                write(out/'receipt.json',result);ctx.close()
with sync_playwright() as pw:
    browser=web.browser_launch(pw)
    for kind in sys.argv[2:] or ['A','B','weight','affected','unrelated']:run(browser,kind)
    browser.close()
