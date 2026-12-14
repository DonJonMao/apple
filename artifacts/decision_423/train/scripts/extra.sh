#!/bin/bash
set -euo pipefail
scripts=$(cd "$(dirname "$0")" && pwd)
out=$1
base=$2
mkdir -p "$out"/double
python -B "$scripts/compat.py" "$base" "$ROOT" "$out/compat" > "$out/compat.json"
python -B "$scripts/race.py" > "$out/race.json"
cp "$scripts"/options/*.py "$out/double/"
cd "$out/double"
python -B options.py > options.log
python -B double.py > double.log
