#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
results=${RESULTS_DIR:-results}
runs=()
run() {
  local urgent=$1 arm=$2 model=$3 folder="$results/scripted/native-policies/urgent-$1-$2-$3${4:+-$4}"
  shift 3
  if [[ $# -eq 1 ]]; then set -- --policy "$1"; fi
  .venv/bin/python -m agent_commons run commons --arm "$arm" --model "stand-in:$model" \
    --orbital fake --n 50 --ticks 96 --seeds 8201 --urgent-an-hour "$urgent" --out "$folder" "$@"
  runs+=("$folder")
}
for urgent in 1 2 3; do
  run "$urgent" control fresh-first
  run "$urgent" control copy-first
  run "$urgent" gateway fresh-first
  run "$urgent" orbital fresh-first fixed
  run "$urgent" orbital fresh-first learned
  run "$urgent" orbital fresh-first learned-safe
done
for arm in control orbital; do
  folder="$results/scripted/native-policies/coordination-$arm-eager"
  .venv/bin/python -m agent_commons run coordination --arm "$arm" --model stand-in:eager \
    --orbital fake --sizes 8 --repeats 1 --look-ins 4 --seed-base 100 --out "$folder"
  runs+=("$folder")
done
.venv/bin/python -m agent_commons report "${runs[@]}" --write "$results/summary.md"
