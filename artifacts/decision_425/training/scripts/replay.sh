#!/usr/bin/env bash
# bash replay.sh BASE_424 CANDIDATE_425 FINAL_425 NEW_OUTPUT
set -euo pipefail
base="$(realpath "$1")"
candidate="$(realpath "$2")"
final="$(realpath "$3")"
output="$(realpath -m "$4")"
driver="$(cd "$(dirname "$0")" && pwd)"
export OLD="${OLD:-$final/artifacts/decision_424}"
test -f "$OLD/train/scripts/browser.py"
test ! -e "$output"
mkdir -p "$output"
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
unset OPENAI_API_KEY ANTHROPIC_API_KEY HZ_CAPTURE_G
for key in $(compgen -A variable HEALTHZIP_ || true); do unset "$key"; done
for version in base candidate after; do
    case "$version" in
       base) export ROOT="$base";;
       candidate) export ROOT="$candidate";;
       after) export ROOT="$final";;
    esac
    cd "$ROOT"
    export PYTHONPATH="$ROOT/src:$ROOT:$ROOT/tools:$ROOT/tests/training"
    python "$driver/service.py" "$output/$version"
    for case in warm live side single end earlier; do
        python "$driver/inspect_ui.py" "$output/$version/$case" "$case"
    done
done
for width in 320 1440; do
    for case in side warm; do
        python "$driver/inspect_ui.py" "$output/after/$case-$width" "$case" "$width"
    done
done
python "$driver/compat.py" "$base" "$output/base/compat.json"
python "$driver/compat.py" "$candidate" "$output/candidate/compat.json"
python "$driver/before_check.py" "$candidate" "$final" "$output/candidate/checks.json"
bash "$driver/check.sh" "$output"
python "$driver/audit.py" "$output"
