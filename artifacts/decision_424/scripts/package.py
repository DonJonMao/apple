"""Pack a verified local evidence directory. Supply an empty output path for the ZIP."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED, ZipInfo
import hashlib
import subprocess
import sys

if not __debug__:
    raise SystemExit('Do not use -O')
root=Path(__file__).resolve().parents[1]
out=Path(sys.argv[1]).resolve()
assert out.name=='HealthZIP_4.24_delivery.zip' and not out.is_relative_to(root)
digest=out.with_suffix('.zip.sha256')
assert not digest.exists() and not out.exists()
files=sorted(p for p in root.rglob('*') if p.is_file())
manifest=root/'SHA256SUMS'
assert all(not f.is_symlink() for f in files)
assert len(manifest.read_text().splitlines())==len(files)-1
subprocess.run(['sha256sum','--quiet','-c','SHA256SUMS'], cwd=root,check=True)
with ZipFile(out,'x',allowZip64=True) as archive:
    for f in files:
        name=out.stem+'/'+f.relative_to(root).as_posix()
        info=ZipInfo(name,(2026,12,14,0,0,0))
        info.external_attr=(0o100755 if f.suffix=='.sh' else 0o100644)<<16
        mode=ZIP_STORED if f.suffix in {'.png','.zip','.gz'} else ZIP_DEFLATED
        archive.writestr(info,f.read_bytes(),compress_type=mode,compresslevel=6)
with out.open('rb') as fd:
    sha=hashlib.file_digest(fd,'sha256').hexdigest()
with digest.open('x') as fd:
    fd.write(sha+'  '+out.name+'\n')
print(out.name, len(files), out.stat().st_size, sha,flush=True)
