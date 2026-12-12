"""Use the paired app harness on the remaining 4-session controls without changing original scripts."""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("stage", type=Path)
parser.add_argument("chromium")
args = parser.parse_args()
extra = args.stage.resolve() / "extras"
out = extra.parent / "other-views"
out.mkdir()
shutil.copyfile(extra / "probes.json", out / "probes.json")
script = (extra / "check_ui.py").read_text()
line = next(line for line in script.splitlines() if line.strip().startswith("for name in ["))
more = [
    k
    for k in json.loads((extra / "probes.json").read_text())
    if not (extra / "browser" / k).is_dir()
]
assert len(more) == 9
script = script.replace(line, "    for name in " + repr(more) + ":")
(out / "additional.py").write_text(script)
subprocess.run([sys.executable, "additional.py", args.chromium], cwd=out, check=True)
