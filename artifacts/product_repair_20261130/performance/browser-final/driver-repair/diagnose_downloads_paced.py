"""Observe repeated native downloads from existing synthetic frozen reports."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

from playwright.sync_api import sync_playwright

SNAPSHOT = Path('/home/sn_maozhifang/.cache/healthzip-product-repair-20261130/final-90de32e')
sys.path.insert(0, str(SNAPSHOT / 'tools'))
sys.path.insert(0, str(SNAPSHOT / 'tests/training'))
from product_repair_browser_benchmark import history_input  # noqa: E402
from repair_preview_benchmark import fixture_copy  # noqa: E402
from strength_workbench_browser_check import isolated_app  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--failed-run', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--mode', choices=('default', 'ignore', 'wait-render'), default='default')
    parser.add_argument('--inter-click-ms', type=int, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    failed = json.loads((args.failed_run / 'summary.json').read_text())
    opening = json.loads((args.failed_run / 'reopen.json').read_text())
    identity = opening['download']['report_id']
    source_database = Path(failed['retained_synthetic_workspace']) / '.local/healthzip.sqlite3'
    cache = SNAPSHOT.parent
    folder = Path(tempfile.mkdtemp(prefix='download-observe-', dir=cache))
    database, counts = fixture_copy(source_database, folder)
    (folder / '.local/knowledge').symlink_to(cache / 'public-knowledge', target_is_directory=True)
    bootstrap = folder / 'bootstrap'
    bootstrap.mkdir()
    (bootstrap / 'src').symlink_to(SNAPSHOT / 'src', target_is_directory=True)
    (bootstrap / '.streamlit').symlink_to(SNAPSHOT / '.streamlit', target_is_directory=True)
    override = ("if not hasattr(st,'_diagnostic_original_download'): st._diagnostic_original_download=st.download_button\n"
        "_original_download=st._diagnostic_original_download\n"
        "def _diagnostic_download(label,*args,**kwargs):\n"
        " if label in ('下载这份复盘','下载身体与力量联合报告'): kwargs['on_click']='ignore'\n"
        " return _original_download(label,*args,**kwargs)\n"
        "st.download_button=_diagnostic_download\n") if args.mode == 'ignore' else ''
    (bootstrap / 'app.py').write_text(
        'import runpy,importlib\nimport streamlit as st\nfrom datetime import datetime\n'
        'class RequestClock(datetime):\n @classmethod\n def now(cls,tz=None):\n'
        "  value=datetime.fromisoformat('2026-11-22T00:00:00+08:00')\n"
        '  return value.astimezone(tz) if tz else value.replace(tzinfo=None)\n'
        "for module in ('healthzip.analytics.workspaces','healthzip.analytics.workspace_summary'):\n"
        ' importlib.import_module(module).datetime=RequestClock\n'
        + override +
        f"st.session_state.setdefault('review_period',{'本周' if failed['period'] == 'week' else '本月'!r})\n"
        f"runpy.run_path({str(SNAPSHOT / 'app.py')!r},run_name='__main__')\n")
    with closing(sqlite3.connect(database)) as connection:
        expected = connection.execute('SELECT markdown FROM joint_period_report WHERE report_id=?', (identity,)).fetchone()[0].encode()
    result = {'diagnostic_only': True, 'not_formal_timing': True, 'product_commit': '90de32e3df36b5aec2f30d1798ac9583f9e542a5',
        'driver_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), 'failed_run': str(args.failed_run),
        'source_database_read_only_backup': str(source_database), 'workspace': str(folder), 'counts': counts,
        'report_id': identity, 'expected_bytes': len(expected), 'expected_sha256': hashlib.sha256(expected).hexdigest(),
        'mode': args.mode, 'explicit_inter_click_ms': args.inter_click_ms, 'initial_host_load': os.getloadavg(),
        'diagnostic_bootstrap_sha256': hashlib.sha256((bootstrap / 'app.py').read_bytes()).hexdigest(),
        'downloads': [], 'network': [], 'cdp_download_events': [], 'blocked_requests': [], 'complete': False}
    def save():
        (args.output / 'diagnostic.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    save()
    with isolated_app(bootstrap, folder) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=['--no-sandbox'])
        context = browser.new_context(viewport={'width': 1440, 'height': 1000}, accept_downloads=True)
        def route_request(route):
            if route.request.url.startswith(base + '/'):
                route.continue_()
            else:
                result['blocked_requests'].append(route.request.url)
                route.abort()
        context.route('http**/*', route_request)
        context.add_init_script("""(()=>{window.__downloadRenderTrace=[];
          window.__downloadState=()=>{const status=document.querySelector('[data-testid=stStatusWidget]');
            return {render:document.querySelector('[data-hz-render]')?.dataset.hzRender??null,
              status_visible:!!(status&&status.getClientRects().length&&getComputedStyle(status).visibility!=='hidden')};};
          let previous='';const track=(kind,event)=>{const state=window.__downloadState(),key=JSON.stringify(state);
            if(kind==='click'||key!==previous){previous=key;window.__downloadRenderTrace.push({kind,at:performance.now(),
              ...state,target:event?.target?.closest?.('button')?.innerText??null});}};
          document.addEventListener('click',e=>track('click',e),true);
          document.addEventListener('DOMContentLoaded',()=>{new MutationObserver(()=>track('mutation')).observe(
            document.documentElement,{subtree:true,attributes:true,childList:true});track('ready');});})();""")
        page = context.new_page()
        def media(event, **fields):
            if '/media/' in fields.get('url', ''):
                result['network'].append({'event': event, 'at': time.time(), **fields})
        page.on('request', lambda request: media('request', url=request.url, method=request.method))
        page.on('response', lambda response: media('response', url=response.url, status=response.status))
        page.on('requestfailed', lambda request: media('requestfailed', url=request.url, failure=request.failure))
        for client, prefix in ((browser.new_browser_cdp_session(), 'Browser'), (context.new_cdp_session(page), 'Page')):
            for event in ('downloadWillBegin', 'downloadProgress'):
                client.on(prefix + '.' + event, lambda value, kind=prefix + '.' + event:
                    result['cdp_download_events'].append({'event': kind, **value}))
        try:
            page.goto(base + '/?workspace=review')
            page.get_by_role('button', name='生成当前周期复盘', exact=True).wait_for(timeout=90000)
            page.get_by_test_id('stStatusWidget').wait_for(state='hidden', timeout=30000)
            page.get_by_text('已保存的复盘', exact=True).click()
            selector = page.get_by_role('combobox', name='历史复盘', exact=True)
            from healthzip.ui.review_page import report_history_labels
            with closing(sqlite3.connect(database)) as connection:
                connection.row_factory = sqlite3.Row
                rows = [dict(row) for row in connection.execute("SELECT report_id,created_at,json_extract(payload_json,'$.period') AS period FROM joint_period_report WHERE user_id='local' ORDER BY created_at DESC LIMIT 30")]
            label = report_history_labels(rows, 'Asia/Shanghai')[identity]
            history_input(page, selector, label.rsplit(' ', 1)[-1], expected_label=label)
            page.get_by_test_id('stStatusWidget').wait_for(state='hidden', timeout=30000)
            page.get_by_role('button', name='打开这份复盘', exact=True).click()
            page.wait_for_function("id=>document.querySelector('[data-hz-report-id]')?.dataset.hzReportId===id", arg=identity, timeout=90000)
            page.get_by_test_id('stStatusWidget').wait_for(state='hidden', timeout=30000)
            button = page.get_by_role('button', name='下载这份复盘', exact=True)
            result['download_button_initial_html'] = button.evaluate('e=>e.outerHTML')
            for index in range(31):
                if index:
                    page.wait_for_timeout(args.inter_click_ms)
                record = {'index': index, 'page_report_id': page.locator('[data-hz-report-id]').get_attribute('data-hz-report-id')}
                record['before'] = page.evaluate('window.__downloadState()')
                started = time.perf_counter()
                with page.expect_download() as pending:
                    button.click()
                download = pending.value
                record.update(url=download.url, suggested_filename=download.suggested_filename)
                try:
                    target = folder / 'download-current.md'
                    download.save_as(str(target))
                    record['seconds_until_saved'] = time.perf_counter() - started
                    text = target.read_bytes()
                    assert text == expected
                    record.update(complete=True, bytes=len(text), sha256=hashlib.sha256(text).hexdigest())
                    record['after_saved'] = page.evaluate('window.__downloadState()')
                    if index == 0:
                        (args.output / 'download-first.md').write_bytes(text)
                except Exception as error:
                    record.update(complete=False, error=str(error), download_failure=download.failure(),
                                  seconds_until_error=time.perf_counter() - started)
                    result['render_trace'] = page.evaluate('window.__downloadRenderTrace')
                    result['downloads'].append(record)
                    save()
                    raise
                result['downloads'].append(record)
                save()
                page.get_by_test_id('stStatusWidget').wait_for(state='hidden', timeout=30000)
                if args.mode == 'wait-render':
                    page.wait_for_function("old=>window.__downloadState().render!==old&&!window.__downloadState().status_visible",
                        arg=record['before']['render'], timeout=30000)
                record['after_preparation'] = page.evaluate('window.__downloadState()')
                result['render_trace'] = page.evaluate('window.__downloadRenderTrace')
            result['complete'] = True
        except Exception as error:
            result['failure'] = str(error)
            page.screenshot(path=str(args.output / 'failure.png'))
            (args.output / 'failure.html').write_text(page.content())
            raise
        finally:
            result['final_host_load'] = os.getloadavg()
            save()
            context.close()
            browser.close()
            (args.output / 'streamlit.txt').write_bytes((folder / 'synthetic-streamlit.log').read_bytes())


if __name__ == '__main__':
    main()
