"""Check archived 4.21 behavior. Recording a finding is not a test that a later release should pass."""
from pathlib import Path
import json

root = Path(__file__).resolve().parent
cases = json.loads((root / "options.json").read_text())
assert len(cases) == 9
for name, server in cases.items():
    page = json.loads((root / "ui" / name / "ui.json").read_text())
    assert page['inputs'] == server['inputs']
    before = page['before']
    if name in ('unlicensed', 'no_upper'):
        assert not page['cards'] and not server['menu'] and page['has_shortcut'] == 0
        assert '确认写入本组计划' not in page['advice']
        continue
    assert page['status'] == server['adopt']['status'] == 'saved'
    chosen = page['cards'][page['selected']]
    source = chosen['source']
    target = chosen['target']
    assert (source, target) == {'first_met_only': (1, 2), 'last_met_only': (2, 1)}.get(name, (1, 1))
    assert f"原第 {source} 个工作组" in chosen['text'] and f"第 {target} 个工作组 · 双进阶" in chosen['text']
    assert f"原计划 · 外部总重 {before[target-1]['planned']['load_value']:g} kg" in chosen['text']
    assert "可选进阶 · 外部总重 65 kg × 8 次 · RIR 2" in chosen['text']
    if name == 'last_met_only':
        assert "下限比上次的 6 次多 2 次" in page["summary"] and "第 1 组 · 本组有可选进阶" in page["summary"]
    if name == 'sore':
        assert page['has_shortcut'] == 0 and '胸酸痛很强' in page['summary'] and '胸酸痛很强' in page['advice']
    event, = page['adoptions']
    assert event['source_set_id'] == page['sources'][source-1] and event['target_set_uuid'] == page['targets'][target-1]
    for i,(a,b) in enumerate(zip(before,page['after'],strict=True),1):
        if i!=target:
            assert a == b
            continue
        assert b['revision'] == a['revision']+1 and b['reps'] is None and b['load_value'] is None
        assert b['planned'] == dict(a['planned'], load_value=65, reps_min=8, reps_max=8)
        assert (a['planned'] == b['planned']) == (name == 'same_trial')
for label in ['normal','same']:
    run = json.loads((root / f'repeat_{label}.json').read_text())
    assert len(run['adoptions']) == len(run['cycles']) == 3
    assert len({e['review_id'] for e in run['adoptions']}) == 3
    for i,(step,event) in enumerate(zip(run['cycles'], run['adoptions'],strict=True),1):
        assert step["status"] == 'saved'
        assert event['revision_after'] == step['after']['revision'] == i+1
        assert step['after']['planned'] == run['cycles'][0]['after']['planned']
        assert step['after']['load_value'] is None and step['after']['reps'] is None
print("4.21 baseline: 9 server / 9 UI scenarios and 2 repeated confirmations checked.")
