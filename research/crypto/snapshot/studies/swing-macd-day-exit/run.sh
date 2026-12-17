#!/bin/bash
set -eu
base="$(cd "$(dirname "$0")" && pwd)"
root="$(dirname "$base")"
cd "${RESEARCH_ROOT:-/private/tmp/macd-spans-20261214.zRxTUU/transitions/pivots/capture/predictors/research}"
export PYTHONPATH="$base" VECLIB_MAXIMUM_THREADS=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
for dir in macd-five macd-hour-exit macd-frequency macd-minimum macd-hundredth macd-slices macd-protection reversal defaults exposure prints exercise bursts decision extremes reserve race ladder roundtrip taker footprint fill-risk eth quick scale approach magnitude recurrent policy rebalance confirmation crossings duration defer cash-cost retrace activity tail capacity days discovery cascades offsets matching ranks order cadence resting attribution denominations clock exits slices events
do
 PYTHONPATH="$PYTHONPATH:$root/swing-$dir"
done
export PYTHONPATH="$PYTHONPATH:$root/swing:."
(cd "$root/swing-defaults" && shasum -a 256 -c manifest.sha256 >/dev/null)
(cd "$root/swing-reversal" && shasum -a 256 -c manifest.sha256 >/dev/null)
(cd "$root/swing-macd-protection" && shasum -a 256 -c manifest.sha256 >/dev/null)
(cd "$root/swing-macd-slices" && shasum -a 256 -c manifest.sha256 >/dev/null)
(cd "$root/swing-macd-hundredth" && shasum -a 256 -c manifest.sha256 >/dev/null)
(cd "$root/swing-macd-minimum" && shasum -a 256 -c manifest.sha256 >/dev/null)
(cd "$root/swing-macd-frequency" && shasum -a 256 -c manifest.sha256 >/dev/null)
(cd "$root/swing-macd-hour-exit" && shasum -a 256 -c manifest.sha256 >/dev/null)
(cd "$root/swing-macd-five" && shasum -a 256 -c manifest.sha256 >/dev/null)
case "${1:-verify}" in
 reproduce)
  for file in run_day verify_day day_tables compare_exits view_day check_overview
  do
   python3 -Bu "$base/$file.py"
  done
  ;;
 verify)
  (cd "$base" && shasum -a 256 -c manifest.sha256 >/dev/null)
  for file in verify_day day_tables compare_exits check_overview
  do
   python3 -Bu "$base/$file.py" --check
  done
  ;;
 browser) python3 -Bu "$base/check_view.py"
  python3 -Bu "$base/verify_scroll.py"
  python3 -Bu "$base/verify_motion.py"
  python3 -Bu "$base/verify_trades.py" ;;
 *) exit 2 ;;
esac
