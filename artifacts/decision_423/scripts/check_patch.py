"""Generate a scoped patch and prove the round trip against a new synthetic checkout."""
import json,hashlib,sys,subprocess,tempfile,shutil
from pathlib import Path
from tools.monthly_pytest_shards import snapshot
P,base,candidate,out=map(lambda x:Path(x).resolve(),sys.argv[1:])
out.mkdir(exist_ok=True)
def write(name,doc):(out/name).write_text(json.dumps(doc,ensure_ascii=False,indent=2)+'\n')
def sh(*args,cwd=P):return subprocess.check_output(args,cwd=cwd)
head=sh('git','rev-parse','HEAD').decode().strip()
assert head=='6560095c30386640405d8bb02d04144921d7c0a1'
old,new=snapshot(base),snapshot(candidate)
assert {k:v for k,v in snapshot(P)["files"].items() if not k.startswith("src/health_zip_workbench.egg-info/")}==new["files"]
write('base.json',old)
write('candidate.json',new)
delta=[k for k in sorted(set(new['files'])|set(old['files'])) if new['files'].get(k)!=old['files'].get(k)]
assert delta and all(k.startswith(('src/','tests/','tools/')) or k=='app.py' for k in delta)
patch=out/'HealthZIP_4.23.patch'
data=sh('git','diff','--binary','--full-index','--no-ext-diff',head,'--',*[k for k in delta if k in old['files']])
for name in delta:
    if name not in old['files']:
        r=subprocess.run(['git','diff','--no-index','--binary','--full-index','/dev/null',name],cwd=P,stdout=subprocess.PIPE)
        assert r.returncode==1
        data+=r.stdout
    if (candidate/name).is_file():
        path=out/'files'/name
        path.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(candidate/name,path)
patch.write_bytes(data)
(out/'changes.txt').write_text(sh('git','apply','--numstat',str(patch)).decode())
with tempfile.TemporaryDirectory() as td:
    for name in old['files']:
        to=Path(td)/name
        to.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(base/name,to)
    assert snapshot(Path(td))['sha256']==old['sha256']
    status=[]
    for args,expected in (([],new),(['--reverse'],old)):
        cmd=['git','apply',*args,'--whitespace=error']
        sh(*cmd,'--check',str(patch),cwd=td)
        sh(*cmd,str(patch),cwd=td)
        actual=snapshot(Path(td))
        assert actual['files']==expected['files']
        status.append(dict(operation='undo' if args else 'apply',ok=True,sha256=actual['sha256']))
write('proof.json',dict(branch=sh('git','branch','--show-current').decode().strip(),head=head,files=delta,
    changed=len(delta),base=old['sha256'],candidate=new['sha256'],patch_sha256=hashlib.sha256(data).hexdigest(),roundtrip=status))
print('Applied and reversed',len(delta), 'files',old['sha256'],new['sha256'])
