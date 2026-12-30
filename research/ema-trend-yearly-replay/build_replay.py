"""Build 5-Year (2022-2026) Interactive Yearly Replay Report for EMA Trend.

Exact parity with `backend/ema_trend_engine.py`:
  - Causal 4H EMA(50/200) macro gate + 4H/1H/15m MACD(12,26,9) 8-State consensus
  - -6.0% intrabar hard stop-loss + intrabar liquidation (~90% / leverage)
  - Optional Vol-Target Smooth profile (35% vol-target + BE ratchet + 48h cooldown + ADX 22)
  - Real Binance Futures 8h historical funding + 0bp (Lighter) / 5bp / 10bp fee stress
  - 5 full calendar years (2022..2026, 1,824 tested days) with 92d pre-2022 true warmup
  - Interactive single-file HTML report modeled on `swing-final-suite` & `burst-yearly-replay`
"""

from __future__ import annotations

import base64
import gzip
import json
import math
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.ema_trend_engine import (
    BUY_STATES,
    SELL_STATES,
    VOL_LOOKBACK_4H_BARS,
    compute_adx,
    compute_ema,
    compute_macd_states,
    compute_realized_vol_4h,
)

CACHE_DIR = HERE / "cache"
COINS: Tuple[str, ...] = ("BTC", "ETH", "SOL", "XRP", "BNB", "DOGE")
SCALES: Dict[str, int] = {
    "BTC": 10,
    "ETH": 100,
    "SOL": 100,
    "XRP": 10000,
    "BNB": 100,
    "DOGE": 100000,
}
KST = timezone(timedelta(hours=9))

YEARS: Tuple[Tuple[str, str, int, int], ...] = (
    (
        "y2022",
        "2022",
        int(datetime(2022, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000),
        int(datetime(2023, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000),
    ),
    (
        "y2023",
        "2023",
        int(datetime(2023, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000),
        int(datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000),
    ),
    (
        "y2024",
        "2024",
        int(datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000),
        int(datetime(2025, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000),
    ),
    (
        "y2025",
        "2025",
        int(datetime(2025, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000),
        int(datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000),
    ),
    (
        "y2026",
        "2026",
        int(datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000),
        int(datetime(2026, 12, 30, 0, 0, tzinfo=timezone.utc).timestamp() * 1000),
    ),
)


@dataclass(frozen=True)
class StrategySpec:
    rule: str
    title: str
    coins: Tuple[str, ...]
    leverage: float
    use_ema_gate: bool = True
    use_hard_sl: bool = True
    sl_pct: float = 6.0
    use_vol_target: bool = False
    vol_target_pct: float = 35.0
    use_breakeven: bool = False
    be_trigger_pct: float = 8.0
    be_lock_pct: float = 0.3
    use_cooldown: bool = False
    cooldown_hours: float = 48.0
    use_adx_filter: bool = False
    min_adx: float = 22.0
    buy_and_hold: bool = False


STRATEGIES: Tuple[StrategySpec, ...] = (
    StrategySpec("ema_btc_1x", "BTC Aggressive 1× (Default)", ("BTC",), 1.0),
    StrategySpec("ema_btc_2x", "BTC Aggressive 2×", ("BTC",), 2.0),
    StrategySpec("ema_btc_3x", "BTC Aggressive 3×", ("BTC",), 3.0),
    StrategySpec("ema_btc_5x", "BTC Aggressive 5× (High Lev)", ("BTC",), 5.0),
    StrategySpec(
        "ema_btc_vt_2x",
        "BTC Vol-Target Smooth 2×",
        ("BTC",),
        2.0,
        use_vol_target=True,
        use_breakeven=True,
        use_cooldown=True,
        use_adx_filter=True,
    ),
    StrategySpec(
        "ema_btc_vt_5x",
        "BTC Vol-Target Smooth 5×",
        ("BTC",),
        5.0,
        use_vol_target=True,
        use_breakeven=True,
        use_cooldown=True,
        use_adx_filter=True,
    ),
    StrategySpec("ema_port6_1x", "6-Coin Portfolio 1× (Equal 1/6)", COINS, 1.0),
    StrategySpec("ema_port6_2x", "6-Coin Portfolio 2× (Equal 1/6)", COINS, 2.0),
    StrategySpec("ema_port6_3x", "6-Coin Portfolio 3× (Equal 1/6)", COINS, 3.0),
    StrategySpec("ema_port6_5x", "6-Coin Portfolio 5× (High Lev)", COINS, 5.0),
    StrategySpec(
        "ema_port6_vt_3x",
        "6-Coin Vol-Target Smooth 3×",
        COINS,
        3.0,
        use_vol_target=True,
        use_breakeven=True,
        use_cooldown=True,
        use_adx_filter=True,
    ),
    StrategySpec("btc_bh_1x", "Benchmark · BTC Buy & Hold 1×", ("BTC",), 1.0, buy_and_hold=True),
)


def _align_causal_idx(base_close_ms: np.ndarray, hi_close_ms: np.ndarray) -> np.ndarray:
    """For each base bar close_ms, return index of latest hi bar with hi_close_ms <= base_close_ms."""
    return np.searchsorted(hi_close_ms, base_close_ms, side="right") - 1


def _zigzag_2pct(closes: np.ndarray, pct: float = 0.02) -> List[List[int]]:
    """Compute ex-post ZigZag(2%) directional legs for oracle overlay."""
    n = len(closes)
    if n < 3:
        return []
    pivots: List[Tuple[int, float, int]] = []  # (idx, price, kind: +1 high / -1 low)
    direction = 0
    hi_i = lo_i = 0
    hi_p = lo_p = float(closes[0])
    for i in range(1, n):
        p = float(closes[i])
        if direction == 0:
            if p >= lo_p * (1.0 + pct):
                pivots.append((lo_i, lo_p, -1))
                direction = 1
                hi_i, hi_p = i, p
            elif p <= hi_p * (1.0 - pct):
                pivots.append((hi_i, hi_p, 1))
                direction = -1
                lo_i, lo_p = i, p
            else:
                if p > hi_p:
                    hi_i, hi_p = i, p
                if p < lo_p:
                    lo_i, lo_p = i, p
        elif direction == 1:
            if p > hi_p:
                hi_i, hi_p = i, p
            elif p <= hi_p * (1.0 - pct):
                pivots.append((hi_i, hi_p, 1))
                direction = -1
                lo_i, lo_p = i, p
        else:
            if p < lo_p:
                lo_i, lo_p = i, p
            elif p >= lo_p * (1.0 + pct):
                pivots.append((lo_i, lo_p, -1))
                direction = 1
                hi_i, hi_p = i, p
    if direction == 1:
        pivots.append((hi_i, hi_p, 1))
    elif direction == -1:
        pivots.append((lo_i, lo_p, -1))
    legs: List[List[int]] = []
    for (a, p0, k0), (b, p1, _k1) in zip(pivots[:-1], pivots[1:]):
        if b > a:
            d = 1 if p1 >= p0 else -1
            legs.append([d, int(a), int(b), p0, p1])
    return legs


def make_hist(vals: Sequence[float], bins: int = 30) -> Dict[str, Any]:
    arr = np.asarray([float(x) for x in vals if math.isfinite(float(x))], dtype=np.float64)
    n = int(len(arr))
    if n == 0:
        edges = np.linspace(-1.0, 1.0, bins + 1)
        return dict(
            n=0, win_pct=0.0, avg_win=0.0, avg_loss=0.0, payoff=0.0, pf=0.0,
            p1=0.0, p5=0.0, p95=0.0, p99=0.0, min=0.0, max=0.0, skew=0.0,
            med=0.0, mean=0.0, edges=[round(float(x), 4) for x in edges], counts=[0] * bins,
        )
    wins = arr[arr > 0]
    losses = arr[arr < 0]
    win_pct = float(len(wins) / n * 100.0)
    avg_win = float(wins.mean()) if len(wins) else 0.0
    avg_loss = float(losses.mean()) if len(losses) else 0.0
    payoff = abs(avg_win / avg_loss) if avg_loss < -1e-9 else (9.99 if avg_win > 0 else 0.0)
    pf = float(wins.sum() / abs(losses.sum())) if len(losses) and abs(losses.sum()) > 1e-9 else (9.99 if len(wins) else 0.0)
    mean = float(arr.mean())
    med = float(np.median(arr))
    std = float(arr.std())
    skew = float(np.mean(((arr - mean) / std) ** 3)) if std > 1e-12 else 0.0
    lo = float(np.percentile(arr, 0.5)) if n >= 20 else float(arr.min())
    hi = float(np.percentile(arr, 99.5)) if n >= 20 else float(arr.max())
    if hi <= lo:
        lo, hi = lo - 1.0, hi + 1.0
    clipped = np.clip(arr, lo, hi)
    cnts, edges = np.histogram(clipped, bins=bins, range=(lo, hi))
    return dict(
        n=n,
        win_pct=round(win_pct, 2),
        avg_win=round(avg_win, 3),
        avg_loss=round(avg_loss, 3),
        payoff=round(min(99.9, payoff), 2),
        pf=round(min(99.9, pf), 2),
        p1=round(float(np.percentile(arr, 1)), 2),
        p5=round(float(np.percentile(arr, 5)), 2),
        p95=round(float(np.percentile(arr, 95)), 2),
        p99=round(float(np.percentile(arr, 99)), 2),
        min=round(float(arr.min()), 2),
        max=round(float(arr.max()), 2),
        skew=round(skew, 2),
        med=round(med, 3),
        mean=round(mean, 3),
        edges=[round(float(x), 4) for x in edges],
        counts=[int(c) for c in cnts],
    )


def extract_dd_episodes(
    eq_d: np.ndarray,
    dates: Sequence[str],
    yr_label: str,
    wt_d: np.ndarray,
    px_d: np.ndarray,
    top_k: int = 3,
) -> List[Dict[str, Any]]:
    """Extract worst daily MTM drawdown episodes with peak, trough, recovery & worst coin."""
    n = len(eq_d)
    if n < 2:
        return []
    episodes: List[Dict[str, Any]] = []
    pk_i = 0
    pk_v = float(eq_d[0])
    in_dd = False
    tr_i = 0
    tr_v = pk_v

    def _close_ep(rec_i: Optional[int]) -> None:
        depth = (tr_v / pk_v - 1.0) * 100.0 if pk_v > 0 else 0.0
        if depth >= -1.0:
            return
        # Approximate coin contribution during peak -> trough
        worst_coin = "—"
        if tr_i > pk_i:
            sub_px = px_d[pk_i : tr_i + 1]
            sub_wt = wt_d[pk_i:tr_i]
            rets = np.where(sub_px[:-1] > 0, sub_px[1:] / sub_px[:-1] - 1.0, 0.0)
            contribs = (sub_wt * rets).sum(axis=0)
            j_min = int(np.argmin(contribs))
            if contribs[j_min] < -1e-6:
                worst_coin = f"{COINS[j_min]} ({contribs[j_min]*100:+.1f}%)"
        episodes.append(
            dict(
                w=yr_label,
                start=dates[pk_i],
                trough=dates[tr_i],
                end=dates[rec_i] if rec_i is not None else "open EOY",
                depth=round(float(depth), 2),
                to_tr=int(tr_i - pk_i),
                dur=int((rec_i if rec_i is not None else (n - 1)) - pk_i),
                worst_coin=worst_coin,
            )
        )

    for i in range(1, n):
        v = float(eq_d[i])
        if v >= pk_v:
            if in_dd:
                _close_ep(i)
                in_dd = False
            pk_i, pk_v = i, v
            tr_i, tr_v = i, v
        else:
            in_dd = True
            if v < tr_v:
                tr_i, tr_v = i, v
    if in_dd:
        _close_ep(None)
    episodes.sort(key=lambda e: e["depth"])
    return episodes[:top_k]


def load_all_coins() -> Dict[str, Any]:
    """Load cached 5.25y Binance Futures arrays and precompute exact causal indicators."""
    t0 = time.time()
    ref_open_15: Optional[np.ndarray] = None
    ref_close_15: Optional[np.ndarray] = None
    ref_open_1h: Optional[np.ndarray] = None
    n_c = len(COINS)

    per_coin: Dict[str, Dict[str, np.ndarray]] = {}
    for coin in COINS:
        p = CACHE_DIR / f"{coin}.npz"
        if not p.exists():
            raise FileNotFoundError(f"Missing {p}. Run fetch_data.py first.")
        with np.load(p) as z:
            b4 = z["b4"]
            b1 = z["b1"]
            b15 = z["b15"]
            fund_t = z["fund_t"]
            fund_r = z["fund_r"]

        o15_ms = b15[:, 0].astype(np.int64)
        c15_ms = b15[:, 1].astype(np.int64)
        o1_ms = b1[:, 0].astype(np.int64)
        c1_ms = b1[:, 1].astype(np.int64)
        c4_ms = b4[:, 1].astype(np.int64)

        if ref_open_15 is None:
            ref_open_15 = o15_ms
            ref_close_15 = c15_ms
            ref_open_1h = o1_ms
        else:
            assert np.array_equal(ref_open_15, o15_ms), f"15m grid mismatch on {coin}"
            assert np.array_equal(ref_open_1h, o1_ms), f"1h grid mismatch on {coin}"

        # Exact indicators from backend.ema_trend_engine
        c4_list = b4[:, 5].tolist()
        c1_list = b1[:, 5].tolist()
        c15_list = b15[:, 5].tolist()

        ema50_4h = np.array(compute_ema(c4_list, 50), dtype=np.float64)
        ema200_4h = np.array(compute_ema(c4_list, 200), dtype=np.float64)
        reg_4h = np.where(ema50_4h > ema200_4h, 1, -1).astype(np.int8)
        b4_dicts = [{"h": float(r[3]), "l": float(r[4]), "c": float(r[5])} for r in b4]
        adx_4h = np.array(compute_adx(b4_dicts, 14), dtype=np.float64)
        vol_4h_raw = compute_realized_vol_4h(c4_list, VOL_LOOKBACK_4H_BARS)
        vol_4h = np.array([np.nan if v is None else float(v) for v in vol_4h_raw], dtype=np.float64)

        st4 = compute_macd_states(c4_list)
        st1 = compute_macd_states(c1_list)
        st15 = compute_macd_states(c15_list)

        def _dir_code(states: Sequence[Optional[str]]) -> np.ndarray:
            arr = np.zeros(len(states), dtype=np.int8)
            for idx, st in enumerate(states):
                if st in BUY_STATES:
                    arr[idx] = 1
                elif st in SELL_STATES:
                    arr[idx] = -1
            return arr

        d4 = _dir_code(st4)
        d1 = _dir_code(st1)
        d15 = _dir_code(st15)

        # Causal alignment onto 15m grid
        ix4 = _align_causal_idx(c15_ms, c4_ms)
        ix1 = _align_causal_idx(c15_ms, c1_ms)
        valid = (ix4 >= 0) & (ix1 >= 0)
        ix4_c = np.maximum(ix4, 0)
        ix1_c = np.maximum(ix1, 0)

        a_reg = np.where(valid, reg_4h[ix4_c], 0).astype(np.int8)
        a_adx = np.where(valid, adx_4h[ix4_c], 0.0)
        a_vol = np.where(valid, vol_4h[ix4_c], np.nan)
        a_d4 = np.where(valid, d4[ix4_c], 0).astype(np.int8)
        a_d1 = np.where(valid, d1[ix1_c], 0).astype(np.int8)
        raw_sig = np.where((a_d4 == 1) & (a_d1 == 1) & (d15 == 1), 1, np.where((a_d4 == -1) & (a_d1 == -1) & (d15 == -1), -1, 0)).astype(np.int8)

        # Causal alignment of 4H EMA(50/200) onto 1h chart grid
        ix4_1h = np.maximum(_align_causal_idx(c1_ms, c4_ms), 0)
        e50_1h = ema50_4h[ix4_1h]
        e200_1h = ema200_4h[ix4_1h]

        # Map 8h funding events onto the 15m bar whose (open_ms, close_ms] covers fundingTime
        fund_on_15m = np.zeros(len(o15_ms), dtype=np.float64)
        if len(fund_t) > 0:
            # Find first 15m bar with close_ms >= fund_t - 5000ms (handles +6ms Binance drift)
            f_idx = np.searchsorted(c15_ms, fund_t - 5000, side="left")
            ok = (f_idx >= 0) & (f_idx < len(o15_ms))
            np.add.at(fund_on_15m, f_idx[ok], fund_r[ok])

        per_coin[coin] = dict(
            o15=b15[:, 2], h15=b15[:, 3], l15=b15[:, 4], c15=b15[:, 5],
            o1=b1[:, 2], h1=b1[:, 3], l1=b1[:, 4], c1=b1[:, 5],
            e50_1h=e50_1h, e200_1h=e200_1h,
            reg=a_reg, adx=a_adx, vol=a_vol, raw_sig=raw_sig,
            fund15=fund_on_15m,
        )
        print(f"  prepared {coin:4s}: raw_sig_bars={int(np.count_nonzero(raw_sig)):6d}, fund_events={int(np.count_nonzero(fund_on_15m)):5d}", flush=True)

    n15 = len(ref_open_15)
    n1 = len(ref_open_1h)
    # Stack into contiguous [T, 6] matrices for fast simulation
    def _stack(key: str, dtype=np.float64) -> np.ndarray:
        return np.column_stack([per_coin[c][key] for c in COINS]).astype(dtype)

    bundle = dict(
        o15_ms=ref_open_15,
        c15_ms=ref_close_15,
        o1_ms=ref_open_1h,
        o15=_stack("o15"), h15=_stack("h15"), l15=_stack("l15"), c15=_stack("c15"),
        o1=_stack("o1"), h1=_stack("h1"), l1=_stack("l1"), c1=_stack("c1"),
        e50_1h=_stack("e50_1h"), e200_1h=_stack("e200_1h"),
        reg=_stack("reg", np.int8),
        adx=_stack("adx"),
        vol=_stack("vol"),
        raw_sig=_stack("raw_sig", np.int8),
        fund15=_stack("fund15"),
    )
    print(f"Prepared all {n_c} coins ({n15} 15m bars, {n1} 1h bars) in {time.time()-t0:.1f}s", flush=True)
    return bundle


def simulate_year(
    mkt: Dict[str, Any],
    spec: StrategySpec,
    start_ms: int,
    end_ms: int,
    fee_bps: float = 0.0,
    include_funding: bool = True,
    collect_hourly: bool = True,
) -> Dict[str, Any]:
    """Simulate one calendar year starting flat at 1,000 USDT on exact 15m bars."""
    o15_ms = mkt["o15_ms"]
    c15_ms = mkt["c15_ms"]
    i_start = int(np.searchsorted(o15_ms, start_ms, side="left"))
    i_end = int(np.searchsorted(o15_ms, end_ms, side="left"))
    n_bars = i_end - i_start
    assert n_bars > 0, f"Empty window {start_ms}..{end_ms}"

    coin_indices = [COINS.index(c) for c in spec.coins]
    n_slots = len(coin_indices)
    lev = float(spec.leverage)
    fee = float(fee_bps) / 10000.0
    base_min = start_ms // 60000

    h15 = mkt["h15"]
    l15 = mkt["l15"]
    c15 = mkt["c15"]
    reg_m = mkt["reg"]
    adx_m = mkt["adx"]
    vol_m = mkt["vol"]
    raw_sig_m = mkt["raw_sig"]
    fund_m = mkt["fund15"]

    # Special case: BTC Buy & Hold 1x benchmark
    if spec.buy_and_hold:
        j = coin_indices[0]
        p0 = float(mkt["o15"][i_start, j])
        units = 1000.0 / p0
        eq_arr = units * c15[i_start:i_end, j]
        lo_arr = units * l15[i_start:i_end, j]
        # Include initial 1,000 mark
        eq_full = np.r_[1000.0, eq_arr]
        pk_full = np.maximum.accumulate(eq_full)
        dd_intrabar = float(min(((lo_arr / pk_full[:-1]) - 1.0).min(), ((eq_arr / pk_full[1:]) - 1.0).min()) * 100.0)
        # Daily marks (every 96 15m bars = 1 day)
        d_idx = np.arange(0, n_bars + 1, 96)
        if d_idx[-1] != n_bars:
            d_idx = np.r_[d_idx, n_bars]
        eq_d = eq_full[d_idx]
        pk_d = np.maximum.accumulate(eq_d)
        dd_d = (eq_d / pk_d - 1.0) * 100.0
        wt_d = np.zeros((len(eq_d), 6), dtype=np.float64)
        wt_d[:, j] = 1.0
        px_d = np.vstack([mkt["o15"][i_start], c15[i_start + d_idx[1:] - 1]])
        end_eq = float(eq_full[-1])
        ret_pct = (end_eq / 1000.0 - 1.0) * 100.0
        rec = None
        if collect_hourly:
            h_idx = np.arange(3, n_bars, 4)  # end of each 1h bar
            eq_h = eq_arr[h_idx]
            w_dict = {c: [0] * len(h_idx) for c in COINS}
            w_dict[COINS[j]] = [1000] * len(h_idx)
            legs_dict = {c: [] for c in COINS}
            legs_dict[COINS[j]] = [[1, 0, int((c15_ms[i_end - 1] - start_ms) // 60000), round(p0, 6), round(float(c15[i_end - 1, j]), 6), round(end_eq - 1000.0, 2), 0.0, 0.0, 1000.0, 100.0, "BUY_HOLD", 1]]
            rec = dict(
                eq=[int(round(v * 10)) for v in eq_h],
                w=w_dict,
                gr=[100] * len(h_idx),
                legs=legs_dict,
                net=round(ret_pct, 2),
                fills=1,
            )
        return dict(
            net_pct=ret_pct,
            end_eq=end_eq,
            stress_dd=dd_intrabar,
            eq_d=eq_d,
            dd_d=dd_d,
            wt_d=wt_d,
            px_d=px_d,
            rec=rec,
            entries=1,
            closed_trades=0,
            hold_ms_sum=int(c15_ms[i_end - 1] - start_ms),
            liq=0,
            turnover=1000.0,
            gross_pnl=end_eq - 1000.0,
            flat_frac=0.0,
            avg_gross=1.0,
            max_gross=1.0,
            leg_rets=[ret_pct],
        )

    # Full stateful 15m simulation (exact parity with backend/ema_trend_engine.py)
    cash_eq = 1000.0
    peak_eq = 1000.0
    max_dd_pct = 0.0
    liq_count = 0
    total_turnover = 0.0
    total_gross_pnl = 0.0  # price + funding before fees
    total_entries = 0
    closed_trades = 0
    hold_ms_sum = 0
    flat_bars = 0
    gross_sum = 0.0
    max_gross = 0.0
    leg_rets: List[float] = []

    # Per-coin state arrays (indexed by slot 0..5)
    pos_dir = [0] * 6
    entry_px = [0.0] * 6
    entry_ts = [0] * 6
    units = [0.0] * 6
    notional = [0.0] * 6
    size_frac = [0.0] * 6
    peak_fav = [0.0] * 6
    cur_sl: List[Optional[float]] = [None] * 6
    be_armed = [False] * 6
    cool_until = [0] * 6
    leg_fund = [0.0] * 6
    leg_open_fee = [0.0] * 6
    leg_eq0 = [1000.0] * 6
    leg_wt_sum = [0.0] * 6
    leg_wt_cnt = [0] * 6
    legs_by_coin: Dict[str, List[List[Any]]] = {c: [] for c in COINS}

    liq_move_single = (0.90 / lev) if (lev > 1.0 and n_slots == 1) else None
    n_days = (n_bars + 95) // 96
    eq_d = np.zeros(n_days + 1, dtype=np.float64)
    wt_d = np.zeros((n_days + 1, 6), dtype=np.float64)
    px_d = np.zeros((n_days + 1, 6), dtype=np.float64)
    eq_d[0] = 1000.0
    px_d[0] = mkt["o15"][i_start]
    day_ptr = 1

    n_hours = n_bars // 4
    eq_h = np.zeros(n_hours, dtype=np.float64) if collect_hourly else None
    gr_h = np.zeros(n_hours, dtype=np.float64) if collect_hourly else None
    w_h = np.zeros((n_hours, 6), dtype=np.float64) if collect_hourly else None
    hr_ptr = 0

    for step_i in range(n_bars):
        idx = i_start + step_i
        ts = int(c15_ms[idx])

        # 1. Funding accrual on open positions
        if include_funding:
            for j in coin_indices:
                if pos_dir[j] != 0:
                    fr = float(fund_m[idx, j])
                    if fr != 0.0:
                        f_usd = -pos_dir[j] * units[j] * float(c15[idx, j]) * fr
                        cash_eq += f_usd
                        leg_fund[j] += f_usd
                        total_gross_pnl += f_usd

        # 2. Check portfolio-wide liquidation (multi-coin leveraged accounts)
        if n_slots > 1 and lev > 1.0:
            worst_mtm = cash_eq
            active_margin = 0.0
            any_open = False
            for j in coin_indices:
                if pos_dir[j] != 0:
                    any_open = True
                    adv_px = float(l15[idx, j]) if pos_dir[j] == 1 else float(h15[idx, j])
                    worst_mtm += pos_dir[j] * units[j] * (adv_px - entry_px[j])
                    active_margin += notional[j] / lev
            if any_open and worst_mtm <= 0.10 * active_margin:
                # Full cross-margin liquidation
                liq_count += 1
                for j in coin_indices:
                    if pos_dir[j] != 0:
                        adv_px = float(l15[idx, j]) if pos_dir[j] == 1 else float(h15[idx, j])
                        px_pnl = pos_dir[j] * units[j] * (adv_px - entry_px[j])
                        aw = (leg_wt_sum[j] / max(1, leg_wt_cnt[j])) * 100.0
                        legs_by_coin[COINS[j]].append([
                            pos_dir[j],
                            int((entry_ts[j] - start_ms) // 60000),
                            int((ts - start_ms) // 60000),
                            round(entry_px[j], 6),
                            round(adv_px, 6),
                            round(px_pnl, 2),
                            round(leg_fund[j], 2),
                            round(leg_open_fee[j], 2),
                            round(leg_eq0[j], 2),
                            round(aw, 1),
                            "LIQUIDATION",
                            0,
                        ])
                        hold_ms_sum += max(0, ts - entry_ts[j])
                        closed_trades += 1
                        leg_rets.append(-100.0 / n_slots)
                        pos_dir[j] = 0
                        units[j] = 0.0
                        notional[j] = 0.0
                        cur_sl[j] = None
                        be_armed[j] = False
                cash_eq = 0.0

        # 3. Per-coin stop-loss / liquidation / breakeven / EMA regime flip
        for j in coin_indices:
            if pos_dir[j] == 0:
                continue
            px = float(c15[idx, j])
            hi = float(h15[idx, j])
            lo = float(l15[idx, j])
            reg = int(reg_m[idx, j])
            d = pos_dir[j]
            epx = entry_px[j]
            exit_reason: Optional[str] = None
            exit_px = px

            if liq_move_single is not None:
                eff_liq = liq_move_single / max(0.05, size_frac[j])
                adv_move = (1.0 - lo / epx) if d == 1 else (hi / epx - 1.0)
                if adv_move >= eff_liq:
                    exit_px = epx * (1.0 - eff_liq) if d == 1 else epx * (1.0 + eff_liq)
                    exit_reason = "LIQUIDATION"
                    liq_count += 1

            if exit_reason is None:
                fav = ((hi / epx - 1.0) if d == 1 else (1.0 - lo / epx)) * 100.0
                if fav > peak_fav[j]:
                    peak_fav[j] = fav
                if cur_sl[j] is not None:
                    stop_px = epx * (1.0 - cur_sl[j] / 100.0) if d == 1 else epx * (1.0 + cur_sl[j] / 100.0)
                    if (d == 1 and lo <= stop_px) or (d == -1 and hi >= stop_px):
                        exit_px = stop_px
                        exit_reason = "BREAKEVEN_STOP" if be_armed[j] else "HARD_SL"
                if exit_reason is None and spec.use_breakeven and peak_fav[j] >= spec.be_trigger_pct:
                    be_armed[j] = True
                    target_sl = -spec.be_lock_pct
                    cur_sl[j] = target_sl if cur_sl[j] is None else min(cur_sl[j], target_sl)
                if exit_reason is None and spec.use_ema_gate and reg == -d:
                    exit_px = px
                    exit_reason = "EMA_REGIME_FLIP"

            if exit_reason is not None:
                if exit_reason == "LIQUIDATION" and n_slots == 1:
                    px_pnl = -cash_eq
                    close_fee = 0.0
                    cash_eq = 0.0
                else:
                    px_pnl = d * units[j] * (exit_px - epx)
                    close_notional = units[j] * exit_px
                    close_fee = close_notional * fee
                    total_turnover += close_notional
                    total_gross_pnl += px_pnl
                    cash_eq = max(0.0, cash_eq + px_pnl - close_fee)

                tot_fee = leg_open_fee[j] + close_fee
                net_leg = px_pnl + leg_fund[j] - tot_fee
                if exit_reason == "HARD_SL" and net_leg < 0.0 and spec.use_cooldown and spec.cooldown_hours > 0.0:
                    cool_until[j] = ts + int(round(spec.cooldown_hours * 3600.0 * 1000.0))

                aw = (leg_wt_sum[j] / max(1, leg_wt_cnt[j])) * 100.0
                legs_by_coin[COINS[j]].append([
                    d,
                    int((entry_ts[j] - start_ms) // 60000),
                    int((ts - start_ms) // 60000),
                    round(epx, 6),
                    round(exit_px, 6),
                    round(px_pnl, 2),
                    round(leg_fund[j], 2),
                    round(tot_fee, 2),
                    round(leg_eq0[j], 2),
                    round(aw, 1),
                    exit_reason,
                    0,
                ])
                if leg_eq0[j] > 0:
                    leg_rets.append(net_leg / leg_eq0[j] * 100.0)
                hold_ms_sum += max(0, ts - entry_ts[j])
                closed_trades += 1
                pos_dir[j] = 0
                units[j] = 0.0
                notional[j] = 0.0
                cur_sl[j] = None
                be_armed[j] = False

        # 4. Evaluate flat entries using position-independent signal
        # Compute live portfolio equity before opening new slots on this bar
        live_eq_pre = cash_eq
        for j in coin_indices:
            if pos_dir[j] != 0:
                live_eq_pre += pos_dir[j] * units[j] * (float(c15[idx, j]) - entry_px[j])

        if live_eq_pre > 1.0:
            for j in coin_indices:
                if pos_dir[j] != 0 or ts < cool_until[j]:
                    continue
                sig_d = int(raw_sig_m[idx, j])
                if sig_d == 0:
                    continue
                if spec.use_ema_gate and sig_d != int(reg_m[idx, j]):
                    continue
                if spec.use_adx_filter and float(adx_m[idx, j]) < spec.min_adx:
                    continue

                px = float(c15[idx, j])
                v_now = float(vol_m[idx, j])
                sf = min(1.0, spec.vol_target_pct / v_now) if (spec.use_vol_target and math.isfinite(v_now) and v_now > 1.0) else 1.0
                slot_notional = (live_eq_pre / n_slots) * lev * sf
                open_fee = slot_notional * fee
                cash_eq = max(0.0, cash_eq - open_fee)
                total_turnover += slot_notional

                pos_dir[j] = sig_d
                entry_px[j] = px
                entry_ts[j] = ts
                size_frac[j] = sf
                notional[j] = slot_notional
                units[j] = slot_notional / px
                peak_fav[j] = 0.0
                be_armed[j] = False
                cur_sl[j] = spec.sl_pct if spec.use_hard_sl else None
                leg_fund[j] = 0.0
                leg_open_fee[j] = open_fee
                leg_eq0[j] = live_eq_pre
                leg_wt_sum[j] = 0.0
                leg_wt_cnt[j] = 0
                total_entries += 1

        # 5. Mark-to-market equity, intrabar worst drawdown, weights & gross exposure
        mtm_eq = cash_eq
        adv_mtm = cash_eq
        bar_gross = 0.0
        n_open_now = 0
        for j in coin_indices:
            if pos_dir[j] != 0:
                n_open_now += 1
                px = float(c15[idx, j])
                adv_px = float(l15[idx, j]) if pos_dir[j] == 1 else float(h15[idx, j])
                mtm_eq += pos_dir[j] * units[j] * (px - entry_px[j])
                adv_mtm += pos_dir[j] * units[j] * (adv_px - entry_px[j])
        mtm_eq = max(0.0, mtm_eq)
        adv_mtm = max(0.0, adv_mtm)

        if mtm_eq > 1e-6:
            for j in coin_indices:
                if pos_dir[j] != 0:
                    w_j = pos_dir[j] * (units[j] * float(c15[idx, j])) / mtm_eq
                    bar_gross += abs(w_j)
                    leg_wt_sum[j] += w_j
                    leg_wt_cnt[j] += 1
        if n_open_now == 0:
            flat_bars += 1
        gross_sum += bar_gross
        if bar_gross > max_gross:
            max_gross = bar_gross

        if peak_eq > 0.0:
            max_dd_pct = min(max_dd_pct, (adv_mtm / peak_eq - 1.0) * 100.0)
        if mtm_eq > peak_eq:
            peak_eq = mtm_eq
        if peak_eq > 0.0:
            max_dd_pct = min(max_dd_pct, (mtm_eq / peak_eq - 1.0) * 100.0)

        # Record hourly point (end of every 4th 15m bar)
        if collect_hourly and (step_i % 4 == 3) and hr_ptr < n_hours:
            eq_h[hr_ptr] = mtm_eq
            gr_h[hr_ptr] = bar_gross
            if mtm_eq > 1e-6:
                for j in coin_indices:
                    if pos_dir[j] != 0:
                        w_h[hr_ptr, j] = pos_dir[j] * (units[j] * float(c15[idx, j])) / mtm_eq
            hr_ptr += 1

        # Record daily point (end of every 96th 15m bar or final bar)
        if ((step_i + 1) % 96 == 0 or step_i == n_bars - 1) and day_ptr < len(eq_d):
            eq_d[day_ptr] = mtm_eq
            px_d[day_ptr] = c15[idx]
            if mtm_eq > 1e-6:
                for j in coin_indices:
                    if pos_dir[j] != 0:
                        wt_d[day_ptr, j] = pos_dir[j] * (units[j] * float(c15[idx, j])) / mtm_eq
            day_ptr += 1

    # Mark any open EOY positions as open legs for chart/ledger completeness
    last_idx = i_end - 1
    last_ts = int(c15_ms[last_idx])
    for j in coin_indices:
        if pos_dir[j] != 0:
            px = float(c15[last_idx, j])
            px_pnl = pos_dir[j] * units[j] * (px - entry_px[j])
            total_gross_pnl += px_pnl
            aw = (leg_wt_sum[j] / max(1, leg_wt_cnt[j])) * 100.0
            legs_by_coin[COINS[j]].append([
                pos_dir[j],
                int((entry_ts[j] - start_ms) // 60000),
                int((last_ts - start_ms) // 60000),
                round(entry_px[j], 6),
                round(px, 6),
                round(px_pnl, 2),
                round(leg_fund[j], 2),
                round(leg_open_fee[j], 2),
                round(leg_eq0[j], 2),
                round(aw, 1),
                "EOY_MARK",
                1,
            ])
            if leg_eq0[j] > 0:
                leg_rets.append((px_pnl + leg_fund[j] - leg_open_fee[j]) / leg_eq0[j] * 100.0)
            hold_ms_sum += max(0, last_ts - entry_ts[j])

    eq_d = eq_d[:day_ptr]
    wt_d = wt_d[:day_ptr]
    px_d = px_d[:day_ptr]
    pk_d = np.maximum.accumulate(eq_d)
    dd_d = np.where(pk_d > 0, (eq_d / pk_d - 1.0) * 100.0, 0.0)
    end_eq = float(eq_d[-1])
    ret_pct = (end_eq / 1000.0 - 1.0) * 100.0

    rec = None
    if collect_hourly:
        eq_h = eq_h[:hr_ptr]
        gr_h = gr_h[:hr_ptr]
        w_h = w_h[:hr_ptr]
        rec = dict(
            eq=[int(round(float(v) * 10)) for v in eq_h],
            w={c: [int(round(float(v) * 1000)) for v in w_h[:, j]] for j, c in enumerate(COINS)},
            gr=[int(round(float(v) * 100)) for v in gr_h],
            legs=legs_by_coin,
            net=round(ret_pct, 2),
            fills=int(total_entries),
        )

    return dict(
        net_pct=ret_pct,
        end_eq=end_eq,
        stress_dd=float(max_dd_pct),
        eq_d=eq_d,
        dd_d=dd_d,
        wt_d=wt_d,
        px_d=px_d,
        rec=rec,
        entries=int(total_entries),
        closed_trades=int(closed_trades),
        hold_ms_sum=int(hold_ms_sum),
        liq=int(liq_count),
        turnover=float(total_turnover),
        gross_pnl=float(total_gross_pnl),
        flat_frac=float(flat_bars / max(1, n_bars)),
        avg_gross=float(gross_sum / max(1, n_bars)),
        max_gross=float(max_gross),
        leg_rets=leg_rets,
    )


def pack_year_candles(mkt: Dict[str, Any], start_ms: int, end_ms: int) -> Dict[str, Any]:
    """Pack hourly OHLC + pre-warmup + causal 4H EMA(50/200) + ZigZag(2%) for one year."""
    o1_ms = mkt["o1_ms"]
    i0 = int(np.searchsorted(o1_ms, start_ms, side="left"))
    i1 = int(np.searchsorted(o1_ms, end_ms, side="left"))
    base_min = start_ms // 60000
    t_rel = [int((int(o1_ms[i]) + 3600000 - start_ms) // 60000) for i in range(i0, i1)]
    coins_pack: Dict[str, Any] = {}
    pre0 = max(0, i0 - 168)
    for j, c in enumerate(COINS):
        sc = SCALES[c]
        cc = mkt["c1"][i0:i1, j]
        zz = _zigzag_2pct(cc, 0.02)
        coins_pack[c] = dict(
            sc=sc,
            pre=[int(round(float(v) * sc)) for v in mkt["c1"][pre0:i0, j]],
            o=[int(round(float(v) * sc)) for v in mkt["o1"][i0:i1, j]],
            h=[int(round(float(v) * sc)) for v in mkt["h1"][i0:i1, j]],
            l=[int(round(float(v) * sc)) for v in mkt["l1"][i0:i1, j]],
            c=[int(round(float(v) * sc)) for v in cc],
            e50_4h=[int(round(float(v) * sc)) for v in mkt["e50_1h"][i0:i1, j]],
            e200_4h=[int(round(float(v) * sc)) for v in mkt["e200_1h"][i0:i1, j]],
            zz=[[d, a, b, int(round(p0 * sc)), int(round(p1 * sc))] for d, a, b, p0, p1 in zz],
        )
    return dict(base_min=base_min, t=t_rel, coins=coins_pack)


def main() -> None:
    t0 = time.time()
    mkt = load_all_coins()

    win_dates: Dict[str, List[str]] = {}
    recs_by_year: Dict[str, Dict[str, Any]] = {}
    for wk, _yr, s_ms, e_ms in YEARS:
        n_days = int((e_ms - s_ms) // 86_400_000)
        win_dates[wk] = [
            datetime.fromtimestamp((s_ms + d * 86_400_000) / 1000.0, tz=KST).strftime("%Y-%m-%d")
            for d in range(n_days + 1)
        ]
        recs_by_year[wk] = pack_year_candles(mkt, s_ms, e_ms)
    print(f"Packed 5 years of hourly candles & 4H EMA(50/200) in {time.time()-t0:.1f}s", flush=True)

    sum_rows: List[Dict[str, Any]] = []
    strats_bundle: Dict[str, Any] = {}
    total_days = sum(int((e_ms - s_ms) // 86_400_000) for _, _, s_ms, e_ms in YEARS)
    total_years = total_days / 365.0
    total_months_window = total_days / 30.4375

    for spec in STRATEGIES:
        win_pack: Dict[str, Any] = {}
        recs_strat: Dict[str, Any] = {}
        eps_all: List[Dict[str, Any]] = []
        daily_rets: List[float] = []
        weekly_rets: List[float] = []
        monthly_rets: List[float] = []
        leg_rets_all: List[float] = []
        year_nets_0: Dict[str, float] = {}
        year_dds_0: Dict[str, float] = {}
        year_nets_5: Dict[str, float] = {}
        year_nets_10: Dict[str, float] = {}

        tot_entries = 0
        tot_hold_ms = 0
        tot_liq = 0
        tot_turnover = 0.0
        tot_gross_pnl = 0.0
        flat_vals: List[float] = []
        avg_g_vals: List[float] = []
        max_g_vals: List[float] = []

        for wk, yr, s_ms, e_ms in YEARS:
            r0 = simulate_year(mkt, spec, s_ms, e_ms, fee_bps=0.0, include_funding=True, collect_hourly=True)
            r5 = simulate_year(mkt, spec, s_ms, e_ms, fee_bps=5.0, include_funding=True, collect_hourly=False)
            r10 = simulate_year(mkt, spec, s_ms, e_ms, fee_bps=10.0, include_funding=True, collect_hourly=False)

            # Exact accounting assertion
            assert abs((r0["end_eq"] / 1000.0 - 1.0) * 100.0 - r0["net_pct"]) < 1e-6

            year_nets_0[yr] = r0["net_pct"]
            year_dds_0[yr] = r0["stress_dd"]
            year_nets_5[yr] = r5["net_pct"]
            year_nets_10[yr] = r10["net_pct"]

            eq_d = r0["eq_d"]
            dd_d = r0["dd_d"]
            win_pack[wk] = dict(
                eq=[round(float(v), 1) for v in eq_d],
                dd=[round(float(v), 2) for v in dd_d],
                stress_dd=round(float(r0["stress_dd"]), 2),
                net=round(float(r0["net_pct"]), 2),
                liq=int(r0["liq"]),
                trades=int(r0["entries"]),
            )
            recs_strat[wk] = r0["rec"]

            eps_all.extend(extract_dd_episodes(eq_d, win_dates[wk], yr, r0["wt_d"], r0["px_d"], top_k=3))
            if len(eq_d) > 1:
                dr = np.where(eq_d[:-1] > 0, (eq_d[1:] / eq_d[:-1] - 1.0) * 100.0, 0.0)
                daily_rets.extend(dr.tolist())
                tw = np.arange(0, len(eq_d), 7)
                if len(tw) > 1:
                    wr = np.where(eq_d[tw[:-1]] > 0, (eq_d[tw[1:]] / eq_d[tw[:-1]] - 1.0) * 100.0, 0.0)
                    weekly_rets.extend(wr.tolist())
                # Calendar monthly returns inside this year
                dts = win_dates[wk]
                m_starts = [0]
                for di in range(1, len(dts)):
                    if dts[di][:7] != dts[di - 1][:7]:
                        m_starts.append(di)
                if m_starts[-1] != len(dts) - 1:
                    m_starts.append(len(dts) - 1)
                for ma, mb in zip(m_starts[:-1], m_starts[1:]):
                    if mb > ma and eq_d[ma] > 0:
                        monthly_rets.append(float((eq_d[mb] / eq_d[ma] - 1.0) * 100.0))

            leg_rets_all.extend(r0["leg_rets"])
            tot_entries += r0["entries"]
            tot_hold_ms += r0["hold_ms_sum"]
            tot_liq += r0["liq"]
            tot_turnover += r0["turnover"]
            tot_gross_pnl += r0["gross_pnl"]
            flat_vals.append(r0["flat_frac"] * 100.0)
            avg_g_vals.append(r0["avg_gross"])
            max_g_vals.append(r0["max_gross"])

        def _cagr(nets: Dict[str, float]) -> float:
            prod = 1.0
            for _wk, yr, _s, _e in YEARS:
                mult = 1.0 + nets[yr] / 100.0
                if mult <= 1e-6:
                    return -100.0
                prod *= mult
            return (prod ** (1.0 / total_years) - 1.0) * 100.0

        c5_0 = _cagr(year_nets_0)
        c5_5 = _cagr(year_nets_5)
        c5_10 = _cagr(year_nets_10)
        wdd5 = min(year_dds_0.values())
        cal5 = c5_0 / max(0.1, abs(wdd5))
        be_bp = (tot_gross_pnl / max(1e-9, tot_turnover) * 10000.0) if tot_turnover > 0 else 0.0
        tr_mo = tot_entries / total_months_window
        hold_d = (tot_hold_ms / max(1, tot_entries)) / 86_400_000.0
        avg_g = float(np.mean(avg_g_vals))
        gmax = float(max(max_g_vals))
        cflat = float(np.mean(flat_vals))
        loss_mo = int(sum(x < 0 for x in monthly_rets))
        tot_mo = len(monthly_rets)

        eps_all.sort(key=lambda e: e["depth"])

        print(
            f"  {spec.rule:16s}: 5yr={c5_0:+6.1f}% (@5bp {c5_5:+6.1f}% @10bp {c5_10:+6.1f}%) "
            f"wdd={wdd5:6.1f}% cal={cal5:+5.2f} | 22={year_nets_0['2022']:+6.1f}% 23={year_nets_0['2023']:+6.1f}% "
            f"24={year_nets_0['2024']:+6.1f}% 25={year_nets_0['2025']:+6.1f}% 26={year_nets_0['2026']:+6.1f}% | "
            f"{tr_mo:4.2f}/mo hold={hold_d:4.1f}d liq={tot_liq} loss_mo={loss_mo}/{tot_mo}",
            flush=True,
        )

        sum_rows.append(
            dict(
                rule=spec.rule,
                title=spec.title,
                c5_0bp=round(c5_0, 2),
                c5_5bp=round(c5_5, 2),
                c5_10bp=round(c5_10, 2),
                wdd5=round(wdd5, 2),
                cal5_0bp=round(cal5, 2),
                y22=round(year_nets_0["2022"], 2),
                dd22=round(year_dds_0["2022"], 2),
                y23=round(year_nets_0["2023"], 2),
                y24=round(year_nets_0["2024"], 2),
                y25=round(year_nets_0["2025"], 2),
                y26=round(year_nets_0["2026"], 2),
                avg_g=round(avg_g, 2),
                gmax=round(gmax, 2),
                be_bp=round(be_bp, 1),
                tr_mo=round(tr_mo, 2),
                hold_d=round(hold_d, 1),
                liq=int(tot_liq),
                loss_mo=loss_mo,
                tot_mo=tot_mo,
                cflat=round(cflat, 1),
            )
        )

        strats_bundle[spec.rule] = dict(
            label=f"{spec.title} · {spec.rule} (5yr {c5_0:+.1f}% · DD {wdd5:.1f}% · Cal {cal5:.2f})",
            meta=dict(
                cagr=round(c5_0, 2),
                cagr_5bp=round(c5_5, 2),
                cagr_10bp=round(c5_10, 2),
                worst_dd=round(wdd5, 2),
                calmar=round(cal5, 2),
                avg_gross=round(avg_g, 2),
                grossMax=round(gmax, 2),
                month_loss=loss_mo,
                total_months=tot_mo,
                be_bp=round(be_bp, 1),
                tr_mo=round(tr_mo, 2),
                hold_d=round(hold_d, 1),
                liq=int(tot_liq),
            ),
            recs=recs_strat,
            win=win_pack,
            eps=eps_all[:10],
            hist=dict(
                daily=make_hist(daily_rets, 34),
                weekly=make_hist(weekly_rets, 24),
                monthly=make_hist(monthly_rets, 14),
                legs=make_hist(leg_rets_all, 30),
            ),
        )

    sum_df = pd.DataFrame(sum_rows)
    non_bench = sum_df[sum_df["rule"] != "btc_bh_1x"].sort_values("cal5_0bp", ascending=False)
    best = non_bench.iloc[0]
    default_strat = str(best["rule"])
    sum_df = pd.concat([non_bench, sum_df[sum_df["rule"] == "btc_bh_1x"]], ignore_index=True)
    sum_df.to_csv(HERE / "ema_trend_yearly_summary.csv", index=False)

    bundle = dict(recs=recs_by_year, dates=win_dates, strats=strats_bundle)
    raw_json = json.dumps(bundle, separators=(",", ":")).encode("utf-8")
    b64 = base64.b64encode(gzip.compress(raw_json, compresslevel=6, mtime=0)).decode("ascii")

    top_chip = (
        f"Best Calmar: {best['rule']} · 5-yr {best['c5_0bp']:+.1f}%/yr · "
        f"DD {best['wdd5']:.1f}% · Cal {best['cal5_0bp']:.2f} · {best['tr_mo']:.2f}/mo · {int(best['liq'])} Liq"
    )
    tpl = (HERE / "replay_template.html").read_text(encoding="utf-8")
    out_html = (
        tpl.replace("__TOP_CHIP__", top_chip, 1)
        .replace("__DEFAULT_STRAT__", default_strat, 1)
        .replace("__B64__", b64, 1)
        .replace("__SUM__", sum_df.round(2).to_json(orient="records"), 1)
    )
    out_path = HERE / "replay.html"
    out_path.write_text(out_html, encoding="utf-8")
    print(
        f"Wrote {out_path.name}: {len(out_html)/1e6:.2f} MB (raw JSON {len(raw_json)/1e6:.2f} MB) in {time.time()-t0:.1f}s",
        flush=True,
    )


if __name__ == "__main__":
    main()
