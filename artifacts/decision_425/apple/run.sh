#!/usr/bin/env bash
# From the tested tree. Reuse only the named run root between successive phases.
set -euo pipefail
phase="${1:?base, candidate or final}"
run="${2:?absolute path to a new temporary run root}"
here="$(cd "$(dirname "$0")" && pwd)"
test -f app.py && test -d src/healthzip
test -x "${CHROME:?Chromium executable}"
test -d "${CALENDAR_HELPERS:=$here/../../decision_423/nav}"
export CALENDAR_HELPERS
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
unset OPENAI_API_KEY ANTHROPIC_API_KEY
[[ $run = /* ]]
case "$phase" in
    base) mode=legacy; test ! -e "$run"; mkdir -p "$run/out" ;;
    candidate) mode=fresh; test -f "$run/out/base/older/migration.json" ;;
    final) mode=fast; test -f "$run/out/candidate/older/migration.json" ;;
    *) exit 2 ;;
esac
out="$run/out/$phase"
work="$run/$phase"
mkdir "$work"
python "$here/matrix.py" "$out"
if [[ $phase == base ]]; then
    python "$here/migrate.py" create - "$work/databases" "$out/older"
else
    python "$here/migrate.py" migrate "$run/base/databases" "$work/databases" "$out/older"
    if [[ $phase == final ]]; then
        python "$here/migrate.py" migrate "$run/candidate/databases" "$work/second" "$out/from-candidate"
    fi
    python "$here/regress.py" "$phase" "${NEW_TEST:=$here/../../../tests/integration/test_apple_revision_visibility_425.py}" "$out/regression.json"
fi
jobs=()
for width in 390 1440; do
    python "$here/browser.py" "$out/$width" "$mode" "$width" "$work/$width" &
    jobs+=("$!")
    if [[ $phase != base ]]; then
        python "$here/browser.py" "$out/reopen-$width" reopen "$width" "$work/reopen-$width" "$run/base/$width" &
        jobs+=("$!")
    fi
done
rc=0
for pid in "${jobs[@]}"; do wait "$pid" || rc=1; done
exit "$rc"
