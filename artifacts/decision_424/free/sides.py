"""Two real choices in the UI. Previous sessions seeded with synthetic fixtures."""
from strength_workbench_browser_check import BrowserCheck,isolated_app
from playwright.sync_api import sync_playwright
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing,chdir
from healthzip.db.repository import Repository
from healthzip.training import TrainingService
import json,os,traceback,sys,hashlib,re
from healthzip.workflows.period_report import load_report
root=Path.cwd();out=Path(sys.argv[1]).resolve();out.mkdir(exist_ok=True,parents=True)
with TemporaryDirectory() as tmp,sync_playwright() as pw:
 work=Path(tmp);db=work/'.local/healthzip.sqlite3';clock=work/'date.txt';script=work/'clock_app.py'
 script.write_text(f"""
import runpy,importlib
from pathlib import Path
from datetime import datetime
from healthzip.training.semantics import timestamp as real_timestamp
import healthzip.training.service as service
import healthzip.training.session_review as session_review
clock=Path({str(clock)!r})
class FixedClock(datetime):
 @classmethod
 def now(cls,tz=None):
  value=datetime.fromisoformat(clock.read_text())
  return value.astimezone(tz) if tz else value.replace(tzinfo=None)
for name in ['healthzip.analytics.workspaces','healthzip.analytics.workspace_summary','healthzip.training.current','healthzip.ui.training_bridge','healthzip.workflows.period_report']:
 importlib.import_module(name).datetime=FixedClock
service.timestamp=session_review.timestamp=lambda value=None: real_timestamp(value) if value else clock.read_text()
runpy.run_path({str(root/'app.py')!r},run_name='__main__')
""")
 def stamp(m):
    clock.write_text('2026-01-01T18:%02d:00+08:00'%m)
 def save(name,data):
    (out/name).write_text(json.dumps(data,ensure_ascii=False,default=str,indent=2))
 def read():
    with closing(Repository(db)) as repo:
        svc=TrainingService(repo)
        result=[]
        for row in reversed(svc.list_sessions()):
            s=svc.get_session(row['id'])
            result.append(dict(session_uuid=s['session_uuid'],status=s['session_status'],template_id=s.get('template_id'),
                         started_at=s['started_at'],ended_at=s['ended_at'],
                         rows=[{k:r.get(k) for k in ('set_uuid','set_number','load_value','load_unit','reps','rir','revision','condition',
                             'planned','started_at','ended_at','available_at','completion_state')} for r in s['sets']]))
        return result
 def settle():
    p.wait_for_timeout(370)
    p.get_by_test_id('stStatusWidget').wait_for(state='hidden',timeout=25000)
    p.wait_for_timeout(200)
 def snap(name,frame=True,target=None):
    settle()
    if target:target.scroll_into_view_if_needed()
    body=(c.frame.locator('#app') if frame else p.locator('body')).inner_text()
    (out/(name+'.txt')).write_text(body)
    p.screenshot(path=out/(name+'.png'))
    if frame:
        if target:target.screenshot(path=out/(name+'-panel.png'))
        assert c.frame.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
    ledger.append(dict(name=name,db=read(),url=p.url,instant=clock.read_text()))
    save('ledger.json',ledger)
    print(name,flush=True)
    return body

 from tests.muscle_judgment_fixture import training_clock
 with closing(Repository(db)) as repo:
    svc=TrainingService(repo)
    exercise='psa.ex.single_arm_dumbbell_row'
    for idx,side in enumerate(['left','right']):
        with training_clock(f'2025-12-31T1{idx}:00:00+08:00'):
            ss=svc.start_session(name='年底同名哑铃')
            eq=svc.create_equipment('同名哑铃','dumbbell')
            instance=svc.add_exercise(ss['id'],exercise,{'side':side,'equipment_instance_id':eq['id'],
                'load_basis':'single_implement_kg','load_basis_confirmed':True,'settings_confirmed':True,
                'settings':{'description':'中立握'},'rom_protocol':'全程','repetition_semantics':'per_limb'})
        with training_clock(f'2025-12-31T1{idx}:04:00+08:00'):
            svc.add_set(instance['id'],{'completion_state':'completed','load_value':'12.5','load_unit':'kg','reps':10+idx})
            svc.end_session(ss['id'])
 with isolated_app(root,work,script=script) as base:
    browser=pw.chromium.launch(executable_path=os.environ['CHROME'],args=['--no-sandbox'])
    ctx=browser.new_context(viewport=dict(width=390,height=844),locale='zh-CN',timezone_id='Asia/Shanghai')
    ctx.route('http**/*',lambda r:r.continue_() if r.request.url.startswith(base+'/') else r.abort())
    p=ctx.new_page()
    p.set_default_timeout(8500)
    c=BrowserCheck(p,db,out)
    ledger=[];reports={};prior={};errors=[]
    p.on('pageerror',lambda e:errors.append(str(e)))
    try:
        day=18;stamp(0)
        p.goto(base)
        p.locator('footer.app-footer').wait_for()
        snap('00_overview',False)
        p.get_by_role('button',name='开始训练',exact=True).first.click()

        c.wait(lambda:c.testid('strength-home').is_visible())
        c.testid('start-training').click()
        c.wait(lambda:c.testid('add-exercises').first.is_visible())
        c.testid('add-exercises').first.click()
        c.testid('catalog-search').fill('单臂哑铃划船')
        c.wait(lambda:c.frame.locator('.catalog-card').count()==1)
        c.frame.locator('.catalog-card').get_by_role('button',name='添加',exact=True).click()
        c.wait(lambda:c.frame.locator('.exercise-card').count()==1)
        c.idle()
        panel=c.frame.locator('[data-testid^="free-record-"]').first
        text=snap('01_no_preselection',target=panel)
        assert not c.action('free-reuse').count()
        assert '左侧' in text and '右侧' in text
        choices=c.frame.locator('[data-free-source] option').all_inner_texts()
        assert len(choices)==3 and '同名哑铃 · 1' in text and '同名哑铃 · 2' in text
        left=next(k for k in choices if '左侧' in k)
        c.frame.locator('[data-free-source]').select_option(label=left)
        assert c.button('沿用所选条件').is_visible()
        snap('02_left',target=panel)
        uid=c.active()['sets'][0]['set_uuid']
        c.row(uid).locator('[data-field="reps"]').fill('9')
        c.click('free-reuse')
        c.wait(lambda:c.active()['sets'][0]['condition'].get('side')=='left')
        assert c.row(uid).locator('[data-field="reps"]').input_value()=='9'
        assert c.row(uid).locator('[data-field="load_value"]').input_value()==''
        assert c.row(uid).locator('[data-field="rir"]').input_value()==''
        snap('03_draft',target=panel)
        stamp(5)
        c.complete_row(uid)
        c.wait(lambda:c.active()['completed_sets']==1)
        stamp(7)
        c.click('open-finish')
        c.click('confirm-end')
        c.wait(lambda:c.testid('training-detail').is_visible())
        snap('04_complete')
        rows=[x['rows'][0] for x in read()]
        keys=[r['condition']['equipment_instance_id'] for r in rows]
        assert keys[0]==keys[2] and keys[1]!=keys[2]
        assert [r['reps'] for r in rows]==[10,11,9]
        assert all(r['rir'] is None for r in rows)
        assert rows[-1]['load_value'] is None
        assert not errors
    except Exception:
        (out/'failed.txt').write_text(p.locator('body').inner_text())
        p.screenshot(path=out/'failed.png')
        try:(out/'failed-frame.txt').write_text(c.frame.locator('#app').inner_text())
        except Exception:pass
        raise
    finally:
        save('errors.json',errors)
        browser.close()
