"""Audit tests for the 5-year (2022-2026) EMA Trend Yearly Replay Report."""

from __future__ import annotations

import base64
import gzip
import json
import re
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
STUDY_DIR = REPO_ROOT / "research" / "ema-trend-yearly-replay"
if str(STUDY_DIR) not in sys.path:
    sys.path.insert(0, str(STUDY_DIR))


def test_yearly_replay_artifacts_and_embedded_js_valid():
    replay_html = STUDY_DIR / "replay.html"
    summary_csv = STUDY_DIR / "ema_trend_yearly_summary.csv"
    if not replay_html.exists() or not summary_csv.exists():
        pytest.skip("Yearly replay artifacts not yet generated")

    df = pd.read_csv(summary_csv)
    assert len(df) == 12
    expected_rules = {
        "ema_btc_1x",
        "ema_btc_2x",
        "ema_btc_3x",
        "ema_btc_5x",
        "ema_btc_vt_2x",
        "ema_btc_vt_5x",
        "ema_port6_1x",
        "ema_port6_2x",
        "ema_port6_3x",
        "ema_port6_5x",
        "ema_port6_vt_3x",
        "btc_bh_1x",
    }
    assert set(df["rule"]) == expected_rules

    # Must always surface 5x stats and trade frequency columns
    for col in ("c5_0bp", "c5_5bp", "c5_10bp", "wdd5", "cal5_0bp", "y22", "y23", "y24", "y25", "y26", "tr_mo", "hold_d", "liq", "loss_mo"):
        assert col in df.columns
        assert df[col].notna().all()

    html = replay_html.read_text(encoding="utf-8")
    assert "__B64__" not in html and "__SUM__" not in html and "__TOP_CHIP__" not in html

    # Unpack embedded gzip+base64 payload and validate all 5 calendar years + strategy consistency
    b64_m = re.search(r'const B64 = "([^"]+)";', html)
    sum_m = re.search(r"const SUM = (\[.+?\]);", html, re.S)
    assert b64_m is not None and sum_m is not None
    bundle = json.loads(gzip.decompress(base64.b64decode(b64_m.group(1))).decode("utf-8"))
    sum_json = json.loads(sum_m.group(1))
    assert len(sum_json) == 12

    for wk in ("y2022", "y2023", "y2024", "y2025", "y2026"):
        assert wk in bundle["recs"]
        assert wk in bundle["dates"]
        rec = bundle["recs"][wk]
        n_bars = len(rec["t"])
        assert n_bars >= 2100
        for coin in ("BTC", "ETH", "SOL", "XRP", "BNB", "DOGE"):
            cp = rec["coins"][coin]
            assert len(cp["c"]) == n_bars
            assert len(cp["e50_4h"]) == n_bars
            assert len(cp["e200_4h"]) == n_bars

    # Verify annual equity matches summary table to within rounding precision (0.15pp)
    row_by_rule = {r["rule"]: r for r in sum_json}
    for rule, st in bundle["strats"].items():
        row = row_by_rule[rule]
        for wk, yk in (("y2022", "y22"), ("y2023", "y23"), ("y2024", "y24"), ("y2025", "y25"), ("y2026", "y26")):
            eq = st["win"][wk]["eq"]
            assert eq[0] == 1000.0
            calc_net = (eq[-1] / eq[0] - 1.0) * 100.0
            assert abs(calc_net - row[yk]) < 0.15, f"{rule} {wk}: {calc_net} vs {row[yk]}"
            assert len(st["recs"][wk]["eq"]) == len(bundle["recs"][wk]["t"])

    # Syntax-check the embedded JS via node --check
    script = html.rsplit("<script>", 1)[1].split("</script>", 1)[0]
    proc = subprocess.run(["node", "--check"], input=script, text=True, capture_output=True)
    assert proc.returncode == 0, proc.stderr


def test_build_replay_parity_with_ema_trend_engine():
    """Verify simulate_year (0bp, no funding) matches ema_trend_engine on synthetic trend data."""
    import numpy as np
    from backend.ema_trend_engine import EmaTrendConfig, evaluate_ema_trend_replay
    import build_replay as br

    # Construct 300 days of smooth uptrending synthetic 15m/1h/4h bars
    start_ms = 1704067200000  # 2024-01-01 00:00 UTC
    n15 = 96 * 120
    o15_ms = np.array([start_ms + i * 900_000 for i in range(n15)], dtype=np.int64)
    c15_ms = o15_ms + 900_000 - 1
    t = np.linspace(0, 12.0, n15)
    # Smooth trend + sinusoidal oscillation so MACD fires multiple entries cleanly
    c15 = 40000.0 * np.exp(0.015 * t) * (1.0 + 0.03 * np.sin(2.5 * t))
    o15 = np.r_[c15[0], c15[:-1]]
    h15 = np.maximum(o15, c15) * 1.002
    l15 = np.minimum(o15, c15) * 0.998

    # Build 1h and 4h aggregates
    def _agg(k: int):
        m = n15 // k
        oms = o15_ms[: m * k : k]
        cms = c15_ms[k - 1 : m * k : k]
        oo = o15[: m * k : k]
        hh = h15[: m * k].reshape(m, k).max(axis=1)
        ll = l15[: m * k].reshape(m, k).min(axis=1)
        cc = c15[k - 1 : m * k : k]
        return oms, cms, oo, hh, ll, cc

    o1_ms, c1_ms, o1, h1, l1, c1 = _agg(4)
    o4_ms, c4_ms, o4, h4, l4, c4 = _agg(16)

    def _to_dicts(oms, cms, oo, hh, ll, cc):
        return [
            {"open_ms": int(oms[i]), "close_ms": int(cms[i]), "o": float(oo[i]), "h": float(hh[i]), "l": float(ll[i]), "c": float(cc[i]), "v": 100.0}
            for i in range(len(oms))
        ]

    # Run live engine over last 30d
    live = evaluate_ema_trend_replay(
        _to_dicts(o4_ms, c4_ms, o4, h4, l4, c4),
        _to_dicts(o1_ms, c1_ms, o1, h1, l1, c1),
        _to_dicts(o15_ms, c15_ms, o15, h15, l15, c15),
        EmaTrendConfig(symbol="BTC", lookback_days=30, capital_usd=1000.0, leverage=2.0, fee_bps_per_side=0.0),
        now_ms=int(c15_ms[-1]) + 1000,
    )
    assert live["ok"] is True

    # Build matching synthetic mkt dict for build_replay.simulate_year
    from backend.ema_trend_engine import BUY_STATES, SELL_STATES, compute_adx, compute_ema, compute_macd_states, compute_realized_vol_4h

    e50 = np.array(compute_ema(c4.tolist(), 50))
    e200 = np.array(compute_ema(c4.tolist(), 200))
    reg4 = np.where(e50 > e200, 1, -1).astype(np.int8)
    adx4 = np.array(compute_adx(_to_dicts(o4_ms, c4_ms, o4, h4, l4, c4), 14))
    vol4 = np.array([np.nan if v is None else float(v) for v in compute_realized_vol_4h(c4.tolist())])
    d4 = np.array([1 if s in BUY_STATES else (-1 if s in SELL_STATES else 0) for s in compute_macd_states(c4.tolist())], dtype=np.int8)
    d1 = np.array([1 if s in BUY_STATES else (-1 if s in SELL_STATES else 0) for s in compute_macd_states(c1.tolist())], dtype=np.int8)
    d15 = np.array([1 if s in BUY_STATES else (-1 if s in SELL_STATES else 0) for s in compute_macd_states(c15.tolist())], dtype=np.int8)

    ix4 = br._align_causal_idx(c15_ms, c4_ms)
    ix1 = br._align_causal_idx(c15_ms, c1_ms)
    valid = (ix4 >= 0) & (ix1 >= 0)
    a_reg = np.where(valid, reg4[np.maximum(ix4, 0)], 0).astype(np.int8)
    a_adx = np.where(valid, adx4[np.maximum(ix4, 0)], 0.0)
    a_vol = np.where(valid, vol4[np.maximum(ix4, 0)], np.nan)
    a_d4 = np.where(valid, d4[np.maximum(ix4, 0)], 0).astype(np.int8)
    a_d1 = np.where(valid, d1[np.maximum(ix1, 0)], 0).astype(np.int8)
    raw_sig = np.where((a_d4 == 1) & (a_d1 == 1) & (d15 == 1), 1, np.where((a_d4 == -1) & (a_d1 == -1) & (d15 == -1), -1, 0)).astype(np.int8)

    def _tile(arr):
        return np.column_stack([arr] * 6)

    mkt = dict(
        o15_ms=o15_ms, c15_ms=c15_ms, o1_ms=o1_ms,
        o15=_tile(o15), h15=_tile(h15), l15=_tile(l15), c15=_tile(c15),
        o1=_tile(o1), h1=_tile(h1), l1=_tile(l1), c1=_tile(c1),
        reg=_tile(a_reg), adx=_tile(a_adx), vol=_tile(a_vol), raw_sig=_tile(raw_sig),
        fund15=np.zeros((n15, 6), dtype=np.float64),
    )
    win_start = int(c15_ms[-1]) - 30 * 86_400_000
    sim = br.simulate_year(
        mkt,
        br.StrategySpec("test_btc_2x", "Test", ("BTC",), 2.0),
        start_ms=win_start,
        end_ms=int(o15_ms[-1]) + 1,
        fee_bps=0.0,
        include_funding=False,
        collect_hourly=False,
    )
    assert sim["entries"] == live["summary"]["total_entries"]
    assert abs(sim["net_pct"] - live["summary"]["total_return_pct"]) < 0.05
