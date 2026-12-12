#!/usr/bin/env bash
set -euo pipefail
export ROOT="$(realpath "$1")" PYTHONDONTWRITEBYTECODE=1
input="$(realpath "$2")"
out="$(realpath -m "$3")"
export PYTHONPATH="$ROOT/src:$ROOT:$ROOT/tools:$ROOT/tests/training" PATH="$ROOT/.venv/bin:$PATH"
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost OPENBLAS_NUM_THREADS=1
while read -r name; do unset "$name"; done < <(compgen -A variable HEALTHZIP_ || true)
chrome="${CHROME:-$HOME/.cache/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-linux-arm64/chrome-headless-shell}"
mkdir "$out"
mkdir "$out"/{fresh,signals,extras}
cp "$input"/fresh/paired.py "$out/fresh"
cp "$input"/signals/phone.py "$out/signals"
cp "$input"/extras/{check_ui,holdout}.py "$out/extras"
cd "$ROOT"
(python "$out/fresh/paired.py" && python "$out/signals/phone.py" "$chrome") >"$out/signals.log" 2>&1 &
a=$!
(cd "$out/extras" && python holdout.py && python check_ui.py "$chrome") > "$out/extras.log" 2>&1 &
b=$!
rc=0
wait "$a" || rc=1
wait "$b" || rc=1
exit "$rc"
