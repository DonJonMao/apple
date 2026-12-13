#!/usr/bin/env bash
# Invoke with ROOT and, for UI, CHROME pointing to an isolated checkout and browser.
set -euo pipefail
export ROOT="${ROOT:-$PWD}"
ROOT="$(cd "$ROOT" && pwd)"
export ROOT
HERE="$(cd "$(dirname "$0")" && pwd)"
export RUN="$(mktemp -d)"
printf 'Fresh output: %s\n' "$RUN"
export PYTHONPATH="$ROOT/src:$ROOT:$ROOT/tools:$ROOT/tests/training"
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1
for item in $(compgen -A variable HEALTHZIP_ || true); do unset "$item"; done
for part in fresh extras plans_holdout rir_holdout signals new_ui follow chain options; do
  mkdir -p "$RUN/$part"
  cp "$HERE/$part/"*.py "$RUN/$part/"
done
cd "$ROOT"
test -f src/healthzip/training/session_review_reading.py
python -c 'import healthzip; print("Imported",healthzip.__file__)'
function rerun_original_inputs() {
  python "$RUN/fresh/paired.py" >"$RUN/fresh.log"
  (cd "$RUN/extras" && python holdout.py > "$RUN/extras.log")
  python "$RUN/plans_holdout/check.py" > "$RUN/plans_holdout.log"
  python "$RUN/rir_holdout/rir.py" > "$RUN/rir_holdout.log"
}
function rerun_reports() {
  python "$RUN/follow/experiment.py" > "$RUN/follow.log"
  python "$RUN/chain/longitudinal.py" > "$RUN/chain.log"
}
function rerun_original_ui() {
  test -x "${CHROME:?Please set CHROME to the full executable path}"
  python "$RUN/new_ui/phone.py" "$CHROME" > "$RUN/new_ui.log"
  python "$RUN/signals/phone.py" "$CHROME" > "$RUN/signals.log"
  (cd "$RUN/extras" && python check_ui.py "$CHROME" > "$RUN/extras_ui.log")
}
function rerun_options_ui() {
  test -x "${CHROME:?Please set CHROME to the full executable path}"
  export CHROME
  (cd "$RUN/options" && python options.py > "$RUN/options.log" && python ui.py > "$RUN/options_ui.log" && python refresh.py > "$RUN/refresh.log")
}
function rerun_tests() {
  python -m pytest -q tests/integration/test_{weekly_reading,weekly_counterexamples,daily_reading_418,pretraining_state_418,decision_419,pretraining_reading_419,weekly_419,pretraining_sleep_420,training_decision_420,weekly_420,reports_421,review_options_421,training_decision_421}.py | tee "$RUN/tests.log"
  node --test tests/training/strength_*check.cjs | tee "$RUN/node.log"
  ruff check --no-cache src tests tools app.py | tee "$RUN/ruff.log"
}
case "${1:-services}" in
  reports) rerun_reports ;;
  services) rerun_original_inputs; rerun_reports; (cd "$RUN/options" && python options.py > "$RUN/options.log") ;;
  options) rerun_options_ui ;;
  original) rerun_original_inputs; rerun_original_ui ;;
  tests) rerun_tests ;;
  all) rerun_original_inputs; rerun_reports; rerun_original_ui; rerun_options_ui; rerun_tests ;;
  *) echo 'Choose reports, services, options, original, tests or all' >&2; exit 2 ;;
esac
printf 'Done. Outputs in %s\n' "$RUN"
