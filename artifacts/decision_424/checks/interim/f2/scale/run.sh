#!/usr/bin/env bash
set -euo pipefail
folder="$(cd "$(dirname "$0")" && pwd)"
if test -e "$folder/week-service.log"; then echo "Copy the scripts into an unused output directory" >&2; exit 1; fi
source_dir="${1:-$PWD/.local/repair9/scale}"
python="${PYTHON:-$PWD/.venv/bin/python}"
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools"
export PYTHONDONTWRITEBYTECODE=1
export TMPDIR="${TMPDIR:-$PWD/.local/repair418/scale-work}"
mkdir -p "$TMPDIR"
work="$(mktemp -d)"
printf 'Temporary work directory %s\n' "$work"
for period in week month; do
  if test "$period" = week; then
    script="$folder/week_scale.py"
  else
    script="$folder/monthly_reader_scale.py"
  fi
  "$python" "$script" --source "$source_dir" --out "$work/$period" 2>&1 | tee "$folder/$period-service.log"
  mkdir "$folder/$period-service"
  cp "$work/$period/"*.json "$folder/$period-service/"
done
for period in week month; do
  "$python" "$folder/ui-scale.py" "$work/$period" "$work/$period-ui" "$period" 2>&1 | tee "$folder/$period-ui.log"
  mkdir "$folder/$period-ui"
  cp "$work/$period-ui/"*.json "$folder/$period-ui/"
  cp "$work/$period-ui/"*.png "$folder/$period-ui/"
done
"$python" "$folder/verify.py" "$work" "$folder" 2>&1 | tee "$folder/verify.log"
