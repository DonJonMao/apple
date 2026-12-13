set -eu
bash "$RUN/freeze.sh" "candidate$1"
unset PYTHONPATH
python tools/monthly_pytest_shards.py --output "$RUN/full-$1" --root "$RUN/candidate$1" --workers 12 >"$RUN/logs/full-$1.log" 2>&1
echo 0 >"$RUN/logs/full-$1.rc"
