#!/usr/bin/env bash
# Run from a HealthZIP repository with the two historical commit objects and a local .venv.
set -euo pipefail
mode=${1:-help}
case "$mode" in
    evidence|prepare|tests|reports|compat|holdout|record|pretrain|full|scale|all) ;;
    *) printf '%s\n' 'Use bash scripts/replay-environment.sh {evidence|prepare|tests|reports|compat|holdout|record|pretrain|full|scale|all}'
       if [[ "$mode" = help ]]; then exit 0; else exit 2; fi ;;
esac

proof=$(cd "$(dirname "$0")/.." && pwd -P)
root=$(pwd -P)
export PATH="$root/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
unset PYTHONOPTIMIZE PYTEST_ADDOPTS PYTHONPATH
if [[ "$mode" = evidence ]]; then
    python "$proof/scripts/audit.py"
    python "$proof/record/verify.py"
    python "$proof/pretrain/verify.py"
    python -m pytest -q -p no:cacheprovider "$proof/independent/test_evidence.py"
    exit
fi

v418=d1210885c218f3f31e4a48aeb40f5b2a98dd568a
v417=8be218167e912d371608abadd4fe92e41a396655
[[ -x "$root/.venv/bin/python" && -f "$proof/healthzip-4.19.patch" ]]
[[ "$(git rev-parse --show-toplevel)" = "$root" ]]
mkdir -p "$root/.local"
run=$(mktemp -d "$root/.local/replay419-XXXXXXXX")
printf 'New replay directory %s\n' "$run"
exec > >(tee "$run/run.log") 2>&1
base="$run/base"
candidate="$run/candidate"
out="$run/output"
mkdir "$base" "$candidate" "$out" "$run/tmp"
export TMPDIR="$run/tmp" SQLITE_TMPDIR="$run/tmp" PYTHON="$root/.venv/bin/python"
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
while IFS= read -r key; do unset "$key"; done < <(compgen -A variable HEALTHZIP_ || true)
# Do not inherit a repository or index location inside the new source copies.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
git archive "$v418" -- src app.py pyproject.toml .streamlit | tar -xf - -C "$base"
git archive "$v418" -- . ':!artifacts' | tar -xf - -C "$candidate"
git archive "$v418" -- artifacts/v14/knowledge artifacts/v171_phase1 artifacts/v171_phase2 | tar -xf - -C "$candidate"
if [[ "$mode" = compat || "$mode" = all ]]; then
    mkdir "$run/old417"
    git archive "$v417" -- src app.py pyproject.toml .streamlit | tar -xf - -C "$run/old417"
fi
cd "$candidate"
export GIT_CEILING_DIRECTORIES="$run"
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "Unexpected Git repository in the temporary copy" >&2
    exit 1
fi
git apply --check "$proof/healthzip-4.19.patch"
git apply "$proof/healthzip-4.19.patch"
git apply --reverse --check "$proof/healthzip-4.19.patch"
ln -s "$root/.venv" .venv
export PYTHONPATH="$candidate/src:$candidate:$candidate/tools"
before_path="$base/src:$candidate:$candidate/tools"
chromium=()
shell1255="$HOME/.cache/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-linux-arm64/chrome-headless-shell"
if [[ -x "$shell1255" ]]; then chromium=(--chromium "$shell1255"); fi
python -c 'import healthzip; print("Candidate", healthzip.__file__)'
PYTHONPATH="$before_path" python -c 'import healthzip; print("Baseline", healthzip.__file__)'

# The old source has to fail behavior checks. Refuse empty collections and infrastructure errors.
require_419_baseline_failure() {
    local output="$1" status=0
    shift
    "$@" >"$output" 2>&1 || status=$?
    tail -n 8 "$output"
    [[ "$status" = 1 ]]
}

replay_419_tests() {
    local checks=(tests/integration/test_{decision_419,pretraining_reading_419,weekly_419,weekly_counterexamples,weekly_reading}.py)
    require_419_baseline_failure "$run/pytest-before.log" env PYTHONPATH="$before_path" python -m pytest -q -o pythonpath= --tb=short "${checks[@]}"
    grep -Eq '[1-9][0-9]* failed' "$run/pytest-before.log"
    grep -Eq '^FAILED tests/integration/test_decision_419.py' "$run/pytest-before.log"
    grep -Eq '^FAILED tests/integration/test_pretraining_reading_419.py' "$run/pytest-before.log"
    grep -Eq '^FAILED tests/integration/test_weekly_419.py' "$run/pytest-before.log"
    require_419_baseline_failure "$run/node-before.log" env HEALTHZIP_COMPONENT_SOURCE="$base/src/healthzip/ui/strength_component/workbench.js" node --test tests/training/strength_picker_events_check.cjs
    grep -Eq '^not ok [0-9]+ - observation follows incline' "$run/node-before.log"
    python -m pytest -q --tb=short "${checks[@]}"
    ruff check src tests tools app.py
    node --test tests/training/strength_*check.cjs
    node --check src/healthzip/ui/strength_component/workbench.js
    python -m compileall -q src tests tools app.py
}

replay_419_reports() {
    local side
    for side in before after; do
        (
            flags=()
            if [[ "$side" = before ]]; then
                export PYTHONPATH="$before_path"
                flags=(--before)
            fi
            python tools/decision_replay_419.py sign "$out/$side/sign" "${flags[@]}"
            python tools/decision_replay_419.py training "$out/$side/training" "${flags[@]}"
            python tools/decision_replay_419.py generate "$out/$side/web" "${flags[@]}" --archive "$run/archive-$side" --cases \
                ordinary load category session exercise no_protocol free mixed M01 W02 W05 W07 W11 W12 body W09
            python tools/decision_replay_419.py history "$out/$side/web" "${flags[@]}" --cases \
                plan1 plan12 order_plan turn drop short steady rise W01 W03 W04 W06 W08 W10 flat M04 M06 \
                single history rebound split within interrupted warmup partial unrelated
            python "$proof/scripts/entry.py" "$out/$side/entry" "${flags[@]}"
            python "$proof/weekly/replay.py" "$out/weekly/$side"
        )
    done
    python tools/decision_replay_419.py generate "$out/after/web" --cases failure
    python "$proof/scripts/confirmation.py" "$run/archive-after" "$out/confirmation"
}

replay_419_compat() {
    local version tree
    for version in 417 418; do
        tree="$base"
        if [[ "$version" = 417 ]]; then tree="$run/old417"; fi
        PYTHONPATH="$tree/src:$candidate:$candidate/tools" python tools/decision_compat_419.py "$out/compat/$version/old" "$run/sealed-$version"
        python tools/decision_compat_419.py "$out/compat/$version/new" "$run/sealed-$version" --previous "$out/compat/$version/old"
    done
}

replay_419_holdout() {
    PYTHONPATH="$before_path" python tools/decision_holdout_419.py "$out/holdout/before" --before
    python tools/decision_holdout_419.py "$out/holdout/after"
    PYTHONPATH="$before_path" python tools/decision_holdout_419.py "$out/arms/before" --before --curl
    python tools/decision_holdout_419.py "$out/arms/after" --curl
    PYTHONPATH="$before_path" python "$proof/independent/read_squat.py" "$out/independent/before" --before
    python "$proof/independent/read_squat.py" "$out/independent/final"
}

replay_419_record() {
    local suite
    PYTHONPATH="$before_path" python tests/training/record_navigation_browser.py "${chromium[@]}" --output "$out/record/before" --baseline --checkout "$base"
    python tests/training/record_navigation_browser.py "${chromium[@]}" --output "$out/record/after"
    for suite in monthly_handoff_browser phase3_session_review_browser training_option_browser; do
        python "tests/training/$suite.py" "${chromium[@]}" --output "$out/record/regressions/$suite"
    done
}

replay_419_pretrain() {
    local d="$out/pretrain"
    PYTHONPATH="$before_path" python tools/pretraining_replay_419.py --output "$d/before"
    python tools/pretraining_replay_419.py --output "$d/after"
    PYTHONPATH="$before_path" python tests/training/pretraining_cases_browser_419.py "${chromium[@]}" --output "$d/browser-before" --baseline --checkout "$base"
    python tests/training/pretraining_cases_browser_419.py "${chromium[@]}" --output "$d/browser-after"
    python tests/training/pretraining_explanation_browser.py "${chromium[@]}" --output "$d/controlled" --handoff-baseline "$base"
    python tests/training/training_reader_browser.py "${chromium[@]}" --output "$d/readers"
    printf '%s\n' '# 本次重放' '由 replay-environment.sh pretrain 独立生成。详见本批运行目录中的 run.log。' > "$d/README.md"
    python tools/pretraining_compare_419.py "$d"
}

replay_419_full() {
    python tools/monthly_pytest_shards.py --root "$candidate" --output "$run/full" --workers 12
    python -c 'import json,sys; assert json.load(open(sys.argv[1]))["all_passed"]' "$run/full/summary.json"
}

replay_419_scale() {
    local folder="$out/scale" work period
    mkdir "$folder" "$run/source"
    cp "$proof/scale/"*.py "$proof/scale/run.sh" "$folder/"
    python tools/repair_personal_fixture.py --output "$run/source/personal.sqlite3"
    python tools/monthly_report_v3_scale.py --source "$run/source/personal.sqlite3" --output "$run/source/targets.sqlite3"
    bash "$folder/run.sh" "$run/source" | tee "$run/scale.log"
    work=$(sed -n '1s/^Temporary work directory //p' "$run/scale.log")
    [[ "$work" = "$TMPDIR/"* ]]
    for period in week month; do cp "$work/$period-ui/"*.png "$folder/$period-ui/"; done
}

case "$mode" in
    prepare) ;;
    all)
        for step in tests reports compat holdout record pretrain full scale; do
            printf '\nRunning %s\n' "$step"
            "replay_419_$step"
        done
        mkdir "$out/scripts"
        cp "$proof/scripts/audit.py" "$out/scripts/"
        python "$out/scripts/audit.py" > "$run/semantic.json"
        ;;
    *) "replay_419_$mode" ;;
esac
printf 'Completed %s in %s\n' "$mode" "$run"
