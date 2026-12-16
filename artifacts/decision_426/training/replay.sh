#!/usr/bin/env bash
# Arguments are isolated 4.25 and 4.26 source trees, the unzipped review kit, and a fresh output directory.
set -euo pipefail
base="$(realpath "$1")"
final="$(realpath "$2")"
kit="$(realpath "$3")"
out="$(realpath -m "$4")"
driver="$(cd "$(dirname "$0")" && pwd)"
test ! -e "$out"
test -x "$CHROME"
mkdir -p "$out"
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
unset OPENAI_API_KEY ANTHROPIC_API_KEY HZ_CAPTURE_G
for key in $(compgen -A variable HEALTHZIP_ || true); do unset "$key"; done
for version in before after; do
    if test "$version" = before; then export ROOT="$base"; else export ROOT="$final"; fi
    cd "$ROOT"
    export PYTHONPATH="$ROOT/src:$ROOT:$ROOT/tools:$ROOT/tests/training"
    dir="$out/$version"
    mkdir -p "$dir"
    cp -R "$kit/scripts/train" "$dir/train"
    cp -R "$kit/scripts/period" "$dir/period"
    for i in edit_form skip previous side side2; do
        python "$dir/train/$i.py" > "$dir/train/$i.jsonl"
    done
    for i in extra fifth; do
        python "$dir/period/$i.py" order_cross order_ok tie_extra tie_extra_order tie_steady pri_stop_one pri_stop pri_resumed > "$dir/period/$i.log"
    done
    python - "$dir" <<'PY'
import sys,json,pathlib
out=pathlib.Path(sys.argv[1])
rows={p.stem:[json.loads(line) for line in p.read_text().splitlines()] for p in sorted((out/'train').glob('*.jsonl'))}
rows['progress']={p.parent.name:json.loads(p.read_text()) for p in sorted((out/'period').glob('*/progress.json'))}
(out/'replay.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2))
PY
    python "$driver/transactions.py" "$dir/transactions.json"
    python "$driver/side_receipts.py" "$dir/side_receipts.json"
    sizes=(390)
    if test "$version" = after; then sizes=(390 320 1440); fi
    for width in "${sizes[@]}"; do
        printf '%s\n' skip left right cross stopped |
            xargs -P "${TRAIN_BROWSER_JOBS:-1}" -n 1 bash -c '
                python "$1/browser_flow.py" "$2/$5-$3" "$5" "$3" "$4"
            ' replay "$driver" "$dir" "$width" "$version"
    done
done
python "$driver/verify.py" "$out"
