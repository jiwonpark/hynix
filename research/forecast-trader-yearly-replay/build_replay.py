"""Build 5-Year (2022-2026) Interactive Yearly Replay Report for 4h Quant Trader.

Exact parity with `backend/causal_ridge.py`:
  - Rolling 1,000-bar Causal Ridge regression on completed 4h candles
  - Strictly completed 1d MA20 trend regime filter (`daily_close_time <= bar_close_time`)
  - Next-bar-open fills (`next_bar_open`) + `hold_same_direction=True`
  - Conservative SL-first intrabar TP/SL + realistic intrabar liquidation (~90% / leverage)
  - Real Binance Futures 8h historical funding + 0bp (Lighter) / 2bp (spread) / 10bp (Binance taker) stress
  - 5 independent full calendar years (2022..2026, 1,824 tested days) with 214d (1,284 4h bars) pre-2022 warmup
  - Interactive single-file HTML report modeled on `research/ema-trend-yearly-replay/`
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

from backend import causal_ridge

CACHE_DIR = HERE / "cache"
COINS: Tuple[str, ...] = ("BTC", "ETH", "SOL", "XRP", "DOGE")
SCALES: Dict[str, int] = {
    "BTC": 10,
    "ETH": 100,
    "SOL": 100,
    "XRP": 10000,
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
    conf_pct: float = 45.0
    conf_by_coin: Optional[Tuple[Tuple[str, float], ...]] = None
    use_daily_trend: bool = True
    hold_same: bool = True
    min_hold_bars: int = 1
    use_stop_loss: bool = False
    sl_pct: float = 3.0
    use_take_profit: bool = False
    tp_pct: float = 4.0
    buy_and_hold: bool = False

    def conf_for(self, coin: str) -> float:
        if self.conf_by_coin:
            for c, v in self.conf_by_coin:
                if c == coin:
                    return float(v)
        return float(self.conf_pct)


STRATEGIES: Tuple[StrategySpec, ...] = (
    StrategySpec("ridge_btc_1x_tp4_sl3", "BTC 1× · TP 4% / SL 3% (c≥45)", ("BTC",), 1.0, conf_pct=45.0, use_stop_loss=True, sl_pct=3.0, use_take_profit=True, tp_pct=4.0),
    StrategySpec("ridge_btc_2x_tp4_sl3", "BTC 2× · TP 4% / SL 3% (c≥45)", ("BTC",), 2.0, conf_pct=45.0, use_stop_loss=True, sl_pct=3.0, use_take_profit=True, tp_pct=4.0),
    StrategySpec("ridge_btc_3x_tp4_sl3", "BTC 3× · TP 4% / SL 3% (c≥45)", ("BTC",), 3.0, conf_pct=45.0, use_stop_loss=True, sl_pct=3.0, use_take_profit=True, tp_pct=4.0),
    StrategySpec("ridge_btc_2x_tp6_sl3", "BTC 2× · TP 6% / SL 3% (c≥45)", ("BTC",), 2.0, conf_pct=45.0, use_stop_loss=True, sl_pct=3.0, use_take_profit=True, tp_pct=6.0),
    StrategySpec("ridge_btc_1x_tp4", "BTC 1× · TP 4% Only (c≥45)", ("BTC",), 1.0, conf_pct=45.0, use_stop_loss=False, use_take_profit=True, tp_pct=4.0),
    StrategySpec("ridge_btc_2x_tp4", "BTC 2× · TP 4% Only (c≥45)", ("BTC",), 2.0, conf_pct=45.0, use_stop_loss=False, use_take_profit=True, tp_pct=4.0),
    StrategySpec("ridge_btc_2x_base", "BTC 2× · No TP/SL (c≥45)", ("BTC",), 2.0, conf_pct=45.0, use_stop_loss=False, use_take_profit=False),
    StrategySpec("ridge_eth_1x_tp4_sl3", "ETH 1× · TP 4% / SL 3% (c≥49)", ("ETH",), 1.0, conf_pct=49.0, use_stop_loss=True, sl_pct=3.0, use_take_profit=True, tp_pct=4.0),
    StrategySpec("ridge_eth_2x_tp4_sl3", "ETH 2× · TP 4% / SL 3% (c≥49)", ("ETH",), 2.0, conf_pct=49.0, use_stop_loss=True, sl_pct=3.0, use_take_profit=True, tp_pct=4.0),
    StrategySpec("ridge_eth_2x_tp3", "ETH 2× · TP 3% Only (c≥49)", ("ETH",), 2.0, conf_pct=49.0, use_stop_loss=False, use_take_profit=True, tp_pct=3.0),
    StrategySpec(
        "ridge_btceth_2x_tp4_sl3",
        "BTC+ETH 50/50 2× · TP 4% / SL 3%",
        ("BTC", "ETH"),
        2.0,
        conf_pct=45.0,
        conf_by_coin=(("BTC", 45.0), ("ETH", 49.0)),
        use_stop_loss=True,
        sl_pct=3.0,
        use_take_profit=True,
        tp_pct=4.0,
    ),
    StrategySpec(
        "ridge_port5_2x_tp4_sl3",
        "5-Coin Portfolio 2× · TP 4% / SL 3%",
        COINS,
        2.0,
        conf_pct=45.0,
        conf_by_coin=(("BTC", 45.0), ("ETH", 49.0), ("SOL", 45.0), ("XRP", 45.0), ("DOGE", 45.0)),
        use_stop_loss=True,
        sl_pct=3.0,
        use_take_profit=True,
        tp_pct=4.0,
    ),
    StrategySpec("btc_bh_1x", "Benchmark · BTC Buy & Hold 1×", ("BTC",), 1.0, buy_and_hold=True),
)


def _zigzag_2pct(closes: np.ndarray, pct: float = 0.02) -> List[List[Any]]:
    """Compute ex-post ZigZag(2%) directional legs for oracle overlay."""
    n = len(closes)
    if n < 3:
        return []
    pivots: List[Tuple[int, float, int]] = []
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
    legs: List[List[Any]] = []
    for (a, p0, _k0), (b, p1, _k1) in zip(pivots[:-1], pivots[1:]):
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


def precompute_coin_signals(
    b4: np.ndarray,
    b1d: np.ndarray,
    *,
    settings_override: Optional[Dict[str, Any]] = None,
    verify_parity: bool = True,
) -> Dict[str, np.ndarray]:
    """Exact NumPy-vectorized Causal Ridge + completed 1d MA20 signals matching `backend/causal_ridge.py`."""
    bars = [
        {
            "time": int(r[0] // 1000),
            "close_time": int(r[1] // 1000),
            "open": float(r[2]),
            "high": float(r[3]),
            "low": float(r[4]),
            "close": float(r[5]),
            "volume": float(r[6]),
            "completed": True,
        }
        for r in b4
    ]
    daily_bars = [
        {
            "time": int(r[0] // 1000),
            "close_time": int(r[1] // 1000),
            "open": float(r[2]),
            "high": float(r[3]),
            "low": float(r[4]),
            "close": float(r[5]),
            "volume": float(r[6]),
            "completed": True,
        }
        for r in b1d
    ]

    cfg = {"use_cost_adjusted_edge_gate": False, **(settings_override or {})}
    settings = causal_ridge.normalize_settings(cfg)
    indicators, rows = causal_ridge.build_feature_rows(bars, settings)
    samples = causal_ridge.make_samples(bars, rows, indicators, settings)
    aligned_daily = causal_ridge.align_daily_trend(bars, daily_bars, ma_period=int(settings["daily_ma_period"]))

    train_window = int(settings["train_window"])
    min_samples = int(settings["min_train_samples"])
    lam = float(settings["ridge_lambda"])
    band = float(settings["neutral_bps"])
    target_k = 0.8
    off_diag_keep = 1.0 - min(0.90, max(0.0, lam / (lam + 45.0)))

    s_target = np.asarray([int(s["target_index"]) for s in samples], dtype=np.int64)
    s_x = np.asarray([s["x"] for s in samples], dtype=np.float64)
    s_y = np.asarray([float(s["y"]) for s in samples], dtype=np.float64)
    s_scale = np.maximum(2.0, np.asarray([float(s["scale"]) for s in samples], dtype=np.float64))
    s_ynorm = s_y / s_scale
    s_ytanh = np.tanh(s_ynorm / target_k)
    s_yclip = np.clip(s_ynorm, -2.5, 2.5)

    n_bars = len(bars)
    raw_dir = np.zeros(n_bars, dtype=np.int8)
    conf_pct = np.zeros(n_bars, dtype=np.float64)
    exp_bps = np.zeros(n_bars, dtype=np.float64)
    d_trend = np.zeros(n_bars, dtype=np.int8)
    d_ma20 = np.zeros(n_bars, dtype=np.float64)

    for i, dctx in enumerate(aligned_daily):
        if dctx is not None:
            d_trend[i] = int(dctx["daily_trend"])
            d_ma20[i] = float(dctx["daily_ma"])

    ptr = 0
    ns = len(samples)
    parity_checked = False

    for idx in range(n_bars):
        while ptr < ns and s_target[ptr] <= idx:
            ptr += 1
        row = rows[idx]
        if row is None or ptr < min_samples:
            continue
        lo = max(0, ptr - train_window)
        x_mat = s_x[lo:ptr]
        n = ptr - lo
        means = x_mat.mean(axis=0)
        diff = x_mat - means
        scales = np.maximum(1e-9, np.sqrt((diff * diff).sum(axis=0) / max(1, n - 1)))
        z_mat = np.tanh(((x_mat - means) / scales) * 0.5) * 2.0

        y_norm = s_ynorm[lo:ptr]
        y_tanh = s_ytanh[lo:ptr]
        y_clip = s_yclip[lo:ptr]

        xtx = z_mat.T @ z_mat
        xty = z_mat.T @ y_tanh
        lam_eff = lam * (n / 500.0)
        xtx_reg = xtx * off_diag_keep
        np.fill_diagonal(xtx_reg, np.diag(xtx) + lam_eff)
        weights = np.linalg.solve(xtx_reg, xty)

        train_scores = z_mat @ weights
        den = float(np.dot(train_scores, train_scores))
        amp_raw = float(np.dot(train_scores, y_clip)) / den if den > 1e-9 else target_k
        amplitude = min(2.5, max(0.25, amp_raw if amp_raw > 0 else target_k))
        res = y_norm - train_scores * amplitude
        norm_center = float(np.median(res))

        source_scale = causal_ridge.local_volatility_scale_bps(bars, indicators, settings, idx)
        x_cur = np.asarray(row["values"], dtype=np.float64)
        z_cur = np.tanh(((x_cur - means) / scales) * 0.5) * 2.0
        pred_bps = float(np.dot(weights, z_cur)) * amplitude * source_scale

        centered = res * source_scale - (norm_center * source_scale)
        plus = pred_bps + centered
        minus = pred_bps - centered
        up = 1.0 + 0.5 * (int((plus > band).sum()) + int((minus > band).sum()))
        down = 1.0 + 0.5 * (int((plus < -band).sum()) + int((minus < -band).sum()))
        total = 3.0 + float(n)
        neutral = total - up - down
        probs = {"up": up / total, "neutral": neutral / total, "down": down / total}
        direction = causal_ridge.classify_probabilities(probs)
        conf = probs[direction]

        if verify_parity and not parity_checked and n >= train_window:
            ref = causal_ridge.forecast_step_from_eligible(bars, indicators, row, samples[lo:ptr], settings, idx)
            assert ref is not None
            assert abs(ref["expected_bps"] - pred_bps) < 1e-8, f"exp mismatch {ref['expected_bps']} vs {pred_bps}"
            assert abs(ref["confidence"] - conf) < 1e-9, f"conf mismatch {ref['confidence']} vs {conf}"
            parity_checked = True

        raw_dir[idx] = 1 if direction == "up" else (-1 if direction == "down" else 0)
        conf_pct[idx] = conf * 100.0
        exp_bps[idx] = pred_bps

    return dict(raw_dir=raw_dir, conf_pct=conf_pct, exp_bps=exp_bps, d_trend=d_trend, d_ma20=d_ma20)


def load_all_coins() -> Dict[str, Any]:
    """Load cached 5.6y Binance Futures arrays and precompute exact causal ridge signals."""
    t0 = time.time()
    ref_open_4: Optional[np.ndarray] = None
    ref_close_4: Optional[np.ndarray] = None
    per_coin: Dict[str, Dict[str, np.ndarray]] = {}

    for coin in COINS:
        p = CACHE_DIR / f"{coin}.npz"
        if not p.exists():
            raise FileNotFoundError(f"Missing {p}. Run fetch_data.py first.")
        with np.load(p) as z:
            b4 = z["b4"]
            b1d = z["b1d"]
            fund_t = z["fund_t"]
            fund_r = z["fund_r"]

        o4_ms = b4[:, 0].astype(np.int64)
        c4_ms = b4[:, 1].astype(np.int64)
        if ref_open_4 is None:
            ref_open_4 = o4_ms
            ref_close_4 = c4_ms
        else:
            assert np.array_equal(ref_open_4, o4_ms), f"4h grid mismatch on {coin}"

        c_t0 = time.time()
        sig = precompute_coin_signals(b4, b1d, verify_parity=True)

        # Map 8h funding events onto the 4h bar whose (open_ms, close_ms] covers fundingTime
        fund_on_4h = np.zeros(len(o4_ms), dtype=np.float64)
        if len(fund_t) > 0:
            f_idx = np.searchsorted(c4_ms, fund_t - 5000, side="left")
            ok = (f_idx >= 0) & (f_idx < len(o4_ms))
            np.add.at(fund_on_4h, f_idx[ok], fund_r[ok])

        per_coin[coin] = dict(
            o4=b4[:, 2], h4=b4[:, 3], l4=b4[:, 4], c4=b4[:, 5],
            raw_dir=sig["raw_dir"],
            conf_pct=sig["conf_pct"],
            d_trend=sig["d_trend"],
            d_ma20=sig["d_ma20"],
            fund4=fund_on_4h,
        )
        n_q45 = int(np.count_nonzero((sig["raw_dir"] != 0) & (sig["conf_pct"] >= 45.0) & (sig["raw_dir"] == sig["d_trend"])))
        print(
            f"  prepared {coin:4s}: 4h={len(o4_ms):5d}, qual(c>=45&1d)={n_q45:4d}, "
            f"fund={int(np.count_nonzero(fund_on_4h)):4d} ({time.time()-c_t0:.1f}s)",
            flush=True,
        )

    def _stack(key: str, dtype=np.float64) -> np.ndarray:
        return np.column_stack([per_coin[c][key] for c in COINS]).astype(dtype)

    bundle = dict(
        o4_ms=ref_open_4,
        c4_ms=ref_close_4,
        o4=_stack("o4"), h4=_stack("h4"), l4=_stack("l4"), c4=_stack("c4"),
        raw_dir=_stack("raw_dir", np.int8),
        conf_pct=_stack("conf_pct"),
        d_trend=_stack("d_trend", np.int8),
        d_ma20=_stack("d_ma20"),
        fund4=_stack("fund4"),
    )
    print(f"Prepared all {len(COINS)} coins ({len(ref_open_4)} 4h bars) in {time.time()-t0:.1f}s", flush=True)
    return bundle


def simulate_year(
    mkt: Dict[str, Any],
    spec: StrategySpec,
    start_ms: int,
    end_ms: int,
    fee_bps: float = 0.0,
    include_funding: bool = True,
    collect_series: bool = True,
) -> Dict[str, Any]:
    """Simulate one calendar year starting flat at 1,000 USDT on exact 4h bars with next-open fills."""
    o4_ms = mkt["o4_ms"]
    c4_ms = mkt["c4_ms"]
    i_start = int(np.searchsorted(o4_ms, start_ms, side="left"))
    i_end = int(np.searchsorted(o4_ms, end_ms, side="left"))
    n_bars = i_end - i_start
    assert n_bars > 0, f"Empty window {start_ms}..{end_ms}"

    n_coins = len(COINS)
    coin_indices = [COINS.index(c) for c in spec.coins]
    n_slots = len(coin_indices)
    lev = float(spec.leverage)
    fee = float(fee_bps) / 10000.0
    conf_thresholds = [spec.conf_for(c) for c in COINS]
    sl_frac = float(spec.sl_pct) / 100.0
    tp_frac = float(spec.tp_pct) / 100.0

    o4 = mkt["o4"]
    h4 = mkt["h4"]
    l4 = mkt["l4"]
    c4 = mkt["c4"]
    raw_dir_m = mkt["raw_dir"]
    conf_m = mkt["conf_pct"]
    d_trend_m = mkt["d_trend"]
    fund_m = mkt["fund4"]

    # Special case: BTC Buy & Hold 1x benchmark
    if spec.buy_and_hold:
        j = coin_indices[0]
        p0 = float(o4[i_start, j])
        units = 1000.0 / p0
        eq_arr = units * c4[i_start:i_end, j]
        lo_arr = units * l4[i_start:i_end, j]
        eq_full = np.r_[1000.0, eq_arr]
        pk_full = np.maximum.accumulate(eq_full)
        dd_intrabar = float(min(((lo_arr / pk_full[:-1]) - 1.0).min(), ((eq_arr / pk_full[1:]) - 1.0).min()) * 100.0)
        d_idx = np.arange(0, n_bars + 1, 6)
        if d_idx[-1] != n_bars:
            d_idx = np.r_[d_idx, n_bars]
        eq_d = eq_full[d_idx]
        pk_d = np.maximum.accumulate(eq_d)
        dd_d = (eq_d / pk_d - 1.0) * 100.0
        wt_d = np.zeros((len(eq_d), n_coins), dtype=np.float64)
        wt_d[:, j] = 1.0
        px_d = np.vstack([o4[i_start], c4[i_start + d_idx[1:] - 1]])
        end_eq = float(eq_full[-1])
        ret_pct = (end_eq / 1000.0 - 1.0) * 100.0
        rec = None
        if collect_series:
            w_dict = {c: [0] * n_bars for c in COINS}
            w_dict[COINS[j]] = [1000] * n_bars
            legs_dict = {c: [] for c in COINS}
            legs_dict[COINS[j]] = [[
                1,
                0,
                int((c4_ms[i_end - 1] - start_ms) // 60000),
                round(p0, 6),
                round(float(c4[i_end - 1, j]), 6),
                round(end_eq - 1000.0, 2),
                0.0,
                0.0,
                1000.0,
                100.0,
                "BUY_HOLD",
                1,
            ]]
            rec = dict(
                eq=[int(round(float(v) * 10)) for v in eq_arr],
                w=w_dict,
                gr=[100] * n_bars,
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
            hold_ms_sum=int(c4_ms[i_end - 1] - start_ms),
            liq=0,
            turnover=1000.0,
            gross_pnl=end_eq - 1000.0,
            flat_frac=0.0,
            avg_gross=1.0,
            max_gross=1.0,
            leg_rets=[ret_pct],
        )

    cash_eq = 1000.0
    peak_eq = 1000.0
    max_dd_pct = 0.0
    liq_count = 0
    total_turnover = 0.0
    total_gross_pnl = 0.0
    total_entries = 0
    closed_trades = 0
    hold_ms_sum = 0
    flat_bars = 0
    gross_sum = 0.0
    max_gross = 0.0
    leg_rets: List[float] = []

    pos_dir = [0] * n_coins
    entry_px = [0.0] * n_coins
    entry_ts = [0] * n_coins
    entry_bar = [0] * n_coins
    units = [0.0] * n_coins
    notional = [0.0] * n_coins
    leg_fund = [0.0] * n_coins
    leg_open_fee = [0.0] * n_coins
    leg_eq0 = [1000.0] * n_coins
    leg_wt_sum = [0.0] * n_coins
    leg_wt_cnt = [0] * n_coins
    pending: List[Optional[Tuple[str, int, str]]] = [None] * n_coins  # (kind, side, reason)
    legs_by_coin: Dict[str, List[List[Any]]] = {c: [] for c in COINS}

    liq_move_single = (0.90 / lev) if (lev > 1.0 and n_slots == 1) else None
    n_days = (n_bars + 5) // 6
    eq_d = np.zeros(n_days + 1, dtype=np.float64)
    wt_d = np.zeros((n_days + 1, n_coins), dtype=np.float64)
    px_d = np.zeros((n_days + 1, n_coins), dtype=np.float64)
    eq_d[0] = 1000.0
    px_d[0] = o4[i_start]
    day_ptr = 1

    eq_4h = np.zeros(n_bars, dtype=np.float64) if collect_series else None
    gr_4h = np.zeros(n_bars, dtype=np.float64) if collect_series else None
    w_4h = np.zeros((n_bars, n_coins), dtype=np.float64) if collect_series else None

    def _close_slot(j: int, exit_px: float, exit_ts: int, reason: str, force_liq_wipe: bool = False) -> None:
        nonlocal cash_eq, total_turnover, total_gross_pnl, hold_ms_sum, closed_trades
        d = pos_dir[j]
        epx = entry_px[j]
        if force_liq_wipe:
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
        aw = (leg_wt_sum[j] / max(1, leg_wt_cnt[j])) * 100.0 if leg_wt_cnt[j] > 0 else (d * lev / n_slots * 100.0)
        legs_by_coin[COINS[j]].append([
            d,
            int((entry_ts[j] - start_ms) // 60000),
            int((exit_ts - start_ms) // 60000),
            round(epx, 6),
            round(exit_px, 6),
            round(px_pnl, 2),
            round(leg_fund[j], 2),
            round(tot_fee, 2),
            round(leg_eq0[j], 2),
            round(aw, 1),
            reason,
            0,
        ])
        if leg_eq0[j] > 0:
            leg_rets.append(net_leg / leg_eq0[j] * 100.0)
        hold_ms_sum += max(0, exit_ts - entry_ts[j])
        closed_trades += 1
        pos_dir[j] = 0
        units[j] = 0.0
        notional[j] = 0.0
        leg_fund[j] = 0.0
        leg_open_fee[j] = 0.0

    for step_i in range(n_bars):
        idx = i_start + step_i
        open_ts = int(o4_ms[idx])
        close_ts = int(c4_ms[idx])

        # 1. Execute queued next-bar-open exits first
        for j in coin_indices:
            act = pending[j]
            if act is not None and act[0] in ("exit", "reverse") and pos_dir[j] != 0:
                _close_slot(j, float(o4[idx, j]), open_ts, act[2])

        # Compute live equity at bar open before opening new entries
        live_eq_open = cash_eq
        for j in coin_indices:
            if pos_dir[j] != 0:
                live_eq_open += pos_dir[j] * units[j] * (float(o4[idx, j]) - entry_px[j])

        # Execute queued next-bar-open entries
        for j in coin_indices:
            act = pending[j]
            pending[j] = None
            if act is not None and act[0] in ("entry", "reverse") and act[1] != 0 and pos_dir[j] == 0 and live_eq_open > 1.0:
                px = float(o4[idx, j])
                slot_notional = (live_eq_open / n_slots) * lev
                open_fee = slot_notional * fee
                cash_eq = max(0.0, cash_eq - open_fee)
                total_turnover += slot_notional
                pos_dir[j] = act[1]
                entry_px[j] = px
                entry_ts[j] = open_ts
                entry_bar[j] = idx
                notional[j] = slot_notional
                units[j] = slot_notional / px
                leg_fund[j] = 0.0
                leg_open_fee[j] = open_fee
                leg_eq0[j] = live_eq_open
                leg_wt_sum[j] = 0.0
                leg_wt_cnt[j] = 0
                total_entries += 1

        # 2. Portfolio-wide cross-margin liquidation check (multi-coin leveraged accounts)
        if n_slots > 1 and lev > 1.0:
            worst_mtm = cash_eq
            active_margin = 0.0
            any_open = False
            for j in coin_indices:
                if pos_dir[j] != 0:
                    any_open = True
                    adv_px = float(l4[idx, j]) if pos_dir[j] == 1 else float(h4[idx, j])
                    worst_mtm += pos_dir[j] * units[j] * (adv_px - entry_px[j])
                    active_margin += notional[j] / lev
            if any_open and worst_mtm <= 0.10 * active_margin:
                liq_count += 1
                for j in coin_indices:
                    if pos_dir[j] != 0:
                        adv_px = float(l4[idx, j]) if pos_dir[j] == 1 else float(h4[idx, j])
                        px_pnl = pos_dir[j] * units[j] * (adv_px - entry_px[j])
                        aw = (leg_wt_sum[j] / max(1, leg_wt_cnt[j])) * 100.0 if leg_wt_cnt[j] > 0 else (pos_dir[j] * lev / n_slots * 100.0)
                        legs_by_coin[COINS[j]].append([
                            pos_dir[j],
                            int((entry_ts[j] - start_ms) // 60000),
                            int((close_ts - start_ms) // 60000),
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
                        hold_ms_sum += max(0, close_ts - entry_ts[j])
                        closed_trades += 1
                        leg_rets.append(-100.0 / n_slots)
                        pos_dir[j] = 0
                        units[j] = 0.0
                        notional[j] = 0.0
                        leg_fund[j] = 0.0
                        leg_open_fee[j] = 0.0
                cash_eq = 0.0

        # 3. Per-coin intrabar liquidation, conservative SL-first, then TP
        for j in coin_indices:
            if pos_dir[j] == 0:
                continue
            d = pos_dir[j]
            epx = entry_px[j]
            hi = float(h4[idx, j])
            lo = float(l4[idx, j])

            if liq_move_single is not None:
                adv_move = (1.0 - lo / epx) if d == 1 else (hi / epx - 1.0)
                if adv_move >= liq_move_single:
                    liq_px = epx * (1.0 - liq_move_single) if d == 1 else epx * (1.0 + liq_move_single)
                    liq_count += 1
                    _close_slot(j, liq_px, close_ts, "LIQUIDATION", force_liq_wipe=(n_slots == 1))
                    continue

            if spec.use_stop_loss:
                stop_px = epx * (1.0 - sl_frac) if d == 1 else epx * (1.0 + sl_frac)
                if (d == 1 and lo <= stop_px) or (d == -1 and hi >= stop_px):
                    _close_slot(j, stop_px, close_ts, "STOP_LOSS")
                    continue

            if spec.use_take_profit:
                tp_px = epx * (1.0 + tp_frac) if d == 1 else epx * (1.0 - tp_frac)
                if (d == 1 and hi >= tp_px) or (d == -1 and lo <= tp_px):
                    _close_slot(j, tp_px, close_ts, "TAKE_PROFIT")
                    continue

        # 4. Funding accrual at bar close on positions still held across this bar
        if include_funding:
            for j in coin_indices:
                if pos_dir[j] != 0:
                    fr = float(fund_m[idx, j])
                    if fr != 0.0:
                        f_usd = -pos_dir[j] * units[j] * float(c4[idx, j]) * fr
                        cash_eq += f_usd
                        leg_fund[j] += f_usd
                        total_gross_pnl += f_usd

        # 5. Mark-to-market equity, intrabar worst DD, weights & gross exposure
        mtm_eq = cash_eq
        adv_mtm = cash_eq
        bar_gross = 0.0
        n_open_now = 0
        for j in coin_indices:
            if pos_dir[j] != 0:
                n_open_now += 1
                px = float(c4[idx, j])
                adv_px = float(l4[idx, j]) if pos_dir[j] == 1 else float(h4[idx, j])
                mtm_eq += pos_dir[j] * units[j] * (px - entry_px[j])
                adv_mtm += pos_dir[j] * units[j] * (adv_px - entry_px[j])
        mtm_eq = max(0.0, mtm_eq)
        adv_mtm = max(0.0, adv_mtm)

        if mtm_eq > 1e-6:
            for j in coin_indices:
                if pos_dir[j] != 0:
                    w_j = pos_dir[j] * (units[j] * float(c4[idx, j])) / mtm_eq
                    bar_gross += abs(w_j)
                    leg_wt_sum[j] += w_j
                    leg_wt_cnt[j] += 1
                    if collect_series:
                        w_4h[step_i, j] = w_j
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

        if collect_series:
            eq_4h[step_i] = mtm_eq
            gr_4h[step_i] = bar_gross

        if ((step_i + 1) % 6 == 0 or step_i == n_bars - 1) and day_ptr < len(eq_d):
            eq_d[day_ptr] = mtm_eq
            px_d[day_ptr] = c4[idx]
            if mtm_eq > 1e-6:
                for j in coin_indices:
                    if pos_dir[j] != 0:
                        wt_d[day_ptr, j] = pos_dir[j] * (units[j] * float(c4[idx, j])) / mtm_eq
            day_ptr += 1

        # 6. Evaluate completed-bar signal for next bar open (position-independent)
        if step_i + 1 < n_bars:
            for j in coin_indices:
                rd = int(raw_dir_m[idx, j])
                cf = float(conf_m[idx, j])
                dt = int(d_trend_m[idx, j])
                sig_side = 0
                if rd != 0 and cf >= conf_thresholds[j]:
                    if (not spec.use_daily_trend) or (dt == rd):
                        sig_side = rd

                if pos_dir[j] != 0:
                    held = idx - entry_bar[j] + 1
                    if held >= spec.min_hold_bars:
                        if spec.hold_same and sig_side == pos_dir[j]:
                            pass
                        elif sig_side != 0 and sig_side != pos_dir[j]:
                            pending[j] = ("reverse", sig_side, "REVERSAL")
                        else:
                            pending[j] = ("exit", 0, "HORIZON_EXIT")
                elif sig_side != 0:
                    pending[j] = ("entry", sig_side, "SIGNAL_ENTRY")

    # Mark any open EOY positions as open legs for chart/ledger completeness
    last_idx = i_end - 1
    last_ts = int(c4_ms[last_idx])
    for j in coin_indices:
        if pos_dir[j] != 0:
            px = float(c4[last_idx, j])
            px_pnl = pos_dir[j] * units[j] * (px - entry_px[j])
            total_gross_pnl += px_pnl
            aw = (leg_wt_sum[j] / max(1, leg_wt_cnt[j])) * 100.0 if leg_wt_cnt[j] > 0 else (pos_dir[j] * lev / n_slots * 100.0)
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
    if collect_series:
        rec = dict(
            eq=[int(round(float(v) * 10)) for v in eq_4h],
            w={c: [int(round(float(v) * 1000)) for v in w_4h[:, j]] for j, c in enumerate(COINS)},
            gr=[int(round(float(v) * 100)) for v in gr_4h],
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
    """Pack 4h OHLC + pre-warmup + causally aligned completed 1d MA20 + ZigZag(2%) for one year."""
    o4_ms = mkt["o4_ms"]
    i0 = int(np.searchsorted(o4_ms, start_ms, side="left"))
    i1 = int(np.searchsorted(o4_ms, end_ms, side="left"))
    base_min = start_ms // 60000
    t_rel = [int((int(o4_ms[i]) + 4 * 3600000 - start_ms) // 60000) for i in range(i0, i1)]
    coins_pack: Dict[str, Any] = {}
    pre0 = max(0, i0 - 60)
    for j, c in enumerate(COINS):
        sc = SCALES[c]
        cc = mkt["c4"][i0:i1, j]
        zz = _zigzag_2pct(cc, 0.02)
        coins_pack[c] = dict(
            sc=sc,
            pre=[int(round(float(v) * sc)) for v in mkt["c4"][pre0:i0, j]],
            o=[int(round(float(v) * sc)) for v in mkt["o4"][i0:i1, j]],
            h=[int(round(float(v) * sc)) for v in mkt["h4"][i0:i1, j]],
            l=[int(round(float(v) * sc)) for v in mkt["l4"][i0:i1, j]],
            c=[int(round(float(v) * sc)) for v in cc],
            d_ma20=[int(round(float(v) * sc)) for v in mkt["d_ma20"][i0:i1, j]],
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
    print(f"Packed 5 years of 4h candles & completed 1d MA20 in {time.time()-t0:.1f}s", flush=True)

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
        year_nets_2: Dict[str, float] = {}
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
            r0 = simulate_year(mkt, spec, s_ms, e_ms, fee_bps=0.0, include_funding=True, collect_series=True)
            r2 = simulate_year(mkt, spec, s_ms, e_ms, fee_bps=2.0, include_funding=True, collect_series=False)
            r10 = simulate_year(mkt, spec, s_ms, e_ms, fee_bps=10.0, include_funding=True, collect_series=False)

            assert abs((r0["end_eq"] / 1000.0 - 1.0) * 100.0 - r0["net_pct"]) < 1e-6

            year_nets_0[yr] = r0["net_pct"]
            year_dds_0[yr] = r0["stress_dd"]
            year_nets_2[yr] = r2["net_pct"]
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
        c5_2 = _cagr(year_nets_2)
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
            f"  {spec.rule:24s}: 5yr={c5_0:+6.1f}% (@2bp {c5_2:+6.1f}% @10bp {c5_10:+6.1f}%) "
            f"wdd={wdd5:6.1f}% cal={cal5:+5.2f} | 22={year_nets_0['2022']:+6.1f}% 23={year_nets_0['2023']:+6.1f}% "
            f"24={year_nets_0['2024']:+6.1f}% 25={year_nets_0['2025']:+6.1f}% 26={year_nets_0['2026']:+6.1f}% | "
            f"{tr_mo:5.1f}/mo hold={hold_d:4.1f}d liq={tot_liq} loss_mo={loss_mo}/{tot_mo}",
            flush=True,
        )

        sum_rows.append(
            dict(
                rule=spec.rule,
                title=spec.title,
                c5_0bp=round(c5_0, 2),
                c5_2bp=round(c5_2, 2),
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
                cagr_2bp=round(c5_2, 2),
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
    sum_df.to_csv(HERE / "forecast_trader_yearly_summary.csv", index=False)

    bundle = dict(recs=recs_by_year, dates=win_dates, strats=strats_bundle)
    raw_json = json.dumps(bundle, separators=(",", ":")).encode("utf-8")
    b64 = base64.b64encode(gzip.compress(raw_json, compresslevel=6, mtime=0)).decode("ascii")

    top_chip = (
        f"Best Calmar: {best['rule']} · 5-yr {best['c5_0bp']:+.1f}%/yr · "
        f"DD {best['wdd5']:.1f}% · Cal {best['cal5_0bp']:.2f} · {best['tr_mo']:.1f}/mo · {int(best['liq'])} Liq"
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
