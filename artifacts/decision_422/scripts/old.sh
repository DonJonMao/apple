set -eu
for pair in 417:8be21816 418:d1210885 419:355e8f2f 420:fe482581 421:934172a2; do
v=${pair%:*}
old="$RUN/old-$v"; mkdir "$old" "$RUN/sealed-$v"
git archive "${pair#*:}" -- src app.py pyproject.toml .streamlit | tar -xf - -C "$old"
PYTHONPATH="$old/src:$ROOT:$ROOT/tools" python "$ROOT/tools/decision_compat_419.py" "$PROOF/compat/$v/old" "$RUN/sealed-$v"
done
echo passed > "$RUN/logs/old.rc"
