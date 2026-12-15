"""Synthetic H and holdouts. Run in checkout, write evidence to a fresh folder."""
import json
import os
import secrets
import sys
import tempfile
import threading
from contextlib import chdir, closing
from datetime import datetime, timedelta
from pathlib import Path

import healthzip
from playwright.sync_api import sync_playwright
from healthzip.db.repository import Repository
from healthzip.sync_server import HealthZipHTTPServer
from healthzip.training import TrainingService
from healthzip.workflows.calendar_facts import read_report_day
from tests.muscle_judgment_fixture import training_clock
from tests.report_fixture_421 import issue, MONTH_CUTOFF, WEEK_CUTOFF

root = Path(sys.argv[1]).resolve()
legacy = json.loads(Path(__file__).with_name('legacy.json').read_text())
key = 'healthzip.training.offline.v1.3'
stamp = '2026-11-25T17:59:00+08:00'
reps, rir = '实际次数', '实际 RIR（未知留空）'
note, rpe, minutes = '结束反馈 / 未完成原因', '整次训练 RPE 0–10（可留空）', '整次训练时长分钟（可留空）'
ss_fields = ('session_uuid','started_at','ended_at','revision','session_rpe','session_rpe_scale',
             'session_rpe_collected_at','duration_seconds','duration_protocol','feedback','notes','session_status')
set_fields = ('session_id','set_uuid','set_number','revision','load_basis','load_value','load_unit','reps','rir',
              'started_at','ended_at','available_at','completion_state','duration_s','distance_m')


def pick(obj, keys):
    return {k:obj[k] for k in keys if k in obj}


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def run(browser, work, mode):
    folder = root / mode
    folder.mkdir(parents=True,exist_ok=True)
    db = work/'offline.sqlite3'
    token = secrets.token_urlsafe(24)
    trace, wire, errors, lose = [], [], [], []
    with closing(Repository(db)) as repo:
        template = TrainingService(repo).create_template('离线卧推', [{
            'exercise_id':'psa.ex.smith_incline_press',
            'condition':{'load_basis':'plates_per_side_kg', 'load_basis_confirmed':True},
            'targets':{'sets':[{'set_type':'work','reps_min':8,'reps_max':12}]}
        }])

    def start(port=0):
        http = HealthZipHTTPServer(('127.0.0.1',port),db,token,1024*1024)
        t = threading.Thread(target=http.serve_forever, daemon=True)
        t.start()
        return http,t

    def stop():
        server.shutdown()
        server.server_close()
        thread.join()

    server,thread = start()
    base = 'http://127.0.0.1:'+str(server.server_address[1])
    print('browser',browser.version,healthzip.__file__,mode,flush=True)

    def record(route):
        payload = route.request.post_data_json
        response = route.fetch()
        body = response.json()
        item = {'posted':payload,'status':response.status,'response':body}
        wire.append(item)
        if lose and payload['events'][0]['operation']==lose[0]:
            item['deliberately_lost']=lose.pop(0)
            route.abort('failed')
        else:
            route.fulfill(response=response)

    def open_page(download=False):
        ctx=browser.new_context(viewport={'width':390,'height':844},timezone_id='Asia/Shanghai',locale='zh-CN')
        ctx.route('**/v1/training/events',record)
        page=ctx.new_page()
        page.set_default_timeout(7500)
        page.clock.set_fixed_time(datetime.fromisoformat(stamp))
        page.on('dialog',lambda d:d.accept())
        page.on('pageerror',lambda ex:errors.append(str(ex)))
        path=work/'phone.html'
        if download:
            page.goto(base+'/training/offline')
            page.locator('#connection summary').click()
            with page.expect_download() as d:
                page.locator('#download').click()
            d.value.save_as(path)
            assert token not in path.read_text()
        page.goto(path.as_uri())
        if not page.locator('#sync').is_visible():page.locator('#connection summary').click()
        return page

    def press(label): page.get_by_role('button',name=label,exact=True).click()
    def field(label): return page.get_by_label(label,exact=True)
    def fill(label,value): field(label).fill(str(value))

    def reload():
        page.reload()
        if not page.locator('#sync').is_visible():page.locator('#connection summary').click()

    def sync():
        page.locator('#sync').click()
        page.wait_for_function('!syncing')

    def connect():
        with page.expect_response('**/v1/training/bootstrap') as res:
            page.locator('#connect').click()
        page.wait_for_function("document.querySelector('#notice').textContent.includes('已缓存在这台设备')")
        return [s['session_uuid'] for s in res.value.json()['sessions']]

    def independent():
        with closing(Repository(db)) as repo:
            svc=TrainingService(repo)
            sessions=[]
            for row in reversed(svc.list_sessions()):
                ss=svc.get_session(row['id'])
                if ss['name']=='独立日期对照': continue
                sessions.append({**pick(ss,ss_fields),'sets':[pick(r,set_fields) for r in ss['sets']]})
            return {'sessions':sessions,'unresolved':len(svc.list_conflicts()),
                    'event_count':len(svc.audit_events()),'audit':[
                        pick(e,('event_id','entity_type','entity_id','action','status','base_revision','recorded_at','occurred_at'))
                        for e in svc.audit_events() if e['action']!='start_session']}

    def snapshot(name,shot=True):
        local=page.evaluate("""key=>{const s=JSON.parse(localStorage.getItem(key));
          return {sessions:s.sessions.filter(t=>t.name!=='独立日期对照'),outbox:s.outbox,active:s.active,conflicts:s.conflicts}
        }""",key)
        visible=page.locator('body').inner_text()
        content={'step':name,'visible':visible,'local':local,'http_through':len(wire),'database':independent(),
                 'values':page.locator('#active input').evaluate_all('a=>a.map(n=>[n.getAttribute("aria-label"),n.value])'),
                 'widths':page.evaluate('()=>[innerWidth,document.documentElement.scrollWidth]')}
        assert token not in str(content)
        assert content['widths'][1]<=content['widths'][0],content['widths']
        if shot: page.screenshot(path=folder/(name+'.png'),full_page=True,mask=[page.locator('#token')])
        trace.append(content)
        print(name,len(local['outbox']),len(content['database']['sessions']),flush=True)
        return content

    def advance(minute=1):
        clock[0]+=timedelta(minutes=minute)
        page.clock.set_fixed_time(clock[0])

    def start_training():
        page.locator('#template').select_option(template['id'])
        page.locator('#start').click()

    def complete(weight,n,r):
        fill('重量 / 刻度',weight)
        fill(reps,n)
        fill(rir,r)
        press('确认完成')

    def pick_choice(label):
        page.get_by_role('button',name=label).click()
        page.wait_for_function('!syncing')

    def pc(what):
        with closing(Repository(db)) as repo:
            return what(TrainingService(repo))

    def dose(value):
        return pc(lambda ts:ts.edit_set(uid,{'reps':value},base_revision=ts.get_set(uid)['revision']))

    def report(name,cutoff):
        with closing(Repository(db)) as repo:
            doc,summary=issue(repo,cutoff)
            (folder/(name+'.md')).write_text(doc['markdown'])
            save(folder/(name+'.json'),summary)
            frozen=read_report_day(repo,doc,'2026-11-25')
            match=next(s for s in frozen["sessions"] if s["session_uuid"]==a["session_uuid"])
            observed=TrainingService(repo).session_as_of(a["session_uuid"],cutoff_time=cutoff)
            save(folder/(name+'-source.json'),{"frozen":pick(match,ss_fields),"at_cutoff":pick(observed,ss_fields)})
            assert match["revision"]==observed["revision"]==(2 if name=="issued-before-note" else 3)
            assert observed["feedback"]["notes"]==("按计划完成" if name=="issued-before-note" else "按计划完成，备注已更新")
            return doc

    try:
        page=open_page(True)
        page.locator('#base').fill(base)
        page.locator('#token').fill(token)
        connect()
        page.context.set_offline(True)
        advance()
        if mode=='mixed':
            page.locator('#start').click()
            def add(exercise,basis):
                page.locator('#active details summary').first.click()
                field('动作').select_option('psa.ex.'+exercise)
                field('重量口径').select_option(basis)
                field('我确认上述重量口径').check()
                press('加入本次训练')
                return page.locator('section.set').last
            row=add('plank','bodyweight_no_external')
            row.get_by_label('持续秒数').fill('17.5')
            row.get_by_role('button',name='确认完成',exact=True).click()
            row=add('farmer_carry','per_dumbbell_kg')
            row.get_by_label('距离米').fill('23.75')
            row.get_by_label('重量 / 刻度').fill('12.5')
            row.get_by_label('单位',exact=True).select_option('stack_level')
            row.get_by_role('button',name='确认完成',exact=True).click()
            assert '重量口径请选择' in snapshot('02_wrong_unit')['visible']
            row.get_by_label('单位',exact=True).select_option('kg')
            row.get_by_role('button',name='确认完成',exact=True).click()
            row=add('assisted_pull_up','assistance_setting')
            row.get_by_label('重量 / 刻度').fill('12.5')
            row.get_by_label(reps).fill('6.25')
            row.get_by_label(rir).fill('0')
            row.get_by_role('button',name='确认完成',exact=True).click()
            assert '整数' in snapshot('03_fractional_reps')['visible']
            row.get_by_label(reps).fill('6')
            row.get_by_role('button',name='确认完成',exact=True).click()
            advance(5)
            press('结束并保存反馈')
            reload()
            page.context.set_offline(False)
            sync()
            last=snapshot('04_synced_train')
            assert not last['local']['outbox']
            sets=last['database']['sessions'][0]['sets']
            assert len(sets)==3 and sets[0]['duration_s']==17.5 and sets[0]['rir'] is None
            assert sets[1]['distance_m']==23.75 and sets[1]['load_value']=='12.5'
            assert sets[2]['reps']==6 and sets[2]['rir']==0 and sets[2]['load_basis']=='assistance_setting'
            return
        start_training()
        advance(4)
        complete(30,10,2)
        s=snapshot('01_offline')
        if mode=='H':
            with page.expect_download() as d:
                page.locator('#export').click()
            path=work/'backup.json'
            d.value.save_as(path)
            assert token not in path.read_text() and not json.loads(path.read_text())['token']
            save(folder/'backup-no-credentials.json',json.loads(path.read_text()))
            page.context.close()
            page=open_page()
            page.locator('#import').set_input_files(path)
            field(reps).wait_for()
            assert not page.locator('#token').input_value()
            assert snapshot('02_restored')['local']==s['local']
            page.locator('#token').fill(token)
        page.context.set_offline(False)
        sync()
        s=snapshot('03_synced')
        a=s['database']['sessions'][0]
        uid=a['sets'][0]['set_uuid']
        original=a['sets'][0]['ended_at']
        advance()
        page.context.set_offline(True)
        fill(reps,8)
        press('确认完成')
        if mode=='successor':
            fill(rir,1)
            press('确认完成')
        dose(9)
        if mode=='old':
            for i in range(32):
                advance()
                pc(lambda ts:ts.start_session('独立日期对照'))
        page.context.set_offline(False)
        sync()
        s=snapshot('04_conflict')
        assert s['database']['unresolved']==1 and s['local']['outbox'][0]['delivery']=='conflicted'
        assert '保留电脑端 9 次' in s['visible'] and '采用本机 8 次' in s['visible']
        if mode=='old':
            assert a['session_uuid'] not in connect()
            fill(rir,1)
        if mode=='server_changes':
            advance()
            dose(11)
            pick_choice('采用本机 8 次')
            s=snapshot('05_not_silent')
            assert '保留电脑端 11 次' in s['visible'] and s['database']['unresolved']==1
        if mode=='H':lose.append('resolve_conflict')
        if mode=='phone':
            count=len(wire)
            page.get_by_role('button',name='采用本机 8 次').dblclick()
            page.wait_for_function('!syncing')
            assert len(wire)==count+1
        else:pick_choice('采用本机 8 次' if mode=='server_changes' else '保留电脑端 9 次')
        if mode=='H':
            s=snapshot('05_lost_reply')
            assert s['local']['conflicts'] and s['local']['outbox'][0]['delivery']=='unknown'
            assert not s['database']['unresolved']
            assert not page.get_by_role('button',name='撤销被拒绝的添加组').count()
            reload()
            sync()
            assert wire[-1]['posted']==wire[-2]['posted'] and wire[-1]['response']['results'][0]['result']['replayed']
            assert independent()['event_count']==s['database']['event_count']
        expected=8 if mode in ('phone','server_changes') else 9
        s=snapshot('06_decided')
        assert field(reps).input_value()==str(expected) and s['database']['sessions'][0]['sets'][0]['reps']==expected
        reload()
        connect()
        assert field(reps).input_value()==str(expected)
        if mode=='successor':
            assert '有后续修改待核对' in s['visible']
            press('按新基线确认后续修改')
        else:
            if mode=='old':assert field(rir).input_value()=='1'
            fill(rir,1)
            press('确认完成')
        sync()
        s=snapshot('07_rir_only')
        final=s['database']['sessions'][0]['sets'][0]
        assert final['rir']==1 and final['reps']==expected and final['ended_at']==original
        assert wire[-1]['posted']['events'][0]['arguments']['changes']=={'rir':1}
        assert not s['local']['outbox']
        if mode!='H':return
        advance(40)
        fill(rpe,7)
        fill(minutes,45)
        fill(note,'按计划完成')
        press('结束并保存反馈')
        sync()
        initial=snapshot('08_end')['database']['sessions'][0]
        prior=report('issued-before-note','2026-11-25T18:46:00+08:00')
        assert initial['session_rpe']==7 and initial['duration_seconds']==2700
        advance(5)
        page.context.set_offline(True)
        fill(note,'按计划完成，备注已更新')
        reload()
        assert field(note).input_value()=='按计划完成，备注已更新'
        press('保存补记反馈')
        snapshot('09_draft_after_reload')
        page.context.set_offline(False)
        sync()
        revised=snapshot('10_note_only')['database']['sessions'][0]
        assert wire[-1]['posted']['events'][0]['arguments']['changes']=={'feedback':{'notes':'按计划完成，备注已更新'}}
        assert all(revised[k]==initial[k] for k in ss_fields if k not in {'feedback','revision'})
        assert revised['feedback']['notes']=='按计划完成，备注已更新'
        press('保存补记反馈')
        assert not snapshot('11_repeat_no_write',False)['local']['outbox']
        assert not page.get_by_role('button',name='复制为新组草稿').count()
        page.evaluate("""p=>{
          const s=JSON.parse(localStorage.getItem(p.key)),x=s.sessions[0].exercises[0];
          p.legacy.event.arguments.session_exercise_id=x.id;
          x.sets.push(p.legacy.row);s.outbox.push(p.legacy.event);localStorage.setItem(p.key,JSON.stringify(s));
        }""",{'key':key,'legacy':legacy})
        reload()
        sync()
        s=snapshot('12_legacy_rejected')
        assert s['local']['outbox'][0]['delivery']=='failed'
        page.context.set_offline(True)
        advance(1440)
        press('复制到新训练')
        assert field(reps).input_value()=='' and field(rir).input_value()==''
        advance(4)
        complete(30,12,1)
        advance(3)
        press('结束并保存反馈')
        snapshot('13_next_offline')
        reload()
        stop()
        server,thread=start(int(base.rsplit(':',1)[1]))
        page.context.set_offline(False)
        connect()
        sync()
        s=snapshot('14_receiver_restart')
        sessions=s['database']['sessions']
        assert len(sessions)==2 and sessions[0]==revised
        b=sessions[1]['sets'][0]
        assert (b['reps'],b['rir'],b['load_value'],b['load_basis'])==(12,1,'30','plates_per_side_kg')
        assert len(s['local']['outbox'])==1 and '接收器已拒绝' in s['visible']
        press('撤销被拒绝的添加组')
        reload()
        sync()
        s=snapshot('15_cancel_only_failed')
        assert not s['local']['outbox'] and not s['local']['conflicts'] and s['database']['sessions']==sessions
        page.locator('#resume').select_option(a['session_uuid'])
        page.locator('#openSession').click()
        for width,theme,scale in [(320,'light',100),(390,'dark',150),(1440,'light',100)]:
            page.set_viewport_size({'width':width,'height':844})
            page.emulate_media(color_scheme=theme)
            page.evaluate("scale=>document.documentElement.style.fontSize=scale+'%'",scale)
            snapshot(f'16_{width}_{theme}_{scale}')
        latest=report('new-week',WEEK_CUTOFF)
        report('new-month',MONTH_CUTOFF)
        assert original[:10] in latest['markdown'] and '9 次' in latest['markdown']
        with closing(Repository(db)) as repo:
            rows=repo.conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%report%'").fetchall()
            persisted=[]
            for row in rows:
                name=row[0]
                columns={entry[1] for entry in repo.conn.execute(f'PRAGMA table_info("{name}")')}
                if {'markdown','report_id'}<=columns:
                    persisted.extend(repo.conn.execute(f'SELECT markdown FROM "{name}" WHERE report_id=?',(prior['report_id'],)))
            assert any(row[0]==prior['markdown'] for row in persisted)
            save(folder/'frozen.json',{'same_markdown':True,'old_id':prior['report_id'],'new_id':latest['report_id']})
        # A later independent correction to the same feedback, followed by explicit zero and clear.
        page.context.set_offline(True)
        fill(note,'手机补记')
        press('保存补记反馈')
        pc(lambda ts:ts.update_session(a['session_uuid'],{'feedback':{'other':{'score':3}},'session_rpe':8},base_revision=revised['revision']))
        page.context.set_offline(False)
        sync()
        snapshot('17_concurrent_feedback')
        pick_choice('采用本机')
        mixed=snapshot('18_merge')['database']['sessions'][0]
        assert mixed['feedback']=={'other':{'score':3},'notes':'手机补记'} and mixed['session_rpe']==8
        for i,(label,value) in enumerate([(rpe,'0'),(minutes,'32.5'),(rpe,'')],19):
            fill(label,value)
            press('保存补记反馈')
            sync()
            row=snapshot(f'{i}_zero_duration_clear')['database']['sessions'][0]
            assert row['ended_at']==initial['ended_at']
            assert row['session_rpe']==(0 if i<21 else None)
            assert row['duration_seconds']==(2700 if i==19 else 1950)
    finally:
        save(folder/'steps.json',trace)
        save(folder/'http.json',wire)
        save(folder/'errors.json',errors)
        page.context.close()
        stop()
        assert not errors


if __name__=='__main__':
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ['CHROME'],args=['--no-sandbox'])
        for case in sys.argv[2:] or ['H','phone','successor','old','server_changes','mixed']:
            with tempfile.TemporaryDirectory() as tmp, chdir(tmp), training_clock(stamp) as clock:
                run(browser,Path(tmp),case)
        browser.close()
