#!/bin/bash
set -eu
out=$1
export HZ_V=$2
mkdir -p "$out"
cp "$(dirname "$0")"/*.py "$out/"
pids=()
for m in full_ui probe real reps; do
  python -B "$out/$m.py" > "$out/$m.log" 2>&1 &
  pids+=($!)
done
status=0
for i in "${pids[@]}"; do wait "$i" || status=1; done
if ((status)); then exit 1; fi
python "$out/check.py" "$out" "$HZ_V" > "$out/check.log"
