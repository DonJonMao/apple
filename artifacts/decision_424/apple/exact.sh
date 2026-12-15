#!/bin/bash
set -eu
: "${BASE:?4.23 source}" "${ROOT:?frozen source}" "${RUN:?isolated output}" "${E:?evidence}"
out="$RUN/after/apple"
for suite in regression reordered; do
  (
  cd "$BASE"
  export PYTHONPATH="$BASE/src:$BASE:$BASE/tools:$BASE/tests/training"
  sed 's/pytest -q/pytest -q --collect-only/' "$E/tests/$suite.sh" | bash > "$out/$suite-collection.log"
  grep '^tests/.*::' "$out/$suite-collection.log" > "$out/$suite-234.txt"
  test "$(wc -l < "$out/$suite-234.txt")" -eq 234
  )
  (
  cd "$ROOT"
  mapfile -t tests < "$out/$suite-234.txt"
  rc=0
  python -m pytest -q -p no:cacheprovider "${tests[@]}" > "$out/$suite-234.log" 2>&1 || rc=$?
  echo "$rc" > "$out/$suite-234.exit"
  tail -n3 "$out/$suite-234.log"
  ) &
done
wait
