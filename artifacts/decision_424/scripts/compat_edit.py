"""Exercise legacy details after an independent new revision on a throwaway copy."""
import sys,os,json,sqlite3,hashlib
from pathlib import Path
from contextlib import closing,chdir
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright
import monthly_report_v3_browser as web
from decision_compat_419 import snapshot
from healthzip.training.service import TrainingService
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from tests.muscle_judgment_fixture import training_clock
from healthzip.workflows.report_objects import read_multi_period
from decision_replay_419 import open_summary
root=Path.cwd()
source,authority,dest=map(lambda f:Path(f).resolve(),sys.argv[1:4])
version=sys.argv[4]
web.CHROMIUM=Path(os.environ['CHROME'])
with sync_playwright() as pw:
    browser=web.browser_launch(pw)
    for name in ('ordinary','M01','W02'):
        old=authority/version/'old'/name
        expected=(old/'report.md').read_bytes()
        sig=json.loads((old/'signature.json').read_bytes())
        initial=json.loads((old/'receipt.json').read_bytes())
        assert initial['synthetic'] and sig['synthetic']
        out=dest/version/name
        out.mkdir(parents=True)
        uid=sig['report_id']
        with TemporaryDirectory() as folder,chdir(folder):
            work=Path(folder)
            db=work/'.local/healthzip.sqlite3'
            web.copy_database(source/('sealed-'+version)/(name+'.sqlite3'),db)
            a=snapshot(db)
            assert a==initial["end"]
            with closing(Repository(db)) as repo:
                row=repo.one("select set_uuid,revision,reps,ended_at from strength_set where completion_state='completed' and set_type='work' and reps>1 order by ended_at desc limit 1")
                k,rev,reps,ended=row
                with training_clock('2026-12-03T12:00:00+08:00'):
                    edited=TrainingService(repo).edit_set(k,dict(reps=reps-1),base_revision=rev)
                assert edited['revision']==rev+1
            with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as check:
                new=check.execute('select set_uuid,revision,reps,ended_at from strength_set where set_uuid=?',(k,)).fetchone()
                assert new==(k,rev+1,reps-1,ended)
            b=snapshot(db)
            assert a['training_event']<b['training_event']
            assert all(a[t]==b[t] for t in ('objects','joint_period_report','analysis_run','frozen_sha256'))
            with closing(Repository(db)) as repo:
                for _ in range(3):
                    r=load_report(repo,uid)
                    assert r['markdown'].encode()==expected
                    data=read_multi_period(repo,r,fields=('observation_summary','report_plan'))
                    assert data=={key:sig[key] for key in ('observation_summary','report_plan') if key in sig}
            script=web.wrapper(work,cutoff='2026-12-05T17:10:00+08:00',period='month' if name=='M01' else 'week')
            with web.isolated_app(root,work,script=script) as base:
                ctx,page,errors=web.connect_page(browser,base,width=390)
                open_summary(page,base+'/?workspace=review&report='+uid,uid)
                body=page.get_by_test_id('stMain')
                before=body.inner_text()
                trigger=page.locator('.hz-week-row,.hz-track')
                details=page.locator('summary').filter(has_text='关键记录与实际 RIR')
                if trigger.count():
                    kind='chart'
                    trigger.first.click()
                    dlg=page.locator('dialog[open]');dlg.wait_for()
                    assert dlg.locator('[data-ref]').count()>=2
                    details_text=dlg.inner_text()
                    page.screenshot(path=out/'details.png')
                    page.keyboard.press('Escape')
                elif details.count():
                    kind='records'
                    details.first.click()
                    web.settled(page)
                    details_text=body.inner_text()
                    assert details_text!=before
                    page.screenshot(path=out/'details.png')
                else:
                    kind='legacy'
                    page.get_by_text('全部轨迹',exact=True).first.click()
                    web.settled(page)
                    details_text=body.inner_text()
                    assert "轨迹范围" in details_text
                    page.screenshot(path=out/'details.png')
                (out/'details.txt').write_text(details_text)
                downloaded=web.download_report(page,expected.decode(),out/'download.md')
                assert not errors
                ctx.close()
            c=snapshot(db)
            assert c==b
            receipt=dict(version=version,source_id=uid,old_set=list(row),new_set=new,
                         before=a,after_edit=b,after_read=c,detail=kind,download=downloaded,service_reopens=3,errors=errors)
            (out/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2))
            print(version,name,kind,downloaded['sha256'],flush=True)
    browser.close()
