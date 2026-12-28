#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ ! -f entries.json ]]; then
    : "${STUDIES:?Set STUDIES to the local research archive directory}"
    cd "$STUDIES/hold-frequency-20261228"
fi
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
exec python3 -Bu viewer.py
