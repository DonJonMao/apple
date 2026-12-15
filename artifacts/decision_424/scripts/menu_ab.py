"""Repeat A/B in a fresh loopback app. Enter only via the overview and visible menus.

Run from the tested source root with ROOT, PYTHONPATH and CHROME set as in replay.md.
python /path/to/scripts/menu_ab.py /new/path/menu A B
"""
from pathlib import Path
import inspect
import os
import sys
import json
import hashlib

import healthzip
import flow_420_browser as flow420
import flow_422_browser as flow422
import monthly_report_v3_browser as web

root=Path(os.environ['ROOT']).resolve()
assert Path.cwd()==root and Path(healthzip.__file__).resolve().is_relative_to(root/'src')
assert __debug__
web.CHROMIUM=Path(os.environ['CHROME'])
os.environ.pop('ARCHIVE_FOLLOWUP',None)
if len(sys.argv)<3: sys.argv.extend(['A','B'])
assert set(sys.argv[2:]) <= {'A','B'}
events={}


def snap(check, stage, action):
    p=check.page
    out=check.output/'menu'
    out.mkdir(exist_ok=True)
    sequence=events.setdefault(out,[])
    p.wait_for_timeout(300)
    web.settled(p)
    tag=f'{len(sequence)+1:02d}-{stage}'
    p.screenshot(path=out/(tag+'.png'))
    (out/(tag+'.txt')).write_text(p.locator('body').inner_text())
    sequence.append(dict(tag=tag,action=action,url=p.url,viewport=p.viewport_size,
                         browser=p.context.browser.version,ledger=web.ledger(check.database)))
    (out/'steps.json').write_text(json.dumps(sequence,ensure_ascii=False,indent=2))
    print(check.output.name,tag,action,flush=True)


def navigate(check, base, stage):
    p=check.page
    before=web.ledger(check.database)
    p.goto(base)
    p.locator('footer.app-footer').wait_for()
    menu=p.get_by_role('button',name='菜单 · 总览').first
    menu.wait_for()
    snap(check,stage+'-start','打开总览')
    menu.click()
    target='训练' if stage=='workout' else '复盘'
    entry=p.get_by_role('button',name=target,exact=True).last
    entry.wait_for()
    snap(check,stage+'-menu','打开菜单')
    entry.click()
    if target=='训练':
        check.wait(lambda:check.testid('continue-training').is_visible(),'training from overview',timeout=60000)
        snap(check,stage+'-training','选择训练')
    else:
        p.get_by_text('复盘范围',exact=True).first.wait_for()
        web.settled(p)
        period='本月' if stage=='month' else '本周'
        p.locator('[data-testid=stRadio]').get_by_text(period,exact=True).first.click()
        label='生成 2026-11 月报' if stage=='month' else '生成当前周期复盘'
        p.get_by_role('button',name=label,exact=True).first.wait_for()
        snap(check,stage+'-review','选择复盘和'+period)
    assert web.ledger(check.database)==before


def reopen(check, identity):
    p=check.page
    p.get_by_role('button',name='复盘',exact=True).first.click()
    p.get_by_text('已保存的复盘',exact=True).first.click()
    btn=p.get_by_role('button',name='打开这份复盘',exact=True).first
    btn.wait_for()
    snap(check,'next-list','展开已保存的复盘')
    btn.click()
    p.get_by_role('button',name='返回当前周期复盘',exact=True).first.wait_for()
    p.locator('[data-hz-report-id="'+identity+'"]').first.wait_for(state='attached',timeout=60000)
    snap(check,'next-reopen','打开刚签发的下一周复盘')


def replace(text,old,new):
    assert text.count(old)==1,old
    return text.replace(old,new)


def adapt(fn,changes,**extra):
    source=inspect.getsource(fn)
    for old,new in changes:
        source=replace(source,old,new)
    assert '.goto(' not in source and '?workspace=' not in source
    ns=dict(fn.__globals__,navigate=navigate,reopen=reopen,**extra)
    exec(compile(source,'menu_ab:'+fn.__name__,'exec'),ns)
    return ns[fn.__name__]


week=adapt(flow420.week,[
    ('page.goto(base + "/?workspace=review&report_mode=week")','navigate(check,base,"next")'),
    ('open_summary(page, base + "/?workspace=review&report=" + identity, identity)','reopen(check,identity)')])
workout=adapt(flow422.workout,[
    ('page.goto(base + "/?workspace=strength")','navigate(check,base,"workout")')], week=week)
file=Path(__file__).parent/'prior/journey.py'
source=file.read_text()
for old,new in [
    ("p.goto(base+'/?workspace=review&report_mode='+period)",'navigate(check,base,period)'),
    ("p.goto(base+'/?workspace=strength')",'navigate(check,base,"workout")'),
    ("from flow_420_browser import clock_app, state, week","from flow_420_browser import clock_app, state"),
    ("from flow_422_browser import workout, inputs as fields, NEXT","from flow_422_browser import inputs as fields, NEXT"),
    ("result['completed']=True","result['completed']=True;result['menu_steps']=len(events[out/'menu']);result['source']=str(healthzip.__file__);result['browser']=browser.version"),
]:
    source=replace(source,old,new)
assert '.goto(' not in source and '?workspace=' not in source
exec(compile(source,str(file),'exec'),dict(week=week,workout=workout,navigate=navigate,events=events,healthzip=healthzip))
