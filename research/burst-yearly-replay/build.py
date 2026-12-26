"""Extract the exact 2023/24 boundary from each frozen replay account."""
import hashlib
import json
import math
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPLIT = 365 * 288


def load_viewer(root):
    work = root / "swing-launch-concentration"
    os.environ.update(HYNIX=str(HERE.parents[1]), DRIFT_LIB=str(root / "swing-drift-insurance/drift.so"),
                      RANGE_LIB=str(root / "swing-range-check/range.so"),
                      OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", VECLIB_MAXIMUM_THREADS="1")
    sys.path.insert(0, str(work))
    import viewer142 as replay

    assert replay.catalog == json.loads((work / "combined.json").read_text())
    return replay


def clear_paths(engine):
    # Each study wraps its predecessor in an LRU. Keep forecasts, release full
    # account paths and position arrays before replaying the next strategy.
    while engine is not None:
        for name in ("account", "packed", "compute"):
            clear = getattr(getattr(engine, name, None), "cache_clear", None)
            if clear:
                clear()
        engine = getattr(engine, "prev", None)


def split_mark(replay, item, case):
    _, path, *_ = replay.account(item["id"], case, 0)
    equity = path[:, 18]
    assert len(equity) == 700 * 288 + 1 and equity[0] == 1000
    mark = float(equity[SPLIT])
    assert math.isfinite(mark) and mark > 0
    total = item["tests"][case]["net"][0]
    assert math.isclose((equity[-1] / 1000 - 1) * 100, total, abs_tol=1e-6)
    return mark


def build(root):
    replay = load_viewer(root)
    assert replay.view.windows == {"older": [27875520, 700], "middle": [28946185, 335],
                                   "recent": [29428585, 360]}
    assert replay.catalog["windows"] == ["older", "middle", "recent"]
    items = replay.catalog["items"]
    marks = {}
    for idx, item in enumerate(items):
        assert item["id"] == idx and item["rule"] not in marks
        marks[item["rule"]] = [split_mark(replay, item, c) for c in range(len(replay.cases))]
        clear_paths(replay)
        if idx % 16 == 0:
            print("Accounts checked through strategy", idx, flush=True)
    digest = hashlib.sha256((replay.here / "combined.json").read_bytes()).hexdigest()
    result = dict(catalog=digest, cases=replay.cases, marks=marks)
    (HERE / "marks.json").write_text(json.dumps(result, allow_nan=False, indent=2) + "\n")
    print("Wrote", len(marks), "sets of year-end marks")


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
