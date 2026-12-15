"""Read-only integrity, reference, test identity and frozen document checks. Standard library."""
import sys, subprocess, csv, json, hashlib, os, struct, re
from pathlib import Path
from urllib.parse import urlsplit, unquote
from html.parser import HTMLParser
from collections import Counter

if not __debug__:
    raise SystemExit("请取消 -O 后重试")
root = Path(__file__).resolve().parents[1]
os.chdir(root)
def get(p):
    return json.loads(Path(p).read_bytes())
def sha(value):
    return hashlib.sha256(value).hexdigest()
def same(first, *others):
    a = Path(first).read_bytes()
    assert a and all(Path(p).read_bytes()==a for p in others), first
    return sha(a)
def run(*args, expected=0):
    result=subprocess.run([sys.executable,'-B',*args],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    if result.returncode!=expected:
        raise RuntimeError((args, result.returncode, result.stderr.decode()[-1200:],result.stdout.decode()[-900:]))
    return result.stdout
def validate(link, base):
    if not link or link.startswith(('#','data:')):return
    parsed=urlsplit(link)
    assert not parsed.scheme and not parsed.netloc,(base,link)
    p=(base.parent/unquote(parsed.path)).resolve()
    assert p.is_relative_to(root) and p.exists(),(base,link)
    global links
    links+=1
class LinkParser(HTMLParser):
    def handle_starttag(self,tag,attrs):
        for key,v in attrs:
            if key in ('href','src','poster','action'):
                validate(v,self.path)

links=0
for p in root.rglob("*.html"):
    parser=LinkParser()
    parser.path=p
    parser.feed(p.read_text())
    parser.close()
for p in root.rglob('*.md'):
    for link in re.findall(r'\]\(([^\s()]+)\)',p.read_text()):
        if not link.startswith(('https://','http://')): validate(link,p)
cases = get("cases.json")
assert [v['id'] for v in cases]==list("ABCDEFGHIJ")+[f"{i:02d}" for i in range(1,21)]
csv_rows=list(csv.DictReader(open("acceptance_424.csv",encoding='utf-8-sig')))
assert len(csv_rows)==20
assert [row["当前状态"] for row in csv_rows]==[v['status'] for v in cases[10:]]
assert json.JSONDecoder().raw_decode(Path('index.html').read_text().split('const all=',1)[1])[0]==cases
pairs=0
for item in cases:
    for path in item["refs"]:validate(path,root/'index.html')
    for label,widths in item["steps"]:
        for width,photos in widths.items():
            assert len(photos)==2
            pairs+=1
            for photo,txt in photos:
                validate(photo,root/'index.html')
                validate(txt,root/'index.html')
                with open(photo,'rb') as stream: header=stream.read(24)
                assert header[:8]==b'\x89PNG\r\n\x1a\n' and struct.unpack('>I',header[16:20])[0]==int(width),photo
                if '/reports/' in photo:
                    for suffix in ('.md','_reader.json'):
                        validate(re.sub(r'(-detail[0-9]+)?[.]png$',suffix,photo),root/'index.html')
docs=json.JSONDecoder().raw_decode(Path('library.html').read_text().split('const data=',1)[1])[0]
assert docs and len({row[0] for row in docs})==len(docs)
for path, title, digest, text in docs:
    validate(path,root/'library.html')
    assert Path(path).read_bytes()==text.encode() and sha(text.encode())==digest,path
version=get('version.json')
patch=Path('source/HealthZIP_4.24.patch').read_bytes()
assert sha(patch)==version['patch_sha256']
for prefix,phase in [('starting','before'),('final','after')]:
    snapshot=get('source/'+prefix+'-files.json')
    assert sha(json.dumps(snapshot['files'],sort_keys=True,separators=(',',':')).encode())==version['source_'+phase]==snapshot['sha256']
    for changed in get('source/files.json'):
        assert changed[phase]==snapshot['files'].get(changed['path'])
        assert ('diff --git a/'+changed['path']+' b/'+changed['path']+'\n').encode() in patch
assert len(get('source/files.json'))==version['changed_files']==patch.count(b'diff --git a/')
summary=get('checks/full/summary.json')
assert summary['source_after_sha256']==summary['source_before_sha256']==version['source_after']
assert all(summary[k] for k in ['verification_ok','all_passed','code_unchanged'])
workers=[get(p) for p in sorted(Path('checks/full').glob('worker-*/nodes.json'))]
assert len(workers)==summary['actual_workers']
nodeids=get('checks/full/all-nodeids.json')
assert set(get('checks/nodes-423.json'))<=set(nodeids)
assert len(set(nodeids))==len(nodeids) and summary['outcome_counts']=={'passed':len(nodeids)}
for key in ('collected_nodeids','executed_nodeids','finished_nodeids'):
    assert Counter(nodeids)==Counter(node for w in workers for node in w[key]),key
for phase,status,code in [('before','mismatch',1),('after','checked',0)]:
    check=json.loads(run('kit/check_first_six.py',phase,expected=code))
    assert len(check)==6 and all(row['result']==status for row in check)
    rows=json.loads(run('scripts/verify_results.py',phase,expected=code))
    assert (rows['issues'],rows['dialogs'],rows['stopped_refs'],rows['correct'])==(14,20,18,2 if phase=='before' else 18)
    for layout in ('offline','offline-desktop'):
        result=json.loads(run('offline/check_results.py',phase+'/'+layout,expected=code))
        assert len(result)==7 and sum(result.values())==(7 if phase=='after' else 2)
for path in ('free/check_e.py','offline/check_h.py','train/scripts/audit.py','apple/verify.py','apple/verify_questions.py'):
    run(path)
run('free/check_e.py','after')
run('offline/check_h.py','after/H4')
assert json.loads(run('scripts/prior/assert_reading.py','after/extras'))==get('checks/reading.json')
assert json.loads(run('scripts/cross/check.py','after/cross'))==get('after/cross/checks.json')
for sub in ['after/reports','after/desktop/reports']:
    dialogs=0
    for p in Path(sub).glob('*/*_reader.json'):
        result=get(p)
        assert not result['errors']
        dialogs+=len(result['dialogs'])
        stem=p.stem.split('_')[0]
        assert same(p.parent/(stem+'.md'),p.parent/(stem+'-download.md'))==result['download']['sha256']
    assert dialogs==20
for d in Path('after/explanation').iterdir():
    receipt=get(d/'receipt.json')
    assert not receipt['errors'] and receipt['unchanged_authority']
    assert receipt['completed']['preceding']==receipt['pending']['id']!=receipt['completed']['id']
    assert same(d/'pending.md',d/'facts-again.md')==receipt['pending']['sha256']
    assert same(d/'completed.md',d/'history.md')==receipt['completed']['sha256']
for path in ['after/fallback/390','after/fallback/1440']:
    receipt=get(path+'.json')
    assert not receipt['errors'] and receipt['ledger_same'] and same(path+'.md')==receipt['download']['sha256']
for letter in "AB":
    base=Path("after/menu")/letter
    r=get(base/"receipt.json")
    assert r["completed"] and len(r["checks"])==12 and all(r["checks"].values())
    assert not r["errors"] and not r["remote"]
    assert len(get(base/"menu/steps.json"))==14
    assert len([k for k,v in r["finished"]["sets"].items() if r["before"]["sets"].get(k)!=v])==1
    for period in ("week","month"):
        same(base/(period+".md"),base/period/"report.md",base/period/"download.md")
    same(base/"next/report.md",base/"next/generated.md",base/"next/history.md")
base=Path("after/menu/D")
d=get(base/"receipt.json")
assert d["completed"] and not d["errors"] and not d["model_calls"] and not d["remote"]
for k in ("set_uuid","started_at","ended_at"):
    assert d["original"][k]==d["corrected"][k]==d["opening"][k]
for k in ("original","opening","corrected"):
    assert (d[k]["reps"],d[k]["revision"])==((7,3) if k=="corrected" else (8,2))
for period in ("week","month","new-month"):
    mark=d["reports"][period]["point"]
    assert mark["id"]==d["original"]["set_uuid"]
    assert (mark["value"],mark["revision"])==((7,3) if period=="new-month" else (8,2))
    same(base/period/"report.md",base/period/"download.md")
    if period!="new-month":
        same(base/period/"report.md",base/period/"reopened.md")
import gzip
assert gzip.decompress((base/"opening.json.gz").read_bytes())==gzip.decompress((base/"opening-reopened.json.gz").read_bytes())
assert get('checks/final-worktree.json')["source"]==version["source_after"]
total=0
for n in range(417,424):
    for scenario in ('ordinary','M01','W02'):
        base=Path('compat')/str(n)
        folder=base/'reopened'/scenario
        receipt=get(folder/'receipt.json')
        assert receipt['begin']==receipt['end'] and receipt['reads']==31
        assert receipt['signed']==f'joint-period-report-4.{n%100}.0'
        assert same(base/'old'/scenario/'report.md',folder/'report.md',folder/'history-390.md',folder/'history-1440.md')==receipt['history-390']['sha256']==receipt['history-1440']['sha256']
        edited = Path("compat/after-edit")/str(n)/scenario
        ed = get(edited/'receipt.json')
        assert ed['after_edit']==ed['after_read'] and ed['before']==receipt['end']
        assert ed['before']['objects']==ed['after_read']['objects']
        assert ed['before']['frozen_sha256']==ed['after_read']['frozen_sha256']
        k,rev,reps,ended=ed['old_set']
        assert ed['new_set']==[k,rev+1,reps-1,ended] and ed['service_reopens']==3
        assert same(edited/'download.md',folder/'report.md')==ed['download']['sha256']
        total+=1
downloads=0
for s in get('scale/summary.json'):
    key=s['period'],s['scenario']
    ui=get('scale/%s-ui/%s.json'%key)
    authority=get('scale/%s-service/%s.json'%key)
    assert len(ui['reads'])==31 and ui['before']==ui['after']
    assert ui['reads'][0]['seconds']==s['browser_first_reopen_s']<=3
    assert sorted(r['seconds'] for r in ui['reads'][1:])[28]==s['browser_hot_reopen_p95_s']<=1
    for r in ui['reads']:
        assert r['download']['frozen_exact'] and not r['model_attempts'] and r['download']['sha256']==authority['sha']
        downloads+=1
assert downloads==124
for file in root.rglob('*'):
    assert not file.is_symlink() and file.suffix not in ('.sqlite3','.db','.sqlite','.pyc','.so'),file
print(json.dumps(dict(entries=len(cases),screen_pairs=pairs,local_references=links,raw_reports=len(docs),pytest_nodes=len(nodeids),menu_replays=["A","B","D"],verified_compatibility=total,scale_downloads=downloads,source=version['source_after'],patch=version['patch_sha256']),indent=2))
