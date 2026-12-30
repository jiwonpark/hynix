"""Audit tests for the 5-year (2022-2026) 4h Quant Trader Yearly Replay Report."""

from __future__ import annotations

import base64
import gzip
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
STUDY_DIR = REPO_ROOT / "research" / "forecast-trader-yearly-replay"
if str(STUDY_DIR) not in sys.path:
    sys.path.insert(0, str(STUDY_DIR))


def test_yearly_replay_artifacts_and_embedded_js_valid():
    replay_html = STUDY_DIR / "replay.html"
    summary_csv = STUDY_DIR / "forecast_trader_yearly_summary.csv"
    root_link = REPO_ROOT / "forecast-trader-yearly-replay.html"
    if not replay_html.exists() or not summary_csv.exists():
        pytest.skip("Forecast trader yearly replay artifacts not yet generated")

    assert root_link.exists(), "Root forecast-trader-yearly-replay.html symlink/file must exist"

    df = pd.read_csv(summary_csv)
    assert len(df) == 13
    expected_rules = {
        "ridge_btc_1x_tp4_sl3",
        "ridge_btc_2x_tp4_sl3",
        "ridge_btc_3x_tp4_sl3",
        "ridge_btc_2x_tp6_sl3",
        "ridge_btc_1x_tp4",
        "ridge_btc_2x_tp4",
        "ridge_btc_2x_base",
        "ridge_eth_1x_tp4_sl3",
        "ridge_eth_2x_tp4_sl3",
        "ridge_eth_2x_tp3",
        "ridge_btceth_2x_tp4_sl3",
        "ridge_port5_2x_tp4_sl3",
        "btc_bh_1x",
    }
    assert set(df["rule"]) == expected_rules

    for col in ("c5_0bp", "c5_2bp", "c5_10bp", "wdd5", "cal5_0bp", "y22", "y23", "y24", "y25", "y26", "tr_mo", "hold_d", "liq", "loss_mo"):
        assert col in df.columns
        assert df[col].notna().all()

    html = replay_html.read_text(encoding="utf-8")
    for token in ("__B64__", "__SUM__", "__TOP_CHIP__", "__DEFAULT_STRAT__"):
        assert token not in html

    b64_m = re.search(r'const B64 = "([^"]+)";', html)
    sum_m = re.search(r"const SUM = (\[.+?\]);", html, re.S)
    assert b64_m is not None and sum_m is not None
    bundle = json.loads(gzip.decompress(base64.b64decode(b64_m.group(1))).decode("utf-8"))
    sum_json = json.loads(sum_m.group(1))
    assert len(sum_json) == 13

    for wk in ("y2022", "y2023", "y2024", "y2025", "y2026"):
        assert wk in bundle["recs"]
        assert wk in bundle["dates"]
        rec = bundle["recs"][wk]
        n_4h = len(rec["t"])
        assert n_4h >= 2100
        for coin in ("BTC", "ETH", "SOL", "XRP", "DOGE"):
            cp = rec["coins"][coin]
            assert len(cp["c"]) == n_4h
            assert len(cp["d_ma20"]) == n_4h

    row_by_rule = {r["rule"]: r for r in sum_json}
    for rule, st in bundle["strats"].items():
        row = row_by_rule[rule]
        for wk, yk in (("y2022", "y22"), ("y2023", "y23"), ("y2024", "y24"), ("y2025", "y25"), ("y2026", "y26")):
            eq = st["win"][wk]["eq"]
            assert eq[0] == 1000.0
            calc_net = (eq[-1] / eq[0] - 1.0) * 100.0
            assert abs(calc_net - row[yk]) < 0.15, f"{rule} {wk}: {calc_net} vs {row[yk]}"
            assert len(st["recs"][wk]["eq"]) == len(bundle["recs"][wk]["t"])

    script = html.rsplit("<script>", 1)[1].split("</script>", 1)[0]
    proc = subprocess.run(["node", "--check"], input=script, text=True, capture_output=True)
    assert proc.returncode == 0, proc.stderr


def test_build_replay_signal_and_trade_parity_with_causal_ridge():
    """Verify build_replay vectorized signals & trade timing match backend/causal_ridge.py."""
    from backend import causal_ridge
    import build_replay as br

    start_ms = 1704067200000  # 2024-01-01 00:00 UTC
    n4 = 420  # 70 days of 4h bars
    step_ms = 4 * 3600 * 1000
    o4_ms = np.array([start_ms + i * step_ms for i in range(n4)], dtype=np.int64)
    c4_ms = o4_ms + step_ms - 1

    closes = np.array([
        40000.0 + i * 22.0 + math.sin(i / 8.0) * 950.0 + math.cos(i / 3.0) * 280.0
        for i in range(n4)
    ], dtype=np.float64)
    opens = np.r_[closes[0], closes[:-1]]
    highs = np.maximum(opens, closes) * 1.015
    lows = np.minimum(opens, closes) * 0.985
    vols = np.full(n4, 500.0, dtype=np.float64)
    b4 = np.column_stack([o4_ms, c4_ms, opens, highs, lows, closes, vols])

    # Aggregate 6x 4h bars into 1d bars
    n_days = n4 // 6
    b1d_rows = []
    for d in range(n_days):
        sl = b4[d * 6 : (d + 1) * 6]
        b1d_rows.append([
            sl[0, 0], sl[-1, 1], sl[0, 2], sl[:, 3].max(), sl[:, 4].min(), sl[-1, 5], sl[:, 6].sum()
        ])
    b1d = np.array(b1d_rows, dtype=np.float64)

    cfg = {
        "symbol": "BTCUSDT",
        "interval": "4h",
        "confidence_pct": 45.0,
        "use_cost_adjusted_edge_gate": False,
        "cost_bps": 0.0,
        "train_window": 200,
        "min_train_samples": 120,
        "use_daily_trend_filter": True,
        "daily_ma_period": 20,
        "hold_same_direction": True,
        "use_stop_loss": True,
        "stop_loss_pct": 3.0,
        "use_take_profit": True,
        "take_profit_pct": 4.0,
    }
    sig = br.precompute_coin_signals(b4, b1d, settings_override=cfg, verify_parity=True)

    bars_list = [
        {
            "time": int(r[0] // 1000), "close_time": int(r[1] // 1000),
            "open": float(r[2]), "high": float(r[3]), "low": float(r[4]),
            "close": float(r[5]), "volume": float(r[6]), "completed": True,
        }
        for r in b4
    ]
    daily_list = [
        {
            "time": int(r[0] // 1000), "close_time": int(r[1] // 1000),
            "open": float(r[2]), "high": float(r[3]), "low": float(r[4]),
            "close": float(r[5]), "volume": float(r[6]), "completed": True,
        }
        for r in b1d
    ]
    eval_bars = 120
    live = causal_ridge.run_causal_replay(
        bars_list, daily_list, cfg,
        notional_usd=1000.0, leverage=1.0, max_eval_bars=eval_bars, initial_equity_usd=1000.0,
    )
    assert live["error"] is None

    def _tile(arr, dtype=np.float64):
        return np.column_stack([arr] * len(br.COINS)).astype(dtype)

    mkt = dict(
        o4_ms=o4_ms, c4_ms=c4_ms,
        o4=_tile(opens), h4=_tile(highs), l4=_tile(lows), c4=_tile(closes),
        raw_dir=_tile(sig["raw_dir"], np.int8),
        conf_pct=_tile(sig["conf_pct"]),
        d_trend=_tile(sig["d_trend"], np.int8),
        d_ma20=_tile(sig["d_ma20"]),
        fund4=np.zeros((n4, len(br.COINS)), dtype=np.float64),
    )
    start_idx = n4 - eval_bars
    sim = br.simulate_year(
        mkt,
        br.StrategySpec("test_btc_1x", "Test", ("BTC",), 1.0, conf_pct=45.0, use_stop_loss=True, sl_pct=3.0, use_take_profit=True, tp_pct=4.0),
        start_ms=int(o4_ms[start_idx]),
        end_ms=int(o4_ms[-1]) + 1,
        fee_bps=0.0,
        include_funding=False,
        collect_series=True,
    )
    # Exact match on trade count & entry/exit price moves
    closed_legs = [lg for lg in sim["rec"]["legs"]["BTC"] if lg[11] == 0]
    assert len(closed_legs) == len(live["trades"])
    for lg, tr in zip(closed_legs, live["trades"]):
        assert lg[0] == tr["side"]
        assert abs(lg[3] - tr["entry_price"]) < 1e-4
        assert abs(lg[4] - tr["exit_price"]) < 1e-4
