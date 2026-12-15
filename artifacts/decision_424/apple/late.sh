#!/usr/bin/env bash
# Repeat report and question views on an isolated candidate snapshot.
set -eu
scripts="$(cd "$(dirname "$0")" && pwd)"
out="$RUN/after/apple"
mkdir -p "$out/Cdriver"
cp "$OLD/nav/"{calendar.c,calendar_app.py} "$out/Cdriver/"
cp "$E/apple/replay.py" "$out/"
cd "$ROOT"
python -c 'import healthzip; print(healthzip.__file__)' > "$out/I-loaded.log"
run() {
    name=$1
    shift
    (rc=0; "$@" >"$out/$name.log" 2>&1 || rc=$?; echo "$rc" > "$out/$name.exit") &
}
run I python "$scripts/journey.py" "$out/I"
run desktop bash "$scripts/desktop.sh" after
run W6-tests python -m pytest -q -p no:cacheprovider tests/integration/test_questions_sdnn_424.py tests/integration/test_product_report_contract.py::test_unknown_pairing_conditions_still_render_true_sdnn_values tests/science/test_product_period_context.py tests/science/test_repair_association_training.py
run question-pages bash "$scripts/questions.sh" combined known empty strength weight sleep sdnn
wait
for f in "$out"/*.exit; do echo "${f##*/} $(cat "$f")"; test "$(cat "$f")" = 0; done
python "$scripts/verify_questions.py" "$out/questions"
