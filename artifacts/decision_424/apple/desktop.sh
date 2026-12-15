#!/usr/bin/env bash
set -eu
scripts="$(cd "$(dirname "$0")" && pwd)"
out="$RUN/$1/apple"
test -d "$out/Cdriver"
cd "$ROOT"
python -c 'import healthzip; print(healthzip.__file__)' > "$out/I1440-loaded.log"
rc=0
python "$scripts/journey.py" "$out/I1440" --desktop > "$out/I1440.log" 2>&1 || rc=$?
echo "$rc" > "$out/I1440.exit"
tail -n3 "$out/I1440.log"
exit "$rc"
