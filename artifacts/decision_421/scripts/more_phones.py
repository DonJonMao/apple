"""Run the input pack's existing record navigation assertions on the four omitted plan cases."""

import json
import subprocess
import sys
from pathlib import Path

base = Path(sys.argv[1]).resolve()
more = base / "more-phones"
more.mkdir()
script = (base / "signals/phone.py").read_text()
line = next(s for s in script.splitlines() if s.startswith("HISTORY="))
extra = [
    k
    for k in json.loads((base / "fresh/data.json").read_text())
    if not (base / "signals" / k).is_dir()
]
assert len(extra) == 4
script = script.replace(line, line.split(" if k in ")[0] + " if k in " + repr(extra) + "}")
(more / "four.py").write_text(script)
subprocess.run([sys.executable, str(more / "four.py"), sys.argv[2]], check=True)
