"""Compare terminal decisions with row 257's frozen hourly signals and 4.5x paper accounts."""
import os
import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent


def check(w):
    if w == "later":
        p, flow = latest()
        t = np.arange(len(p["close_s"])) * 12
        days = 18
    else:
        x, t, p, _ = m.setup(w)
        p["C1"] = x["price"][t]
        flow = x["flow"]
        days = m.sim.windows[w][1]
    sums = h.cs(flow.sum(2))
    p["turnover_1h"] = sums[t] - sums[(t - 12).clip(min=0)]
    d = h.decide(p, cfg, days)
    d["first"] = len(t) - 1 - 24 * days if w == "later" else 0
    if w != "later":
        with np.load(archive / "pack" / f"retrace_one-{w}-0.npz") as data:
            np.testing.assert_array_equal(d["extra"], data["extra"])
    with patch.object(h.gb, "chart_series", return_value={}), patch.object(h, "scanner", return_value={}):
        result = h.replay(p, d, cfg, days, 5)
    s = result["summary"]
    actual = [len(result["entry_signals"]), s["simulated_fills_count"],
              len(result["trades"]) + len(result["open_trades"]), len(result["trades"]),
              sum(tr["net_pnl_usd"] > 0 for tr in result["trades"]),
              s["net_return_pct"], s["max_drawdown_pct"]]
    print(w, actual, flush=True)
    np.testing.assert_allclose(actual, expected.loc[w, ["signals", "fills", "entries", "closed", "won", "net", "dd"]].astype(float),
                               atol=1e-6, rtol=0)


if __name__ == "__main__":
    archive = Path(os.environ["STUDIES"]) / "hold-frequency-20261228"
    os.chdir(archive)
    sys.path.insert(0, str(archive))
    from paper import h, latest, m

    cfg = h.config({"strategy_id": h.turns.ID})
    expected = pd.concat([pd.read_csv(HERE / f"paper-{k}.csv") for k in ("history", "later")])
    expected = expected[expected.rule == "retrace_one"].set_index("window")
    for window in ("later", "recent", "middle", "older"):
        check(window)
        m.sim.market.cache_clear()
