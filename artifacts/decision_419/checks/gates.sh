set -e
mkdir -p "$PROOF/checks"
ruff check src tests tools app.py > "$PROOF/checks/ruff.log"
node --test tests/training/strength_*check.cjs >"$PROOF/checks/node.log"
( set -x; node --version; python --version; ruff --version; node --check src/healthzip/ui/strength_component/workbench.js; python -m compileall -q src tests tools app.py; git diff --check -- src tests tools app.py; echo "OK" ) > "$PROOF/checks/script.log" 2>&1
