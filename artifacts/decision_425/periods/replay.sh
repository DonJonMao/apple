#!/usr/bin/env bash
# Inputs are three independent source roots, a new destination, and CHROME.
set -euo pipefail
base="$(realpath "$1")"
candidate="$(realpath "$2")"
final="$(realpath "$3")"
out="$(realpath -m "$4")"
driver="$(cd "$(dirname "$0")" && pwd)"
test ! -e "$out"
mkdir -p "$out"/{tmp,shots}
export TMPDIR="$out/tmp" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
unset OPENAI_API_KEY ANTHROPIC_API_KEY
for key in $(compgen -A variable HEALTHZIP_ || true); do unset "$key"; done
test -x "$CHROME"
select_source(){
    cd "$1"
    export PYTHONPATH="$1/src:$1:$1/tools:$1/tests/training"
}
browse_cases(){
    python "$driver/inspect_browser.py" "$out/${1}1" "$out/shots/$2" "${@:3}"
}
for ref in base candidate release; do
    case "$ref" in
        base) select_source "$base";;
        candidate) select_source "$candidate";;
        release) select_source "$final";;
    esac
    python "$driver/build.py" "$out/${ref}1"
    browse_cases "$ref" "$ref-zh" tie:390:month tie:390:week tieload:390:month later:390:month \
        confirm:390:month missing:390:month order:390:month forward:390:month again:390:month morning:390:week \
        dense:390:month incline:390:month short:390:month solo:390:month dense:320:month dense:1440:month \
        many:390:month longtie:390:month longtie:390:month:fallback steady:390:month barrier:390:week barrier:390:month
    if [[ $ref != base ]]; then
        browse_cases "$ref" "$ref-zh" sleeptie:390:month other:390:month later2:390:month three:390:month \
            reverse:390:month offset:390:week recover:390:month duplicate:390:month evening:390:week \
            order:390:week confirm:390:week missing:390:week two:390:month only:390:month
    fi
done
browse_cases release release-zh tie:390:week:menu later:390:week dense:390:month:menu moved:390:month split:390:month effort:390:month
for ref in base candidate; do
    browse_cases "$ref" "renew-$ref" tie:390:month tie:390:week dense:390:month
done
python "$driver/collect.py" "$out" "$out/evidence"
python "$driver/verify.py" "$out/evidence"
