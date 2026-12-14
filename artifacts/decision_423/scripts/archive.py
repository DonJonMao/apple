"""Pack only the evidence tree after checking every file. No databases or internal Git objects."""
from pathlib import Path
import hashlib,zipfile,sys,gzip,re
root=Path(__file__).resolve().parents[1]
dest=Path(sys.argv[1]).resolve()
work=Path(sys.argv[2]).resolve()
assert not dest.exists() and not work.exists()
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def check(data,name):
    assert not data.startswith((b'SQLite format 3',b'\x7fELF')),name
    assert not re.search(rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\bsk-[a-zA-Z0-9_\-]{32,}',data),name
files=[]
for p in sorted(root.rglob('*')):
    assert not p.is_symlink()
    if not p.is_file() or p.name=='manifest.sha256':continue
    name=p.relative_to(root).as_posix()
    assert p.suffix.lower() not in ('.sqlite','.sqlite3','.db','.pem','.key','.pyc','.so','.env') and not any(part in ('.git','__pycache__','.local') for part in p.parts)
    raw=p.read_bytes()
    if p.suffix=='.zip':
        assert name.startswith('nav/')
        with zipfile.ZipFile(p) as z:
            assert z.namelist()==['apple_health_export/export.xml']
            check(z.read(z.namelist()[0]),name)
    elif p.suffix=='.gz':check(gzip.decompress(raw),name)
    else:check(raw,name)
    files.append((name,hashlib.sha256(raw).hexdigest()))
manifest=root/'manifest.sha256'
manifest.write_text(''.join(sha+'  '+name+'\n' for name,sha in files))
files.append(('manifest.sha256',digest(manifest)))
with zipfile.ZipFile(dest,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    for n,sha in files:
        z.write(root/n,'HealthZIP_4.23/'+n,compress_type=zipfile.ZIP_STORED if n.endswith(('.png','.gz','.zip')) else zipfile.ZIP_DEFLATED)
total=digest(dest)
dest.with_suffix('.zip.sha256').write_text(total+'  '+dest.name+'\n')
with zipfile.ZipFile(dest) as z:
    assert len(z.namelist())==len(files)
    z.extractall(work)
for n,sha in files: assert digest(work/'HealthZIP_4.23'/n)==sha,n
print('Files verified',len(files),'bytes',dest.stat().st_size,'sha256',total,flush=True)
