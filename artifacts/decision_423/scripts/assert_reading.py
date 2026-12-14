"""Audit actual page text, raw observations, frozen references and downloads."""
import json,sys,re
from pathlib import Path
root=Path(sys.argv[1])
result={}
def read(p):return json.loads(p.read_text())
def test(k,c,expected,ok):
    result[k]=dict(case=c,expected=expected,passed=bool(ok))
def live(c):return root/c/'live'
def graphs(c,period):return read(live(c)/(period+'.json'))
def text(c,key):return (live(c)/(key+'.txt')).read_text()
c='zero_latest'
logs=read(live(c)/'raw.json');stop=logs[-1]
assert stop['completion_state']=='aborted' and stop['reps']==0 and logs[-2]['reps']==10
for key in ('week','month'):
    data=graphs(c,key);page=text(c,key)
    test('02-'+key,c,'11/24 完成，11/27 中止可查，不进完成组',all(t in page for t in ('11/24','11/27','中止','原因未记录')) and data['coverage']['recorded_work_sets']==(1 if key=='week' else 3) and data['marks'].get(stop['uuid'],{}).get('revision')==stop['revision'] and stop['uuid'] not in data['scopes'][0]['rows'][0]['refs'] and '中止' in (live(c)/(key+'.md')).read_text())
c='unusable_end'
test('02-quality',c,'两种限制',all('不适' in text(c,k) and '动作质量受限' in text(c,k) for k in ('week','month')))
c='gap_most';raw=read(live(c)/'raw.json')
falls=[(a,b) for a,b in zip(raw,raw[1:]) if a['reps']>b['reps']]
paired=[(a,b) for a,b in falls if a['sleep'] and b['sleep']]
assert len(falls)==5 and len(paired)==1
g=graphs(c,'month');row=g['scopes'][0]['rows'][0]
test('03',c,'5 次中只有 1 对，最近 4 次缺，反例独立',all(all(t in s for t in ['5 次回落','1 次','11/5','11/8','4 次','405','10']) and '回落前睡眠没有缩短' not in s for s in [text(c,'month'),(live(c)/'month.md').read_text()]) and [p['uuid'] for p in paired[0]] in row['pairs'] and row.get('coverage',{}).get('falls')==5 and row['coverage']['paired_falls']==1)
c='chest_conflict'
for key in ('week','month'):
    t=text(c,key).splitlines()[1]
    test('04-'+key,c,'首组增加次组回落、夹胸持平', ('第 1 组' in t or '首组' in t) and ('第 2 组' in t or '第二组' in t) and '夹胸' in t and (('多 1' in t and '少 1' in t) if key=='week' else ('8→11' in t and '12→9' in t)))
c='rhr_M08'
def probe(c,k):return (root/'probes'/c/(k+'.txt')).read_text()
test('07',c,'选日保留心率及两端',all(t in probe(c,'day') for t in ('68','70','静息心率','bpm','返回全月')) and '睡眠 无法配对' not in probe(c,'day'))
test('07-single','only_last','单晚可查', '450' in probe('only_last','day') and '缺' in probe('only_last','day'))
test('07-both','signals_aligned','睡眠和心率都可查',all(t in probe('signals_aligned','popup') for t in ('睡眠','心率','68','70')))
c='timing_inversion'
test('11',c,'同期低 5，最近 6→9',all(t in text(c,'week-aligned').replace(' ','') for t in ('低5','6→9')))
test('11-rest','rest','上斜实记与余力',all(t in probe('rest','first').replace(' ','') for t in ('185→60','2→0')))
test('11-rir','rir_drop','下拉努力变化',all(t in text('rir_drop','month') for t in ('余力','减少')))
test('control','two_sessions','同日早晚不合并',len(graphs('two_sessions','month')['scopes'][0]['rows'][0]['refs'])==4)
test('controls','zero_mid','中止阻断趋势',graphs('zero_mid','week')['scopes'][0]['rows'][0]['last']['delta'] is None)
print(json.dumps(result,ensure_ascii=False,indent=2))
sys.exit(int(not all(x['passed'] for x in result.values())))
