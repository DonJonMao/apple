"""Separate 31-click synthetic diagnostic; no official latency samples."""
from __future__ import annotations
import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
import time
import traceback
from contextlib import closing
from pathlib import Path

SOURCE = Path('/home/sn_maozhifang/.cache/healthzip-product-repair-20261130/final-095e23e')
ROOT = Path('/home/sn_maozhifang/apple')
sys.path[:0] = [str(SOURCE/'src'), str(SOURCE), str(SOURCE/'tools'), str(SOURCE/'tests/training')]
from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import isolated_app
from product_repair_browser_benchmark import fixture_copy, frozen


def run(output, knowledge, count):
    output.mkdir(parents=True, exist_ok=False)
    folder = Path(tempfile.mkdtemp(prefix='personal-future-diagnostic-', dir='/home/sn_maozhifang/.cache/healthzip-product-repair-20261130'))
    database, counts = fixture_copy(Path('/tmp/healthzip-repair-personal/synthetic-two-year.sqlite3'), folder)
    (folder/'.local/knowledge').symlink_to(knowledge.resolve(), target_is_directory=True)
    wrapper = folder/'bootstrap'; wrapper.mkdir()
    (wrapper/'src').symlink_to(SOURCE/'src', target_is_directory=True)
    (wrapper/'.streamlit').symlink_to(SOURCE/'.streamlit', target_is_directory=True)
    tracing = Path(__file__).with_name('future_trace.py').resolve()
    (wrapper/'app.py').write_text('import runpy,importlib\nimport streamlit as st\nfrom datetime import datetime\n'
        + f'runpy.run_path({str(tracing)!r})\n'
        + 'class RequestClock(datetime):\n @classmethod\n def now(cls,tz=None):\n'
        + "  value=datetime.fromisoformat('2026-11-22T00:00:00+08:00')\n"
        + '  return value.astimezone(tz) if tz else value.replace(tzinfo=None)\n'
        + "for module in ('healthzip.analytics.workspaces','healthzip.analytics.workspace_summary'):\n importlib.import_module(module).datetime=RequestClock\n"
        + "st.session_state.setdefault('review_period','本周')\n"
        + f'runpy.run_path({str(SOURCE/"app.py")!r},run_name="__main__")\n')
    manifest=json.loads((ROOT/'artifacts/product_repair_20261130/validation/reading4/source-manifest.json').read_text())
    def source_check():
        return [name for name,digest in manifest.items() if hashlib.sha256((SOURCE/name).read_bytes()).hexdigest()!=digest]
    receipt={'synthetic_only':True,'diagnostic_only':True,'official_latency_samples':False,
        'source_commit':'095e23ef54f9457190ec5ca9310b556171b7ba88','knowledge_mode':'shared_public_root',
        'knowledge_root':str(knowledge.resolve()),'workspace':str(folder),'counts':counts,
        'requested_generations':count,'completed_generations':[],'source_before_mismatches':source_check(),
        'instrumentation':'only runtime submit/compute/poll observation; no calculation, queue, retry or download changes',
        'future_trace_sha256':hashlib.sha256(tracing.read_bytes()).hexdigest(),'errors':[]}
    with isolated_app(wrapper,folder) as base,sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,args=['--no-sandbox'],executable_path='/home/sn_maozhifang/.cache/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-linux-arm64/chrome-headless-shell')
        context=browser.new_context(viewport={'width':1440,'height':1000})
        context.route('http**/*',lambda route:route.continue_() if route.request.url.startswith(base+'/') else route.abort())
        page=context.new_page()
        try:
            page.goto(base+'/?workspace=review')
            generate=page.get_by_role('button',name='生成当前周期复盘',exact=True)
            generate.wait_for(timeout=90000)
            page.get_by_test_id('stStatusWidget').wait_for(state='hidden',timeout=30000)
            previous=None
            for index in range(count):
                old_render=page.locator('[data-hz-render]').get_attribute('data-hz-render')
                page.evaluate('()=>window.__priorPlots=new Set(document.querySelectorAll(".js-plotly-plot"))')
                generate.click()
                state=page.wait_for_function("previous=>{const main=document.querySelector('[data-testid=stMain]');if(main?.innerText.includes('本次复盘任务未完成或已过期'))return {status:'failed_or_expired'};const e=document.querySelector('[data-hz-report-id]');return e&&e.dataset.hzReportId!==previous?{status:'ready',id:e.dataset.hzReportId}:false}",arg=previous,timeout=90000).json_value()
                if state['status']!='ready':
                    receipt['ui_terminal_status']=state['status'];break
                identity=state['id']
                stored,preview,markdown=frozen(database,identity)
                series=next(s for kind in ('strength','body') for s in preview['reading_view']['multi_period'].get(kind,[]) if s.get('points'))
                expected={'x':[p['date'] for p in series['points']],'y':[p['value'] for p in series['points']]}
                page.wait_for_function("v=>{const e=document.querySelector('.js-plotly-plot');return e&&!window.__priorPlots.has(e)&&!e.closest('[data-stale=true]')&&JSON.stringify({x:Array.from(e.data[0].x),y:Array.from(e.data[0].y)})===JSON.stringify(v)}",arg=expected,timeout=30000)
                page.get_by_test_id('stStatusWidget').wait_for(state='hidden',timeout=30000)
                page.wait_for_function("old=>{const main=document.querySelector('[data-testid=stMain]');const e=main?.querySelector('[data-hz-render]');return e&&e.dataset.hzRender!==old&&!main.querySelector('[data-stale=true]')}",arg=old_render,timeout=30000)
                receipt['completed_generations'].append({'index':index,'report_id':identity,'render_identity':page.locator('[data-hz-render]').get_attribute('data-hz-render')})
                previous=identity
                (output/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
            receipt['complete']=len(receipt['completed_generations'])==count
            page.screenshot(path=str(output/'terminal.png'),full_page=True)
            (output/'terminal.html').write_text(page.content())
        except Exception:
            receipt['failure']=traceback.format_exc();receipt['complete']=False
            page.screenshot(path=str(output/'terminal.png'),full_page=True)
            (output/'terminal.html').write_text(page.content())
        context.close();browser.close()
    shutil.copy2(folder/'synthetic-streamlit.log',output/'streamlit.txt')
    if (folder/'.local/future-trace.jsonl').exists():
        shutil.copy2(folder/'.local/future-trace.jsonl',output/'future-trace.jsonl')
        records=[json.loads(line) for line in (output/'future-trace.jsonl').read_text().splitlines()]
        receipt['future_events']={event:sum(r['event']==event for r in records) for event in sorted({r['event'] for r in records})}
        receipt['compute_failures']=[r for r in records if r['event']=='compute_failed']
    receipt['source_after_mismatches']=source_check()
    (output/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({key:receipt.get(key) for key in ['complete','future_events','compute_failures','source_after_mismatches']}))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);parser.add_argument('--knowledge',type=Path,required=True);parser.add_argument('--count',type=int,default=31)
    args=parser.parse_args();run(args.output,args.knowledge,args.count)
