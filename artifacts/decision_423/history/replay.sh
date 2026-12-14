#!/usr/bin/env bash
set -euo pipefail
# Args: checkout, original HZ421, new target
root="$(realpath "$1")"
source_dir="$(realpath "$2")"
out="$(realpath -m "$3")"
mkdir "$out"
export PYTHONPATH="$root/src:$root:$root/tools:$root/tests/training" PYTHONDONTWRITEBYTECODE=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
for item in $(compgen -A variable HEALTHZIP_ || true); do unset "$item"; done
cd "$root"
python -c 'import healthzip; print("Using",healthzip.__file__)'
mkdir "$out"/{chain,follow}
cp "$source_dir/chain/longitudinal.py" "$out/chain/"
cp "$source_dir/follow/experiment.py" "$out/follow/"
python "$out/chain/longitudinal.py" > "$out/chain.log" 2>&1 &
a=$!
python "$out/follow/experiment.py" > "$out/follow.log" 2>&1 &
b=$!
rc=0
wait "$a" || rc=1
wait "$b" || rc=1
exit "$rc"
