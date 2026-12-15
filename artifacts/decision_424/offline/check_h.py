"""Read-only verification of saved receipts with no browser or application required."""
import json
import sys
from pathlib import Path

root=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parent

def load(name):
    return json.loads((root/name).read_text())

for branch in ['H','phone','server_changes','successor','old','mixed']:
    assert not load(branch+'/errors.json')
    rows=load(branch+'/steps.json')
    wire=load(branch+'/http.json')
    assert all(len(w['posted']['events'])==1 and w['status']==200 for w in wire)
    assert all(w['response']['results'][0]['event_id']==w['posted']['events'][0]['event_id'] for w in wire)
    assert rows[-1]['http_through']==len(wire)
    assert all(s['widths'][0]>=s['widths'][1] for s in rows)
    assert not rows[-1]['local']['outbox'] and rows[-1]['database']['unresolved']==0
    print(branch,len(rows),'snapshots',len(wire),'requests')
    if branch=='mixed':
        r=rows[-1]['database']['sessions'][0]['sets']
        assert len(r)==3 and r[0]['duration_s']==17.5 and r[1]['distance_m']==23.75 and r[2]['rir']==0
        continue
    by_name={s['step']:s for s in rows}
    start=by_name['03_synced']['database']['sessions'][0]['sets'][0]
    final=by_name['07_rir_only']['database']['sessions'][0]['sets'][0]
    assert start['set_uuid']==final['set_uuid'] and start['ended_at']==final['ended_at']
    expected=8 if branch in ('server_changes','phone') else 9
    assert final['reps']==expected and final['rir']==1
    assert wire[by_name['07_rir_only']['http_through']-1]['posted']['events'][0]['arguments']['changes']=={'rir':1}
    if branch!='H':continue
    lost=by_name['05_lost_reply']
    assert lost['database']['event_count']==by_name['06_decided']['database']['event_count']
    assert lost['local']['conflicts'] and not lost['database']['unresolved']
    index=lost['http_through']-1
    assert wire[index]['deliberately_lost'] and wire[index]['posted']==wire[index+1]['posted']
    a,b=(by_name[name]['database']['sessions'][0] for name in ('08_end','10_note_only'))
    assert a['session_rpe']==7 and a['duration_seconds']==2700
    assert all(a[k]==b[k] for k in a if k not in ('feedback','revision'))
    assert by_name['14_receiver_restart']['database']['sessions']==by_name['15_cancel_only_failed']['database']['sessions']
    assert len(by_name['14_receiver_restart']['local']['outbox'])==1
    assert not by_name['15_cancel_only_failed']['local']['outbox']
    session_b=by_name['14_receiver_restart']['database']['sessions'][1]
    assert len(session_b['sets'])==1 and (session_b['sets'][0]['reps'],session_b['sets'][0]['rir'])==(12,1)
    assert load('H/issued-before-note-source.json')['frozen']['revision']==2
    for tag in ('new-week','new-month'):
        signed=load('H/'+tag+'-source.json')
        assert signed['frozen']['revision']==3 and signed['at_cutoff']['feedback']==b['feedback']
        assert '9 次' in (root/'H'/(tag+'.md')).read_text()
    assert not load('H/backup-no-credentials.json')['token']
    assert load('H/frozen.json')['same_markdown']
