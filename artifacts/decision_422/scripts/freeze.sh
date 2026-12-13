set -eu
out="$RUN/$1"
mkdir "$out"
git archive HEAD -- . ':!artifacts' ':!src' ':!tests' ':!tools' | tar -xf - -C "$out"
git archive HEAD artifacts/v14/knowledge artifacts/v171_phase1 artifacts/v171_phase2 | tar -xf - -C "$out"
cp -a src tests tools "$out/"
cp app.py pyproject.toml "$out/"; cp .streamlit/config.toml "$out/.streamlit/"
ln -s "$ROOT/.venv" "$out/.venv"
