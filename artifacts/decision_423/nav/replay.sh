#!/usr/bin/env bash
# New directories only. A 4.22 run is expected to exit nonzero.
set -euo pipefail
: "${ROOT:?product root}" "${CHROME:?path to local chromium}"
out=$(realpath "$1")
here=$(cd "$(dirname "$0")" && pwd)
mkdir "$out"
mkdir "$out/.home"
export HOME="$out/.home"
unset OPENAI_API_KEY ANTHROPIC_API_KEY
cp "$here"/*.{py,c} "$out/"
cd "$ROOT"
export PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$ROOT/src:$ROOT:$ROOT/tools:$ROOT/tests/training"
export NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
for name in $(compgen -A variable HEALTHZIP_ || true); do unset "$name"; done
declare -a jobs=()
run_fixture() {
  python "$out/$1.py" "$2" > "$out/$2.log" 2>&1 &
  jobs+=("$!")
}
run_fixture navigation run1
run_fixture variant stagger1
run_fixture chart charts
run_fixture flow_c C
for _ in {1..90}; do
  if [ -s "$out/stagger1/body.zip" ] && [ -s "$out/run1/body.zip" ]; then break; fi
  sleep 1
done
run_fixture modes modes
status=0
for p in "${jobs[@]}"; do wait "$p" || status=1; done
python "$out/judge.py" "$out" | tee "$out/checks.json"
exit "$status"
