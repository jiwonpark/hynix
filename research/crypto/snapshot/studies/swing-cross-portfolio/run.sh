#!/bin/bash
set -eu
base="$(cd "$(dirname "$0")" && pwd)"
root="$(dirname "$base")"
cd "${RESEARCH_ROOT:-/private/tmp/macd-spans-20261214.zRxTUU/transitions/pivots/capture/predictors/research}"
export PYTHONPATH="$base" VECLIB_MAXIMUM_THREADS=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
for dir in joint-scenarios balanced-execution signal-capacity trim-floor persistence barrier-time side-prints inventory-cost market-curvature step-orders volume-balance alignment-effect spot-leads activity-exit broad-transfer turnover-transfer cash-direction peer-disagreement pressure-return thresholds phases reversal defaults exposure prints exercise bursts decision extremes reserve race ladder roundtrip taker footprint fill-risk eth quick scale approach magnitude recurrent policy rebalance confirmation crossings duration defer cash-cost retrace activity tail capacity days discovery cascades offsets matching ranks order cadence resting attribution denominations clock exits slices events
do
 PYTHONPATH="$PYTHONPATH:$root/swing-$dir"
done
export PYTHONPATH="$PYTHONPATH:$root/swing:."
for dir in joint-scenarios balanced-execution signal-capacity defaults reversal phases thresholds pressure-return peer-disagreement cash-direction turnover-transfer broad-transfer activity-exit spot-leads alignment-effect volume-balance step-orders market-curvature inventory-cost side-prints barrier-time persistence trim-floor macd-frequency macd-five
do
 (cd "$root/swing-$dir" && shasum -a 256 -c manifest.sha256 >/dev/null)
done
(cd "$root/swing-macd-minimum" && grep '  filters.json$' manifest.sha256 | shasum -a 256 -c -)
(cd "$root/swing-macd-frequency" && grep -E '  marks[01].npz$' manifest.sha256 | shasum -a 256 -c -)
shasum -a 256 -c "$root/swing-side-prints/trades.sha256"
export A6="$root/swing-signal-capacity" U6="$root/swing-balanced-execution" Y6="$root/swing-joint-scenarios" Z6="$base"
(cd "$base" && shasum -a 256 -c manifest.sha256 >/dev/null)
(cd "$root/swing-ma-crosses" && grep '  entry_signals.csv.gz$' manifest.sha256 | shasum -a 256 -c -)
(cd "$root/swing-macd-slices" && grep '  sources.csv$' manifest.sha256 | shasum -a 256 -c -)
case "${1:-verify}" in
 verify) python3 -Bu "$base/check_cross.py" ;;
 reproduce)
   python3 -Bu "$base/span_votes.py" --check
   python3 -Bu "$base/replay_cross.py" --check
   python3 -Bu "$base/episode.py" --check
   python3 -Bu "$base/replay_cross.py" --bounds --check
   python3 -Bu "$base/check_cross.py" ;;
 *) exit 2 ;;
esac
