#!/usr/bin/env bash
# Start at the root of a 4.27 checkout with development dependencies installed.
set -euo pipefail
test -f src/healthzip/workflows/report_synthesis.py
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
export ROOT="$PWD" NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
A="$PWD/artifacts/decision_427"
D=$(mktemp -d)
printf 'Synthetic outputs %s\n' "$D"
export HOME="$D/home" TMPDIR="$D/tmp"
mkdir -p "$HOME" "$TMPDIR"
for variable in ${!HEALTHZIP_AI_@}; do unset "$variable"; done
python "$A/input/replay.py" "$D/readings.json"
python "$A/input/summarize.py" "$D/readings.json" >"$D/summary.json"
python "$A/issue.py" "$A/input/cases.json" "$D/issued"
python "$A/web/extra.py" "$D/issued"
python "$A/validate.py" "$D/issued" "$D/summary.json" "$D/recompute.json"
python "$A/holdouts.py" "$D/held"
python -m pytest -q -p no:cacheprovider tests/integration/*427*.py
if [[ "${1-}" == "--browser" ]]; then
    test -x "$CHROME"
    python "$A/web/browser.py" "$D/issued" "$D/pages" baseline:390:week:menu baseline:390:month:menu break:390:week
    python "$A/web/browser.py" "$D/held" "$D/pages" back:390:month squat:390:week
    python "$A/pre/browser.py" "$D/pre" after baseline:390 short:390 different:390
    for case_name in eight five early; do
        python "$A/follow/quick.py" "$A/input/cases.json" "$D/quick" "$case_name"
        python "$A/web/browser.py" "$D/quick" "$D/pages" "$case_name:390:week:menu"
    done
    export SIGNED_B="$D/pages"
    python "$A/pre/browser.py" "$D/next" after eight:390 five:390 early:390
fi
