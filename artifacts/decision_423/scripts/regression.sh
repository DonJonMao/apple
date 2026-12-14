#!/usr/bin/env bash
set -euo pipefail
# ROOT product candidate. OLD 4.22 scripts. R scratch workspace. All input DBs here must be synthetic.
D="$(cd "$(dirname "$0")/.." && pwd)"
cd "${ROOT:?}"
export PYTHONPATH="$ROOT/src:$ROOT:$ROOT/tools:$ROOT/tests/training" PYTHONDONTWRITEBYTECODE=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
: "${OLD:?}" "${R:?}" "${CHROME:?}"
mkdir -p "$R/logs"
jobs=()
run() {
    local log="$R/logs/$1"
    shift
    (set +e; "$@" >"$log" 2>&1; rc=$?; echo "$rc" > "$log.exit"; exit "$rc") &
    jobs+=("$!")
}
run full06.log env -u PYTHONPATH python tools/monthly_pytest_shards.py --root "$PWD" --workers 20 --output "$R/full06"
run chain06 bash -ec 'bash "$OLD/history/replay.sh" "$ROOT" "$R/HZ421" "$R/chain06"; python "$OLD/history/check.py" "$R/chain06"'
run first06 python tests/training/flow_422_browser.py --output "$R/flow06"
run rest06 python tests/training/flow_422_browser.py --output "$R/rest06" --second
run ex06 env OUT="$R/ex06" READY=1 python "$OLD/explanation/success.py"
run controlled06 python tests/training/pretraining_explanation_browser.py --chromium "$CHROME" --output "$R/controlled06"
for k in A B weight affected unrelated; do run "j06-$k" python "$D/scripts/journey.py" "$R/j06" "$k"; done
for v in 417 418 419 420 421 422; do run "compat06-$v" python tools/decision_compat_419.py "$R/compat06/$v/reopened" "$R/sealed-$v" --previous "$D/compat/$v/old"; done
run check06.log bash "$D/scripts/reports.sh" "$R/check06"
run visual06.log python "$D/scripts/visual.py" "$R/visual06"
run hold06 python "$D/scripts/holdout.py" "$R/hold06"
run gen06 python tools/decision_replay_419.py generate "$R/generation06" --cases W02 M01 M06 failure
run node06 node --test tests/training/*.cjs
run lint06 bash -ec 'node --check src/healthzip/ui/report_graph.js; node --check src/healthzip/ui/strength_component/workbench.js; ruff check --no-cache src tests tools app.py; git diff --check'
run special06 python -m pytest -q tests/integration/test_{observation_history_422,option_scope_422,pretraining_422,report_graphs_422,report_decisions_423,weekly_420}.py
ret=0
for pid in "${jobs[@]}";do wait "$pid" || ret=1;done
python "$D/scripts/assert_reading.py" "$R/check06" > "$R/green06.json"
exit "$ret"
