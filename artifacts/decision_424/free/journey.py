"""E using the review kit free.py clock. All writes, choices, corrections and reports are UI actions."""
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
    clock.write_text('2026-11-%02dT18:%02d:00+08:00'%(day,m))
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
 def radio(name):
    label=p.get_by_role('radio',name=name,exact=True).first.locator('xpath=ancestor::label[1]')
    if not label.is_visible() and name in ('本月','本周','周月复盘','问题分析'):
        p.get_by_role('button',name='复盘',exact=True).first.click()
        p.wait_for_timeout(350)
        if not label.is_visible() and name in ('本月','本周'):
            p.get_by_text('报告设置',exact=True).first.click()
    label.click()
    settle()
    p.keyboard.press('Escape')
    settle()
 def menu(name):
    p.get_by_role('button',name=re.compile('菜单 · ')).first.click()
    p.get_by_role('button',name=name,exact=True).last.click()
    settle()
 def data_report(rid):
    with closing(Repository(db)) as repo:return load_report(repo,rid)
 def download(page,button,path):
    with page.expect_download(timeout=20000) as d:
        page.get_by_role('button',name=button,exact=True).first.click()
    d.value.save_as(path)
    return path.read_bytes()
 def publish(period,tag):
    label='生成当前周期复盘' if period=='week' else '生成 2026-11 月报'
    generator=p.get_by_role('button',name=label,exact=True).first
    if not generator.is_visible():radio('本周' if period=='week' else '本月')
    displayed=p.locator('.hz-decisions[data-hz-report-id]').first
    prev=displayed.get_attribute('data-hz-report-id') if displayed.count() else None
    generator.click()
    if prev:
        p.wait_for_function("prev=>document.querySelector('.hz-decisions')?.dataset.hzReportId!==prev",arg=prev,timeout=40000)
    displayed.wait_for(timeout=70000)
    p.get_by_role('button',name='下载身体与力量联合报告',exact=True).first.wait_for(timeout=25000)
    settle()
    rid=displayed.get_attribute('data-hz-report-id')
    assert rid!=prev
    doc=data_report(rid)
    assert doc['period']==period
    snap(tag,False,target=displayed)
    data=download(p,'下载身体与力量联合报告',out/(tag+'.md'))
    assert doc['markdown'].encode()==data
    save(tag+'-projection.json',json.loads(displayed.get_attribute('data-hz-view')))
    reports[tag]=dict(rid=rid,period=period,cutoff=doc['cutoff_time'],sha256=hashlib.sha256(data).hexdigest())
    if tag.startswith('original'):
        with ctx.expect_page() as opened:
            p.get_by_role('link',name='打开这份冻结报告的链接').first.click()
        tab=opened.value
        tab.locator('.hz-decisions').first.wait_for(timeout=26000)
        prior[tag]=tab
    save('reports.json',reports)
 def choose(key,value):
    node=c.frame.locator('[data-condition="'+key+'"]')
    if node.evaluate('el=>el.tagName')=='SELECT':node.select_option(value)
    else:node.fill(value)
 def free(day,rep,index):
    stamp(0)
    c.wait(lambda:c.testid('strength-home').is_visible())
    c.testid('start-training').click()
    c.wait(lambda:c.testid('add-exercises').first.is_visible())
    c.testid('add-exercises').first.click()
    c.testid('catalog-search').fill('杠铃卧推')
    c.wait(lambda:c.frame.locator('.catalog-card').count()==1)
    c.frame.locator('.catalog-card').get_by_role('button',name='添加',exact=True).click()
    c.wait(lambda:c.frame.locator('.exercise-card').count()==1)
    c.idle()
    session=c.active()
    uid=session['sets'][0]['set_uuid']
    assert not session.get('template_id')
    assert not session['exercises'][0]['condition'].get('condition_key')
    panel=c.frame.locator('[data-testid^="free-record-"]').first
    row=c.row(uid)
    def actual():
        return [row.locator('[data-field="'+key+'"]').input_value() for key in ('load_value','reps','rir')]
    assert actual()==['','','']
    text=snap(f'{index}_before',target=panel)
    if index==1:
        assert '暂无上次实记' in text
    elif index<=4:
        assert '上次实记' in text and '补充条件' in text and not c.action('free-reuse').count()
    if index==5:
        c.click('free-reuse')
        assert actual()==['','',''] and c.active()['sets'][0]['reps'] is None
        snap('5_reuse_blank',target=panel)
    c.fill_row(uid,load='60',quantity=str(rep),rir='2')
    if index==1:
        assert '60 kg 指什么' in panel.inner_text()
        c.action('free-open').first.click()
        labels=c.frame.locator('[data-condition="load_basis"] option').all_inner_texts()
        assert labels==['不确定','外部总重','单边配重']
        snap('1_optional',target=panel)
        c.click('free-close')
    if index in (4,6):
        if index==4:
            c.button('补充条件').click()
            choose('load_basis','external_total_kg')
            choose('side','both')
            choose('repetition_semantics','simultaneous')
            choose('rom_protocol','触胸至伸直')
            choose('description','平凳、中握距')
        else:c.button('有变化').click()
        choose('equipment_instance_id','create')
        choose('new_equipment','杠铃 A' if index==4 else '杠铃 B')
        snap(f'{index}_form',target=panel)
        c.action('free-submit').first.scroll_into_view_if_needed()
        p.screenshot(path=out/f'{index}_confirmation.png')
        c.click('free-submit')
        c.wait(lambda:c.active()['sets'][0]['condition_key'] is not None,'conditions confirmed')
        assert actual()==['60',str(rep),'2']
        recorded=snap(f'{index}_recorded',target=panel)
        if index==6: assert '器械从 杠铃 A 换成 杠铃 B' in recorded
    stamp(4)
    c.complete_row(uid)
    c.wait(lambda:c.active()['completed_sets']==1)
    row=c.active()['sets'][0]
    assert (row['load_value'],row['load_unit'],row['reps'],row['rir'])==('60','kg',rep,2)
    if index<=3:assert row['load_basis']=='unknown' and not row.get('condition_key')
    if index>=4:assert row['load_basis']=='external_total_kg' and row['condition_key']
    stamp(8)
    c.click('open-finish')
    c.click('confirm-end')
    c.wait(lambda:c.testid('training-detail').is_visible())
    snap(f'{index}_finished')
    return uid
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
        for i,(day,rep) in enumerate(((18,12),(21,10),(25,8)),1):
            third=free(day,rep,i)
            if i<3:c.click('home')
        before=read()
        assert [x['rows'][0]['reps'] for x in before]==[12,10,8]
        c.action('progress').first.click()
        p.get_by_text('打开本次原始训练',exact=True).wait_for()
        snap('3_progress',False)
        menu('复盘')
        publish('week','original-week')
        publish('month','original-month')
        radio('问题分析')
        radio('本月')
        snap('3_questions',False)
        menu('训练')
        if p.get_by_text('打开本次原始训练',exact=True).count():
            p.get_by_text('打开本次原始训练',exact=True).click()
        c.wait(lambda:c.testid('training-detail').is_visible(),'third training detail')
        stamp(18)
        c.click('set-menu',third)
        c.click('edit-completed',third)
        c.row(third).locator('[data-field="reps"]').fill('7')
        c.complete_row(third)
        snap('3_corrected')
        revised=read()
        assert revised[-1]['rows'][0]['reps']==7 and revised[-1]['rows'][0]['ended_at']==before[-1]['rows'][0]['ended_at']
        for i,(day,rep) in enumerate(((26,10),(28,11),(30,12)),4):
            c.click('home')
            free(day,rep,i)
        actual=read()
        assert actual[:3]==revised
        keys=[s['rows'][0]['condition']['condition_key'] for s in actual]
        assert keys[:3]==[None]*3 and keys[3]==keys[4] and keys[4]!=keys[5]
        save('actual.json',actual)
        c.action('progress').first.click()
        p.get_by_text('打开本次原始训练',exact=True).wait_for()
        snap('6_progress',False)
        menu('复盘')
        if p.get_by_text('记录来源',exact=True).count():radio('周月复盘')
        publish('month','new-month')
        for tag,tab in prior.items():
            tab.reload()
            tab.locator('.hz-decisions').first.wait_for(timeout=30000)
            downloaded=download(tab,'下载这份复盘',out/(tag+'-reopened.md'))
            assert downloaded==(out/(tag+'.md')).read_bytes()
            assert data_report(reports[tag]['rid'])['markdown'].encode()==downloaded
            reports[tag]['unchanged_after_revision']=True
            tab.screenshot(path=out/(tag+'-reopened.png'))
        save('reports.json',reports)
        assert '8 次' in (out/'original-month.md').read_text() and '7 次' in (out/'new-month.md').read_text()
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
