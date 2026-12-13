set -euo pipefail
root="$(realpath "$1")"
out="$(realpath -m "$2")"
scripts="$(cd "$(dirname "$0")" && pwd)"
export ROOT="$root" PYTHONPATH="$root/src:$root:$root/tools:$root/tests/training"
inputs="$(realpath "$3")"
cd "$root"
bash "$scripts/replay.sh" "$root" "$inputs" "$out"
python "$scripts/more_phones.py" "$out" "$CHROME" > "$out/more.log" 2>&1
python "$scripts/extra_views.py" "$out" "$CHROME" > "$out/extra.log" 2>&1
