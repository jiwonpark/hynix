"""Unit tests for backend/ema_trend_engine.py (Aggressive Baseline defaults & AGENTS.md invariants)."""

from __future__ import annotations

import math
from typing import Dict, List

from backend.ema_trend_engine import (
    BUY_STATES,
    SELL_STATES,
    EmaTrendConfig,
    align_higher_tf,
    compute_ema,
    compute_macd_states,
    evaluate_ema_trend_replay,
    split_completed_and_forming,
)


def _synth_bars(
    start_ms: int,
    step_ms: int,
    closes: List[float],
    wick_pct: float = 0.003,
) -> List[Dict[str, float]]:
    bars: List[Dict[str, float]] = []
    for idx, c in enumerate(closes):
        o = closes[idx - 1] if idx > 0 else c
        hi = max(o, c) * (1.0 + wick_pct)
        lo = min(o, c) * (1.0 - wick_pct)
        open_ms = start_ms + idx * step_ms
        bars.append({
            "open_ms": open_ms,
            "close_ms": open_ms + step_ms - 1,
            "o": o,
            "h": hi,
            "l": lo,
            "c": c,
            "v": 100.0,
        })
    return bars


def _build_multi_tf_dataset(num_4h: int = 320, trend: str = "up") -> tuple:
    """Synthesize aligned 4h, 1h, and 15m bars with clear oscillatory swings inside a macro trend."""
    step_15m = 15 * 60 * 1000
    step_1h = 60 * 60 * 1000
    step_4h = 4 * 60 * 60 * 1000
    n_15m = num_4h * 16
    start_ms = 1_700_000_000_000

    closes_15m: List[float] = []
    px = 50000.0
    for i in range(n_15m):
        # Slow macro trend + cyclical pullbacks so 4H/1H/15m MACD enter BUY/SELL states repeatedly
        drift = 0.00018 if trend == "up" else -0.00018
        wave_macro = 0.025 * math.sin(i / 280.0)
        wave_mid = 0.012 * math.sin(i / 48.0)
        wave_fast = 0.005 * math.sin(i / 9.0)
        px = 50000.0 * math.exp(drift * i + wave_macro + wave_mid + wave_fast)
        closes_15m.append(px)

    b15 = _synth_bars(start_ms, step_15m, closes_15m, wick_pct=0.004)

    def aggregate(bars_15m: List[Dict[str, float]], factor: int, step_ms: int) -> List[Dict[str, float]]:
        out: List[Dict[str, float]] = []
        for idx in range(0, len(bars_15m) - factor + 1, factor):
            chunk = bars_15m[idx : idx + factor]
            out.append({
                "open_ms": chunk[0]["open_ms"],
                "close_ms": chunk[0]["open_ms"] + step_ms - 1,
                "o": chunk[0]["o"],
                "h": max(x["h"] for x in chunk),
                "l": min(x["l"] for x in chunk),
                "c": chunk[-1]["c"],
                "v": sum(x["v"] for x in chunk),
            })
        return out

    b1 = aggregate(b15, 4, step_1h)
    b4 = aggregate(b15, 16, step_4h)
    now_ms = int(b15[-1]["close_ms"]) + 1000
    return b4, b1, b15, now_ms


def test_aggressive_baseline_defaults():
    cfg = EmaTrendConfig().normalized()
    assert cfg.symbol == "BTC"
    assert cfg.fee_bps_per_side == 0.0
    assert cfg.use_ema_gate is True
    assert cfg.ema_fast == 50
    assert cfg.ema_slow == 200
    assert cfg.use_hard_sl is True
    assert cfg.sl_pct == 6.0
    # Optional dampeners MUST default to OFF (aggressive baseline)
    assert cfg.use_vol_target is False
    assert cfg.use_breakeven is False
    assert cfg.use_cooldown is False
    assert cfg.use_adx_filter is False
    assert cfg.use_ema_sep is False


def test_forming_candle_strictly_excluded():
    b4, b1, b15, now_ms = _build_multi_tf_dataset(num_4h=120)
    # Add an extreme forming candle in the future
    future_bar = {
        "open_ms": int(b15[-1]["open_ms"]) + 15 * 60 * 1000,
        "close_ms": now_ms + 600_000,
        "o": b15[-1]["c"],
        "h": b15[-1]["c"] * 2.0,
        "l": b15[-1]["c"] * 0.5,
        "c": b15[-1]["c"] * 1.9,
        "v": 999.0,
    }
    comp, forming = split_completed_and_forming(b15 + [future_bar], now_ms)
    assert len(comp) == len(b15)
    assert forming is not None and forming["close_ms"] == future_bar["close_ms"]

    res = evaluate_ema_trend_replay(b4, b1, b15 + [future_bar], EmaTrendConfig(lookback_days=14), now_ms=now_ms)
    assert res["ok"] is True
    assert res["latest_completed_15m_ms"] == b15[-1]["close_ms"]
    assert res["latest_forming_price"] == round(future_bar["c"], 6)
    assert res["latest_completed_price"] == round(b15[-1]["c"], 6)


def test_position_independent_entry_signals_while_position_open():
    """MANDATORY AGENTS.md invariant: a second qualifying candle while a simulated position
    is ALREADY open must STILL be returned in `entry_signals`."""
    b4, b1, b15, now_ms = _build_multi_tf_dataset(num_4h=260, trend="up")
    cfg = EmaTrendConfig(
        symbol="BTC",
        lookback_days=30,
        use_ema_gate=True,
        use_hard_sl=False,  # Keep simulated position open for entire uptrend!
        use_breakeven=False,
        use_cooldown=False,
        use_vol_target=False,
    )
    res = evaluate_ema_trend_replay(b4, b1, b15, cfg, now_ms=now_ms)
    assert res["ok"] is True
    assert res["paper_only"] is True
    assert res["read_only"] is True
    # Must fire multiple entry signals while only 1 simulated position opens (since no SL & uptrend stays LONG-ONLY)
    assert res["summary"]["entry_signal_count"] > 1
    assert res["summary"]["has_open_position"] is True
    assert res["summary"]["entry_signal_count"] > res["summary"]["simulated_trade_count"] + 1


def test_toggles_change_conditions_and_replay():
    b4, b1, b15, now_ms = _build_multi_tf_dataset(num_4h=260, trend="up")

    agg = evaluate_ema_trend_replay(b4, b1, b15, EmaTrendConfig(lookback_days=30), now_ms=now_ms)
    assert agg["ok"] is True
    assert agg["live_signal"]["recommended_size_pct"] == 100.0
    cond_by_key = {c["key"]: c for c in agg["conditions"]}
    assert cond_by_key["vol_target"]["status"] == "OFF"
    assert cond_by_key["breakeven"]["status"] == "OFF"
    assert cond_by_key["cooldown"]["status"] == "OFF"
    assert cond_by_key["adx_filter"]["status"] == "OFF"

    # Turn Vol-Target ON with tight 10% target -> recommended size shrinks below 100%
    vt = evaluate_ema_trend_replay(
        b4, b1, b15,
        EmaTrendConfig(lookback_days=30, use_vol_target=True, vol_target_pct=10.0, use_adx_filter=True, min_adx=55.0),
        now_ms=now_ms,
    )
    vt_cond = {c["key"]: c for c in vt["conditions"]}
    assert vt_cond["vol_target"]["status"] == "PASS"
    assert vt["live_signal"]["recommended_size_pct"] < 100.0
    assert vt_cond["adx_filter"]["status"] in ("PASS", "WAITING")
    assert vt["summary"]["entry_signal_count"] <= agg["summary"]["entry_signal_count"]

    # Disable EMA gate -> no counter-trend signals blocked
    no_gate = evaluate_ema_trend_replay(
        b4, b1, b15,
        EmaTrendConfig(lookback_days=30, use_ema_gate=False),
        now_ms=now_ms,
    )
    assert no_gate["summary"]["blocked_counter_trend_count"] == 0
    assert {c["key"]: c for c in no_gate["conditions"]}["ema_gate"]["status"] == "OFF"


def test_alt_leverage_safeguard_warning_and_chart_sync():
    b4, b1, b15, now_ms = _build_multi_tf_dataset(num_4h=200, trend="up")

    btc_2x = evaluate_ema_trend_replay(b4, b1, b15, EmaTrendConfig(symbol="BTC", leverage=2.0), now_ms=now_ms)
    sol_2x = evaluate_ema_trend_replay(b4, b1, b15, EmaTrendConfig(symbol="SOL", leverage=2.0), now_ms=now_ms)

    btc_sf = {s["key"]: s for s in btc_2x["safeguards"]}
    sol_sf = {s["key"]: s for s in sol_2x["safeguards"]}
    assert btc_sf["ALT_LEVERAGE_RISK"]["status"] == "PASS"
    assert sol_sf["ALT_LEVERAGE_RISK"]["status"] == "WARN"

    # Chart timestamps must be strictly increasing
    times_4h = [row["time"] for row in btc_2x["chart_4h"]]
    assert len(times_4h) > 10
    assert times_4h == sorted(set(times_4h))


def test_causal_higher_tf_alignment_zero_lookahead():
    b15 = [
        {"open_ms": 0, "close_ms": 899},
        {"open_ms": 900, "close_ms": 1799},
        {"open_ms": 1800, "close_ms": 2699},
        {"open_ms": 2700, "close_ms": 3599},
    ]
    b1h = [
        {"open_ms": 0, "close_ms": 3599},
    ]
    aligned = align_higher_tf(b15, b1h, ["S2"])
    # Bar 0..2 cannot see the 1H close at 3599 yet; only bar 3 (close_ms=3599) sees it!
    assert aligned == [None, None, None, "S2"]
    assert len(compute_macd_states([100.0 + i for i in range(40)])) == 40
    assert len(compute_ema([10.0, 20.0, 30.0], 2)) == 3
    assert "S2" in BUY_STATES and "S5" in SELL_STATES


def test_trade_frequency_and_5x_leverage_comparison_always_present():
    b4, b1, b15, now_ms = _build_multi_tf_dataset(num_4h=260, trend="up")
    res = evaluate_ema_trend_replay(b4, b1, b15, EmaTrendConfig(symbol="BTC", lookback_days=30, leverage=5.0), now_ms=now_ms)
    assert res["ok"] is True
    assert res["config"]["leverage"] == 5.0
    s = res["summary"]
    assert "trades_per_month" in s and s["trades_per_month"] > 0
    assert "avg_hold_days" in s and s["avg_hold_days"] >= 0
    assert "liquidation_count" in s

    cmp_rows = res["leverage_comparison"]
    assert [r["leverage"] for r in cmp_rows] == [1.0, 2.0, 3.0, 5.0]
    row_5x = next(r for r in cmp_rows if r["leverage"] == 5.0)
    assert row_5x["is_active"] is True
    assert "trades_per_month" in row_5x and "liquidation_count" in row_5x
    sf = {item["key"]: item for item in res["safeguards"]}
    assert sf["HIGH_LEVERAGE_SL_DRAG"]["status"] == "WARN"


def test_5x_intrabar_liquidation_when_stop_disabled():
    b4, b1, b15, now_ms = _build_multi_tf_dataset(num_4h=260, trend="up")
    base = evaluate_ema_trend_replay(
        b4, b1, b15,
        EmaTrendConfig(symbol="BTC", lookback_days=30, leverage=5.0, use_hard_sl=False),
        now_ms=now_ms,
    )
    assert base["open_position"] is not None
    entry_px = base["open_position"]["entry_price"]
    # Inject a -25% wick below entry_price on a late 15m bar while LONG is open (liquidation at 18% for 5x)
    b15_crash = [dict(x) for x in b15]
    b15_crash[-5]["l"] = entry_px * 0.75
    res = evaluate_ema_trend_replay(
        b4, b1, b15_crash,
        EmaTrendConfig(symbol="BTC", lookback_days=30, leverage=5.0, use_hard_sl=False),
        now_ms=now_ms,
    )
    assert res["summary"]["liquidation_count"] >= 1
    assert any(t["exit_reason"] == "LIQUIDATION" for t in res["trades"])
    assert res["summary"]["final_equity_usd"] == 0.0
