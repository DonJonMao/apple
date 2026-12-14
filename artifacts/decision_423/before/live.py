from probe import *
import os
import monthly_report_v3_browser as web
from playwright.sync_api import sync_playwright
app=Path(os.environ['ROOT'])
web.CHROMIUM=Path(os.environ['CHROME'])
def shot(p,d,name):
    p.mouse.move(0,0);p.wait_for_timeout(150)
    p.screenshot(path=d/f'{name}.png')
    (d/f'{name}.txt').write_text(p.locator('.hz-decisions').inner_text())
def live(browser,k):
    folder=out/k/'live';folder.mkdir(exist_ok=True,parents=True)
    with TemporaryDirectory(dir=out) as tmp:
        work=Path(tmp);db=work/'.local/healthzip.sqlite3'
        with chdir(work),closing(Repository(db)) as repo:
            logs=seed(repo,cases[k]);dump(folder/'raw.json',logs)
            reports={period:issue(repo,cutoff)[0] for period,cutoff in [('week',WEEK_CUTOFF),('month',MONTH_CUTOFF)]}
        script=web.wrapper(work,cutoff='2026-12-06T12:30:00+08:00')
        with web.isolated_app(app,work,script=script) as base:
            for period,report in reports.items():
                context,p,errors=web.connect_page(browser,base,width=390)
                p.goto(base+'/?workspace=review&report='+report['report_id'])
                p.locator('.hz-headline').wait_for(timeout=20000);web.settled(p)
                data=json.loads(p.locator('.hz-decisions').get_attribute('data-hz-view'))
                assert all(data[key]==val for key,val in report['multi_period']['observation_summary']['graph'].items())
                dump(folder/f'{period}.json',data)
                shot(p,folder,period)
                if period=='week':
                    p.locator('.hz-toggle button').nth(1).click()
                    shot(p,folder,period+'-aligned')
                else:
                    p.locator('.hz-session').last.click()
                    shot(p,folder,period+'-last')
                if p.locator('.hz-area').count()>1:
                    p.locator('.hz-area').last.click()
                    shot(p,folder,period+'-other')
                if k=='uneven_trend' and period=='month':
                    p.locator('.hz-all-dates summary').click()
                    p.locator('.hz-session').nth(7).click()
                    shot(p,folder,period+'-middle')
                rec=web.download_report(p,report['markdown'],folder/f'{period}.md');assert not errors,errors
                print(k,period,p.locator('.hz-headline').inner_text(),rec,flush=True)
                context.close()
if __name__=='__main__':
 with sync_playwright() as pw:
    b=web.browser_launch(pw)
    for k in sys.argv[1:] or ['chest_conflict','gap_sleep','timing_inversion','interrupted','unusable_end','rir_drop','two_targets','uneven_trend']:
        try:live(b,k)
        except Exception:traceback.print_exc()
    b.close()
