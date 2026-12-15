#!/bin/bash
set -eu
out="$RUN/$1/apple"
mkdir -p "$out/Cdriver"
cp "$OLD/nav/"{calendar.c,calendar_app.py,flow_c.py} "$out/Cdriver"
run() {
 name=$1
 shift
 (code=0; "$@" >"$out/$name.log" 2>&1 || code=$?; echo "$code" >"$out/$name.exit") &
}
run replay python "$out/replay.py" "$out" --browser
run dates python "$out/dates.py" "$out"
run C python "$out/Cdriver/flow_c.py" C
wait
