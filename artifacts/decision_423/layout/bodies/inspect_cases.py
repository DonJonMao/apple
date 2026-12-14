"""Supplement to scripts/inspect_cases.py. Only fresh local synthetic databases."""
import json
import os
import sys
import traceback
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import monthly_report_v3_browser as web
from decision_replay_419 import open_summary
from playwright.sync_api import sync_playwright
from healthzip.analytics.cache import clear
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report, load_report
from tests.integration.test_monthly_followup_handoff import _clock
from tests.integration.test_monthly_combined_evidence import mixed_input
from tests.integration.test_v171_training_associations import RMSSD, at, insert, sample
from tests.monthly_report_v3_fixture import BENCH, INCLINE, FLY, import_sleep, seed_monthly_v3

ROOT=Path.cwd().resolve()
OUT=Path(sys.argv[1]).resolve()
CASES=['signals_missing','signals_changed','signals_no_protocol','signals_late','rhr_M09','hrv_pair','partial_sleep']
GAP={'signals_missing':'两端都缺记录','signals_changed':'来源或协议不同','signals_late':'记录晚到','signals_no_protocol':'协议未确认'}

def wr(p,o):
    p.write_text(json.dumps(o,ensure_ascii=False,indent=1,default=str))

def build(repo,k,out):
    if k.startswith('signals_'):
        mixed_input(repo,k[8:])
    elif k=='rhr_M09':
        seed_monthly_v3(repo,'M09',with_plan=False)
    elif k=='hrv_pair':
        mixed_input(repo,'aligned')
        for day,value in ((21,31),(25,33)):
            insert(repo,[sample(RMSSD, f'rmssd-{day}',at(day,8),value,'ms')],available=at(day,8,4))
    elif k=='partial_sleep':
        def before_last(db,dt,minutes):
            if dt.day!=25:
                return import_sleep(db,dt,minutes)
        with patch('tests.integration.test_monthly_combined_evidence.import_sleep',before_last):
            mixed_input(repo,'aligned')
    else:
        raise ValueError(k)
    samples=[dict(a) for a in repo.conn.execute("""
    SELECT h.id,h.canonical_type,h.source_record_id,h.source_name,h.device,h.start_utc,
      h.raw_value,h.raw_unit,h.normalized_unit,h.normalized_value,h.metadata_json,
      s.revision_id,s.available_at FROM health_sample h JOIN source_revision s
      ON s.table_name='health_sample' AND s.record_id=h.id ORDER BY s.revision_id""")]
    wr(out/'samples.json',samples)
    if k=='hrv_pair':
        assert [float(r['raw_value']) for r in samples if r['canonical_type']==RMSSD]==[31,33]
    return {f"health_sample:{a['id']}":a for a in samples}

def run(browser,k):
    out=OUT/k;out.mkdir(parents=True)
    with TemporaryDirectory() as d,chdir(d):
        clear()
        f=Path(d);db=f/'.local/healthzip.sqlite3'
        cutoff='2026-11-30T23:59:59+08:00'
        with closing(Repository(db)) as repo:
            samples=build(repo,k,out)
            with patch('healthzip.workflows.period_report.datetime',_clock(cutoff)):
                report=create_report(repo,dict(cutoff_time=cutoff,timezone='Asia/Shanghai',selection_context={}),period='month',report_month='2026-11',knowledge_root=f/'missing')
            rid=report['report_id'];saved=load_report(repo,rid)
            assert saved['markdown']==report['markdown']
            (out/'report.md').write_text(saved['markdown'])
        saved,summary,raw=web.saved_summary(db,rid)
        wr(out/'summary.json',summary)
        wr(out/'raw.json',raw)
        before=web.ledger(db)
        wrapper=web.wrapper(f,cutoff=cutoff,period='month')
        with web.isolated_app(ROOT,f,script=wrapper) as base:
            ctx,p,errors=web.connect_page(browser,base,width=390)
            open_summary(p,base+'/?workspace=review&report='+rid,rid)
            p.set_default_timeout(9000)
            article=p.locator('.hz-decisions')
            article.locator('h2').first.wait_for()
            rec={'errors':errors,'browser':browser.version,'id':rid,'before':before}
            def shot(key):
                p.wait_for_timeout(220)
                p.screenshot(path=out/(key+'.png'))
                (out/(key+'.txt')).write_text(article.inner_text())
                wr(out/'receipt.json',rec)
            shot('first')
            p.locator('.hz-pair').first.click()
            dlg=p.locator('dialog[open]')
            dlg.wait_for()
            dlg.locator('.hz-pair-notes summary').click()
            (out/'popup.txt').write_text(dlg.inner_text())
            shot('evidence')
            p.keyboard.press('Escape')
            dlg.wait_for(state='hidden')
            p.locator('.hz-session').last.click()
            shot('day')
            ctrl=p.locator('.hz-day-body')
            ctrl.focus()
            p.keyboard.press('Enter')
            dlg.wait_for()
            detail=dlg.inner_text()
            (out/'selected-popup.txt').write_text(detail)
            p.screenshot(path=out/'selected-popup.png')
            actual=[]
            for row in dlg.locator('[data-ref]').all():
                row.locator('summary').click()
                actual.append((row.get_attribute('data-ref'),int(row.get_attribute('data-revision')),row.inner_text()))
            wr(out/'originals.json',actual)
            p.screenshot(path=out/'sources.png')
            p.keyboard.press('Escape')
            dlg.wait_for(state='hidden')
            rec['return_focus']=ctrl.evaluate('e=>e===document.activeElement')
            p.locator('.hz-back-month').click()
            shot('return')
            assert p.locator('.hz-day-body').count()==0
            rec['download']=web.download_report(p,saved['markdown'],out/'download.md')
            rec['after']=web.ledger(db)
            rec['ledger_same']=before==rec['after']
            rec['bytes_same']=(out/'download.md').read_bytes()==(out/'report.md').read_bytes()
            rec['model_calls']=p.locator('[data-hz-review-model-calls]').first.get_attribute('data-hz-review-model-calls')
            wr(out/'receipt.json',rec)
            ctx.close()
            assert not errors and rec['ledger_same'] and rec['bytes_same'] and rec['return_focus'] and rec['model_calls']=='0'
        raw=[a for a in raw if a["completion_state"]=="completed"]
        sets={a['set_uuid']:a for a in raw if a['ended_at'][:10] in ('2026-11-21','2026-11-25')}
        assert set(sets)=={x[0] for x in actual} and len(sets)==len(actual)==6
        for ex in [BENCH,INCLINE,FLY]:
            entries=sorted((a for a in raw if a['catalog_id']==ex and a['ended_at'].startswith('2026-11')),key=lambda a:a['ended_at'])
            assert [a['reps'] for a in entries]==([12]*6 if ex==FLY else [8,9,10,12,10,8])
        rec['body_samples']={}
        for uid,rev,detail_row in actual:
            a=sets[uid]
            mark=summary['graph']['marks'][uid]
            assert rev==a['revision']==mark['revision'] and f'{rev} · {uid}' in detail_row
            assert mark['session_exercise_id']==a['session_exercise_id'] and a['session_exercise_id'] in detail_row
            assert mark['value']==a['reps'] and f"{a['reps']} 次" in detail_row
            for o in mark['observations']:
                if not o['refs'][0].startswith('health_sample:'):
                    continue
                ref=o['refs'][0]; h=samples[ref]
                assert h['canonical_type']==o['metric'] and str(h['revision_id']) in o['revisions']
                assert h['raw_unit']==o['unit'] and float(h['raw_value'])==o['value'] and h['source_name']==o['source']
                assert ref in detail_row and o['time'] in detail_row and o['source'] in detail_row
                rec['body_samples'][ref]=[o['value'],o['unit'],o['revisions']]
        if k in GAP:
            assert GAP[k] in detail
            assert '静息心率共同变化' not in detail
            if k in ['signals_changed','signals_no_protocol']:
                assert '静息心率 68 count/min' in detail and '静息心率 70 count/min' in detail
            else:
                assert '静息心率 68 count/min' not in detail and '静息心率 70 count/min' not in detail
        if k=='rhr_M09':
            assert '60→60 bpm' in detail and '主睡眠' not in detail and '70 bpm' in saved['markdown']
        else:
            assert 'SDNN 46 ms' in detail and 'SDNN 45 ms' in detail
        if k=='hrv_pair':
            assert 'SDNN 31 ms' not in detail and 'SDNN 33 ms' not in detail
            rec['displayed_RMSSD']='RMSSD' in detail
        if k=='partial_sleep':
            for filename in ['first.txt','day.txt','return.txt','report.md']:
                text=(out/filename).read_text()
                assert '2 次回落中只有 1 次有睡眠对照' in text and '最近 1 次缺少可比记录' in text, filename
            assert '68→70 bpm' in detail
        rec['verified']=True
        wr(out/'receipt.json',rec)

with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=os.environ['CHROME'],args=['--no-sandbox'])
    failures=[]
    for k in sys.argv[2:] or CASES:
        try:
            run(browser,k)
            print(k,'ok',flush=True)
        except Exception:
            failures.append(k)
            print(k,traceback.format_exc(),flush=True)
    browser.close()
    if failures:
        raise SystemExit(1)
