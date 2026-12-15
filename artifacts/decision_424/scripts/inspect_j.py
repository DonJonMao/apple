"""Loopback Streamlit from overview, same synthetic DB for all views in each case."""
from prior.probe import seed,series,BENCH,cases,MONTH_CUTOFF,Repository,load_report
from pathlib import Path
from contextlib import closing,chdir
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright
from flow_420_browser import clock_app
from strength_workbench_browser_check import isolated_app
import monthly_report_v3_browser as web
import os,sys,json
root=Path.cwd()
dest=Path(sys.argv[1]).resolve()
kind=sys.argv[2]
records=cases['uneven_trend'] if kind=='rebound' else series(BENCH,[8,9,0,10],dates=(16,21,24,27),sl=[420,445,None,420])
def dump(path,x):path.write_text(json.dumps(x,ensure_ascii=False,indent=2,default=str))
def snap(label):
    p.wait_for_timeout(400)
    assert not p.locator('[data-testid=stException]').count()
    p.screenshot(path=out/(label+'.png'))
    t=p.locator('body').inner_text()
    (out/(label+'.txt')).write_text(t)
    return t
def btn(name):return p.get_by_role("button",name=name,exact=True).first
def text(name):return p.get_by_text(name,exact=True).first
for width in (390,1440):
  with TemporaryDirectory() as tmp,sync_playwright() as pw:
    work=Path(tmp);db=work/'.local/healthzip.sqlite3'
    out=dest/kind/str(width);out.mkdir(parents=True)
    with chdir(work),closing(Repository(db)) as repo:
        raw=seed(repo,records);dump(out/'raw.json',raw)
    script=clock_app(root,work)
    (work/'instant.txt').write_text(MONTH_CUTOFF)
    with isolated_app(root,work,script=script) as base:
        browser=pw.chromium.launch(executable_path=os.environ['CHROME'],args=['--no-sandbox'])
        try:
            ctx=browser.new_context(viewport=dict(width=width,height=844 if width==390 else 900),locale="zh-CN",timezone_id="Asia/Shanghai",color_scheme='light' if width==390 else 'dark')
            ctx.route('http**/*',lambda r:r.continue_() if r.request.url.startswith(base+'/') else r.abort())
            p=ctx.new_page();p.set_default_timeout(9000)
            log={'page_errors':[],'width':width,'browser':browser.version}
            p.on("pageerror",lambda e:log['page_errors'].append(str(e)))
            try:
                p.goto(base);p.locator("footer.app-footer").wait_for();snap('01-start')
                if width<600:
                    p.get_by_role('button',name='菜单 · 总览').first.click();btn('复盘').click()
                else:p.locator('.st-key-desktop_navigation').get_by_text("复盘",exact=True).click()
                text('复盘范围').wait_for();web.settled(p)
                p.locator('[data-testid=stRadio]').get_by_text('本月',exact=True).click()
                btn('生成 2026-11 月报').click()
                art=p.locator('.hz-decisions[data-hz-report-id]');art.wait_for(timeout=65000);art.locator('.hz-headline').wait_for();web.settled(p)
                rid=log['id']=art.get_attribute("data-hz-report-id")
                with closing(Repository(db)) as repo:doc=load_report(repo,rid,include_details=True)
                assert doc["period"]=='month'
                frozen=web.ledger(db)
                (out/'month.md').write_text(doc['markdown']);dump(out/'signed.json',doc['multi_period']['observation_summary'])
                snap('02-first');log['visible_dates']=art.locator('[data-date]:visible').evaluate_all('els=>els.map(e=>e.dataset.date)')
                loc=art.locator('[data-date="2026-11-'+('29' if kind=='rebound' else '24')+'"]')
                if loc.count():
                    loc.click()
                    if not p.locator('dialog[open]').count():
                        snap('03-point');art.locator('.hz-day-body').click()
                else:
                    snap("03-no-point");art.locator('.hz-attempt').first.click()
                modal=p.locator('dialog[open]');modal.wait_for()
                log['refs']=modal.locator('[data-ref]').evaluate_all("els=>els.map(e=>[e.dataset.ref,e.dataset.revision])")
                snap('04-details');p.keyboard.press("Escape")
                if kind!='rebound':
                    art.locator('[data-date="2026-11-27"]').click();snap('05-other')
                    art.locator('.hz-day-body').click();modal.wait_for();snap("06-body");p.keyboard.press("Escape")
                if art.locator('.hz-back-month').count():art.locator('.hz-back-month').click()
                log['first_download']=web.download_report(p,doc["markdown"],out/'download.md')
                btn('复盘').click();text('问题分析').click()
                text('同动作完成表现').wait_for();web.settled(p)
                p.locator('.st-key-page_period').get_by_text('本月',exact=True).click()
                web.settled(p);snap("07-W1")
                p.locator('.st-key-review_question').get_by_role("combobox").click()
                p.get_by_role("option").filter(has_text='哪些训练之后').click()
                text('训练与随后状态').wait_for();snap("08-W2")
                text('周月复盘').click();text("已保存的复盘").click()
                btn('打开这份复盘').click();btn('返回当前周期复盘').wait_for()
                art.wait_for();web.settled(p);assert art.get_attribute('data-hz-report-id')==rid
                snap('09-reopen')
                log['reopen_download']=web.download_report(p,doc['markdown'],out/'reopened.md')
                assert frozen==web.ledger(db) and not log["page_errors"]
                log["frozen_unchanged"]=True
            except Exception:
                p.screenshot(path=out/'failure.png');print(p.locator('body').inner_text()[:650]);raise
            finally:dump(out/'receipt.json',log);ctx.close()
        finally:browser.close()
