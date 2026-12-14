#!/usr/bin/env bash
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
: "${ROOT:?Set ROOT to product snapshot}" "${CHROME:?Set CHROME to the Chromium executable}"
script="$(cd "$(dirname "$0")" && pwd)"
export PYTHONPATH="$ROOT/src:$ROOT:$ROOT/tools:$ROOT/tests/training"
dest="$1"
mkdir "$dest"
dest="$(cd "$dest" && pwd)"
cd "$ROOT"
run() {
  local suffix="$1"
  shift
  python "$script/real.py" "$dest" "$@" >"$dest/$suffix.log" 2>&1
}
run a W08 W09 body zero_reps ordinary W10 & a=$!
run b W02 W06 M06 same_day_reversal equipment & b=$!
run c pull_week pull_month squat load zero_rir no_rir & c=$!
run d five seven duplicate_compound third_target_counterexample & d=$!
run e dense & e=$!
exit_code=0
for task in "$a" "$b" "$c" "$d" "$e"; do wait "$task" || exit_code=1; done
python "$script/check.py" "$dest" > "$dest/check.log" || exit_code=1
cat "$dest/check.log"
exit "$exit_code"
