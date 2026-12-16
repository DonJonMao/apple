#!/usr/bin/env bash
# Real R02 probes. Run in the project Python environment, with a new output path.
set -euo pipefail
umask 077
base=$(realpath "$1")
final=$(realpath "$2")
out=$(realpath -m "$3")
scripts=$(cd "$(dirname "$0")" && pwd)
test -x "$CHROME"
test ! -e "$out"
mkdir -p "$out"
private=$(mktemp -d)
trap 'rm -f "$private/export/legacy.json" "$private/old.html"; rmdir "$private/export" "$private"' EXIT
for k in $(compgen -A variable HEALTHZIP_ || true); do unset "$k"; done
unset OPENAI_API_KEY ANTHROPIC_API_KEY PYTHONOPTIMIZE
export PYTHONDONTWRITEBYTECODE=1 NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
offline_source() {
 cd "$1"
 export ROOT="$PWD" PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
 python -c 'import healthzip,pathlib; assert pathlib.Path(healthzip.__file__).resolve().is_relative_to(pathlib.Path.cwd()/"src")'
}
offline_source "$base"
python "$scripts/baseline.py" "$out/before" "$private/export"
python -c 'from healthzip.training.offline import recorder_html; import sys; sys.stdout.buffer.write(recorder_html())' > "$private/old.html"
offline_source "$final"
python tests/training/offline_finish_browser_check.py --output "$out/after" --legacy "$private/export/legacy.json"
python "$scripts/additional.py" "$private/old.html" "$out/extra"
python -m pytest -q -p no:cacheprovider tests/training/test_offline*.py
python "$scripts/verify.py" "$out"
