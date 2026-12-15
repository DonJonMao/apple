#!/usr/bin/env bash
# bash replay.sh /path/to/423 /path/to/424 /new/evidence
set -euo pipefail
base=$(realpath "${1:?4.23 working tree required}")
candidate=$(realpath "${2:?4.24 working tree required}")
result=$(realpath -m "${3:?new output directory required}")
test ! -e "$result"
mkdir -p "$result/logs"
drivers=$(cd "$(dirname "$0")" && pwd)
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost PYTHONDONTWRITEBYTECODE=1
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
unset HZ_CAPTURE_G ARCHIVE_FOLLOWUP
record_run() {
    local destination=$1
    shift
    python -B "$@" > "$result/logs/$destination.log" 2>&1 || {
        tail -n 24 "$result/logs/$destination.log"
        return 1
    }
}
for version in before after; do
    if [[ "$version" == before ]]; then export ROOT=$base; else export ROOT=$candidate; fi
    export PYTHONPATH="$ROOT/src:$ROOT:$ROOT/tools:$ROOT/tests/training"
    cd "$ROOT"
    for width in 390 1440; do
        for variant in side gear race warm none; do
            record_run G-"$version"-"$width"-"$variant" "$drivers/g.py" "$result/$version/G/$width" "$version" "$width" "$variant"
        done
        for variant in timed compact partial series; do
            record_run F-"$version"-"$width"-"$variant" "$drivers/f.py" "$result/$version/F/$width" "$version" "$width" "$variant"
        done
    done
    for variant in gear side; do
        HZ_CAPTURE_G=1 record_run bridge-"$version"-"$variant" "$drivers/g.py" "$result/$version/bridge" "$version" 390 "$variant"
    done
    record_run B-"$version" "$drivers/repro16.py" "$result/$version" B
done
record_run compat "$drivers/compat.py" "$base" "$candidate" "$result/compat"
record_run direct "$drivers/direct.py" "$result/direct"
for view in 320-100 320-150 390-150; do
    record_run scale-"$view" "$drivers/textscale.py" "$result/after/scale" "$view"
done
for view in 320-150 390-150; do
    record_run scale-confirmed-"$view" "$drivers/textscale.py" "$result/after/scale-confirmed" "$view"
done
python -B "$drivers/audit.py" "$result" | tee "$result/logs/audit.json"
