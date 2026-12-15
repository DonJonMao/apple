"""Disable only a browser capability before app startup. No DOM changes."""
import json,sys
from pathlib import Path
from contextlib import closing
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright
import monthly_report_v3_browser as web
from healthzip.db.repository import Repository
out=Path(sys.argv[2]).resolve();out.mkdir()
src=Path(sys.argv[1]).resolve()
assert json.loads(src.with_suffix('.json').read_text())['synthetic_only']
with TemporaryDirectory() as td,sync_playwright() as pw:
    work=Path(td);db=work/'.local/healthzip.sqlite3'
    web.copy_database(src,db)
    with closing(Repository(db)) as repo:
        rid,doc=repo.one('SELECT report_id,markdown FROM joint_period_report LIMIT 1')
    frozen=web.ledger(db)
    with web.isolated_app(Path.cwd(),work,script=web.wrapper(work,period='month',cutoff='2026-12-01T00:00:00+08:00')) as base:
        b=web.browser_launch(pw)
        for width in (390,1440):
            ctx,p,errors=web.connect_page(b,base,width=width)
            p.add_init_script("Object.defineProperty(window,'DecompressionStream',{value:undefined})")
            p.goto(base+'/?workspace=review&report='+rid)
            el=p.locator('[data-hz-fallback=text]');el.wait_for(timeout=35000);web.settled(p)
            label=el.inner_text();(out/f'{width}.txt').write_text(label)
            assert '当前浏览器未能展开' in label and '组' in label
            p.screenshot(path=out/f'{width}.png')
            rec=web.download_report(p,doc,out/f'{width}.md')
            assert web.ledger(db)==frozen and not errors
            (out/f'{width}.json').write_text(json.dumps({'download':rec,'ledger_same':True,'uid':rid,'errors':errors},indent=2))
            ctx.close()
        b.close()
