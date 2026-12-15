"""Check the reviewer paths with independent positive assertions on either tree."""
import json
import sys
from pathlib import Path

base=Path(sys.argv[1])
def branch(name):
    content=json.loads((base/name/'results.json').read_text())
    assert not content['errors']
    return content

c=branch('conflict')
n=branch('notes')
copy=branch('copy')
normal=branch('normal')
def valid_snapshot(point):
    row=point['server']['sets'][0]
    return (row['reps']==9 and point['ui']['reps']==['9'] and not point['server']['unresolved']
            and row['revision']==point['ui']['current_set_revision'])

def solved(v):
    retry=v['12_retry']
    return (retry['server']['session_count']==retry['ui']['local_session_count']==2 and not retry['ui']['pending']
        and any(r['reps']==12 and r['rir']==1 and r['completion_state']=='completed' for r in retry['server']['sets']))

initial=n['08_end']['server']
note=n['09_note_only']['server']
assert initial['session_rpe']==7 and initial['duration_seconds']==2700 and initial['feedback']['notes']=='按计划完成'
checks={
    '03.keep_and_reconnect':all(valid_snapshot(c[key]) for key in ['05_keep_current','06_reconnect']),
    '03.rir_only':valid_snapshot(c['07_after_edit_only_rir']) and c['07_after_edit_only_rir']['server']['sets'][0]['rir']==1,
    '03.backup':c['backup_token_blank'] and c['02_restored']['ui']['reps']==['10'],
    '04.note_only':all(note[k]==initial[k] for k in ['session_rpe','duration_seconds','session_status','ended_at'])
         and note['feedback']['notes']=='按计划完成，备注已更新',
    '06.B_while_A_rejected':copy['11_next_session']['ui']['pending']==['add_set']
        and copy['11_next_session']['server']['session_count']==2,
    '06.both_after_retry':solved(copy),
    '06.normal':solved(normal)
}
print(json.dumps(checks,ensure_ascii=False,indent=2))
sys.exit(0 if all(checks.values()) else 1)
