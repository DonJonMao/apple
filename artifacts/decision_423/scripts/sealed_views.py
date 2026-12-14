"""Record both viewports in the original tree on a fresh copy of the signed database."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys,json
from contextlib import chdir
from decision_compat_419 import snapshot
from decision_replay_419 import ROOT,open_summary,screen
import monthly_report_v3_browser as web
from playwright.sync_api import sync_playwright
d=Path(sys.argv[1]).resolve()
out=d/'old/A/next'
identity=json.loads((out/'signature.json').read_text())['report_id']
with sync_playwright() as pw,TemporaryDirectory() as temp,chdir(temp):
    work=Path(temp)
    db=work/'.local/healthzip.sqlite3'
    web.copy_database(d/'next.sqlite3',db)
    before=snapshot(db)
    browser=web.browser_launch(pw)
    wrapper=web.wrapper(work,cutoff='2026-12-05T17:10:00+08:00',period='week')
    with web.isolated_app(ROOT,work,script=wrapper) as base:
        ctx,page,errors=web.connect_page(browser,base,width=390)
        for width in [390,1440]:
            page.set_viewport_size({'width':width,'height':844 if width==390 else 900})
            open_summary(page,base+'/?workspace=review&report='+identity,identity)
            screen(page,out,'history-'+str(width))
            rec=web.download_report(page,(out/'report.md').read_text(),out/f'history-{width}.md')
            assert rec['frozen_exact'] and not errors
        ctx.close()
    browser.close()
    assert snapshot(db)==before
