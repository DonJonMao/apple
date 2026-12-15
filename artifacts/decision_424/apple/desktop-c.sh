#!/usr/bin/env bash
set -eu
out="$RUN/$1/apple"
test -d "$out/Cdriver"
cd "$ROOT"
python -c 'import healthzip; print(healthzip.__file__)' > "$out/C1440-loaded.log"
python - "$out/Cdriver" <<'PY'
from pathlib import Path
import sys
root = Path(sys.argv[1])
original = (root / 'flow_c.py').read_text()
modified = original.replace('viewport={"width": 390, "height": 844}', 'viewport={"width": 1440, "height": 900}')
start = modified.index('    def menu(name):')
end = modified.index('    def optional(n):', start)
modified = modified[:start] + '    def menu(name):\n        radio(name)\n        settle(p)\n\n' + modified[end:]
(root / 'flow_c_desktop.py').write_text(modified)
PY
rc=0
python "$out/Cdriver/flow_c_desktop.py" C1440 > "$out/C1440.log" 2>&1 || rc=$?
echo "$rc" > "$out/C1440.exit"
tail -n2 "$out/C1440.log"
exit "$rc"
