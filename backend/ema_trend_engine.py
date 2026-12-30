"""Read-only / Paper-Only Lighter 0-Fee 4H EMA(50/200) + 3-TF MACD Trend Engine.

Causal multi-timeframe strategy engine implementing:
  - Aggressive Baseline defaults:
      4H EMA(50/200) macro trend gate (ON) + 4H/1H/15m MACD(12,26,9) 8-State
      consensus + -6.0% intrabar hard stop-loss (ON) + 0.0 bp Lighter fee.
  - Optional user-toggleable risk/filter controls (all OFF by default):
      7d Vol-Target Sizing, Breakeven Ratchet, Post-SL Cooldown, 4H ADX(14),
      and 4H EMA Separation.

Invariants (AGENTS.md):
  - Strictly read-only / paper-only: NO live order placement path, NO permanent
    24/7 background polling loop (lightweight on-demand 60s cache < 1 MB RAM).
  - Position-independent `entry_signals`: evaluates every completed 15m candle
    as flat without consulting simulated positions, balances, margin, or loss
    cooldown state. Simulated fills/trades are computed in a separate pass.
  - Forming candles (`close_ms > now_ms`) are strictly excluded from indicator
    and signal evaluation and surfaced separately for clock transparency.
"""

from __future__ import annotations

import gzip
import json
import logging
import math
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

KST = timezone(timedelta(hours=9))

BINANCE_FAPI_KLINES = "https://fapi.binance.com/fapi/v1/klines"
BINANCE_SPOT_KLINES = "https://api.binance.com/api/v3/klines"

LIGHTER_ZERO_FEE_MARKETS: Dict[str, Dict[str, Any]] = {
    "BTC": {"binance": "BTCUSDT", "lighter_market_id": 1, "name": "Bitcoin", "is_alt": False},
    "ETH": {"binance": "ETHUSDT", "lighter_market_id": 0, "name": "Ethereum", "is_alt": False},
    "SOL": {"binance": "SOLUSDT", "lighter_market_id": 2, "name": "Solana", "is_alt": True},
    "XRP": {"binance": "XRPUSDT", "lighter_market_id": 7, "name": "XRP", "is_alt": True},
    "DOGE": {"binance": "DOGEUSDT", "lighter_market_id": 3, "name": "Dogecoin", "is_alt": True},
}

MACD_STATE_MAP: Dict[Tuple[str, str, str], str] = {
    ("+", "+", "+"): "S1",
    ("+", "+", "-"): "S2",
    ("+", "-", "-"): "S3",
    ("+", "-", "+"): "S4",
    ("-", "-", "-"): "S5",
    ("-", "-", "+"): "S6",
    ("-", "+", "+"): "S7",
    ("-", "+", "-"): "S8",
}
BUY_STATES = frozenset({"S2", "S3", "S6"})
SELL_STATES = frozenset({"S5", "S7", "S8"})

CACHE_TTL_SECONDS = 300.0
VOL_LOOKBACK_4H_BARS = 42  # 7 days * 6 bars/day
BARS_4H_PER_YEAR = 6 * 365


@dataclass
class EmaTrendConfig:
    symbol: str = "BTC"
    lookback_days: int = 30
    capital_usd: float = 1000.0
    leverage: float = 1.0
    fee_bps_per_side: float = 0.0
    use_ema_gate: bool = True
    ema_fast: int = 50
    ema_slow: int = 200
    use_adx_filter: bool = False
    min_adx: float = 22.0
    use_ema_sep: bool = False
    min_ema_sep_pct: float = 1.5
    use_hard_sl: bool = True
    sl_pct: float = 6.0
    use_breakeven: bool = False
    be_trigger_pct: float = 8.0
    be_lock_pct: float = 0.3
    use_cooldown: bool = False
    cooldown_hours: float = 48.0
    use_vol_target: bool = False
    vol_target_pct: float = 35.0

    def normalized(self) -> "EmaTrendConfig":
        sym = str(self.symbol or "BTC").upper().replace("USDT", "")
        if sym not in LIGHTER_ZERO_FEE_MARKETS:
            sym = "BTC"
        lb = int(self.lookback_days or 30)
        if lb not in (14, 30, 60, 90):
            lb = min((14, 30, 60, 90), key=lambda x: abs(x - lb))
        fast = max(5, min(150, int(self.ema_fast or 50)))
        slow = max(fast + 5, min(400, int(self.ema_slow or 200)))
        return EmaTrendConfig(
            symbol=sym,
            lookback_days=lb,
            capital_usd=max(50.0, min(1000000.0, float(self.capital_usd))),
            leverage=max(0.5, min(5.0, float(self.leverage))),
            fee_bps_per_side=max(0.0, min(25.0, float(self.fee_bps_per_side))),
            use_ema_gate=bool(self.use_ema_gate),
            ema_fast=fast,
            ema_slow=slow,
            use_adx_filter=bool(self.use_adx_filter),
            min_adx=max(5.0, min(60.0, float(self.min_adx))),
            use_ema_sep=bool(self.use_ema_sep),
            min_ema_sep_pct=max(0.0, min(20.0, float(self.min_ema_sep_pct))),
            use_hard_sl=bool(self.use_hard_sl),
            sl_pct=max(1.0, min(25.0, float(self.sl_pct))),
            use_breakeven=bool(self.use_breakeven),
            be_trigger_pct=max(1.0, min(40.0, float(self.be_trigger_pct))),
            be_lock_pct=max(0.0, min(10.0, float(self.be_lock_pct))),
            use_cooldown=bool(self.use_cooldown),
            cooldown_hours=max(0.0, min(168.0, float(self.cooldown_hours))),
            use_vol_target=bool(self.use_vol_target),
            vol_target_pct=max(10.0, min(100.0, float(self.vol_target_pct))),
        )


def format_kst_iso(ts_ms: Optional[int]) -> Optional[str]:
    if not ts_ms:
        return None
    dt = datetime.fromtimestamp(int(ts_ms) / 1000.0, tz=KST)
    return dt.strftime("%Y-%m-%d %H:%M:%S KST")


def compute_ema(values: Sequence[float], span: int) -> List[float]:
    if not values:
        return []
    k = 2.0 / (max(1, int(span)) + 1.0)
    out = [float(values[0])]
    for v in values[1:]:
        out.append(float(v) * k + out[-1] * (1.0 - k))
    return out


def compute_macd_states(closes: Sequence[float]) -> List[Optional[str]]:
    """Compute exact 8-state MACD(12, 26, 9) matching MacdEngine.kt."""
    n = len(closes)
    if n == 0:
        return []
    e12 = compute_ema(closes, 12)
    e26 = compute_ema(closes, 26)
    macd_line = [a - b for a, b in zip(e12, e26)]
    signal = compute_ema(macd_line, 9)
    hist = [a - b for a, b in zip(macd_line, signal)]
    states: List[Optional[str]] = [None] * n
    for i in range(1, n):
        s_sign = "+" if signal[i] >= 0.0 else "-"
        h_sign = "+" if hist[i] >= 0.0 else "-"
        dh_sign = "+" if (hist[i] - hist[i - 1]) >= 0.0 else "-"
        states[i] = MACD_STATE_MAP[(s_sign, h_sign, dh_sign)]
    return states


def compute_adx(bars: Sequence[Mapping[str, Any]], period: int = 14) -> List[float]:
    n = len(bars)
    if n == 0:
        return []
    tr = [0.0] * n
    pdm = [0.0] * n
    mdm = [0.0] * n
    for i in range(1, n):
        h = float(bars[i]["h"])
        l = float(bars[i]["l"])
        pc = float(bars[i - 1]["c"])
        tr[i] = max(h - l, abs(h - pc), abs(l - pc))
        up = h - float(bars[i - 1]["h"])
        dn = float(bars[i - 1]["l"]) - l
        pdm[i] = up if (up > dn and up > 0.0) else 0.0
        mdm[i] = dn if (dn > up and dn > 0.0) else 0.0
    atr = compute_ema(tr, period)
    ap = compute_ema(pdm, period)
    am = compute_ema(mdm, period)
    dx = [0.0] * n
    for i in range(1, n):
        if atr[i] > 0.0:
            pdi = 100.0 * ap[i] / atr[i]
            mdi = 100.0 * am[i] / atr[i]
            if pdi + mdi > 0.0:
                dx[i] = 100.0 * abs(pdi - mdi) / (pdi + mdi)
    return compute_ema(dx, period)


def compute_realized_vol_4h(closes: Sequence[float], window: int = VOL_LOOKBACK_4H_BARS) -> List[Optional[float]]:
    """Annualized trailing log-return volatility (%) on completed 4H bars."""
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    if n <= window:
        return out
    rets = [0.0] * n
    for i in range(1, n):
        prev = float(closes[i - 1])
        curr = float(closes[i])
        rets[i] = math.log(curr / prev) if (prev > 0.0 and curr > 0.0) else 0.0
    ann_scale = math.sqrt(BARS_4H_PER_YEAR) * 100.0
    for i in range(window, n):
        win = rets[i - window + 1 : i + 1]
        mu = sum(win) / float(window)
        var = sum((x - mu) ** 2 for x in win) / float(window)
        out[i] = math.sqrt(max(0.0, var)) * ann_scale
    return out


def align_higher_tf(
    base_bars: Sequence[Mapping[str, Any]],
    hi_bars: Sequence[Mapping[str, Any]],
    hi_values: Sequence[Any],
) -> List[Any]:
    """Strict causal alignment: higher-TF value visible only once hi_bar.close_ms <= base_bar.close_ms."""
    out: List[Any] = [None] * len(base_bars)
    j = -1
    n_hi = len(hi_bars)
    for i, bar in enumerate(base_bars):
        t_close = int(bar["close_ms"])
        while j + 1 < n_hi and int(hi_bars[j + 1]["close_ms"]) <= t_close:
            j += 1
        if j >= 0:
            out[i] = hi_values[j]
    return out


def split_completed_and_forming(
    raw_bars: Sequence[Mapping[str, Any]],
    now_ms: int,
) -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Exclude any still-forming bar (`close_ms > now_ms`) from strategy evaluation."""
    completed: List[Dict[str, Any]] = []
    forming: Optional[Dict[str, Any]] = None
    for b in raw_bars:
        bar = {
            "open_ms": int(b["open_ms"]),
            "close_ms": int(b["close_ms"]),
            "o": float(b["o"]),
            "h": float(b["h"]),
            "l": float(b["l"]),
            "c": float(b["c"]),
            "v": float(b.get("v", 0.0)),
        }
        if bar["close_ms"] <= now_ms:
            completed.append(bar)
        else:
            forming = bar
    return completed, forming


def evaluate_ema_trend_replay(
    bars_4h_raw: Sequence[Mapping[str, Any]],
    bars_1h_raw: Sequence[Mapping[str, Any]],
    bars_15m_raw: Sequence[Mapping[str, Any]],
    cfg: EmaTrendConfig,
    now_ms: Optional[int] = None,
    source_label: str = "Binance Futures Public Klines (Lighter 0bp fee model)",
) -> Dict[str, Any]:
    """Run causal live condition evaluation, position-independent entry signals, and paper replay."""
    cfg = cfg.normalized()
    ts_now = int(now_ms if now_ms is not None else time.time() * 1000)

    b4, forming_4h = split_completed_and_forming(bars_4h_raw, ts_now)
    b1, forming_1h = split_completed_and_forming(bars_1h_raw, ts_now)
    b15, forming_15m = split_completed_and_forming(bars_15m_raw, ts_now)

    market_meta = LIGHTER_ZERO_FEE_MARKETS[cfg.symbol]

    if len(b4) < 35 or len(b1) < 35 or len(b15) < 35:
        return {
            "ok": False,
            "read_only": True,
            "paper_only": True,
            "error": f"Insufficient completed candles for {cfg.symbol} (4h={len(b4)}, 1h={len(b1)}, 15m={len(b15)})",
            "server_time_ms": ts_now,
            "server_time_kst": format_kst_iso(ts_now),
            "config": asdict(cfg),
        }

    c4 = [b["c"] for b in b4]
    c1 = [b["c"] for b in b1]
    c15 = [b["c"] for b in b15]

    ema_fast_4h = compute_ema(c4, cfg.ema_fast)
    ema_slow_4h = compute_ema(c4, cfg.ema_slow)
    regime_4h = [1 if ema_fast_4h[i] > ema_slow_4h[i] else -1 for i in range(len(b4))]
    sep_4h = [
        (abs(ema_fast_4h[i] - ema_slow_4h[i]) / ema_slow_4h[i] * 100.0) if ema_slow_4h[i] > 0.0 else 0.0
        for i in range(len(b4))
    ]
    adx_4h = compute_adx(b4, 14)
    vol_4h = compute_realized_vol_4h(c4, VOL_LOOKBACK_4H_BARS)

    st4 = compute_macd_states(c4)
    st1 = compute_macd_states(c1)
    st15 = compute_macd_states(c15)

    # Strict causal alignment onto completed 15m grid
    a4_st = align_higher_tf(b15, b4, st4)
    a1_st = align_higher_tf(b15, b1, st1)
    a_reg = align_higher_tf(b15, b4, regime_4h)
    a_sep = align_higher_tf(b15, b4, sep_4h)
    a_adx = align_higher_tf(b15, b4, adx_4h)
    a_vol = align_higher_tf(b15, b4, vol_4h)
    a_efast = align_higher_tf(b15, b4, ema_fast_4h)
    a_eslow = align_higher_tf(b15, b4, ema_slow_4h)
    a_b4_open_s = align_higher_tf(b15, b4, [b["open_ms"] // 1000 for b in b4])

    # Determine lookback replay start boundary (preserving full warmup on indicators above)
    latest_close_ms = b15[-1]["close_ms"]
    window_start_ms = latest_close_ms - cfg.lookback_days * 86_400 * 1000
    start_idx = 0
    for idx, bar in enumerate(b15):
        if bar["open_ms"] >= window_start_ms:
            start_idx = idx
            break
    start_idx = max(start_idx, 30)

    # ── PASS 1: Position-independent entry_signals stream (MANDATORY AGENTS.md invariant) ──
    entry_signals: List[Dict[str, Any]] = []
    blocked_counter_trend_count = 0
    blocked_filter_count = 0
    signal_by_15m_idx: Dict[int, Dict[str, Any]] = {}

    for i in range(start_idx, len(b15)):
        s4, s1, s15 = a4_st[i], a1_st[i], st15[i]
        reg = a_reg[i]
        if s4 is None or s1 is None or s15 is None or reg is None:
            continue
        raw_dir = (
            1
            if (s4 in BUY_STATES and s1 in BUY_STATES and s15 in BUY_STATES)
            else (-1 if (s4 in SELL_STATES and s1 in SELL_STATES and s15 in SELL_STATES) else 0)
        )
        if raw_dir == 0:
            continue
        if cfg.use_ema_gate and raw_dir != reg:
            blocked_counter_trend_count += 1
            continue
        if cfg.use_adx_filter and float(a_adx[i] or 0.0) < cfg.min_adx:
            blocked_filter_count += 1
            continue
        if cfg.use_ema_sep and float(a_sep[i] or 0.0) < cfg.min_ema_sep_pct:
            blocked_filter_count += 1
            continue

        bar = b15[i]
        sig = {
            "id": f"sig:{cfg.symbol}:{bar['close_ms']}",
            "side": "LONG" if raw_dir == 1 else "SHORT",
            "dir": raw_dir,
            "time_15m_sec": bar["open_ms"] // 1000,
            "close_ms": bar["close_ms"],
            "time_kst": format_kst_iso(bar["close_ms"]),
            "time_4h_sec": int(a_b4_open_s[i]) if a_b4_open_s[i] is not None else (bar["open_ms"] // 1000),
            "price": round(bar["c"], 6),
            "states": {"4h": s4, "1h": s1, "15m": s15},
            "regime_4h": "LONG-ONLY" if reg == 1 else "SHORT-ONLY",
            "adx_4h": round(float(a_adx[i] or 0.0), 2),
            "ema_sep_pct": round(float(a_sep[i] or 0.0), 3),
            "vol_ann_pct": None if a_vol[i] is None else round(float(a_vol[i]), 2),
        }
        entry_signals.append(sig)
        signal_by_15m_idx[i] = sig

    # ── PASS 2: Separate Position-Aware Paper Simulator (with liquidation & trade-frequency stats) ──
    window_days = max(1.0 / 24.0, (b15[-1]["close_ms"] - b15[start_idx]["open_ms"]) / 86_400_000.0)
    fee = cfg.fee_bps_per_side / 10000.0

    def _run_sim(lev: float, collect_curves: bool = True) -> Dict[str, Any]:
        eq_usd = float(cfg.capital_usd)
        peak_eq_usd = eq_usd
        max_dd_pct = 0.0
        pos_dir = 0
        entry_px = 0.0
        entry_ts_ms = 0
        entry_time_4h_sec = 0
        entry_sig_id = ""
        pos_size_frac = 1.0
        pos_notional_usd = 0.0
        peak_fav_pct = 0.0
        cur_sl_pct: Optional[float] = None
        be_armed = False
        cool_until_ms = 0
        liquidation_count = 0
        total_hold_ms = 0

        sim_trades: List[Dict[str, Any]] = []
        eq_4h: Dict[int, float] = {}
        eq_15m: Dict[int, float] = {}
        # ~90% maintenance margin liquidation move (e.g., 18% adverse at 5x, 30% at 3x)
        liq_move_frac = (0.90 / lev) if lev > 1.0 else None

        for i in range(start_idx, len(b15)):
            bar = b15[i]
            px = bar["c"]
            hi = bar["h"]
            lo = bar["l"]
            ts = bar["close_ms"]
            reg = a_reg[i]

            if pos_dir != 0:
                exit_reason: Optional[str] = None
                exit_px = px
                eff_liq_move = (liq_move_frac / max(0.05, pos_size_frac)) if liq_move_frac is not None else None
                adv_move = (1.0 - lo / entry_px) if pos_dir == 1 else (hi / entry_px - 1.0)

                if eff_liq_move is not None and adv_move >= eff_liq_move:
                    exit_px = entry_px * (1.0 - eff_liq_move) if pos_dir == 1 else entry_px * (1.0 + eff_liq_move)
                    exit_reason = "LIQUIDATION"
                    liquidation_count += 1
                elif pos_dir == 1:
                    fav = (hi / entry_px - 1.0) * 100.0
                    if fav > peak_fav_pct:
                        peak_fav_pct = fav
                    if cur_sl_pct is not None:
                        stop_px = entry_px * (1.0 - cur_sl_pct / 100.0)
                        if lo <= stop_px:
                            exit_px = stop_px
                            exit_reason = "BREAKEVEN_STOP" if be_armed else "HARD_SL"
                    if exit_reason is None and cfg.use_breakeven and peak_fav_pct >= cfg.be_trigger_pct:
                        be_armed = True
                        target_sl = -cfg.be_lock_pct
                        cur_sl_pct = target_sl if cur_sl_pct is None else min(cur_sl_pct, target_sl)
                    if exit_reason is None and cfg.use_ema_gate and reg == -1:
                        exit_px = px
                        exit_reason = "EMA_REGIME_FLIP"
                else:
                    fav = (1.0 - lo / entry_px) * 100.0
                    if fav > peak_fav_pct:
                        peak_fav_pct = fav
                    if cur_sl_pct is not None:
                        stop_px = entry_px * (1.0 + cur_sl_pct / 100.0)
                        if hi >= stop_px:
                            exit_px = stop_px
                            exit_reason = "BREAKEVEN_STOP" if be_armed else "HARD_SL"
                    if exit_reason is None and cfg.use_breakeven and peak_fav_pct >= cfg.be_trigger_pct:
                        be_armed = True
                        target_sl = -cfg.be_lock_pct
                        cur_sl_pct = target_sl if cur_sl_pct is None else min(cur_sl_pct, target_sl)
                    if exit_reason is None and cfg.use_ema_gate and reg == 1:
                        exit_px = px
                        exit_reason = "EMA_REGIME_FLIP"

                if exit_reason is not None:
                    eq_before = eq_usd
                    if exit_reason == "LIQUIDATION":
                        raw_ret = -1.0 / max(0.05, lev * pos_size_frac)
                        net_ret = raw_ret
                        pnl_usd = -eq_before
                        eq_usd = 0.0
                    else:
                        raw_ret = (exit_px / entry_px - 1.0) if pos_dir == 1 else (1.0 - exit_px / entry_px)
                        net_ret = raw_ret - 2.0 * fee
                        pnl_usd = eq_before * net_ret * lev * pos_size_frac
                        eq_usd = max(0.0, eq_before + pnl_usd)
                    total_hold_ms += max(0, ts - entry_ts_ms)
                    if exit_reason == "HARD_SL" and net_ret < 0.0 and cfg.use_cooldown and cfg.cooldown_hours > 0.0:
                        cool_until_ms = ts + int(round(cfg.cooldown_hours * 3600.0 * 1000.0))
                    sim_trades.append({
                        "id": f"trd:{len(sim_trades) + 1}",
                        "signal_id": entry_sig_id,
                        "side": "LONG" if pos_dir == 1 else "SHORT",
                        "status": "CLOSED",
                        "entry_time_ms": entry_ts_ms,
                        "entry_time_kst": format_kst_iso(entry_ts_ms),
                        "entry_time_4h_sec": entry_time_4h_sec,
                        "entry_price": round(entry_px, 6),
                        "exit_time_ms": ts,
                        "exit_time_kst": format_kst_iso(ts),
                        "exit_time_4h_sec": int(a_b4_open_s[i]) if a_b4_open_s[i] is not None else (bar["open_ms"] // 1000),
                        "exit_price": round(exit_px, 6),
                        "exit_reason": exit_reason,
                        "size_pct": round(pos_size_frac * 100.0, 1),
                        "notional_usd": round(pos_notional_usd, 2),
                        "peak_fav_pct": round(peak_fav_pct, 2),
                        "net_ret_pct": round((pnl_usd / eq_before * 100.0) if eq_before > 0 else 0.0, 3),
                        "unlevered_ret_pct": round(net_ret * 100.0, 3),
                        "pnl_usd": round(pnl_usd, 2),
                        "equity_after_usd": round(eq_usd, 2),
                        "hold_days": round(max(0, ts - entry_ts_ms) / 86_400_000.0, 2),
                        "intrabar_stop_hypothetical": exit_reason in ("HARD_SL", "BREAKEVEN_STOP", "LIQUIDATION"),
                    })
                    pos_dir = 0
                    cur_sl_pct = None
                    be_armed = False

            sig = signal_by_15m_idx.get(i)
            if pos_dir == 0 and sig is not None and eq_usd > 1.0 and ts >= cool_until_ms:
                pos_dir = int(sig["dir"])
                entry_px = px
                entry_ts_ms = ts
                entry_time_4h_sec = int(sig["time_4h_sec"])
                entry_sig_id = str(sig["id"])
                peak_fav_pct = 0.0
                be_armed = False
                cur_sl_pct = cfg.sl_pct if cfg.use_hard_sl else None
                vol_now = a_vol[i]
                if cfg.use_vol_target and vol_now is not None and vol_now > 1.0:
                    pos_size_frac = min(1.0, cfg.vol_target_pct / float(vol_now))
                else:
                    pos_size_frac = 1.0
                pos_notional_usd = eq_usd * lev * pos_size_frac

            mtm_usd = eq_usd
            if pos_dir != 0:
                ur = ((px / entry_px - 1.0) if pos_dir == 1 else (1.0 - px / entry_px)) - fee
                mtm_usd = max(0.0, eq_usd + eq_usd * ur * lev * pos_size_frac)
                adv_px = lo if pos_dir == 1 else hi
                adv_ur = ((adv_px / entry_px - 1.0) if pos_dir == 1 else (1.0 - adv_px / entry_px)) - fee
                adv_mtm = max(0.0, eq_usd + eq_usd * adv_ur * lev * pos_size_frac)
                if peak_eq_usd > 0.0:
                    max_dd_pct = min(max_dd_pct, (adv_mtm / peak_eq_usd - 1.0) * 100.0)
            peak_eq_usd = max(peak_eq_usd, mtm_usd)
            if peak_eq_usd > 0.0:
                max_dd_pct = min(max_dd_pct, (mtm_usd / peak_eq_usd - 1.0) * 100.0)

            if collect_curves:
                t4_sec = int(a_b4_open_s[i]) if a_b4_open_s[i] is not None else (bar["open_ms"] // 1000)
                eq_4h[t4_sec] = round(mtm_usd, 2)
                eq_15m[bar["open_ms"] // 1000] = round(mtm_usd, 2)

        sim_open: Optional[Dict[str, Any]] = None
        last_px = b15[-1]["c"]
        if pos_dir != 0:
            ur = ((last_px / entry_px - 1.0) if pos_dir == 1 else (1.0 - last_px / entry_px)) - fee
            unreal_usd = max(-eq_usd, eq_usd * ur * lev * pos_size_frac)
            open_hold_ms = max(0, b15[-1]["close_ms"] - entry_ts_ms)
            total_hold_ms += open_hold_ms
            stop_price = None
            if cur_sl_pct is not None:
                stop_price = round(entry_px * (1.0 - cur_sl_pct / 100.0) if pos_dir == 1 else entry_px * (1.0 + cur_sl_pct / 100.0), 6)
            sim_open = {
                "side": "LONG" if pos_dir == 1 else "SHORT",
                "entry_time_ms": entry_ts_ms,
                "entry_time_kst": format_kst_iso(entry_ts_ms),
                "entry_price": round(entry_px, 6),
                "mark_price": round(last_px, 6),
                "size_pct": round(pos_size_frac * 100.0, 1),
                "notional_usd": round(pos_notional_usd, 2),
                "peak_fav_pct": round(peak_fav_pct, 2),
                "breakeven_armed": be_armed,
                "active_stop_price": stop_price,
                "hold_days": round(open_hold_ms / 86_400_000.0, 2),
                "unrealized_pnl_usd": round(unreal_usd, 2),
                "unrealized_ret_pct": round(ur * 100.0 * lev * pos_size_frac, 3),
            }

        final_eq = max(0.0, eq_usd + (sim_open["unrealized_pnl_usd"] if sim_open else 0.0))
        sim_wins = [t for t in sim_trades if t["pnl_usd"] > 0]
        sim_losses = [t for t in sim_trades if t["pnl_usd"] <= 0]
        g_win = sum(t["pnl_usd"] for t in sim_wins)
        g_loss = abs(sum(t["pnl_usd"] for t in sim_losses))
        pf = round(g_win / g_loss, 2) if g_loss > 0 else (99.99 if g_win > 0 else 0.0)
        total_entries = len(sim_trades) + (1 if sim_open else 0)
        tpm = round(total_entries / (window_days / 30.4375), 2)
        tpw = round(total_entries / (window_days / 7.0), 2)
        avg_hold_days = round((total_hold_ms / total_entries) / 86_400_000.0, 2) if total_entries > 0 else 0.0
        avg_days_between = round(window_days / total_entries, 1) if total_entries > 0 else None

        return {
            "leverage": lev,
            "trades": sim_trades,
            "open_position": sim_open,
            "eq_by_4h_sec": eq_4h,
            "eq_by_15m_sec": eq_15m,
            "cool_until_ms": cool_until_ms,
            "final_eq_usd": final_eq,
            "total_return_pct": round((final_eq / cfg.capital_usd - 1.0) * 100.0, 2),
            "net_pnl_usd": round(final_eq - cfg.capital_usd, 2),
            "max_drawdown_pct": round(max_dd_pct, 2),
            "wins": sim_wins,
            "losses": sim_losses,
            "win_rate_pct": round(len(sim_wins) / len(sim_trades) * 100.0, 1) if sim_trades else 0.0,
            "profit_factor": pf,
            "liquidation_count": liquidation_count,
            "total_entries": total_entries,
            "trades_per_month": tpm,
            "trades_per_week": tpw,
            "avg_hold_days": avg_hold_days,
            "avg_days_between_trades": avg_days_between,
            "window_days": round(window_days, 1),
        }

    primary_sim = _run_sim(cfg.leverage, collect_curves=True)
    last_px = b15[-1]["c"]
    trades = primary_sim["trades"]
    open_position = primary_sim["open_position"]
    eq_by_4h_sec = primary_sim["eq_by_4h_sec"]
    eq_by_15m_sec = primary_sim["eq_by_15m_sec"]
    cool_until_ms = primary_sim["cool_until_ms"]
    final_eq_usd = primary_sim["final_eq_usd"]
    max_dd_pct = primary_sim["max_drawdown_pct"]
    wins = primary_sim["wins"]
    losses = primary_sim["losses"]
    profit_factor = primary_sim["profit_factor"]

    # Always compute 1x, 2x, 3x, and 5x leverage stats side-by-side (including liquidation count & frequency)
    leverage_comparison: List[Dict[str, Any]] = []
    for cmp_lev in (1.0, 2.0, 3.0, 5.0):
        sim = primary_sim if abs(cmp_lev - cfg.leverage) < 1e-6 else _run_sim(cmp_lev, collect_curves=False)
        leverage_comparison.append({
            "leverage": cmp_lev,
            "is_active": abs(cmp_lev - cfg.leverage) < 1e-6,
            "final_equity_usd": round(sim["final_eq_usd"], 2),
            "total_return_pct": sim["total_return_pct"],
            "net_pnl_usd": sim["net_pnl_usd"],
            "max_drawdown_pct": sim["max_drawdown_pct"],
            "total_entries": sim["total_entries"],
            "closed_trades": len(sim["trades"]),
            "has_open_position": sim["open_position"] is not None,
            "trades_per_month": sim["trades_per_month"],
            "avg_hold_days": sim["avg_hold_days"],
            "win_rate_pct": sim["win_rate_pct"],
            "liquidation_count": sim["liquidation_count"],
        })

    # ── Synchronized Chart Series (exact ordered timestamps on 4H and 15m grids) ──
    chart_4h_start_ms = b15[start_idx]["open_ms"] - 86_400 * 1000
    chart_4h: List[Dict[str, Any]] = []
    last_eq_val = round(float(cfg.capital_usd), 2)
    for idx, bar in enumerate(b4):
        if bar["open_ms"] < chart_4h_start_ms:
            continue
        t_sec = bar["open_ms"] // 1000
        if t_sec in eq_by_4h_sec:
            last_eq_val = eq_by_4h_sec[t_sec]
        chart_4h.append({
            "time": t_sec,
            "open": round(bar["o"], 6),
            "high": round(bar["h"], 6),
            "low": round(bar["l"], 6),
            "close": round(bar["c"], 6),
            "ema_fast": round(ema_fast_4h[idx], 6),
            "ema_slow": round(ema_slow_4h[idx], 6),
            "regime": regime_4h[idx],
            "adx": round(adx_4h[idx], 2),
            "vol_ann_pct": None if vol_4h[idx] is None else round(vol_4h[idx], 2),
            "equity_usd": last_eq_val,
        })

    chart_15m_start = max(start_idx, len(b15) - 400)
    chart_15m: List[Dict[str, Any]] = []
    last_15m_eq = round(float(cfg.capital_usd), 2)
    for idx in range(chart_15m_start, len(b15)):
        bar = b15[idx]
        t_sec = bar["open_ms"] // 1000
        if t_sec in eq_by_15m_sec:
            last_15m_eq = eq_by_15m_sec[t_sec]
        ef = a_efast[idx]
        es = a_eslow[idx]
        chart_15m.append({
            "time": t_sec,
            "open": round(bar["o"], 6),
            "high": round(bar["h"], 6),
            "low": round(bar["l"], 6),
            "close": round(bar["c"], 6),
            "ema_fast": None if ef is None else round(float(ef), 6),
            "ema_slow": None if es is None else round(float(es), 6),
            "regime": a_reg[idx],
            "equity_usd": last_15m_eq,
        })

    # ── Latest Completed Bar Live Strategy Verdict & Sizing Calculator ──
    last_i = len(b15) - 1
    lat_s4 = a4_st[last_i]
    lat_s1 = a1_st[last_i]
    lat_s15 = st15[last_i]
    lat_reg = int(a_reg[last_i] or regime_4h[-1])
    lat_adx = float(a_adx[last_i] if a_adx[last_i] is not None else adx_4h[-1])
    lat_sep = float(a_sep[last_i] if a_sep[last_i] is not None else sep_4h[-1])
    lat_vol = a_vol[last_i] if a_vol[last_i] is not None else vol_4h[-1]
    lat_efast = float(a_efast[last_i] if a_efast[last_i] is not None else ema_fast_4h[-1])
    lat_eslow = float(a_eslow[last_i] if a_eslow[last_i] is not None else ema_slow_4h[-1])

    lat_raw = (
        1
        if (lat_s4 in BUY_STATES and lat_s1 in BUY_STATES and lat_s15 in BUY_STATES)
        else (-1 if (lat_s4 in SELL_STATES and lat_s1 in SELL_STATES and lat_s15 in SELL_STATES) else 0)
    )
    rec_size_frac = (
        min(1.0, cfg.vol_target_pct / float(lat_vol))
        if (cfg.use_vol_target and lat_vol is not None and lat_vol > 1.0)
        else 1.0
    )
    rec_notional_usd = round(cfg.capital_usd * cfg.leverage * rec_size_frac, 2)
    in_cooldown = bool(cfg.use_cooldown and ts_now < cool_until_ms)
    cooldown_rem_h = max(0.0, (cool_until_ms - ts_now) / 3600000.0) if in_cooldown else 0.0

    eval_bar_kst = format_kst_iso(b15[-1]["close_ms"])
    conditions = [
        {
            "key": "macd_3tf",
            "label": "3-TF MACD 8-State Consensus (4H + 1H + 15m)",
            "optional": False,
            "source": "PAPER",
            "evaluated_at_kst": eval_bar_kst,
            "status": "PASS" if lat_raw != 0 else "WAITING",
            "value": f"4H={lat_s4} · 1H={lat_s1} · 15m={lat_s15}",
            "threshold": "All 3 in BUY {S2,S3,S6} or SELL {S5,S7,S8}",
        },
        {
            "key": "ema_gate",
            "label": f"4H EMA({cfg.ema_fast}/{cfg.ema_slow}) Macro Trend Gate",
            "optional": True,
            "enabled": cfg.use_ema_gate,
            "source": "PAPER",
            "evaluated_at_kst": format_kst_iso(b4[-1]["close_ms"]),
            "status": (
                "OFF"
                if not cfg.use_ema_gate
                else ("PASS" if (lat_raw != 0 and lat_raw == lat_reg) else "WAITING")
            ),
            "value": f"{'LONG-ONLY' if lat_reg == 1 else 'SHORT-ONLY'} (EMA{cfg.ema_fast}={lat_efast:,.2f} vs EMA{cfg.ema_slow}={lat_eslow:,.2f})",
            "threshold": "Signal direction must match 4H EMA regime",
        },
        {
            "key": "hard_sl",
            "label": f"Intrabar Hard Stop-Loss (-{cfg.sl_pct:.1f}%)",
            "optional": True,
            "enabled": cfg.use_hard_sl,
            "source": "PAPER",
            "evaluated_at_kst": eval_bar_kst,
            "status": "OFF" if not cfg.use_hard_sl else ("PASS" if open_position else "N/A"),
            "value": (
                f"Active stop @ ${open_position['active_stop_price']:,.2f}"
                if (open_position and open_position.get("active_stop_price"))
                else "No open paper position"
            ),
            "threshold": f"-{cfg.sl_pct:.1f}% from entry (hypothetical intrabar 15m stop)",
        },
        {
            "key": "vol_target",
            "label": f"Optional 7d Vol-Target Sizing ({cfg.vol_target_pct:.0f}% ann)",
            "optional": True,
            "enabled": cfg.use_vol_target,
            "source": "PAPER",
            "evaluated_at_kst": format_kst_iso(b4[-1]["close_ms"]),
            "status": "OFF" if not cfg.use_vol_target else ("UNAVAILABLE" if lat_vol is None else "PASS"),
            "value": (
                f"7d Vol={lat_vol:.1f}% → {rec_size_frac * 100.0:.0f}% size (${rec_notional_usd:,.0f})"
                if lat_vol is not None
                else "Insufficient 4H bars"
            ),
            "threshold": (
                f"size = min(100%, {cfg.vol_target_pct:.0f}% / 7d_vol)"
                if cfg.use_vol_target
                else "OFF (100% full aggressive sizing)"
            ),
        },
        {
            "key": "breakeven",
            "label": f"Optional Breakeven Ratchet (+{cfg.be_trigger_pct:.1f}% → +{cfg.be_lock_pct:.1f}%)",
            "optional": True,
            "enabled": cfg.use_breakeven,
            "source": "PAPER",
            "evaluated_at_kst": eval_bar_kst,
            "status": (
                "OFF"
                if not cfg.use_breakeven
                else (
                    "N/A"
                    if not open_position
                    else ("PASS" if open_position["breakeven_armed"] else "WAITING")
                )
            ),
            "value": (
                f"Peak +{open_position['peak_fav_pct']:.2f}% ({'ARMED' if open_position['breakeven_armed'] else 'not reached'})"
                if open_position
                else "OFF (let winners ride to 4H EMA flip)"
            ),
            "threshold": f"Move SL to +{cfg.be_lock_pct:.1f}% once peak gain ≥ +{cfg.be_trigger_pct:.1f}%",
        },
        {
            "key": "cooldown",
            "label": f"Optional Post-Stop Cooldown ({cfg.cooldown_hours:.0f}h)",
            "optional": True,
            "enabled": cfg.use_cooldown,
            "source": "PAPER",
            "evaluated_at_kst": eval_bar_kst,
            "status": "OFF" if not cfg.use_cooldown else ("WAITING" if in_cooldown else "PASS"),
            "value": f"Cooling ({cooldown_rem_h:.1f}h left)" if in_cooldown else ("Clear (fills allowed)" if cfg.use_cooldown else "OFF (immediate re-entry)"),
            "threshold": f"Suppress simulated re-entry for {cfg.cooldown_hours:.0f}h after HARD_SL (never suppresses entry_signals)",
        },
        {
            "key": "adx_filter",
            "label": f"Optional 4H ADX(14) ≥ {cfg.min_adx:.1f}",
            "optional": True,
            "enabled": cfg.use_adx_filter,
            "source": "PAPER",
            "evaluated_at_kst": format_kst_iso(b4[-1]["close_ms"]),
            "status": "OFF" if not cfg.use_adx_filter else ("PASS" if lat_adx >= cfg.min_adx else "WAITING"),
            "value": f"ADX={lat_adx:.1f}",
            "threshold": f"≥ {cfg.min_adx:.1f}",
        },
        {
            "key": "ema_sep",
            "label": f"Optional 4H EMA Separation ≥ {cfg.min_ema_sep_pct:.1f}%",
            "optional": True,
            "enabled": cfg.use_ema_sep,
            "source": "PAPER",
            "evaluated_at_kst": format_kst_iso(b4[-1]["close_ms"]),
            "status": "OFF" if not cfg.use_ema_sep else ("PASS" if lat_sep >= cfg.min_ema_sep_pct else "WAITING"),
            "value": f"{lat_sep:.2f}%",
            "threshold": f"≥ {cfg.min_ema_sep_pct:.1f}%",
        },
    ]

    safeguards = [
        {
            "key": "PAPER_ONLY_NO_LIVE_ORDERS",
            "status": "PASS",
            "detail": "Read-only paper replay & signal monitor. No order-submission endpoint exists on this tab.",
        },
        {
            "key": "COMPLETED_CANDLE_ONLY",
            "status": "PASS",
            "detail": f"Evaluates strictly closed bars (latest closed 15m: {eval_bar_kst}; forming bar excluded).",
        },
        {
            "key": "LIGHTER_0BP_MARKET",
            "status": "PASS",
            "detail": f"{cfg.symbol} verified Lighter 0 bp perpetual (market_id={market_meta['lighter_market_id']}). Replay fee={cfg.fee_bps_per_side:.1f} bp/side.",
        },
        {
            "key": "ALT_LEVERAGE_RISK",
            "status": "WARN" if (market_meta["is_alt"] and cfg.leverage > 1.0) else "PASS",
            "detail": (
                f"CAUTION: {cfg.symbol} at {cfg.leverage:.1f}× — 4-year backtest showed >1× leverage HURT alts (SOL/XRP/DOGE) and caused wipeouts at 5×."
                if (market_meta["is_alt"] and cfg.leverage > 1.0)
                else f"{cfg.symbol} at {cfg.leverage:.1f}× gross leverage."
            ),
        },
        {
            "key": "HIGH_LEVERAGE_SL_DRAG",
            "status": "WARN" if cfg.leverage >= 3.0 else "PASS",
            "detail": (
                f"HIGH LEVERAGE ({cfg.leverage:.1f}×): each -{cfg.sl_pct:.1f}% stop-loss costs -{cfg.sl_pct * cfg.leverage:.1f}% equity (liquidation at ~{90.0 / cfg.leverage:.1f}% adverse move)."
                if cfg.leverage >= 3.0
                else f"Leverage {cfg.leverage:.1f}× (each -{cfg.sl_pct:.1f}% stop-loss costs -{cfg.sl_pct * cfg.leverage:.1f}% equity)."
            ),
        },
    ]

    return {
        "ok": True,
        "read_only": True,
        "paper_only": True,
        "symbol": cfg.symbol,
        "binance_symbol": market_meta["binance"],
        "lighter_market_id": market_meta["lighter_market_id"],
        "symbol_name": market_meta["name"],
        "is_alt": market_meta["is_alt"],
        "server_time_ms": ts_now,
        "server_time_kst": format_kst_iso(ts_now),
        "latest_completed_15m_ms": b15[-1]["close_ms"],
        "latest_completed_15m_kst": eval_bar_kst,
        "latest_completed_4h_ms": b4[-1]["close_ms"],
        "latest_completed_4h_kst": format_kst_iso(b4[-1]["close_ms"]),
        "latest_forming_15m_kst": format_kst_iso(forming_15m["open_ms"]) if forming_15m else None,
        "latest_forming_price": round(forming_15m["c"], 6) if forming_15m else round(last_px, 6),
        "latest_completed_price": round(last_px, 6),
        "data_age_ms": max(0, ts_now - b15[-1]["close_ms"]),
        "source": source_label,
        "config": asdict(cfg),
        "live_signal": {
            "regime_4h": "LONG-ONLY" if lat_reg == 1 else "SHORT-ONLY",
            "ema_fast_4h": round(lat_efast, 6),
            "ema_slow_4h": round(lat_eslow, 6),
            "ema_sep_pct": round(lat_sep, 3),
            "adx_4h": round(lat_adx, 2),
            "vol_7d_ann_pct": None if lat_vol is None else round(float(lat_vol), 2),
            "states": {"4h": lat_s4, "1h": lat_s1, "15m": lat_s15},
            "macd_consensus": "LONG" if lat_raw == 1 else ("SHORT" if lat_raw == -1 else "NEUTRAL"),
            "recommended_size_pct": round(rec_size_frac * 100.0, 1),
            "recommended_notional_usd": rec_notional_usd,
            "in_cooldown": in_cooldown,
            "cooldown_remaining_hours": round(cooldown_rem_h, 1),
        },
        "conditions": conditions,
        "safeguards": safeguards,
        "summary": {
            "capital_usd": round(cfg.capital_usd, 2),
            "final_equity_usd": round(final_eq_usd, 2),
            "total_return_pct": round((final_eq_usd / cfg.capital_usd - 1.0) * 100.0, 2),
            "net_pnl_usd": round(final_eq_usd - cfg.capital_usd, 2),
            "max_drawdown_pct": round(max_dd_pct, 2),
            "entry_signal_count": len(entry_signals),
            "blocked_counter_trend_count": blocked_counter_trend_count,
            "blocked_filter_count": blocked_filter_count,
            "simulated_trade_count": len(trades),
            "total_entries": primary_sim["total_entries"],
            "window_days": primary_sim["window_days"],
            "trades_per_month": primary_sim["trades_per_month"],
            "trades_per_week": primary_sim["trades_per_week"],
            "avg_hold_days": primary_sim["avg_hold_days"],
            "avg_days_between_trades": primary_sim["avg_days_between_trades"],
            "liquidation_count": primary_sim["liquidation_count"],
            "win_count": len(wins),
            "loss_count": len(losses),
            "win_rate_pct": round(len(wins) / len(trades) * 100.0, 1) if trades else 0.0,
            "profit_factor": profit_factor,
            "has_open_position": open_position is not None,
        },
        "leverage_comparison": leverage_comparison,
        "open_position": open_position,
        "entry_signals": entry_signals[-250:],
        "trades": list(reversed(trades))[:120],
        "chart_4h": chart_4h,
        "chart_15m": chart_15m,
    }


def _http_get_json(url: str, timeout: float = 12.0) -> Any:
    ctx = ssl.create_default_context()
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "User-Agent": "SKHynix-EmaTrendEngine/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        raw = resp.read()
        if resp.headers.get("Content-Encoding", "").lower() == "gzip":
            raw = gzip.decompress(raw)
        return json.loads(raw.decode("utf-8"))


INTERVAL_MS: Dict[str, int] = {
    "15m": 15 * 60 * 1000,
    "1h": 60 * 60 * 1000,
    "4h": 4 * 60 * 60 * 1000,
}


def _parse_klines_rows(rows: Any) -> List[Dict[str, Any]]:
    if not isinstance(rows, list) or not rows:
        return []
    return [
        {
            "open_ms": int(r[0]),
            "o": float(r[1]),
            "h": float(r[2]),
            "l": float(r[3]),
            "c": float(r[4]),
            "v": float(r[5]),
            "close_ms": int(r[6]),
        }
        for r in rows
    ]


def fetch_binance_klines(
    binance_symbol: str,
    interval: str,
    total_bars: int,
    base_url: str = BINANCE_FAPI_KLINES,
) -> List[Dict[str, Any]]:
    """Fetch `total_bars` recent klines in chronological order using parallelized chunk requests."""
    max_per_call = 1500 if "fapi.binance.com" in base_url else 1000
    target = max(1, int(total_bars))
    interval_ms = INTERVAL_MS.get(interval)

    chunks: List[List[Dict[str, Any]]] = []
    if interval_ms is not None and target > max_per_call:
        now_ms = int(time.time() * 1000)
        step_bars = max(1, max_per_call - 2)  # 2-bar overlap guarantees zero gaps
        n_chunks = int(math.ceil(target / float(step_bars)))
        specs: List[Tuple[int, Optional[int]]] = []
        for idx in range(n_chunks):
            end_ms = None if idx == 0 else (now_ms - idx * step_bars * interval_ms)
            specs.append((max_per_call, end_ms))

        def _fetch_one(spec: Tuple[int, Optional[int]]) -> List[Dict[str, Any]]:
            lim, ems = spec
            params: Dict[str, Any] = {
                "symbol": binance_symbol,
                "interval": interval,
                "limit": lim,
            }
            if ems is not None:
                params["endTime"] = ems
            url = f"{base_url}?{urllib.parse.urlencode(params)}"
            return _parse_klines_rows(_http_get_json(url, timeout=8.0))

        with ThreadPoolExecutor(max_workers=min(6, n_chunks)) as pool:
            chunks = list(pool.map(_fetch_one, specs))
    else:
        remaining = target
        end_time_ms: Optional[int] = None
        while remaining > 0:
            limit = min(max_per_call, remaining)
            params = {
                "symbol": binance_symbol,
                "interval": interval,
                "limit": limit,
            }
            if end_time_ms is not None:
                params["endTime"] = end_time_ms
            url = f"{base_url}?{urllib.parse.urlencode(params)}"
            parsed = _parse_klines_rows(_http_get_json(url, timeout=8.0))
            if not parsed:
                break
            chunks.append(parsed)
            if len(parsed) < limit:
                break
            end_time_ms = parsed[0]["open_ms"] - 1
            remaining -= len(parsed)

    out: List[Dict[str, Any]] = []
    seen_open: set[int] = set()
    for ch in chunks:
        for b in ch:
            if b["open_ms"] not in seen_open:
                seen_open.add(b["open_ms"])
                out.append(b)
    out.sort(key=lambda b: b["open_ms"])
    return out


class EmaTrendEngine:
    """On-demand cached market data + replay engine (zero 24/7 background thread)."""

    def __init__(self, cache_ttl_seconds: float = CACHE_TTL_SECONDS) -> None:
        self.cache_ttl_seconds = float(cache_ttl_seconds)
        self._lock = threading.Lock()
        self._cache: Dict[Tuple[str, int], Dict[str, Any]] = {}

    def _fetch_all_tfs(self, bn_sym: str, n_4h: int, n_1h: int, n_15m: int, base_url: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
        with ThreadPoolExecutor(max_workers=3) as pool:
            f4 = pool.submit(fetch_binance_klines, bn_sym, "4h", n_4h, base_url)
            f1 = pool.submit(fetch_binance_klines, bn_sym, "1h", n_1h, base_url)
            f15 = pool.submit(fetch_binance_klines, bn_sym, "15m", n_15m, base_url)
            return f4.result(), f1.result(), f15.result()

    def _fetch_bars(self, symbol: str, lookback_days: int) -> Dict[str, Any]:
        meta = LIGHTER_ZERO_FEE_MARKETS[symbol]
        bn_sym = meta["binance"]
        n_4h = max(320, lookback_days * 6 + 240)
        n_1h = max(400, lookback_days * 24 + 120)
        n_15m = lookback_days * 96 + 120

        source_label = "Binance Futures Public Klines (Lighter 0bp fee model)"
        try:
            b4, b1, b15 = self._fetch_all_tfs(bn_sym, n_4h, n_1h, n_15m, BINANCE_FAPI_KLINES)
        except Exception as exc:
            logger.warning("EmaTrendEngine futures kline fetch failed for %s (%s); falling back to spot", bn_sym, exc)
            source_label = "Binance Spot Public Klines (fallback; Lighter 0bp fee model)"
            b4, b1, b15 = self._fetch_all_tfs(bn_sym, n_4h, n_1h, n_15m, BINANCE_SPOT_KLINES)

        return {
            "fetched_at": time.monotonic(),
            "fetched_at_ms": int(time.time() * 1000),
            "source_label": source_label,
            "b4": b4,
            "b1": b1,
            "b15": b15,
        }

    def get_replay(self, cfg: EmaTrendConfig, force_refresh: bool = False) -> Dict[str, Any]:
        norm = cfg.normalized()
        key = (norm.symbol, norm.lookback_days)
        now_mono = time.monotonic()

        cached: Optional[Dict[str, Any]] = None
        stale_fallback: Optional[Dict[str, Any]] = None
        with self._lock:
            # Prefer exact match or any larger cached lookback for the same symbol
            candidates = [
                (lb, ent)
                for (sym, lb), ent in self._cache.items()
                if sym == norm.symbol and lb >= norm.lookback_days
            ]
            candidates.sort(key=lambda item: float(item[1]["fetched_at"]), reverse=True)
            if candidates:
                stale_fallback = candidates[0][1]
                if not force_refresh:
                    for _, ent in candidates:
                        if (now_mono - float(ent["fetched_at"])) < self.cache_ttl_seconds:
                            cached = ent
                            break

        served_stale = False
        stale_warning: Optional[str] = None
        if cached is None:
            t0 = time.monotonic()
            try:
                fetched = self._fetch_bars(norm.symbol, norm.lookback_days)
                fetched["fetch_ms"] = int(round((time.monotonic() - t0) * 1000.0))
                with self._lock:
                    if len(self._cache) >= 5 and key not in self._cache:
                        oldest_key = min(self._cache.keys(), key=lambda k: float(self._cache[k]["fetched_at"]))
                        self._cache.pop(oldest_key, None)
                    self._cache[key] = fetched
                    cached = fetched
            except Exception as exc:
                if stale_fallback is None:
                    raise
                logger.warning("EmaTrendEngine refresh failed for %s (%s); serving stale cache", norm.symbol, exc)
                cached = stale_fallback
                served_stale = True
                stale_warning = f"Live kline refresh failed ({exc}); showing cached bars"

        result = evaluate_ema_trend_replay(
            cached["b4"],
            cached["b1"],
            cached["b15"],
            norm,
            now_ms=int(time.time() * 1000),
            source_label=str(cached.get("source_label") or ""),
        )
        result["cache_age_ms"] = max(0, int(time.time() * 1000) - int(cached["fetched_at_ms"]))
        result["fetch_duration_ms"] = int(cached.get("fetch_ms", 0))
        result["stale"] = served_stale
        if stale_warning:
            result["warning"] = stale_warning
        return result
