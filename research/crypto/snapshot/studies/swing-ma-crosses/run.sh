#!/bin/bash
set -eu
cd "$(dirname "$0")"
study="$PWD"
root="$(dirname "$study")"
case "${1:-verify}" in
 verify) shasum -a 256 -c manifest.sha256 ;;
 check) python3 -Bu check.py
        python3 -B render.py ;;
 browser) python3 -Bu check.py
          python3 -B render.py
          python3 -Bu verify.py ;;
 sources|stress|recheck)
    base="$root/swing-macd-day-exit"
    cd "${RESEARCH_ROOT:-/private/tmp/macd-spans-20261214.zRxTUU/transitions/pivots/capture/predictors/research}"
export PYTHONPATH="$base" VECLIB_MAXIMUM_THREADS=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
for dir in macd-five macd-hour-exit macd-frequency macd-minimum macd-hundredth macd-slices macd-protection reversal defaults exposure prints exercise bursts decision extremes reserve race ladder roundtrip taker footprint fill-risk eth quick scale approach magnitude recurrent policy rebalance confirmation crossings duration defer cash-cost retrace activity tail capacity days discovery cascades offsets matching ranks order cadence resting attribution denominations clock exits slices events
do
 PYTHONPATH="$PYTHONPATH:$root/swing-$dir"
done
export PYTHONPATH="$PYTHONPATH:$root/swing:."

    case "$1" in
       sources) python3 -Bu "$study/inputs.py" --check ;;
       stress) python3 -Bu "$study/robustness.py" ;;
       recheck) python3 -Bu "$study/robustness.py" --check ;;
    esac ;;
 *) echo "Use verify, check, browser or sources" >&2; exit 2 ;;
esac
