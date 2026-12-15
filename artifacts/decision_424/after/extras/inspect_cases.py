"""Local, synthetic only. Run from the target checkout with src, tools, tests/training on PYTHONPATH."""
from contextlib import closing,chdir
from pathlib import Path
import json, os,traceback,sys
from datetime import datetime
from unittest.mock import patch
from tempfile import TemporaryDirectory
import monthly_report_v3_browser as web
from decision_replay_419 import open_summary
from playwright.sync_api import sync_playwright
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report,load_report
from healthzip.analytics.cache import clear
from tests.integration.test_monthly_followup_handoff import _clock
from tests.integration.test_monthly_combined_evidence import mixed_input
from tests.monthly_report_v3_fixture import BENCH,INCLINE,FLY,CHEST,EQUIPMENT,training_clock,import_sleep,seed_monthly_v3
from tests.decision_fixture_421 import history_session
ROOT=Path.cwd().resolve()
OUT=Path(sys.argv[1]).resolve()
def wr(p,o):p.write_text(json.dumps(o,ensure_ascii=False,indent=1,default=str))
def build(repo,k,out):
    if k.startswith('signals_'):
        mixed_input(repo,k[8:])
        return
    if k.startswith('rhr_'):
        seed_monthly_v3(repo,k[4:],with_plan=False)
        return
    svc=TrainingService(repo)
    with training_clock('2026-10-01T12:00:00+08:00'):
        for key in [BENCH,INCLINE,FLY]:
            equip,kind,*_=EQUIPMENT[key]
            svc.create_equipment(equip,kind,equipment_id=equip)
    dates=[2,5,9,12,16,18,20,23,25,26,28,29,30] if k=='dense' else [2,9,16,21,25,28]
    rows=[]
    for i,day in enumerate(dates):
        date=f'2026-11-{day:02}'
        reps=([8,10,9,11,10,9,12,13,15,12,10,9,8] if k=='dense' else [8,9,10,12,10,8])[i]
        minutes=(450 if i%3 else 425)
        if k=='lone_sleep' and i not in (0,1,5):minutes=None
        if k=='only_last' and i!=5:minutes=None
        if k=='dense':minutes=390+i*4
        if k=='regular':minutes=450
        if minutes is not None:import_sleep(repo,datetime.fromisoformat(date+'T18:00:00+08:00'),minutes)
        sets={BENCH:[dict(reps=reps,rir=2)],INCLINE:[dict(reps=reps,rir=2)],FLY:[dict(reps=12,rir=2)]}
        if k=='dense':
            sets={e:[dict(reps=v,rir=1+j%2) for j,v in enumerate(nums)] for e,nums in [(BENCH,[reps,9+i%4,7+i%3]),(INCLINE,[8+i%5,9,8-i%3]),(FLY,[12,11,10])]}
        if k in ['rest','regular']:
            for e in (INCLINE,FLY):sets[e][0].update(rest_recorded_s=185,rest_recorded_method='manual')
            if k=='rest' and i==5:sets[INCLINE][0].update(rest_recorded_s=60,rir=0)
        entry=dict(day=date,sets=sets)
        rows.append(dict(**entry,minutes=minutes))
        history_session(svc, entry, CHEST,'180s')
    wr(out/'input.json',rows)
def run(browser,k):
    out=OUT/k;out.mkdir(parents=True)
    with TemporaryDirectory() as d,chdir(d):
        clear()
        f=Path(d);db=f/'.local/healthzip.sqlite3'
        cutoff='2026-11-30T23:59:59+08:00'
        with closing(Repository(db)) as repo:
            build(repo,k,out)
            with patch('healthzip.workflows.period_report.datetime',_clock(cutoff)):
                report=create_report(repo,dict(cutoff_time=cutoff,timezone='Asia/Shanghai',selection_context={}),period='month',report_month='2026-11',knowledge_root=f/'missing')
            rid=report['report_id'];saved=load_report(repo,rid)
            assert saved['markdown']==report['markdown']
            (out/'report.md').write_text(saved['markdown'])
        saved,summary,raw=web.saved_summary(db,rid)
        wr(out/'summary.json',summary)
        if k in ['signals_changed','signals_late','signals_no_protocol','signals_missing','rhr_M09']:return
        before=web.ledger(db)
        wrapper=web.wrapper(f,cutoff=cutoff,period='month')
        with web.isolated_app(ROOT,f,script=wrapper) as base:
            ctx,p,errors=web.connect_page(browser,base,width=390)
            open_summary(p,base+'/?workspace=review&report='+rid,rid)
            p.set_default_timeout(5500)
            article=p.locator('.hz-decisions')
            article.locator('h2').first.wait_for()
            rec={'errors':errors,'browser':browser.version,'id':rid}
            def shot(key):
                p.wait_for_timeout(230)
                p.screenshot(path=out/(key+'.png'))
                (out/(key+'.txt')).write_text(article.inner_text())
                rec[key]=article.evaluate("""el=>Object.fromEntries(['.hz-step','.hz-update','.hz-pair','.hz-task','.hz-headline','.hz-selection','.hz-session[aria-pressed="true"]','.hz-all-dates'].map(s=>{
                  const n=el.querySelector(s); if(!n)return [s,null];let box=n.getBoundingClientRect();return [s,{text:n.innerText.slice(0,220),top:box.top,bottom:box.bottom,width:box.width,open:n.open,visible:box.height>0&&box.top>=0&&box.bottom<=innerHeight}]}))""")
                wr(out/'receipt.json',rec)
            shot('first')
            if k=='dense':
                toggle=p.locator('.hz-all-dates summary')
                if toggle.count():toggle.click()
                mid=p.locator('[data-date="2026-11-25"]')
                mid.click();shot('selected')
                p.set_viewport_size({'width':320,'height':844});shot('narrow')
                p.set_viewport_size({'width':390,'height':844});shot('back')
                p.locator('.hz-selection button').click()
                shot('what_opened')
                p.keyboard.press('Escape')
            elif k.startswith('signals_') or k.startswith('rhr_'):
                if p.locator('.hz-pair').count():
                    p.locator('.hz-pair').click();shot('evidence')
                    (out/'popup.txt').write_text(p.locator('dialog[open]').inner_text())
                    p.keyboard.press('Escape')
                p.locator('.hz-session').last.click();shot('day')
                ctrl=p.locator('.hz-day-body')
                if ctrl.count():
                    ctrl.focus();p.keyboard.press('Enter')
                    dlg=p.locator('dialog[open]');dlg.wait_for()
                    actual=dlg.locator('[data-ref]').evaluate_all('els=>els.map(e=>[e.dataset.ref,Number(e.dataset.revision)])')
                    assert actual and all(summary['graph']['marks'][uid]['revision']==rev for uid,rev in actual)
                    rec['selected_refs']=actual
                    detail=dlg.inner_text()
                    (out/'selected-popup.txt').write_text(detail)
                    if k=='rhr_M08':assert '68' in detail and '70' in detail
                    if k=='only_last':assert '450' in detail
                    p.screenshot(path=out/'selected-popup.png')
                    p.keyboard.press("Escape");dlg.wait_for(state="hidden")
                    assert ctrl.evaluate("e=>e===document.activeElement")
                    p.locator('.hz-back-month').click();shot('return')
                    assert p.locator('.hz-day-body').count()==0
            else:
                p.locator('.hz-session').last.click();shot('day')
                p.locator('.hz-selection button').click();shot('originals')
                (out/'popup.txt').write_text(p.locator('dialog[open]').inner_text())
                p.keyboard.press('Escape')
            rec['download']=web.download_report(p,saved['markdown'],out/'download.md')
            rec['ledger_same']=before==web.ledger(db);rec['bytes_same']=(out/'download.md').read_bytes()==(out/'report.md').read_bytes()
            wr(out/'receipt.json',rec)
            assert not errors and rec['ledger_same'] and rec['bytes_same']
            ctx.close()
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=os.environ['CHROME'],args=['--no-sandbox'])
    for k in sys.argv[2:] or ['signals_aligned','signals_opposed','signals_missing','signals_changed','signals_no_protocol','signals_late','rhr_M08','rhr_M09','lone_sleep','only_last','rest','regular','dense']:
        try:
            run(browser,k)
            print(k,'ok',flush=True)
        except Exception:print(k,traceback.format_exc(),flush=True)
    browser.close()
