#!/bin/bash
set -eu
base="$(cd "$(dirname "$0")" && pwd)"
export STUDY_ROOT="${STUDY_ROOT:-/Users/jiwon/.codex/visualizations/2026/09/12/01a09336-83b7-71c3-9d86-4ee240caeb60}"
cd "${RESEARCH_ROOT:-/private/tmp/macd-spans-20261214.zRxTUU/transitions/pivots/capture/predictors/research}"
export PYTHONPATH="$base" VECLIB_MAXIMUM_THREADS=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
for dir in joint-scenarios balanced-execution signal-capacity trim-floor persistence barrier-time side-prints inventory-cost market-curvature step-orders volume-balance alignment-effect spot-leads activity-exit broad-transfer turnover-transfer cash-direction peer-disagreement pressure-return thresholds phases reversal defaults exposure prints exercise bursts decision extremes reserve race ladder roundtrip taker footprint fill-risk eth quick scale approach magnitude recurrent policy rebalance confirmation crossings duration defer cash-cost retrace activity tail capacity days discovery cascades offsets matching ranks order cadence resting attribution denominations clock exits slices events
do
  PYTHONPATH="$PYTHONPATH:$STUDY_ROOT/swing-$dir"
done
export PYTHONPATH="$PYTHONPATH:$STUDY_ROOT/swing:."
export A6="$STUDY_ROOT/swing-signal-capacity" U6="$STUDY_ROOT/swing-balanced-execution" Y6="$STUDY_ROOT/swing-joint-scenarios" Z6="$base"

clang++ -O3 -std=c++17 -shared -fPIC "$base/dh_macd.cpp" -o "$base/dh_macd.so"
python3 -Bu "$base/mdh_eth.py"
python3 -Bu "$base/mdh_portfolio.py"
