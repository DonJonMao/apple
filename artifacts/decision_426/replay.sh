#!/usr/bin/env bash
# KIT is the unpacked 4.25 review kit. Run inside a disposable 4.26 checkout.
set -euo pipefail
umask 077
base=$(realpath "$1")
kit=$(realpath "$2")
out=$(realpath -m "$3")
new=$(cd "$(dirname "$0")/../.." && pwd)
a="$new/artifacts/decision_426"
test -x "$CHROME"
test ! -e "$out"
test "$(git -C "$base" rev-parse HEAD)" = c4c7bd432bb116e2176d8a3379d300439ee59a94
mkdir -p "$out/new" "$out/tmp" "$out/home"
export HOME="$out/home" TMPDIR="$out/tmp" PYTHONDONTWRITEBYTECODE=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
for name in $(compgen -A variable HEALTHZIP_ || true); do unset "$name"; done
unset OPENAI_API_KEY ANTHROPIC_API_KEY PYTHONOPTIMIZE
(cd "$kit" && sha256sum -c SHA256SUMS > "$out/manifest.txt" && python confirm_425.py)
# Each job has its own checkout selection, output, browser profile and SQLite fixtures.
# The original all-mode run stays intact. Collect every exit status before comparing.
run_review_job() (
  local suite="$1" project="$2"
  mkdir "$out/home/$suite" "$out/tmp/$suite"
  export HOME="$out/home/$suite" TMPDIR="$out/tmp/$suite"
  cd "$project"
  export ROOT="$PWD" PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
  case "$suite" in
    old)
      bash "$kit/replay.sh" all > "$out/old.log"
      python "$kit/confirm_425.py" "$(awk 'NR==1{print $2}' "$out/old.log")" | tee "$out/reproduced.txt"
      ;;
    finish)
      bash "$a/offline/replay.sh" "$base" "$new" "$out/finish" > "$out/finish.log"
      tail -n 3 "$out/finish.log"
      ;;
    *)
      bash "$kit/replay.sh" "$suite" > "$out/$suite.log"
      ln -s "$(awk 'NR==1{print $2}' "$out/$suite.log")/$suite" "$out/new/$suite"
      ;;
  esac
  echo "Completed $suite"
)
jobs=()
for suite in old finish train apple period read; do
  project="$new"
  if test "$suite" = old; then project="$base"; fi
  run_review_job "$suite" "$project" &
  jobs+=("$!")
done
failed=0
for pid in "${jobs[@]}"; do
  wait "$pid" || failed=1
done
test "$failed" = 0
before=$(awk 'NR==1{print $2}' "$out/old.log")
python "$a/check_replay.py" "$before" "$out/new" "$out/checked"
python "$a/apple/compare.py" "$before" "$out/new" > "$out/apple-comparison.json"
