#!/usr/bin/env bash
# Paths to 4.24, initial 4.25, tested final source and a NEW output folder.
set -euo pipefail
base="$(realpath "$1")"
candidate="$(realpath "$2")"
final="$(realpath "$3")"
out="$(realpath -m "$4")"
scripts="$(cd "$(dirname "$0")" && pwd)"
test -x "$CHROME"
test ! -e "$out"
umask 077
mkdir -p "$out"
scratch="$(mktemp -d)"
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
export HZ_OLD_FILE="$scratch/old.html"
for key in $(compgen -A variable HEALTHZIP_ || true); do unset "$key"; done
unset OPENAI_API_KEY ANTHROPIC_API_KEY PYTHONOPTIMIZE
if test -f "$final/tests/training/offline_integrity_browser_check.py"; then
 cmp "$scripts/offline_integrity_browser_check.py" "$final/tests/training/offline_integrity_browser_check.py"
fi
function offline_source {
 cd "$1"
 export ROOT="$PWD" PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
 python -c 'import healthzip,pathlib; p=pathlib.Path(healthzip.__file__).resolve();assert p.is_relative_to(pathlib.Path.cwd()/"src");print(p)'
}
offline_source "$base"
python - <<'PY'
from pathlib import Path
import os
from healthzip.training.offline import recorder_html
Path(os.environ["HZ_OLD_FILE"]).write_bytes(recorder_html())
PY
function offline_cases {
 local source=$1 label=$2 code=0
 shift 2
 offline_source "$source"
 python "$scripts/run.py" --output "$out/$label" "$@" || code=$?
 echo "$code" > "$out/$label.exit"
 test -f "$out/$label/summary.json"
}
offline_cases "$base" before note second lan atomic quota restore_damage storage_damage mixed bootstrap read_error single
offline_cases "$candidate" candidate
offline_cases "$final" after
offline_source "$final"
python tests/training/offline_handoff_browser_check.py --output "$out/handoff"
if [[ -n "${FULL_CHROME:-}" ]]; then python "$scripts/history.py" "$out"; fi
python "$scripts/check.py" "$out"
