"""Validate saved downloads, condition identities and the revision ledger using the standard library."""
import hashlib
import json
import sys
from pathlib import Path

root=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent
def load(name):
    return json.loads((root/name).read_text())

assert not load('E/errors.json') and not load('sides/errors.json')
entries={row['name']:row for row in load('E/ledger.json')}
original=entries['3_finished']['db']
corrected=entries['3_corrected']['db']
assert len(original)==3
old=[s['rows'][0] for s in original]
final=[s['rows'][0] for s in load('E/actual.json')]
assert [x['reps'] for x in old]==[12,10,8]
assert [x['reps'] for x in final]==[12,10,7,10,11,12]
assert old[-1]['set_uuid']==final[2]['set_uuid'] and old[-1]['revision']+1==final[2]['revision']
assert old[-1]['ended_at']==final[2]['ended_at'] and corrected==load('E/actual.json')[:3]
assert all(x['load_value']=='60' and x['load_unit']=='kg' and x['rir']==2 for x in final)
assert all(x['condition']['load_basis']=='unknown' for x in final[:3])
keys=[x['condition']['condition_key'] for x in final]
assert keys[:3]==[None]*3 and keys[3] and keys[4]==keys[3] and keys[4]!=keys[5]
for tag,data in load('E/reports.json').items():
    raw=(root/'E'/(tag+'.md')).read_bytes()
    assert hashlib.sha256(raw).hexdigest()==data['sha256']
    if tag.startswith('original'):
        assert (root/'E'/(tag+'-reopened.md')).read_bytes()==raw
        assert data['unchanged_after_revision']
    print(tag,data['rid'],len(raw),'bytes')
sides=[s['rows'][0] for s in load('sides/ledger.json')[-1]['db']]
assert [x['condition']['side'] for x in sides]==['left','right','left']
assert [x['reps'] for x in sides]==[10,11,9]
assert sides[-1]['rir'] is None and sides[-1]['load_value'] is None
print('E',len(entries),'snapshots','sides',len(sides),'sessions')
