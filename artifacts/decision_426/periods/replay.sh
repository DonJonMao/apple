#!/usr/bin/env bash
# Use two isolated checkout roots, an active development environment and an empty destination.
set -euo pipefail
old=$(realpath "$1")
new=$(realpath "$2")
work=$(realpath -m "$3")
scripts=$(cd "$(dirname "$0")" && pwd)
test ! -e "$work"
test -x "$CHROME"
mkdir -p "$work"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
export NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1
for name in $(compgen -A variable HEALTHZIP_ || true); do unset "$name"; done
inspect=artifacts/decision_425/periods/inspect_browser.py
cd "$old"
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
python "$scripts/issue.py" "$work/old"
python "$inspect" "$work/old" "$work/web-old" both_up:390:month both_down:1440:month peak:390:month valley:390:month \
  incline_prior:390:month dense_prior:1440:month incline:390:month again_prior:390:month
cd "$new"
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
python "$scripts/issue.py" "$work/final"
python "$inspect" "$work/final" "$work/web-final" both_up:390:month both_down:1440:month opposite:390:month both_up:320:month \
  incline_prior:390:month dense_prior:1440:month incline_prior:320:month two_prior:390:month \
  peak:390:month valley:390:month peak:320:month valley:1440:month \
  incline_prior:1440:month dense_prior:390:month peak:1440:month again_prior:390:month \
  incline_prior:390:week both_up:390:week both_up:1440:month incline_prior:390:month:menu \
  unequal:390:month pause:390:month rebound:390:month incline:390:month
python "$inspect" "$work/old" "$work/web-history" incline_prior:390:month peak:390:month \
  valley:1440:month dense_prior:320:month both_up:390:month incline_prior:390:week
python "$scripts/history.py" "$work/old" "$work/final" "$work/history.json"
python "$scripts/compare.py" --collect "$work" --root "$work/collected"
