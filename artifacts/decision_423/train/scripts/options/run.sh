#!/bin/bash
set -eu
out=$1
mkdir -p "$out"
cp "$(dirname "$0")"/*.py "$out/"
cd "$out"
python options.py > options.log 2>&1
pids=()
for m in ui stale refresh; do
  python "$m.py" > "$m.log" 2>&1 &
  pids+=($!)
done
status=0
for i in "${pids[@]}"; do wait "$i" || status=1; done
if ((status)); then exit 1; fi
