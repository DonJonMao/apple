"""Zero history -> three free sessions via the UI. Simulated local dates, isolated browser and DB."""
from strength_workbench_browser_check import BrowserCheck,isolated_app
from playwright.sync_api import sync_playwright
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing,chdir
from healthzip.db.repository import Repository
from tests.report_fixture_421 import issue,WEEK_CUTOFF,MONTH_CUTOFF
import json,os,traceback
root=Path.cwd();out=Path(__file__).parent.resolve()/'free';out.mkdir(exist_ok=True)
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
    clock.write_text('2026-11-%02dT18:%02d:00+08:00'%(day,m))
 def snap(name,frame=True):
    p.wait_for_timeout(425);t=c.frame.locator('#app').inner_text() if frame else p.locator('body').inner_text()
    (out/f'{name}.txt').write_text(t)
    p.screenshot(path=out/f'{name}.png')
    print(name,t[:140].replace('\n',' '),flush=True)
 with isolated_app(root,work,script=script) as base:
    browser=pw.chromium.launch(executable_path=os.environ['CHROME'],args=['--no-sandbox'])
    ctx=browser.new_context(viewport=dict(width=1440,height=900),locale='zh-CN',timezone_id='Asia/Shanghai')
    ctx.route('http**/*',lambda r:r.continue_() if r.request.url.startswith(base+'/') else r.abort())
    p=ctx.new_page();p.set_default_timeout(8000)
    c=BrowserCheck(p,db,out); rec=[]
    try:
        day=18;stamp(0);p.goto(base);p.locator('footer.app-footer').wait_for()
        snap('empty',False)
        p.get_by_role('button',name='开始训练',exact=True).first.click()
        for day,rep in [(18,12),(21,10),(25,8)]:
            stamp(0)
            c.wait(lambda:c.testid('strength-home').is_visible());snap(f'{day}_home')
            c.testid('start-training').click();c.wait(lambda:c.testid('add-exercises').first.is_visible())
            c.testid('add-exercises').first.click();c.testid('catalog-search').fill('杠铃卧推')
            c.wait(lambda:c.frame.locator('.catalog-card').count()==1)
            c.frame.locator('.catalog-card').get_by_role('button',name='添加',exact=True).click()
            c.wait(lambda:c.frame.locator('.exercise-card').count()==1);c.idle();p.wait_for_timeout(650)
            snap(f'{day}_begin');s=c.active();row=s['sets'][0];uid=row['set_uuid']
            stamp(4);c.fill_row(uid,load='60',quantity=str(rep),rir='2');c.complete_row(uid)
            c.wait(lambda:c.active()['completed_sets']==1);c.idle()
            s=c.active();rec.append(dict(session=s['started_at'],condition=s['exercises'][0].get('condition'),row={k:s['sets'][0].get(k) for k in ['set_uuid','revision','load_value','load_unit','reps','rir','ended_at']}))
            (out/'rows.json').write_text(json.dumps(rec,default=str,ensure_ascii=False,indent=2))
            stamp(8);c.click('open-finish');c.click('confirm-end');c.wait(lambda:c.testid('training-detail').is_visible());snap(f'{day}_end')
            if day!=25:c.click('home')
        try:
            p.locator('.st-key-desktop_navigation').get_by_text('复盘',exact=True).click()
            p.get_by_text('复盘范围',exact=True).wait_for()
            p.get_by_role('button',name='生成当前周期复盘').first.wait_for(timeout=14000)
            snap('via_menu',False)
            p.get_by_role('button',name='生成当前周期复盘').first.click()
            p.locator('.hz-decisions').first.wait_for(timeout=22000)
            snap('generated',False)
        except Exception:traceback.print_exc()
        day=30;stamp(15)
        with chdir(work),closing(Repository(db)) as repo:
            docs={k:issue(repo,until)[0] for k,until in [('week',WEEK_CUTOFF),('month',MONTH_CUTOFF)]}
            for k,d in docs.items():(out/f'{k}.md').write_text(d['markdown'])
        for key,url in [('progress','progress'),('review','review'),('overview','overview')]+[(k,'review&report='+v['report_id']) for k,v in docs.items()]:
            p.goto(base+'/?workspace='+url);p.locator('footer.app-footer').wait_for(timeout=22000);snap(key,False)
    except Exception:
        traceback.print_exc()
        p.screenshot(path=out/'failed.png')
        print(p.locator('body').inner_text()[:300])
        try: print(c.frame.locator('#app').inner_text()[:300])
        except Exception: pass
        raise
    finally:browser.close()
