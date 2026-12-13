"""Independent service adoption oracle against the supplied 4.21 fixtures."""
import json
import sys
from pathlib import Path

base = Path(__file__).resolve().parent / sys.argv[1]
results = json.loads((base / 'options.json').read_bytes())
expected = {
    'first_met_only':[(1,1)],
    'last_met_only':[(2,2)],
    'normal':[(1,1)],
    'same_trial':[],
    'sore':[],
    'no_upper':[],
    'unlicensed':[],
}
failed=[]
for key, targets in expected.items():
    actual = [(x['source'], x['target']) for x in results[key]['menu']]
    if targets != actual:
        failed.append(key)
    print(key, 'expected', targets, 'actual', actual)
for key,n in [('normal',1), ('same',0)]:
    if (base/f'repeat_{key}.json').exists():
        repeat=json.loads((base/f'repeat_{key}.json').read_bytes())
        count=len(repeat['adoptions'])
        print('repeat', key, 'expected',n, 'actual',count)
        if count!=n: failed.append('repeat_'+key)
assert not failed, failed
