"""Issue with the original kit seeder, run the production history reader and capture its downloads."""
import os,sys,json
from pathlib import Path
from contextlib import chdir,closing
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright
from healthzip.db.repository import Repository
from tests.report_fixture_421 import issue, WEEK_CUTOFF, MONTH_CUTOFF
from healthzip.workflows.period_report import load_report
import monthly_report_v3_browser as web
root=Path.cwd();out=Path(sys.argv[1]).resolve()
probe=out/'probe.py'
ns={}
exec(compile(probe.read_text().split('for name in sys.argv[2:] or CASES:')[0],str(probe),'exec'),ns)
with sync_playwright() as pw:
    browser=web.browser_launch(pw)
    for name,spec in ns['CASES'].items():
        folder=out/name;folder.mkdir(exist_ok=True)
        with TemporaryDirectory() as tmp:
            work=Path(tmp);db=work/'.local/healthzip.sqlite3'
            with chdir(work),closing(Repository(db)) as repo:
                raw=ns['seed'](repo,spec);ns['dump'](folder/'raw.json',raw)
                docs={}
                for k,cut in [('week',WEEK_CUTOFF),('month',MONTH_CUTOFF)]:
                    doc,s=issue(repo,cut)
                    stored=load_report(repo,doc['report_id'],include_details=True)
                    assert doc['markdown']==stored['markdown'] and s==stored['multi_period']['observation_summary']
                    docs[k]=doc
                    (folder/(k+'.md')).write_text(doc['markdown'])
                    ns['dump'](folder/(k+'.json'),dict(doc=dict(report_id=doc['report_id'],reading_view={'version':doc['reading_view']['version']}),**{a:s.get(a) for a in ['brief','graph','coverage','stopped_sets','period','window','last_training_date','version']}))
            before=web.ledger(db)
            with web.isolated_app(root,work,script=web.wrapper(work,cutoff=MONTH_CUTOFF)) as base:
                for k,doc in docs.items():
                    ctx,p,errors=web.connect_page(browser,base,width=1440);p.set_viewport_size(dict(width=1440,height=900))
                    uid=doc['report_id']
                    p.goto(base+'/?workspace=review&report='+uid)
                    art=p.locator('.hz-decisions[data-hz-report-id="'+uid+'"]');art.locator('.hz-headline').wait_for(timeout=30000);web.settled(p)
                    visible=art.inner_text()
                    p.screenshot(path=folder/(k+'.png'))
                    dialogs=[]
                    loc=art.locator(('.hz-week-row' if k=='week' else '.hz-track') if name=='interval' else '.hz-attempt')
                    for i,item in enumerate(loc.all()):
                        item.click();m=p.locator('dialog[open]');m.wait_for()
                        refs=m.locator('[data-ref]').evaluate_all("els=>els.map(e=>e.dataset.ref)")
                        dialogs.append(dict(text=m.inner_text(),refs=refs))
                        p.screenshot(path=folder/(k+'-detail'+str(i)+'.png'))
                        p.locator('.hz-close').click()
                    assert dialogs
                    receipt=web.download_report(p,doc['markdown'],folder/(k+'-download.md'))
                    assert not errors and web.ledger(db)==before
                    ns['dump'](folder/(k+'_reader.json'),dict(visible=visible,dialogs=dialogs,download=receipt,errors=errors))
                    print(name,k,len(dialogs),uid,receipt,flush=True)
                    ctx.close()
    browser.close()
