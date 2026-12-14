"""Read the synthetic scale fixture on an independent temporary copy, separate from timing."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

from decision_replay_419 import open_summary
import monthly_report_v3_browser as web
from playwright.sync_api import expect, sync_playwright

ROOT = Path.cwd().resolve()
source, out = [Path(x).resolve() for x in sys.argv[1:]]
out.mkdir(parents=True)
metadata = json.loads(source.with_suffix('.json').read_text())
assert metadata['synthetic_only'] and metadata['records']==918
with closing(sqlite3.connect(source.as_uri() + '?mode=ro',uri=True)) as conn:
    assert conn.execute('SELECT file_sha256 FROM import_batch').fetchall()==[('synthetic-personal-two-years-27112026',)]

def write(name,value):
    (out/name).write_text(json.dumps(value,ensure_ascii=False,indent=1))

with TemporaryDirectory() as d, sync_playwright() as pw:
    root=Path(d)
    db=root/'.local/healthzip.sqlite3'
    web.copy_database(source,db)
    with closing(sqlite3.connect(db)) as conn:
        rid=conn.execute('SELECT report_id FROM joint_period_report ORDER BY rowid LIMIT 1').fetchone()[0]
    saved,summary,raw=web.saved_summary(db,rid)
    assert hashlib.sha256(saved['markdown'].encode()).hexdigest()==metadata['sha']
    (out/'report.md').write_text(saved['markdown'])
    raw={p['set_uuid']:p for p in raw}
    before=web.ledger(db)
    browser=web.browser_launch(pw)
    script=web.wrapper(root,period='month',cutoff='2026-12-01T00:00:00+08:00')
    rec=dict(id=rid,version=saved['version'],chromium=browser.version,before=before,synthetic_only=True)
    with web.isolated_app(ROOT,root,script=script) as base:
        ctx,page,errors=web.connect_page(browser,base,width=390)
        try:
            open_summary(page,base+'/?workspace=review&report='+rid,rid)
            article=page.locator('article.hz-decisions')
            article.locator('.hz-headline').first.wait_for()
            page.screenshot(path=out/'first.png')
            payload=article.get_attribute('data-hz-view')
            rec['payload_characters']=len(payload)
            assert len(payload)>256*1024
            graph=summary['graph']
            assert all(json.loads(payload)[key]==value for key,value in graph.items())
            refs=[ref for row in graph['scopes'][0]['rows'] for ref in row['refs']]
            assert len(refs)==len(set(refs))==918
            table=article.locator('.hz-values')
            toggle=table.locator('summary')
            rows=table.locator('tbody tr')
            rec['initial_dom_rows']=rows.count()
            toggle.click()
            expect(rows).to_have_count(918)
            toggle.scroll_into_view_if_needed()
            page.screenshot(path=out/'opened.png')
            cells=rows.evaluate_all('rows=>rows.map(r=>[...r.cells].map(c=>c.innerText))')
            results=[]
            for ref,line in zip(refs,cells,strict=True):
                orig=raw[ref]
                p=graph['marks'][ref]
                day=orig['ended_at'][:10]
                expected=f"{int(day[5:7])}/{int(day[-2:])} {orig['ended_at'][11:16]}"
                assert orig['revision']==p['revision'] and orig['session_exercise_id']==p['session_exercise_id']
                assert expected==line[0] and orig['exercise_name'] in line[1] and f"第 {orig['set_number']} 组" in line[1]
                assert line[2]==f"{orig['reps']} 次"
                assert line[4]==('未填' if orig['rir'] is None else f"{orig['rir']:g} 次")
                assert '原组 '+ref+' · 修订 '+str(p['revision']) in saved['markdown']
                results.append(dict(id=ref,revision=orig['revision'],instance=orig['session_exercise_id'],ended_at=orig['ended_at'],exercise=orig['exercise_name'],set_number=orig['set_number'],reps=orig['reps'],rir=orig['rir'],cells=line))
            write('rows.json',results)
            rows.last.scroll_into_view_if_needed()
            expect(rows.last).to_be_visible()
            page.screenshot(path=out/'bottom.png')
            toggle.scroll_into_view_if_needed()
            toggle.press('Space')
            expect(table.locator('table')).not_to_be_visible()
            expect(toggle).to_be_focused()
            toggle.press('Enter')
            expect(table.locator('table')).to_be_visible()
            expect(toggle).to_be_focused()
            assert rows.evaluate_all('rows=>rows.map(r=>[...r.cells].map(c=>c.innerText))')==cells
            rec['reopened_dom_rows']=rows.count()
            rec['return_focus']=True
            rec['model_calls']=int(page.locator('[data-hz-review-model-calls]').get_attribute('data-hz-review-model-calls'))
            rec['download']=web.download_report(page,saved['markdown'],out/'download.md')
            rec['after']=web.ledger(db)
            rec['errors']=errors
            assert not errors and rec['model_calls']==0 and rec['before']==rec['after']
            assert (out/'report.md').read_bytes()==(out/'download.md').read_bytes()
            rec['verified']=True
        except Exception:
            page.screenshot(path=out/'failure.png')
            raise
        finally:
            write('receipt.json',rec)
            ctx.close()
            browser.close()
print(rec)
