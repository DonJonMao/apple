#!/usr/bin/env bash
set -eu
scripts="$(cd "$(dirname "$0")" && pwd)"
out="$RUN/after/apple/questions"
mkdir -p "$out"
cd "$ROOT"
python -c 'import healthzip; print(healthzip.__file__)' > "$out/loaded.log"
if (( $# == 0 )); then set -- empty strength weight sleep sdnn combined known; fi
for scenario in "$@"; do
  (rc=0; python "$scripts/questions.py" "$out" "$scenario" > "$out/$scenario.log" 2>&1 || rc=$?; echo "$rc" > "$out/$scenario.exit") &
done
wait
for f in "$out"/*.exit; do echo "${f##*/} $(cat "$f")"; test "$(cat "$f")" = 0; done
