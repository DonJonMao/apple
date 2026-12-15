"""Read-only checks on selected 4.24 invariants. Failures on archived 4.23 outputs are expected.
Checks data, not design, and cannot substitute for full acceptance. No application imports.
"""
import json,sys
from pathlib import Path
if len(sys.argv)!=2: sys.exit('python check_first_six.py <run-dir>')
D=Path(sys.argv[1])
def load(name):
    return json.loads((D/(name+'.json')).read_text(encoding='utf-8'))
def require(ok,what):
    if not ok:raise ValueError(what)
def plans(group,examples):
    suite=load('train/'+group)
    for name,accepted,weight in examples:
        v=suite[name]; dst=v['after']['rows'][0]
        require(v['attempt']['status']==('saved' if accepted else 'error'),name+' 采纳结果不符')
        require(dst['planned']['load_value']==weight,name+' 计划重量不符')
        require(dst['reps'] is None and dst['load_value'] is None and dst['completion_state']=='draft',name+' 实绩或状态被改')
        if not accepted:
            require(v['actions'][0]['bridge_options']==0,name+' 仍有不可用的选项')
            require('apply_session_review_option' not in v['after']['events'],name+' 不应采纳')
        else:
            require('apply_session_review_option' in v['after']['events'],name+' 未实际采纳')
def side():
    plans('side',[(k,False,20) for k in ('two_sides_swap','left_clear_then_right','right_affected','left_clear_then_right_recheck')])
def warmup():
    plans('history',[('None_None',True,65),('aborted_None',False,60),('aborted_warmup',False,60),('aborted_draft',False,60),('aborted_skipped',False,60),('aborted_warmup_no_permission',False,60)])
def gear():
    plans('gear',[('available_60kg',True,60),('missing_60kg',False,55),('pounds_only',False,55),('no_permission',False,55)])
def offline(name):
    v=load('offline/'+name+'/results')
    require(v['errors']==[],name+' 页面异常')
    return v
def conflict():
    v=offline('conflict')
    for k in ('05_keep_current','06_reconnect','07_after_edit_only_rir'):
        a=v[k];row=a['server']['sets'][0]
        require(a['ui']['reps']==['9'] and row['reps']==9 and a['server']['unresolved']==0,k+' 两端未同时保留 9 次')
        require(a['ui']['current_set_revision']==row['revision'],k+' 版本不一致')
    require(v['07_after_edit_only_rir']['server']['sets'][0]['rir']==1,'余力未保存')
def note():
    v=offline('notes');a=v['08_end']['server'];b=v['09_note_only']['server']
    require(a['session_rpe']==7 and a['duration_seconds']==2700 and a['ended_at'],'原始反馈不符')
    for k in ('session_rpe','duration_seconds','ended_at','session_status'):
        require(a[k]==b[k],k+' 被补备注改掉')
    require(b['feedback']['notes']=='按计划完成，备注已更新','新备注未写入')
def queue():
    for s in ('normal','copy'):
        a=offline(s)['12_retry'];server=a['server']
        require(server['session_count']==2 and a['ui']['local_session_count']==2,s+' 第二场没有落库')
        require(not a['ui']['pending'],s+' 仍有未处理事件')
        require(any(row['reps']==12 and row['rir']==1 for row in server['sets']),s+' 未读到第二场实绩')
results=[];bad=False;missing=False
for n,task in enumerate([side,warmup,conflict,note,gear,queue],1):
    try:task();status='checked';detail='selected checks only'
    except ValueError as e:
        if isinstance(e,json.JSONDecodeError):missing=True;status='unverified'
        else:bad=True;status='mismatch'
        detail=str(e)
    except (OSError,KeyError,IndexError,TypeError) as e:missing=True;status='unverified';detail=str(e)
    results.append({'item':f'{n:02d}','result':status,'detail':detail})
print(json.dumps(results,ensure_ascii=False,indent=2))
sys.exit(2 if missing else 1 if bad else 0)
