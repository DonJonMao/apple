"""Run after checking the external SHA. Give the local ZIP path and a fresh extraction path."""
from pathlib import Path, PurePosixPath
import hashlib, json, subprocess, sys
from zipfile import ZipFile

if not __debug__:
    raise SystemExit('Do not use -O')
z,dst=(Path(x).resolve() for x in sys.argv[1:])
def run(root,*args):
    return subprocess.run(args,cwd=root,stdout=subprocess.PIPE,text=True,check=True).stdout
def digest(f):
    with f.open('rb') as fd:return hashlib.file_digest(fd,'sha256').hexdigest()
assert z.name=='HealthZIP_4.24_delivery.zip'
receipt=z.with_suffix('.validation.json')
assert not receipt.exists()
assert z.with_suffix('.zip.sha256').read_text()==digest(z)+'  '+z.name+'\n'
dst.mkdir()
with ZipFile(z) as archive:
    names=archive.namelist()
    assert len(names)==len(set(names)) and len(names)>1
    for info in archive.infolist():
        path=PurePosixPath(info.filename)
        assert path.parts[0]==z.stem and '..' not in path.parts and not path.is_absolute()
        assert info.external_attr >> 28 == 8 and not info.is_dir()
    assert archive.testzip() is None
    archive.extractall(dst)
root=dst/z.stem
manifest=root/'SHA256SUMS'
actual={str(f.relative_to(root)) for f in root.rglob('*') if f.is_file() and f!=manifest}
expected={s[66:].removeprefix('./') for s in manifest.read_text().splitlines()}
assert actual==expected and len(expected)+1==len(names)
for f in [root,root/'kit']:run(f,'sha256sum','--quiet','-c','SHA256SUMS')
audit=json.loads(run(root,sys.executable,'-B','scripts/audit_delivery.py'))
assert audit==json.loads((root/'checks/delivery-audit.json').read_text())
print('CRC, manifests, local references, source, patch, frozen records and test receipts verified',audit,flush=True)
screens=dst/'browser'
subprocess.run([sys.executable,'-B','scripts/offline_browser.py',str(screens)],cwd=root,check=True)
browser=json.loads((screens/'result.json').read_text())
assert browser==json.loads((root/'checks/offline/result.json').read_text())
run(root,'sha256sum','--quiet','-c','SHA256SUMS')
assert len([f for f in root.rglob('*') if f.is_file()])==len(names)
result=dict(archive=z.name,archive_bytes=z.stat().st_size,sha256=digest(z),zip_crc_ok=True,
            files=len(names),internal_digests=len(actual),manifest_sha256=digest(manifest),
            manifests_checked=True,offline_browser=browser,extracted_audit=audit,
            unpacked_files_unchanged=True)
with receipt.open('x') as fd:json.dump(result,fd,ensure_ascii=False,indent=2)
print('OK',receipt)
