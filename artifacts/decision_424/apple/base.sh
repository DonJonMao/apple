#!/usr/bin/env bash
set -eu
: "${RUN:?isolated driver tree}" "${ROOT:?source tree}" "${E:?evidence}" "${OLD:?4.23 assets}"
scripts="$(cd "$(dirname "$0")" && pwd)"
out="$RUN/$1/apple"
test -d "$out"
cd "$ROOT"
python -c 'import healthzip; print(healthzip.__file__)' > "$out/loaded.log"
A=tests/integration/test_workspace_summary_ui.py::test_shared_navigation_retains_an_active_saved_draft_when_switching_body_workspaces
B=tests/integration/test_workspace_switching.py::test_overview_direct_training_counts_only_completed_facts
run() {
 name=$1
 shift
 (code=0; "$@" >"$out/$name.log" 2>&1 || code=$?; echo "$code" >"$out/$name.exit") &
}
# The kit's three original probes assume Dec 14, 2026 in Shanghai.
probe=()
if [[ $(TZ=Asia/Shanghai date +%F) != 2026-12-14 || ${SET_APPLE_CLOCK:-0} == 1 ]]; then
  gcc -fPIC -shared -o "$out/probe-clock.so" "$OLD/nav/calendar.c"
  delta=$(($(date -d '2026-12-14T17:00:00+08:00' +%s) - $(date +%s)))
  probe=(env LD_PRELOAD="$out/probe-clock.so" SYNTHETIC_SHIFT_SECONDS="$delta")
fi
run replay "${probe[@]}" python "$out/replay.py" "$out" --browser
run custom "${probe[@]}" python "$out/custom.py" "$out"
run dates "${probe[@]}" python "$out/dates.py" "$out"
if [[ ${EXTERNAL_MATRIX:-0} != 1 ]]; then
run ab python -m pytest -p no:cacheprovider -q "$A" "$B"
run ba python -m pytest -p no:cacheprovider -q "$B" "$A"
run a python -m pytest -p no:cacheprovider -q "$A"
run b python -m pytest -p no:cacheprovider -q "$B"
run regression bash "$E/tests/regression.sh"
run reordered bash "$E/tests/reordered.sh"
run mixed python -m pytest -p no:cacheprovider -q "$A" tests/integration/test_calendar_cards_423.py "$B" tests/integration/test_workspace_analysis_scope.py
run permutation python -m pytest -p no:cacheprovider -q tests/integration/test_workspace_analysis_scope.py "$A" tests/integration/test_weight_history_reference.py "$B"
fi
mkdir "$out/Cdriver"
cp "$OLD/nav/"{calendar.c,calendar_app.py,flow_c.py} "$out/Cdriver"
run C python "$out/Cdriver/flow_c.py" C
run I python "$scripts/journey.py" "$out/I"
run controls python "$scripts/controls.py" "$out/controls"
run resume python "$scripts/resume.py" "$out/resume"
if [[ $1 == after ]]; then
  run links python "$scripts/controls.py" "$out/links" --links
  run W6-tests python -m pytest -q -p no:cacheprovider tests/integration/test_questions_sdnn_424.py tests/integration/test_product_report_contract.py::test_unknown_pairing_conditions_still_render_true_sdnn_values tests/science/test_product_period_context.py tests/science/test_repair_association_training.py
  run refresh python "$scripts/refresh.py" "$out/refresh"
  run migration python "$scripts/migration.py" "$RUN/before/apple/I" "$out/migration.json"
  run apple-tests python -m pytest -q -p no:cacheprovider tests/integration/test_apple_history_424.py tests/science/test_alternate_observations.py tests/integration/test_{workspace_analysis_scope,typed_source_queries,repository_open_concurrency,final_sleep_zip}.py
fi
wait
rc=0
python "$scripts/judge.py" "$out" >"$out/judge.log" 2>&1 || rc=$?
echo "$rc" > "$out/judge.exit"
for f in "$out"/*.exit; do echo "${f##*/} $(cat "$f")";done
exit "$rc"
