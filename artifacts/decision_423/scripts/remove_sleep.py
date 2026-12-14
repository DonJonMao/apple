"""Use the incremental deletion API on an isolated synthetic database, then reissue."""
from probe import TemporaryDirectory,Path,chdir,closing,Repository,seed,series,INCLINE,issue,MONTH_CUTOFF,load_report,dump,sys
from healthzip.importers.incremental import import_json_payload
out=Path(sys.argv[1]).resolve()
out.mkdir(parents=True)
with TemporaryDirectory() as tmp,chdir(tmp),closing(Repository(Path(tmp)/'synthetic.db')) as repo:
    raw=seed(repo,series(INCLINE,[12,10,7,5],(4,13,19,26),sl=[500,470,460,435]))
    dump(out/'raw.json',raw)
    a,s=issue(repo,MONTH_CUTOFF)
    prior=s['graph']['scopes'][0]['rows'][0]
    (out/'original.md').write_text(a['markdown'])
    revision=repo.one('select max(revision_id) from source_revision')[0]
    inp={'deleted':[{'id':'sleep-2026-11-19'}]}
    res=import_json_payload(inp,repo,source_name='synthetic-sleep-exporter',source_kind='canonical')
    assert res.deleted==1,res
    # Only synthetic arrivals created by this import, using the fixture's clock convention.
    repo.conn.execute("UPDATE source_revision SET available_at=? WHERE revision_id>?",('2026-11-30T20:00:00+08:00',revision))
    repo.conn.commit()
    b,t=issue(repo,MONTH_CUTOFF)
    current=t['graph']['scopes'][0]['rows'][0]
    (out/'reissued.md').write_text(b['markdown'])
    frozen=load_report(repo,a['report_id'])
    dump(out/'receipt.json',dict(original=a['report_id'],reissued=b['report_id'],prior=prior,current=current,input=inp,deleted=res.deleted,
        original_unchanged=frozen['markdown']==a['markdown']))
    print(prior['coverage'],current['coverage'])
    assert a['report_id']!=b['report_id'] and frozen['markdown']==a['markdown']
    assert prior['refs']==current['refs']==[r['uuid'] for r in raw]
    assert prior['direction']==current['direction']=='fall'
    assert prior['coverage']['falls']==current['coverage']['falls']==3
    assert prior['coverage']['paired_falls']==3 and current['coverage']['paired_falls']==1
