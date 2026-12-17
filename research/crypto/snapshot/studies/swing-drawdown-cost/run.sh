#!/bin/bash
set -eu
base="$(cd "$(dirname "$0")" && pwd)"
root="$(dirname "$base")"
export PYTHONPATH="$base:$root/swing-side-prints:$root/swing-inventory-cost:$root/swing-volume-balance"
case "${1:-verify}" in
 verify) python3 -Bu "$base/checks.py" ;;
 reproduce)
   cd "${RESEARCH_ROOT:-.}"
   python3 -Bu "$base/dip.py" --check
   python3 -Bu "$base/checks.py" ;;
 *) exit 2 ;;
esac
