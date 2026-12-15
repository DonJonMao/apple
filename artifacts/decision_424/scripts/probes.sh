#!/usr/bin/env bash
set -eu
o="$RUN/$1"
python -c 'import healthzip;print(healthzip.__file__)' |tee "$o/root/environment.txt"
function capture {
 local name=$1; shift
 local result=0
 python -B -u "$@" >"$o/$name.log" 2>&1 || result=$?
 echo "$result" >"$o/$name.exit"
 echo "$name $result"; tail -2 "$o/$name.log"
}
for task in free progress questions controls; do capture root/$task "$o/root/$task.py" & done
capture reports/probe "$o/reports/probe.py" "$o/reports"
capture reports/reader "$o/reports/reader.py" "$o/reports"
wait
