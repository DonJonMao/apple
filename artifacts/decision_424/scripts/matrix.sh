#!/usr/bin/env bash
set -euo pipefail
# ROOT checkout; R ephemeral scratch; D delivery scripts; E kit evidence, OLD 4.23; OUT fresh path
cd "${ROOT:?}"
o="${OUT:?}"
prior="$D/scripts/prior"
older="$P/artifacts/decision_422"
mkdir -p "$o"/{logs,journey,root,reports}
jobs=()
run() {
 local log="$o/logs/$1"
 shift
 (set +e; printf '%q ' "$@" >"$log.command"; "$@" >"$log.log" 2>&1; rc=$?; echo "$rc" > "$log.exit"; exit "$rc") &
 jobs+=("$!")
}
python -c "import healthzip;print(healthzip.__file__)" >"$o/loaded.log"
case "$1" in
product)
 for k in A B weight affected unrelated; do run "journey-$k" python "$prior/journey.py" "$o/journey" "$k"; done
 for key in rebound stopped;do run "J-$key" python "$D/scripts/inspect_j.py" "$o/J" "$key";done
 run visual python "$prior/visual.py" "$o/visual"
 run controlled python tests/training/pretraining_explanation_browser.py --chromium "$CHROME" --output "$o/controlled"
 run ex env OUT="$o/explanation" READY=1 python "$older/explanation/success.py"
 run holdout python "$prior/holdout.py" "$o/holdout"
 run history bash -ec 'bash "$1/history/replay.sh" "$2" "$3/HZ421" "$4/history"; python "$1/history/check.py" "$4/history"' -- "$older" "$ROOT" "$prior" "$o"
 run generation python tools/decision_replay_419.py generate "$o/generation" --cases W02 M01 M06 failure
 ;;
full)
 run full env -u PYTHONPATH python tools/monthly_pytest_shards.py --root "$ROOT" --workers 20 --output "$o/full"
 run ruff ruff check --no-cache src tests tools app.py
 run diff git diff --check -- src tests tools app.py
 run workbench node --check src/healthzip/ui/strength_component/workbench.js
 run graph node --check src/healthzip/ui/report_graph.js
 run node node --test tests/training/*check.cjs
 run prior python -m pytest -q -p no:cacheprovider tests/integration/test_*423.py
 run targeted python -m pytest -q -p no:cacheprovider tests/{integration,training}/test_*424.py tests/integration/test_{action_scope_423,option_scope_422,review_candidate_flow}.py tests/training/test_offline.py
 run phone python tests/training/offline_browser_check.py
 run regression bash "$E/tests/regression.sh"
 run reordered bash "$E/tests/reordered.sh"
 A=tests/integration/test_workspace_summary_ui.py::test_shared_navigation_retains_an_active_saved_draft_when_switching_body_workspaces
 B=tests/integration/test_workspace_switching.py::test_overview_direct_training_counts_only_completed_facts
 run ab python -m pytest -p no:cacheprovider -q "$A" "$B"
 run ba python -m pytest -p no:cacheprovider -q "$B" "$A"
 run a python -m pytest -p no:cacheprovider -q "$A"
 run b python -m pytest -p no:cacheprovider -q "$B"
 run mixed python -m pytest -p no:cacheprovider -q "$A" tests/integration/test_calendar_cards_423.py "$B" tests/integration/test_workspace_analysis_scope.py
 run permutation python -m pytest -p no:cacheprovider -q tests/integration/test_workspace_analysis_scope.py "$A" tests/integration/test_weight_history_reference.py "$B"
 ;;
evidence)
 cp "$E"/root/*.py "$o/root"
 cp "$E"/reports/{reader,probe}.py "$o/reports"
 for task in free controls progress questions; do run "$task" python "$o/root/$task.py"; done
 run component bash -ec 'mkdir "$1"; python "$2/probe.py" "$1"; python "$2/reader.py" "$1"' -- "$o/component" "$o/reports"
 run reports python "$D/scripts/downloads.py" "$o/reports"
 run extra bash "$prior/reports.sh" "$o/extras"
 run first python tests/training/flow_422_browser.py --output "$o/first"
 run second python tests/training/flow_422_browser.py --output "$o/rest" --second
 ;;
compat)
 for v in 417 418 419 420 421 422 423; do run "compat-$v" python tools/decision_compat_419.py "$o/compat/$v/reopened" "$R/sealed-$v" --previous "$D/compat/$v/old"; done
 ;;
esac
rc=0
for job in "${jobs[@]}";do wait "$job" || rc=1;done
for f in "$o/logs/"*.exit;do echo "$(basename "$f") $(cat "$f")"; done
exit "$rc"
