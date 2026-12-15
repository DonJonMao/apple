"""Read stored evidence directly. No product code or kit validators used."""
import json,sys
from pathlib import Path
d=Path(sys.argv[1]);checks={}
def read(p):return json.loads(p.read_text())
def check(k,test):checks[k]=bool(test)
count=clicks=distinct=correct=0
stops=set()
for file in sorted((d/'reports').glob('*/raw.json')):
    c=file.parent.name;rows=read(file)
    for period in ['week','month']:
        key=f'{c}/{period}'
        doc=file.with_name(period+'.md')
        data=read(file.with_name(period+'.json'))
        ui=read(file.with_name(period+'_reader.json'))
        count+=1;clicks+=len(ui['dialogs'])
        check(key+'/bytes',doc.read_bytes()==file.with_name(period+'-download.md').read_bytes())
        marks=data['graph']['marks']
        for row in rows:
            uid=row['set_uuid']
            if uid not in marks:
                continue
            m=marks[uid]
            check(key+'/version/'+uid,m['revision']==row['revision'] and m['occurred_at']==row['ended_at'])
            if row['completion_state']!='aborted':continue
            stops.add(uid);distinct+=1
            vals={'repetitions':('reps','次'),'duration':('duration_s','秒'),'distance':('distance_m','米')}
            k,unit=vals[row['mode']]
            refs=[l for l in doc.read_text().splitlines() if uid in l and l.startswith('- 中止组')]
            dialog=next(v for v in ui['dialogs'] if v['refs'][0]==uid)
            expected=format(row[k],'g')+' '+unit if row[k] is not None else '次数未填'
            match=(len(refs)==1 and expected in refs[0] and expected in dialog['text'] and m['value']==row[k] and m['unit']==unit and not m['comparison_eligible']
                   and not any(uid in r['refs'] for s in data['graph']['scopes'] for r in s['rows']))
            correct+=match;check(key+'/source/'+uid,match)
            if row['stop_reason']=='volitional_failure':
                check(key+'/failure', '力竭' in dialog['text'] and 'volitional_failure' in refs[0])
        if c=='interval':
            check(key+'/lower',all('自报余力 ≥'+v in ui['dialogs'][0]['text'] and '≥'+v in doc.read_text() for v in '12'))
        if c=='weight': check(key+'/load',all(v in ui['dialogs'][0]['text'] for v in ('40 kg','60 kg')))
check('denominators',(count,clicks,len(stops),distinct)==(14,20,9,18))
root=d/'root'
for c,strings in {'abort':['11-27','中止','11-24','8 → 10'],'only_abort':['中止','尚无完成组'],'mixed_abort':['第 2 组','0 次','中止','9 次'],'limited':['12 次','不适','受限'],'gap':['两场之间','中止']}.items():
    content=(root/c/'progress.txt').read_text()
    check('08/'+c,all(s in content for s in strings))
controls=read(root/'controls/result.json')
for name in ['bare','basis','equipment']:
    v=controls[name]['headline']
    check('07/'+name,all(s in v for s in ['12 次','10 次','8 次','尚未确认']) and '条件已变' not in v)
for name in ['known','protocol']:check('07/'+name,'下降' in controls[name]['headline'])
check('07/changed','器械改变' in controls['changed']['headline'])
check('07/weight','65 kg' in controls['weight']['headline'])
w1,w2,w4=read(root/'questions/differ.json')['questions']
check('11/W1',all(v in w1['observation'] for v in ['平板','上斜','夹胸','+1 次','-1 次','持平']) and not w1['counterevidence'])
check('11/W2','共 4 场' in w2['observation'] and '记录的 0 场' in w2['observation'] and not w2['support'])
for width in ('390','1440'):
    for kind in ('stopped','rebound'):
        folder=d/'J'/kind/width
        first=(folder/'02-first.txt').read_text()
        data=read(folder/'receipt.json')
        check('J/'+width+kind,data.get('frozen_unchanged') and all((folder/(k+'.md')).read_bytes()==(folder/'month.md').read_bytes() for k in ['download','reopened']))
        if kind=='stopped':
            uid=read(folder/'raw.json')[2]['uuid']
            check('18/'+width+kind, '2026-11-24' in data['visible_dates'] and data['refs'][0][0]==uid)
        else:check('18/'+width+kind,all(s in first for s in ['4 次回升','7→9→10→11→12','早些时候','4 次回落']) and '解释近期回落' not in first)
print(json.dumps(dict(issues=count,dialogs=clicks,stopped_refs=distinct,correct=correct,failed=[k for k in checks if not checks[k]],checks=checks),indent=2,ensure_ascii=False))
sys.exit(int(not all(checks.values())))
