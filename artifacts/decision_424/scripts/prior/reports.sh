#!/bin/bash
set -euo pipefail
dir="$(realpath "$1")"
mkdir -p "$dir"
cp "$(dirname "$0")"/{probe,live,inspect_cases}.py "$dir/"
python "$dir/probe.py" > "$dir/service.log" 2>&1 &
a=$!
python "$dir/inspect_cases.py" "$dir/probes" > "$dir/probes.log" 2>&1 &
b=$!
python "$dir/live.py" zero_latest gap_most chest_conflict timing_inversion unusable_end rir_drop gap_sleep interrupted lost_position same_time two_sessions two_targets two_targets_changed uneven_trend zero_mid > "$dir/browser.log" 2>&1 &
c=$!
wait "$a"; wait "$b"; wait "$c"
! grep -nE 'Traceback|ERROR' "$dir"/*.log
