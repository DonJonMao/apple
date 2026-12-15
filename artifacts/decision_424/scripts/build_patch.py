"""Compare copied source and verify both directions without touching the user's index."""
import hashlib,json,os,subprocess,shutil
from pathlib import Path
from tools.monthly_pytest_shards import snapshot
D,P,R,base,final=[Path(os.environ[x]) for x in ('D','P','R','BASE','ROOT')]
out=D/'source';out.mkdir(exist_ok=True)
def write(file,data):file.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
def git(path,*args):return subprocess.check_output(['git','-C',str(path),*args])
old=snapshot(base);new=snapshot(final);interim=snapshot(R/'final1')
assert new['files']=={k:v for k,v in snapshot(P)['files'].items() if not k.startswith('src/health_zip_workbench.egg-info/')}
assert old['sha256']==json.load(open(R/'base.json'))['sha256']
write(out/'starting-files.json',old)
write(out/'final-files.json',new)
for d in (base,final):
 assert git(d,'rev-parse','HEAD').decode().startswith('0c602523')
paths=sorted(k for k in set(old['files'])|set(new['files']) if old['files'].get(k)!=new['files'].get(k))
changes=[dict(path=k,before=old['files'].get(k),after=new['files'].get(k)) for k in paths]
write(out/'files.json',changes)
artifacts=git(P,'diff','--name-only','401b4e61','0c602523').decode().splitlines()
assert len(artifacts)==6245 and all(x.startswith('artifacts/decision_423/') for x in artifacts)
clone=R/('patch-test-'+final.name)
git(P,'clone','--shared','--local','--no-checkout','--quiet',str(P),str(clone))
git(clone,'read-tree','HEAD')
for k in paths:
 if k in old['files']:assert hashlib.sha256(git(P,'show','HEAD:'+k)).hexdigest()==old['files'][k]
 if k in new['files']:
    (clone/k).parent.mkdir(parents=True,exist_ok=True);shutil.copy2(final/k,clone/k)
git(clone,'add','-N','--',*[k for k in paths if k not in old['files']])
patch=out/'HealthZIP_4.24.patch'
patch.write_bytes(git(clone,'diff','--binary','--full-index','--',*paths))
git(clone,'diff','--check','--',*paths)
checks=[]
for args,files in [(['--reverse'],old),([],new),(['--reverse'],old)]:
 git(clone,'apply','--check','--whitespace=error',*args,str(patch))
 git(clone,'apply','--whitespace=error',*args,str(patch))
 for k in paths:
    if k in files['files']:assert hashlib.sha256((clone/k).read_bytes()).hexdigest()==files['files'][k]
    else:assert not (clone/k).exists()
 checks.append({'direction':'reverse' if args else 'forward','exact_files':len(paths)})
version=dict(base=git(P,'rev-parse','401b4e61').decode().strip(),start=git(P,'rev-parse','HEAD').decode().strip(),branch=git(P,'branch','--show-current').decode().strip(),delivery_423_only=len(artifacts),source_before=old["sha256"],source_after=new["sha256"],first_candidate=interim["sha256"],first_to_final=[k for k in new['files'] if new['files'][k]!=interim['files'].get(k)],patch_sha256=hashlib.sha256(patch.read_bytes()).hexdigest(),patch_checks=checks,changed_files=len(paths),new_files=sum(k not in old['files'] for k in paths),signed=['joint-period-report-4.24.0','report-observations-10','observation-reading-10','report-reading-view-12','working-set-graph-3'],training=['session-pretraining-review-1.11.0','pretraining-reading-7','training-state-scope-4','session-review-exercise-history-1.3.0'],query='body-questions-1.6',day_unchanged='joint-period-report-4.12.0',schema='schema_version 5',repository_migration_revision='9 → 10',alternate_observation_ledger='1 → 2',event_identity='unchanged',offline='authoritative entity receipt and field edits, update_session for feedback',status='local, synthetic only')
second=snapshot(R/'final2')
version.update(previous_candidate=second['sha256'],previous_to_final=[k for k in new['files'] if new['files'][k]!=second['files'].get(k)],context_version="question-period-context-3",migration="schema_version 5 maintained, repository 9 to 10, alternate ledger 1 to 2")
third=snapshot(R/'final3')
version.update(final3=third['sha256'],final3_to_final4=[k for k in new['files'] if new['files'][k]!=third['files'].get(k)],repository="DonJonMao/apple")
assert version['final3_to_final4']==['src/healthzip/ui/assets/glass.css']
write(D/'version.json',version)
print(json.dumps(version,indent=2,ensure_ascii=False))
