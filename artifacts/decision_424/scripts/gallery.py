from pathlib import Path
import json,csv,hashlib,struct
from catalog import items,flows
root=Path(__file__).resolve().parents[1]
data=[]
def add(id,title,pairs,desc,refs,**extra):
    steps=[]
    for label,p in pairs:
        widths={}
        for width in (390,1440,320):
            v=dict(w=width,folder='root' if width==390 else 'desktop',r='reports' if width==390 else 'desktop/reports',o='offline' if width==390 else 'offline-desktop',apple='I' if width==390 else 'I1440',c='C' if width==390 else 'C1440')
            def frame(side):
                f=p.format(s=side,**v)+'.png'
                # The extra final phone runs use the same scripted histories.
                if width==390 and side=='after' and f.startswith('train/after/') and (root/f[6:]).is_file():
                    f=f[6:]
                a=root/f
                if not a.exists():return
                with a.open('rb') as buf:
                    if struct.unpack('>I',buf.read(20)[16:])[0]!=width:return
                t=a.with_suffix('.txt')
                if not t.exists() and 'offline' in f and (a.parent/'results.json').exists():
                    t=a.parent/'results.json'
                if not t.exists() and 'reports/' in f:
                    t=a.parent/(a.stem.split('-')[0]+'_reader.json')
                if not t.exists() and (a.parent/'receipt.json').exists():
                    t=a.parent/'receipt.json'
                return [f,str(t.relative_to(root)) if t.exists() else None]
            a=frame('before');b=frame('after')
            if a and b:widths[width]=[a,b]
        if widths:steps.append([label,widths])
        else: print('missing pair',id,p)
    for f in refs:assert (root/f).is_file(),f
    assert steps,id
    data.append(dict(id=id,title=title,steps=steps,desc=desc,refs=refs,**extra))
def series(path,*names):return [(n,path+f) for n,f in names]
def t(g,name,first='open',second='changed-option'):
    return series('train/{s}/'+g+'/{w}/'+name+'/',('首屏',first),('操作后',second))
def i(*names):return series('{s}/apple/{apple}/',*names)
def j(kind):return series('{s}/J/'+kind+'/{w}/',('首屏','02-first'),('滚动后 · 原组','04-details'),('问题分析','07-W1'),('练后记录','08-W2'),('历史重开','09-reopen'))
def o(name,*names):return series('{s}/{o}/'+name+'/',*names)
def reports(name):
    prefix={'timed':'计时与距离','missing':'未填','zero':'零次','nonzero':'已做 4 次','interval':'余力下限','reasons':'中止原因'}[name]
    return [(prefix+' · '+t,v) for t,v in series('{s}/{r}/'+name+'/',('月报首屏','month'),('滚动后 · 月报原组','month-detail0'),('周报首屏','week'),('滚动后 · 周报原组','week-detail0'))]
def v(name):return [(('月报' if name=='month' else '周报')+' · '+t,v) for t,v in series('{s}/visual/A/'+name+'/',('浅色首屏','light-{w}'),('深色首屏','dark-{w}'),('滚动后 · 原组','2026-11-10-sleep' if name=='month' else 'incline-last'),('大字号','large-{w}'))]
def f(*names):return series('{s}/{folder}/free/',*names)
def g(name):return t('G',name)
def ft(*names):return series('train/{s}/F/{w}/timed/',*names)
rising=j('rebound')
stop=j('stopped')
free=f(('第三场结束','25_end'),('输入前','25_begin'),('动作进展','progress'),('周报','week'),('月报','month'))
training=ft(('首屏','open'),('首组保存后','e1-p1-receipt'),('结束','ended'),('重开','reopened'),('周报','week-result'),('月报','month-result'))
phone=o('conflict',('冲突','04_conflict'),('保留电脑端','05_keep_current'),('重连','06_reconnect'),('只改余力','07_after_edit_only_rir'))
imp=i(('最近实测','05-weight-card'),('自定义','06-custom-weight'),('滚动后 · 明细','07-custom-weight-chart'),('活动量','09-activity'),('睡眠','11-sleep'),('运动','12-workout'),('扩大范围','16-cycle'),('修订','19-pending'),('重开','24-reopened'),('新签发','25-new'))
c=series('{s}/apple/Cdriver/{c}/',('首次导入','08-mixed'),('心率','09-heart'),('换表','10-other'),('第一组','first'),('三组','three'),('订正','corrected'),('结束','finished'))
ab=series('{s}/journey/B/',('练前','review-390'),('录入','record'),('第二组','second'),('结束','finished'))
sets=[v('month')+series('{s}/journey/A/',('练前','review-{w}'),('只练平板','finished'),('下一周','next/generated'))+v('week'),ab+[(('跨周对照 · '+n),v) for n,v in training],c,v('month')+series('{s}/visual/A/corrected/',('订正后','corrected')),free,training,g('side')+[('仅热身',g('warm')[1][1]),('缺档位',g('gear')[1][1])],phone+o('notes',('仅补备注','09_note_only')),imp,rising+[('中止 · 首屏',stop[0][1]),('中止 · 原组',stop[1][1])]]
more=['after/journey/A/month.md','train/after/F/390/timed/receipt.json','after/apple/judge.json','after/visual/A/corrected/report.md','after/E/reports.json','after/F/390/timed/month/report.md','train/logs/audit.json','after/H4/H/http.json','after/apple/migration.json','after/J/stopped/390/month.md']
domain=['review.md','train/README.md','apple/README.md','acceptance.md','free/README.md','train/README.md','train/README.md','offline/README.md','apple/README.md','checks/independent.md']
for it,steps,doc,read in zip(flows,sets,more,domain,strict=True):
    letter,title,description,ref,scope=it
    ref=ref.replace('free/E/','after/E/').replace('train/after/F/390/timed/','after/F/390/timed/').replace('train/after/G/390/side/','after/G/390/side/').replace('offline/H/','after/H4/H/')
    add(letter,title,steps,description,[ref,doc,read],status='已通过',group='流程 '+letter,scope=scope)
progress=series('{s}/{folder}/',('最近中止','abort/progress'),('次组中止','mixed_abort/progress'),('技限完成','limited/progress'),('只有中止','only_abort/progress'))
controls=series('{s}/apple/controls/',('日期输入','custom-{w}-100'),('体重页','weight-{w}-100'),('总览','overview-{w}-100'),('150%','custom-{w}-150'))
pairs=[g('side'),g('warm'),phone,o('notes',('首次结束','08_end'),('仅改备注','09_note_only')),g('gear'),o('copy',('结束后','08_end'),('旧坏项','10_copy_after_end'),('下一场','11_next_session'),('重试','12_retry')),free,progress,reports('timed')+reports('nonzero')+reports('missing')+reports('zero'),reports('interval')+reports('reasons'),[('W1 · 三动作','{s}/{folder}/questions/differ')]+stop[2:4],imp[:3],imp[1:5],imp[6:7]+i(('再次打开','17-cycle-again'),('再次关闭','18-off')),imp[7:],training+series('train/{s}/F/{w}/compact/',('三动作 · 结束','ended'),('三动作 · 重开','reopened')),controls+i(('冻结报告链接','25-new'))+series('{s}/apple/controls/',('焦点','date-focus'),('日历','calendar'),('跟随系统','system-dark'),('降低透明度','solid-light'))+v('month'),sets[-1],imp[5:6]+i(('新增事件','22-added-event'),('重复导入','23-added-event-again')),controls[2:3]]
original=list(csv.DictReader(open(root/'checks/original.csv',encoding='utf-8-sig')))
risks={3:'未测同一设备多标签同时操作。',4:'旧客户端需更新才能补记。',6:'不涵盖设备丢失、浏览器主动清除存储。',7:'缺的条件不追认历史，确认自本次起生效。',8:'演示以当前可见修订回查，历史签发单独核验。',11:'练后 24 小时是观察范围，未验证真实生理效应。',13:'历史回放只代表当时可见资料。',15:'弱身份仍需本人选择，不能自动证明同一测量。',16:'键盘遮挡按缩短可视区域模拟，未在实体机测试。',17:'Chromium 实测。无 Safari、实体机、读屏器或全面控件状态组合认证。',19:'老库部分子项缺批次来源，仅保留审计并标待核，不主张可推回真实重复次数。',20:'复现的是测试污染，不能据此推定线上日期错误。'}
tests = {
  'tests/integration/test_training_guard_424.py':{1,2,5},
  'tests/training/test_offline_recovery_424.py':{3,4,6},
  'tests/training/test_free_recording_424.py':{7},
  'tests/integration/test_work_reading_424.py':{7,9,11,18},
  'tests/integration/test_questions_sdnn_424.py':{11},
  'tests/integration/test_apple_history_424.py':{12,13,14,15,19},
  'tests/integration/test_report_graph_interface_423.py':{9,10,18},
  'scripts/verify_results.py':{9,10},
  'scripts/progress_open.py':{8},
  'train/scripts/audit.py':{1,2,5,16},
  'apple/verify.py':{12,13,14,15,16,17,19,20},
  'tests/integration/test_workspace_summary_ui.py':{20},
  'tests/integration/test_workspace_switching.py':{20}
}
for n,(row,it,steps) in enumerate(zip(original,items,pairs,strict=True),1):
    title,flow,old,new,changes,ctrl,e,other=it
    status='部分验证' if n==17 else '已通过'
    risk=risks.get(n,'合成数据和本地环境，未评估真实训练效果。')
    if n==12:ctrl+=' 另见 after/apple/browser.json。'
    if n==15:ctrl+=' 选择前后独立查库见 after/apple/I/steps.json。'
    if n==20:ctrl+=' 对照图展示总览正常入口，顺序问题以两次测试日志为准。'
    other=other.replace('free/E/','after/E/').replace('train/after/F/390/timed/','after/F/390/timed/').replace('train/after/G/390/','after/G/390/').replace('offline/H/','after/H4/H/')
    row.update({'基线复现证据':'before/'+e+' ｜ '+old,'修复文件与测试':changes+' 复核见 '+'、'.join(name for name,nums in tests.items() if n in nums),'候选验证证据':'after/'+e+' ｜ '+new,'对照证据':ctrl+' '+other,'当前状态':status,'限制及未验证范围':risk})
    add(f'{n:02}',title,steps,new,['before/'+e,'after/'+e,other],before=old,control=ctrl,status=status,group=row['优先级']+' · '+row['任务编号'],scope=flow,risk=risk)
with open(root/'acceptance_424.csv','w',encoding='utf-8-sig',newline='') as stream:
    writer=csv.DictWriter(stream,fieldnames=original[0]);writer.writeheader();writer.writerows(original)
(root/'cases.json').write_text(json.dumps(data,ensure_ascii=False,indent=1))
def expand(s):return json.dumps(s,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
reports=[]
for d in ['after','free','offline','train','before','compat']:
    for p in sorted((root/d).rglob('*.md')):
        if 'README' in p.name or p.name=='expected.md':continue
        body=p.read_text()
        if not body.startswith('# ') or not any(k in body[:48] for k in ['报告','复盘','月报','周报','回顾']):continue
        reports.append([str(p.relative_to(root)),body.splitlines()[0].lstrip('# '),hashlib.sha256(p.read_bytes()).hexdigest(),body])
print('reports',len(reports))
(root/'index.html').write_text((root/'scripts/index.template').read_text().replace('__DATA__',expand(data)))
(root/'library.html').write_text((root/'scripts/library.template').read_text().replace('__DATA__',expand(reports)))
