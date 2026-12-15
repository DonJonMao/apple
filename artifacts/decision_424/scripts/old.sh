set -eu
for pair in 417:8be21816 418:d1210885 419:355e8f2f 420:fe482581 421:934172a2 422:6560095c 423:401b4e61; do
v=${pair%:*}
old="$R/old-$v"; mkdir "$old" "$R/sealed-$v"
git -C "$P" archive "${pair#*:}" -- src app.py pyproject.toml .streamlit | tar -xf - -C "$old"
PYTHONPATH="$old/src:$PYTHONPATH" python "$ROOT/tools/decision_compat_419.py" "$D/compat/$v/old" "$R/sealed-$v"
done
