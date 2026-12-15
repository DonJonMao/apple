"""Copy only browser captures, synthetic fixtures, downloaded content and receipts."""

import os
import shutil
import sys
from pathlib import Path

source = Path(sys.argv[1])
dest = Path(sys.argv[2])
dest.mkdir(exist_ok=True, parents=True)
for item in source.rglob("*"):
    if not item.is_file():
        continue
    rel = item.relative_to(source)
    if any(part.startswith((".", "controls-attempt", "__pycache__")) for part in rel.parts):
        continue
    if item.suffix not in {".json", ".png", ".txt", ".zip", ".py", ".c", ".md", ".exit", ".log"}:
        continue
    if item.name in ("synthetic-streamlit.log",):
        continue
    target = dest / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    if item.suffix in (".log", ".txt", ".json"):
        text = item.read_text()
        for key in ("R", "P", "ROOT"):
            if os.environ.get(key):
                text = text.replace(os.environ[key], "$" + key)
        target.write_text(text)
    else:
        shutil.copyfile(item, target)
