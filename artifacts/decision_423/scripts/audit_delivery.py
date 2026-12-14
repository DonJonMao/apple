"""Verify signed identity, downloaded bytes, task-specific controls and candidate consistency."""
import hashlib,json,sys
from cases423 import D,J,text,dump,links,prepare
def digest(f):return hashlib.sha256((D/f).read_bytes()).hexdigest()
def exact(*names):
    assert len(set(map(digest,names)))==1,names
def verify():
    prepare()
    missing=[item['path'] for k in links.values() for group in k.values() for item in group if not (D/item['path']).is_file()]
    assert not missing,missing
    summary=J('checks/full/summary.json')
    src=J('source/proof.json')
    c=src['candidate']
    assert summary['all_passed'] and summary['code_unchanged'] and summary['coverage']['exact_identity_match']
    assert summary['source_before_sha256']==summary['source_after_sha256']==c==J('layout/source.json')['candidate']==J('nav/after/summary.json')['sha256']==J('train/candidate.json')['sha256']
    assert digest('source/HealthZIP_4.23.patch')==src['patch_sha256']
    manifest=J('source/candidate.json')['files']
    for f in src['files']:assert manifest[f]==digest('source/files/'+f)
    statuses=list((D/'checks/logs').glob('*.exit'))
    assert len(statuses)==24 and all(f.read_text().strip()=='0' for f in statuses)
    assert sum(not m['passed'] for m in J('checks/red.json').values())==12
    assert all(m['passed'] for m in J('checks/green.json').values())
    assert J('train/summary.json')['after']['failed']==[]
    for name,kg,n,events in [('before/full_ui_4.22',65,8,1),('after/full_ui_4.23',60,8,0),('after/uncertain',60,8,0),('after/affected',60,8,0),('after/unrelated',65,8,1),('after/reps_6',60,12,1),('after/reps_10',60,12,1)]:
        obj=J('train/'+name+'/receipt.json')
        assert not obj['errors'] and obj['actual']==[None]*3
        assert len(obj['adoption'])==events and obj['plan_after']['load_value']==kg and obj['plan_after']['reps_min']==n
    for phase in ('before','after'):
        folder=D/phase
        cases=list(folder.glob('*/case.json'));live=list(folder.glob('*/live/raw.json'))
        assert len(cases)==27 and len(live)==15
        for f in cases:
            for side in ('week','month'):
                assert (f.parent/(side+'.md')).stat().st_size>400
                assert 'brief' in J(f.parent/(side+'.json'))
        for f in live:
            raw={r['uuid']:r for r in J(f)}
            for period in ('week','month'):
                assert (f.parent/(period+'.png')).stat().st_size>3000
                data=J(f.parent/(period+'.json'))
                for uid,p in data["marks"].items():
                    assert raw[uid]['revision']==p['revision'] and raw[uid]['reps']==p['value']
                if phase=='after':
                    r=J(f.parent/(period+'-receipt.json'))
                    assert not r['errors'] and r['unchanged'] and r['download']['frozen_exact']
                    assert r['download']['sha256']==digest(f.parent/(period+'.md'))
        probes=list((folder/'probes').glob('*/report.md'))
        receipts=list((folder/'probes').glob('*/receipt.json'))
        assert len(probes)==13 and len(receipts)==8
        for f in receipts:
            r=J(f)
            assert r['ledger_same'] and r['bytes_same'] and not r['errors']
            exact(f.parent/'report.md',f.parent/'download.md')
    for group in ['A','B','weight','affected','unrelated']:
        root='after/journey/'+group+'/'
        r=J(root+'receipt.json')
        assert r['completed'] and all(r['checks'].values()) and not r['errors'] and not r['remote']
        for key in ('week','month'):
            exact(root+key+'/report.md',root+key+'/download.md',root+key+'.md')
            assert J(root+key+'/signature.json')['report_id']==r[key]['id']
        if group in ['A','B']:exact(*(root+'next/'+f+'.md' for f in ('generated','history','report')))
        if group in ['affected','unrelated']:assert r['state']['candidate_permitted']==(group=='unrelated')
    for case in ('flowA','rest'):
        r=J('after/'+case+'/receipt.json')
        assert r['previous_unchanged'] and not r['errors'] and all(r['checks'].values())
        exact(*('after/'+case+'/next/'+f+'.md' for f in ('generated','history','report')))
    n=J('nav/after/C/receipt.json')
    assert not n['errors'] and n['passed']
    assert [r[1] for r in n['corrected']]==[10,9,9] and [r[2] for r in n['corrected']]==[None,0,2]
    assert [(r[0],r[-1]) for r in n['initial']]==[(r[0],r[-1]) for r in n['corrected']]
    assert J('nav/after/checks.json')['passed']==28
    for d in ('visual/A/', 'before/visual/A/'):
        x=J(d+'revision.json')
        assert x['original']['revision']==2 and x['original']['reps']==8
        assert x['later']['revision']==3 and x['later']['reps']==7
        assert J(d+'corrected/mark.json')['value']==7
        for f in ('month','week','corrected'):exact(d+f+'/report.md',d+f+'/download.md')
    for k in ['A/week','A/month','A-wed/wed','A-wed/month']:
        r=J('visual/'+k+'/receipt.json')
        assert r['before']==r['after'] and not r['errors'] and not r['external'] and not r['model_attempts']
    for p in ['week','month']:
        for w in (390,1440):
            d=f'explanation/{p}-{w}/'
            r=J(d+'receipt.json')
            assert r['passed'] and not r['errors'] and r['controlled_calls']==1 and r['real_transport_attempts']==0
            assert r['pending']['id']!=r['completed']['id'] and r['pending']['sha256']==digest(d+'pending.md')
            assert r['completed']['sha256']==digest(d+'completed.md')
            exact(d+'completed.md',d+'history.md')
            exact(d+'pending.md',d+'facts-again.md')
    r=J('controlled/receipt.json')
    assert r['external_requests']==0 and r['scenarios']['locked']['locked'] and not r['scenarios']['locked']['late_explanation_visible']
    assert all(len(s['calls'])==1 for s in r['scenarios'].values())
    exact('generation/failure/390-failed.md','generation/failure/390-pending.md','generation/failure/report.md')
    versions=[(f'compat/{v}/old/{n}/',f'compat/{v}/reopened/{n}/') for v in range(417,423) for n in ('W02','M01','ordinary')]
    versions.append(('compat/follow/old/A/next/','compat/follow/new/next/'))
    for prev,current in versions:
        assert J(prev+'signature.json')==J(current+'signature.json')
        exact(prev+'report.md',current+'report.md',current+'history-390.md',current+'history-1440.md')
        r=J(current+'receipt.json')
        assert r['begin']==r['end'] and r['reads']==31
    assert '"passed": 53' in text('checks/logs/chain06')
    m=J('layout/after/measurements.json')
    assert m['downloads']==22 and not m['failed'] and all(m['totals'][k]['visible']==[14,14] for k in ('390-100','1440-100','320-100'))
    assert J('after/removed-night/receipt.json')['original_unchanged']
    print('Verified reports, references, downloads, ledgers, histories, controlled replies, plans and application patch.')
    if '--pre' in sys.argv:return
    rows=J('scale/summary.json')
    for row in rows:
        r=J('scale/'+row['period']+'-ui/'+row['scenario']+'.json')
        assert r['before']==r['after'] and len(r['reads'])==31 and row['downloads_verified']==31
        assert all(x['download']['frozen_exact'] and not x['model_attempts'] for x in r['reads'])
    assert len(rows)==4
    return dict(candidate=c,pytest=summary['coverage'],outcomes=summary['outcome_counts'],skipped=0,xfail=summary['xfailed_phase_reports'],
        xpass=summary['xpassed_phase_reports'],node=20,reports=54,report_browser=30,probes=13,probe_browser=8,extra_body_browser=7,
        layout=m['totals'],history_tasks=53,old_reports=len(versions),scale=rows,models=dict(real_requests=0,
        controlled_report_successes=4,controlled_opening_replies=2,controlled_report_failure_before_transport=1))
if __name__=='__main__':
    result=verify()
    if result:dump('checks/audit.json',result)
