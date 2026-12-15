#!/usr/bin/env bash
# Run from the final product root. OUTPUT must be a fresh directory.
set -euo pipefail
output="$(realpath -m "${1:?path to new output}")"
mkdir -p "$output"
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
temporary="$(mktemp -d)"
python -m pytest -q --junitxml="$temporary/check.xml" tests/integration/{test_training_recheck_425,test_exercise_progress_425,test_nonwork_limits_425,test_training_guard_424,test_option_scope_422,test_action_scope_423,test_final_same_catalog_instances,test_v171_phase3_action_review,test_v171_phase3_workbench_review,test_f1f4_target_coverage}.py
node --check src/healthzip/ui/strength_component/workbench.js
node --test tests/training/strength_picker_events_check.cjs >"$temporary/node.out"
python - "$temporary" "$output" <<'PY'
from pathlib import Path
import xml.etree.ElementTree as ET
import json,sys,re
src,dest=map(Path,sys.argv[1:])
tests=ET.parse(src/'check.xml').findall('.//testcase')
cases=[t.attrib['classname']+'::'+t.attrib['name'] for t in tests if len(t)==0]
assert len(tests)==len(cases)
def count(key):
    return int(re.search(r'^# '+key+r' (\d+)$',(src/'node.out').read_text(),re.M)[1])
assert count('pass')==count('tests')
(dest/'checks.json').write_text(json.dumps(dict(pytest_total=len(cases),pytest_passed=cases,node_total=count('tests'),node_passed=count('pass')),ensure_ascii=False,indent=2))
PY
