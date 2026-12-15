"""Extract and verify the immutable 4.23 observations. Stage only probes in fresh output dirs."""
import argparse,hashlib,json,subprocess,sys,shutil,zipfile
from pathlib import Path
here=Path(__file__).resolve().parent
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('target',type=Path,help='a NEW directory outside the checkout')
args=p.parse_args()
dst=args.target.resolve()
if dst.exists():sys.exit('Target exists. Use a new directory.')
z=here/'HealthZIP_423_Evidence.zip'
if hashlib.sha256(z.read_bytes()).hexdigest()!=json.loads((here/'kit.json').read_text())['input_sha256']:
    sys.exit('Unexpected evidence archive. Check the download.')
dst.mkdir(parents=True)
with zipfile.ZipFile(z) as arc:
    for n in arc.namelist():
        if not (dst/n).resolve().is_relative_to(dst/'HealthZIP_423_Evidence'):
            sys.exit('Unexpected archive layout')
    arc.extractall(dst)
src=dst/'HealthZIP_423_Evidence'
for entry in (src/'SHA256SUMS').read_text().splitlines():
    digest,name=entry.split('  ',1)
    if hashlib.sha256((src/name).read_bytes()).hexdigest()!=digest:sys.exit(name+' checksum mismatch')
subprocess.run([sys.executable,'-B',str(src/'verify_evidence.py')],check=True,cwd=src)
for label in ['before','after']:
    for group in ('root','train','reports','offline','apple'):
        g=dst/label/group
        g.mkdir(parents=True)
        for f in (src/group).glob('*.py'):
            if f.name!='verify.py':shutil.copyfile(f,g/f.name)
print('Verified historical observations only. The new app has NOT been tested.')
print('Archive:',src)
print('Empty output directories with probe sources:',dst/'before',dst/'after')
