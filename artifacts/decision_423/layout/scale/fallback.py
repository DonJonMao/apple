"""Feature simulation in Chromium on a fresh copy of the synthetic November fixture."""
from contextlib import closing
from pathlib import Path
import hashlib
import json
import sqlite3
import sys
from tempfile import TemporaryDirectory
import monthly_report_v3_browser as web
from playwright.sync_api import sync_playwright

source,out=(Path(v).resolve() for v in sys.argv[1:])
out.mkdir(parents=True)
meta=json.loads(source.with_suffix('.json').read_text())
assert meta['synthetic_only'] and meta['records']==918
with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as conn:
    assert conn.execute('SELECT file_sha256 FROM import_batch').fetchall()==[('synthetic-personal-two-years-27112026',)]
with TemporaryDirectory() as d, sync_playwright() as pw:
    root=Path(d)
    db=root/'.local/healthzip.sqlite3'
    web.copy_database(source,db)
    with closing(sqlite3.connect(db)) as conn:
        rid=conn.execute('SELECT report_id FROM joint_period_report ORDER BY rowid LIMIT 1').fetchone()[0]
    saved,summary,raw=web.saved_summary(db,rid)
    assert hashlib.sha256(saved['markdown'].encode()).hexdigest()==meta['sha']
    browser=web.browser_launch(pw)
    script=web.wrapper(root,period='month',cutoff='2026-12-01T00:00:00+08:00')
    rec=dict(id=rid,version=saved['version'],chromium=browser.version,before=web.ledger(db),synthetic_only=True,simulated='window.DecompressionStream unavailable')
    with web.isolated_app(Path.cwd().resolve(),root,script=script) as base:
        ctx,page,errors=web.connect_page(browser,base,width=390)
        try:
            page.add_init_script('Object.defineProperty(window, "DecompressionStream", {value: undefined, configurable:true})')
            page.goto(base+'/?workspace=review&report='+rid)
            page.get_by_text('当前浏览器未能展开大型图表',exact=False).first.wait_for(timeout=90000)
            web.settled(page)
            rec['message']=page.locator('article.hz-decisions').first.inner_text()
            rec['errors']=errors
            page.screenshot(path=out/'fallback.png')
            (out/'screen.txt').write_text(page.get_by_test_id('stMain').inner_text())
            page.locator('details.hz-signed-text summary').first.click()
            signed=page.locator('details.hz-signed-text').inner_text()
            (out/'signed.txt').write_text(signed)
            assert summary['brief']['finding'] in signed and summary['brief']['action'] in signed
            page.screenshot(path=out/'signed.png')
            rec['signed_text_verified']=True
            rec['model_calls']=int(page.locator('[data-hz-review-model-calls]').get_attribute('data-hz-review-model-calls'))
            rec['download']=web.download_report(page,saved['markdown'],out/'download.md')
            rec['after']=web.ledger(db)
            assert rec['model_calls']==0 and not errors and rec['after']==rec['before']
            assert (out/'download.md').read_bytes()==saved['markdown'].encode()
            rec['verified']=True
        finally:
            (out/'receipt.json').write_text(json.dumps(rec,ensure_ascii=False,indent=1))
            ctx.close()
            browser.close()
print(rec)
