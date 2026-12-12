"""Verify files and relative links in the unzipped evidence. Requires Pillow."""
import gzip
import json
import re
from collections import Counter
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
count = Counter()
bad = []


def check(parent, url):
    parts = urlsplit(url)
    if parts.scheme or parts.netloc:
        bad.append((str(parent),url))
        return
    dest = (parent / unquote(parts.path)).resolve()
    if not dest.is_relative_to(ROOT) or not dest.exists():
        bad.append((str(parent),url))
    count["local_links"] += 1


class Links(HTMLParser):
    def __init__(self, folder):
        super().__init__()
        self.folder = folder

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name in ("src","href"):
                check(self.folder,value)


def main():
    for f in ROOT.rglob("*"):
        assert not f.is_symlink(), f
        if not f.is_file() or f.name == "SHA256SUMS" or f==ROOT/"checks/integrity.json":
            continue
        assert f.suffix not in {".db",".sqlite",".sqlite3",".pyc",".env",".key",".pem",".p12"}, f
        count["files_checked"] += 1
        if f.suffix == ".png":
            with Image.open(f) as img:
                assert img.format=="PNG" and min(img.size)>0
                img.verify()
            count["png"] += 1
        elif f.suffix==".json":
            obj=json.loads(f.read_text())
            if f.name=="result.json" and "model_calls" in obj:
                assert obj["model_calls"]==0
                count["zero_model_receipts"]+=1
            count["json"]+=1
        elif f.suffix==".jsonl":
            for line in f.read_text().splitlines():
                json.loads(line)
            count["jsonl"]+=1
        elif f.suffix==".gz":
            json.loads(gzip.decompress(f.read_bytes()))
            count["gzipped_json"]+=1
        elif f.suffix==".html":
            Links(f.parent).feed(f.read_text())
        elif f.suffix==".md" and (f.name=="README.md" or f.parent==ROOT):
            for path in re.findall(r'\]\(([^)]+)\)',f.read_text()):
                check(f.parent,path)
    data=(ROOT/"index.html").read_text().split("const [cases,views,allFiles]=",1)[1].split(";\nconst el=",1)[0]
    cases,_,files=json.loads(data)
    assert len(cases)==77
    for folder in cases.values():
        for side in folder["sides"]:
            for file in side["files"]:
                check(ROOT,file)
            for name in side["pics"].values():
                check(ROOT,side["folder"]+name)
    for name in files:
        check(ROOT,name)
    assert not bad, bad[:20]
    assert sha256((ROOT/"healthzip-4.19.patch").read_bytes()).hexdigest()==json.loads((ROOT/"checks/patch.json").read_text())["patch_sha256"]
    final=json.loads((ROOT/"checks/full-06/summary.json").read_text())
    assert all(final[k] for k in ("verification_ok","all_passed","code_unchanged"))
    assert final["outcome_counts"]=={"passed":4181}
    print(json.dumps(dict(count,broken_links=0,final_tests=final["outcome_counts"]),indent=2))


if __name__=="__main__":
    main()
