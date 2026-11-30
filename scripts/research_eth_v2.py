#!/usr/bin/env python3
"""Research a cost-aware, regime-aware execution policy for Tab 11.

The Ridge forecast stream is computed once with matured labels only. Candidate
execution policies are ranked on chronological development data. The newest six
months remain untouched until the ranked development shortlist is final.

This script only reads public candle JSON. It never contacts an exchange or an
order endpoint and cannot enable the live bot.
"""

from __future__ import annotations

import argparse
import itertools
import math
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend import causal_ridge
from scripts.research_eth_improvement import (
    HALF_YEAR_SECONDS,
    correlation,
    fold_boundaries,
    load_rows,
    rank_ic,
    ranks,
)


@dataclass(frozen=True)
class Policy:
    direction: str
    confidence_pct: float
    uncertainty_sigma: float
    daily_filter: bool
    daily_ma_period: int
    regime: str
    max_vol_percentile: float
    min_hold_bars: int
    continuation: str
    volatility_sizing: bool

    def label(self) -> str:
        daily = f"dMA{self.daily_ma_period}" if self.daily_filter else "daily-off"
        sizing = "vol-size" if self.volatility_sizing else "fixed-size"
        return (
            f"{self.direction},conf{self.confidence_pct:g},cost+{self.uncertainty_sigma:g}sigma,"
            f"{daily},{self.regime},volq<={self.max_vol_percentile:g},"
            f"hold{self.min_hold_bars},continue:{self.continuation},{sizing}"
        )


def rolling_regime(bars: Sequence[Dict[str, Any]], lookback: int = 60, rank_window: int = 365) -> List[Dict[str, float]]:
    """Return strictly trailing return-autocorrelation and volatility percentiles."""
    returns = [0.0]
    for idx in range(1, len(bars)):
        returns.append(math.log(float(bars[idx]["close"]) / float(bars[idx - 1]["close"])) * 10_000.0)
    vol: List[float] = [0.0] * len(bars)
    rho: List[float] = [0.0] * len(bars)
    for idx in range(lookback, len(bars)):
        window = returns[idx - lookback + 1 : idx + 1]
        vol[idx] = statistics.stdev(window)
        rho[idx] = correlation(window[1:], window[:-1])
    out: List[Dict[str, float]] = []
    for idx in range(len(bars)):
        start = max(lookback, idx - rank_window + 1)
        history = [value for value in vol[start : idx + 1] if value > 0]
        percentile = (
            sum(1 for value in history if value <= vol[idx]) / len(history)
            if history and vol[idx] > 0
            else 1.0
        )
        out.append({"rho": rho[idx], "vol_bps": vol[idx], "vol_percentile": percentile})
    return out


def policy_grid() -> Iterable[Policy]:
    # Deliberately modest grid: every dimension has an economic interpretation.
    for values in itertools.product(
        ("long_only", "two_way"),
        (0.0, 50.0),
        (0.0, 0.05, 0.10, 0.15),
        (False, True),
        (20, 100),
        ("all", "mean_reverting", "trending"),
        (0.85, 1.0),
        (3, 6, 12),
        ("entry", "fixed"),
        (False, True),
    ):
        policy = Policy(*values)
        if not policy.daily_filter and policy.daily_ma_period != 20:
            continue
        yield policy


def signal_side(
    signal: Dict[str, Any],
    policy: Policy,
    daily_ctx: Optional[Dict[str, Any]],
    regime: Dict[str, float],
    round_trip_cost_bps: float,
) -> int:
    raw_side = int(signal["raw_side"])
    if raw_side == 0 or (policy.direction == "long_only" and raw_side < 0):
        return 0
    if float(signal["confidence_pct"]) < policy.confidence_pct:
        return 0
    sigma = max(0.0, float(signal.get("residual_sigma_bps", 0.0)))
    required_edge = round_trip_cost_bps + policy.uncertainty_sigma * sigma
    if abs(float(signal["expected_bps"])) < required_edge:
        return 0
    if policy.daily_filter:
        if daily_ctx is None or int(daily_ctx["daily_trend"]) != raw_side:
            return 0
    rho = float(regime["rho"])
    if policy.regime == "mean_reverting" and rho >= 0:
        return 0
    if policy.regime == "trending" and rho <= 0:
        return 0
    if float(regime["vol_percentile"]) > policy.max_vol_percentile:
        return 0
    return raw_side


def build_signal_stream(
    policy: Policy,
    signals: Sequence[Dict[str, Any]],
    daily: Sequence[Optional[Dict[str, Any]]],
    regimes: Sequence[Dict[str, float]],
    cost_bps: float,
) -> Dict[int, int]:
    return {
        int(signal["index"]): signal_side(
            signal,
            policy,
            daily[int(signal["index"])],
            regimes[int(signal["index"])],
            cost_bps,
        )
        for signal in signals
    }


def simulate(
    policy: Policy,
    bars: Sequence[Dict[str, Any]],
    sides: Dict[int, int],
    regimes: Sequence[Dict[str, float]],
    start: int,
    end: int,
    cost_bps: float,
) -> Dict[str, float]:
    equity = 100.0
    peak = equity
    max_drawdown = 0.0
    trades: List[float] = []
    open_pos: Optional[Dict[str, Any]] = None
    pending: Optional[Tuple[str, int]] = None
    fee = cost_bps / 10_000.0
    target_vol_bps = 100.0

    def close(price: float) -> None:
        nonlocal equity, peak, max_drawdown, open_pos
        if open_pos is None:
            return
        gross = int(open_pos["side"]) * (price / float(open_pos["entry_price"]) - 1.0)
        net = (gross - fee) * float(open_pos["size"])
        equity += 100.0 * net
        trades.append(net * 100.0)
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - equity) / peak * 100.0)
        open_pos = None

    for idx in range(start, end):
        bar = bars[idx]
        if pending is not None:
            action, action_side = pending
            if action in {"exit", "reverse"}:
                close(float(bar["open"]))
            if action in {"entry", "reverse"} and action_side:
                local_vol = max(1.0, float(regimes[idx]["vol_bps"]))
                size = min(1.0, max(0.25, target_vol_bps / local_vol)) if policy.volatility_sizing else 1.0
                open_pos = {
                    "entry_price": float(bar["open"]),
                    "entry_index": idx,
                    "side": action_side,
                    "size": size,
                }
        pending = None

        if open_pos is not None:
            adverse = float(bar["low"]) if int(open_pos["side"]) > 0 else float(bar["high"])
            raw = int(open_pos["side"]) * (adverse / float(open_pos["entry_price"]) - 1.0) - fee
            adverse_equity = equity + 100.0 * raw * float(open_pos["size"])
            if peak > 0:
                max_drawdown = max(max_drawdown, (peak - adverse_equity) / peak * 100.0)

        if idx + 1 >= end:
            continue
        side = int(sides.get(idx, 0))
        if open_pos is None:
            if side:
                pending = ("entry", side)
            continue
        held = idx - int(open_pos["entry_index"]) + 1
        if held < policy.min_hold_bars:
            continue
        if policy.continuation == "fixed":
            pending = ("exit", 0)
        elif side != int(open_pos["side"]):
            pending = ("reverse", side) if side else ("exit", 0)

    if open_pos is not None:
        close(float(bars[end - 1]["close"]))
    gains = sum(value for value in trades if value > 0)
    losses = -sum(value for value in trades if value < 0)
    return {
        "return": equity - 100.0,
        "drawdown": max_drawdown,
        "trades": float(len(trades)),
        "profit_factor": gains / losses if losses > 1e-12 else (99.0 if gains > 0 else 0.0),
        "win_rate": (sum(value > 0 for value in trades) / len(trades) * 100.0) if trades else 0.0,
        "worst_trade": min(trades) if trades else 0.0,
    }


def summarize_folds(
    policy: Policy,
    bars: Sequence[Dict[str, Any]],
    sides: Dict[int, int],
    regimes: Sequence[Dict[str, float]],
    folds: Sequence[Tuple[int, int]],
    cost_bps: float,
) -> Dict[str, Any]:
    rows = [simulate(policy, bars, sides, regimes, start, end, cost_bps) for start, end in folds]
    total = simulate(policy, bars, sides, regimes, folds[0][0], folds[-1][1], cost_bps)
    return {
        "folds": rows,
        "total": total,
        "positive_folds": sum(row["return"] > 0 for row in rows),
        "worst_fold": min(row["return"] for row in rows),
        "median_fold": statistics.median(row["return"] for row in rows),
    }


def rank_score(summary: Dict[str, Any]) -> float:
    total = summary["total"]
    return (
        total["return"] / max(5.0, total["drawdown"]) * 3.0
        + min(3.0, total["profit_factor"]) * 0.5
        + summary["positive_folds"] * 0.35
        + summary["median_fold"] * 0.1
        + summary["worst_fold"] * 0.2
    )


def fmt(metrics: Dict[str, float]) -> str:
    return (
        f"ret={metrics['return']:+.2f}% dd={metrics['drawdown']:.2f}% "
        f"PF={metrics['profit_factor']:.2f} trades={int(metrics['trades'])} "
        f"win={metrics['win_rate']:.1f}% worst={metrics['worst_trade']:.2f}%"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--four-hour", nargs="+", type=Path, required=True)
    parser.add_argument("--daily", nargs="+", type=Path, required=True)
    parser.add_argument("--top", type=int, default=12)
    parser.add_argument("--cost-bps", type=float, default=20.0)
    args = parser.parse_args()

    bars = causal_ridge.parse_binance_klines(load_rows(args.four_hour), "4h")
    daily_bars = causal_ridge.parse_binance_klines(load_rows(args.daily), "1d")
    settings = {
        **causal_ridge.DEFAULT_SETTINGS,
        "use_momentum": True,
        "use_macd": True,
        "use_rsi": True,
        "use_ma": False,
        "use_volatility": True,
        "use_confidence_gate": False,
        "use_expected_edge_gate": False,
        "use_daily_trend_filter": False,
        "entry_direction_mode": "two_way",
        "train_window": 1000,
        "ridge_lambda": 400.0,
        "horizon_bars": 1,
    }
    replay = causal_ridge.run_causal_replay(
        bars,
        daily_bars,
        settings,
        notional_usd=100.0,
        initial_equity_usd=100.0,
        max_eval_bars=len(bars),
    )
    signals = replay["entry_signals"]
    holdout_time = int(bars[-1]["time"]) - HALF_YEAR_SECONDS
    holdout_start = next(idx for idx, bar in enumerate(bars) if int(bar["time"]) >= holdout_time)
    folds = fold_boundaries(bars, int(bars[holdout_start]["time"]))
    regimes = rolling_regime(bars)
    daily_cache = {
        period: causal_ridge.align_daily_trend(bars, daily_bars, period)
        for period in (20, 100)
    }
    print(
        f"bars={len(bars)} daily={len(daily_bars)} signals={len(signals)} "
        f"dev_folds={len(folds)} holdout_bars={len(bars) - holdout_start}",
        flush=True,
    )
    print(
        f"alpha dev_rank_ic={rank_ic(signals, bars, folds[0][0], holdout_start):+.4f} "
        f"holdout_rank_ic={rank_ic(signals, bars, holdout_start, len(bars)):+.4f}",
        flush=True,
    )

    preselected: List[Tuple[float, Policy, Dict[int, int], Dict[str, float]]] = []
    for policy in policy_grid():
        sides = build_signal_stream(policy, signals, daily_cache[policy.daily_ma_period], regimes, args.cost_bps)
        dev = simulate(policy, bars, sides, regimes, folds[0][0], folds[-1][1], args.cost_bps)
        if dev["trades"] < 30 or dev["return"] <= 0 or dev["profit_factor"] < 1.15 or dev["drawdown"] > 30:
            continue
        score = dev["return"] / max(5.0, dev["drawdown"]) + min(3.0, dev["profit_factor"]) * 0.25
        preselected.append((score, policy, sides, dev))
    preselected.sort(key=lambda row: row[0], reverse=True)
    print(f"development_preselected={len(preselected)}", flush=True)

    ranked: List[Tuple[float, Policy, Dict[int, int], Dict[str, Any]]] = []
    for _, policy, sides, _ in preselected[:160]:
        summary = summarize_folds(policy, bars, sides, regimes, folds, args.cost_bps)
        total = summary["total"]
        if (
            total["trades"] >= 30
            and total["return"] > 0
            and total["profit_factor"] >= 1.25
            and summary["positive_folds"] >= 6
            and summary["worst_fold"] > -5.0
        ):
            ranked.append((rank_score(summary), policy, sides, summary))
    ranked.sort(key=lambda row: row[0], reverse=True)
    print(f"development_fold_qualified={len(ranked)}", flush=True)

    for position, (score, policy, sides, summary) in enumerate(ranked[: args.top], 1):
        holdout = simulate(policy, bars, sides, regimes, holdout_start, len(bars), args.cost_bps)
        status = "PASS" if summary["total"]["profit_factor"] >= 1.5 and holdout["profit_factor"] >= 1.5 and holdout["trades"] >= 15 else "RESEARCH"
        print(f"#{position} {status} score={score:.3f} {policy.label()}")
        print("  dev20", fmt(summary["total"]), "folds", [round(row["return"], 2) for row in summary["folds"]])
        print("  hold20", fmt(holdout))


if __name__ == "__main__":
    main()
