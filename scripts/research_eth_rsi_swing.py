#!/usr/bin/env python3
"""Build a causal multi-timeframe RSI swing-reversal research artifact.

The fixed strategy was selected on five chronological development folds and
checked on two later confirmation folds.  The final six months remain labeled
exploratory because earlier Tab 12 work already inspected that period.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.research_eth_improvement import HALF_YEAR_SECONDS
from scripts.research_eth_reversal_nn import Fold, chronological_folds
from scripts.research_eth_rsi_fusion import completed_source_indices, parse_saved_bars, rsi_tables


TIMEFRAMES = ("1h", "1d", "1w")
SUPPORTED_PERIODS = (2, 3, 5, 7, 9, 14, 21, 28)
SECONDS_PER_DAY = 86_400


@dataclass(frozen=True)
class SwingSettings:
    use_daily_cross: bool = True
    daily_period: int = 2
    daily_entry_max: float = 20.0
    use_hourly_confirmation: bool = True
    hourly_period: int = 5
    hourly_max: float = 40.0
    use_weekly_regime: bool = True
    weekly_period: int = 3
    weekly_min: float = 30.0
    use_exit_rsi: bool = True
    exit_daily_period: int = 2
    exit_daily_min: float = 60.0
    use_horizon: bool = True
    horizon_bars: int = 84
    use_stop: bool = False
    stop_pct: float = 10.0
    cost_bps: float = 20.0


def build_states(
    decision_bars: Sequence[Dict[str, Any]],
    bars_by_timeframe: Dict[str, Sequence[Dict[str, Any]]],
) -> List[Optional[Dict[str, Any]]]:
    source_indices = {
        timeframe: completed_source_indices(decision_bars, bars_by_timeframe[timeframe])
        for timeframe in TIMEFRAMES
    }
    tables = rsi_tables(bars_by_timeframe, SUPPORTED_PERIODS)
    states: List[Optional[Dict[str, Any]]] = [None] * len(decision_bars)
    for index, bar in enumerate(decision_bars):
        values: Dict[str, Dict[str, float]] = {}
        previous_daily: Dict[str, float] = {}
        source_times: Dict[str, int] = {}
        valid = True
        for timeframe in TIMEFRAMES:
            source_index = source_indices[timeframe][index]
            if source_index < 0:
                valid = False
                break
            source_times[timeframe] = int(bars_by_timeframe[timeframe][source_index]["close_time"])
            values[timeframe] = {}
            for period in SUPPORTED_PERIODS:
                value = tables[timeframe][period][source_index]
                if value is None or not math.isfinite(float(value)):
                    valid = False
                    break
                values[timeframe][str(period)] = float(value)
            if not valid:
                break
        daily_index = source_indices["1d"][index]
        if valid and daily_index > 0:
            for period in SUPPORTED_PERIODS:
                previous = tables["1d"][period][daily_index - 1]
                if previous is None or not math.isfinite(float(previous)):
                    valid = False
                    break
                previous_daily[str(period)] = float(previous)
        else:
            valid = False
        if not valid:
            continue
        prior_source = source_indices["1d"][index - 1] if index > 0 else -1
        states[index] = {
            "time": int(bar["time"]),
            "source_close_times": source_times,
            "source_advanced": daily_index != prior_source,
            "rsi": values,
            "previous_daily_rsi": previous_daily,
        }
    return states


def evaluate_entry_signals(
    states: Sequence[Optional[Dict[str, Any]]],
    settings: SwingSettings,
    start: int,
    end: int,
) -> List[Dict[str, Any]]:
    signals: List[Dict[str, Any]] = []
    for index in range(max(0, start), min(end, len(states))):
        state = states[index]
        if state is None:
            continue
        daily = float(state["rsi"]["1d"][str(settings.daily_period)])
        previous_daily = float(state["previous_daily_rsi"][str(settings.daily_period)])
        hourly = float(state["rsi"]["1h"][str(settings.hourly_period)])
        weekly = float(state["rsi"]["1w"][str(settings.weekly_period)])
        daily_pass = bool(state["source_advanced"]) and previous_daily > settings.daily_entry_max >= daily
        hourly_pass = hourly <= settings.hourly_max
        weekly_pass = weekly >= settings.weekly_min
        if settings.use_daily_cross and not daily_pass:
            continue
        if settings.use_hourly_confirmation and not hourly_pass:
            continue
        if settings.use_weekly_regime and not weekly_pass:
            continue
        signals.append({
            "signal_index": index,
            "time": int(state["time"]),
            "side": 1,
            "replay_eligible": index + 1 < end,
            "source_close_times": state["source_close_times"],
            "conditions": {
                "daily_cross": daily_pass,
                "daily_rsi": daily,
                "previous_daily_rsi": previous_daily,
                "hourly_confirmation": hourly_pass,
                "hourly_rsi": hourly,
                "weekly_regime": weekly_pass,
                "weekly_rsi": weekly,
            },
        })
    return signals


def simulate(
    bars: Sequence[Dict[str, Any]],
    states: Sequence[Optional[Dict[str, Any]]],
    signals: Sequence[Dict[str, Any]],
    settings: SwingSettings,
    start: int,
    end: int,
) -> Dict[str, Any]:
    equity = 1.0
    peak = 1.0
    max_drawdown = 0.0
    gross_profit = 0.0
    gross_loss = 0.0
    next_signal_index = start
    trades: List[Dict[str, Any]] = []
    cost = settings.cost_bps / 10_000.0
    for signal in signals:
        signal_index = int(signal["signal_index"])
        if signal_index < start or signal_index >= end or signal_index < next_signal_index:
            continue
        entry_index = signal_index + 1
        if entry_index >= end:
            continue
        entry_price = float(bars[entry_index]["open"])
        horizon_index = min(end - 1, entry_index + settings.horizon_bars - 1) if settings.use_horizon else end - 1
        exit_index = horizon_index
        exit_price = float(bars[exit_index]["close"])
        reason = "horizon" if settings.use_horizon else "data_end"
        stop_price = entry_price * (1.0 - settings.stop_pct / 100.0)
        for index in range(entry_index, horizon_index + 1):
            if settings.use_stop and float(bars[index]["low"]) <= stop_price:
                exit_index = index
                exit_price = stop_price
                reason = "stop"
                break
            state = states[index]
            if not settings.use_exit_rsi or state is None:
                continue
            exit_rsi = float(state["rsi"]["1d"][str(settings.exit_daily_period)])
            if exit_rsi >= settings.exit_daily_min and index + 1 < end:
                exit_index = index + 1
                exit_price = float(bars[exit_index]["open"])
                reason = "rsi_recovery"
                break
        starting_equity = equity
        for index in range(entry_index, exit_index + 1):
            adverse_return = float(bars[index]["low"]) / entry_price - 1.0 - cost
            adverse_equity = max(0.0, starting_equity * (1.0 + adverse_return))
            max_drawdown = max(max_drawdown, (peak - adverse_equity) / peak)
        net_return = exit_price / entry_price - 1.0 - cost
        equity = max(0.0, starting_equity * (1.0 + net_return))
        pnl = equity - starting_equity
        gross_profit += max(0.0, pnl)
        gross_loss += max(0.0, -pnl)
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, (peak - equity) / peak)
        trades.append({
            "signal_index": signal_index,
            "entry_index": entry_index,
            "exit_index": exit_index,
            "side": 1,
            "entry_price": entry_price,
            "exit_price": exit_price,
            "reason": reason,
            "net_return": net_return,
            "equity": equity,
        })
        next_signal_index = exit_index
    days = max(1.0, (int(bars[end - 1]["time"]) - int(bars[start]["time"])) / SECONDS_PER_DAY)
    returns = [float(row["net_return"]) for row in trades]
    return {
        "trades": len(trades),
        "wins": sum(value > 0 for value in returns),
        "win_rate_pct": sum(value > 0 for value in returns) / len(returns) * 100.0 if returns else None,
        "return_pct": (equity - 1.0) * 100.0,
        "daily_compound_pct": (equity ** (1.0 / days) - 1.0) * 100.0 if equity > 0 else -100.0,
        "max_drawdown_pct": max_drawdown * 100.0,
        "profit_factor": gross_profit / gross_loss if gross_loss > 0 else (math.inf if gross_profit > 0 else 0.0),
        "worst_trade_pct": min(returns, default=0.0) * 100.0,
        "days": days,
        "entry_signals": len(signals),
        "trades_detail": trades,
    }


def combine_fold_performance(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    equity = math.prod(1.0 + float(row["return_pct"]) / 100.0 for row in rows)
    days = sum(float(row["days"]) for row in rows)
    gains = sum(
        max(0.0, float(trade["net_return"]))
        for row in rows for trade in row["trades_detail"]
    )
    losses = -sum(
        min(0.0, float(trade["net_return"]))
        for row in rows for trade in row["trades_detail"]
    )
    return {
        "trades": sum(int(row["trades"]) for row in rows),
        "entry_signals": sum(int(row["entry_signals"]) for row in rows),
        "return_pct": (equity - 1.0) * 100.0,
        "daily_compound_pct": (equity ** (1.0 / days) - 1.0) * 100.0 if equity > 0 else -100.0,
        "max_drawdown_pct": max((float(row["max_drawdown_pct"]) for row in rows), default=0.0),
        "profit_factor": gains / losses if losses > 0 else (math.inf if gains > 0 else 0.0),
        "positive_folds": sum(float(row["return_pct"]) > 0 for row in rows),
        "fold_returns_pct": [float(row["return_pct"]) for row in rows],
    }


def compact_performance(row: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in row.items() if key != "trades_detail"}


def build_artifact(
    bars: Sequence[Dict[str, Any]],
    bars_by_timeframe: Dict[str, Sequence[Dict[str, Any]]],
    states: Sequence[Optional[Dict[str, Any]]],
    settings: SwingSettings,
) -> Dict[str, Any]:
    newest_time = int(bars[-1]["time"])
    holdout_start = next(
        index for index, bar in enumerate(bars)
        if int(bar["time"]) >= newest_time - HALF_YEAR_SECONDS
    )
    folds = chronological_folds(bars, holdout_start)
    fold_rows = []
    for fold in folds:
        signals = evaluate_entry_signals(states, settings, fold.start, fold.end)
        fold_rows.append(simulate(bars, states, signals, settings, fold.start, fold.end))
    holdout_signals = evaluate_entry_signals(states, settings, holdout_start, len(bars))
    holdout_performance = simulate(
        bars, states, holdout_signals, settings, holdout_start, len(bars)
    )
    compact_bars = []
    for index in range(holdout_start, len(bars)):
        bar = bars[index]
        state = states[index]
        if state is None:
            raise RuntimeError(f"Missing RSI state inside holdout at decision index {index}")
        compact_bars.append({
            "time": int(bar["time"]),
            "close_time": int(bar["close_time"]),
            "open": float(bar["open"]),
            "high": float(bar["high"]),
            "low": float(bar["low"]),
            "close": float(bar["close"]),
            "volume": float(bar.get("volume", 0.0) or 0.0),
            "source_close_times": state["source_close_times"],
            "source_advanced": bool(state["source_advanced"]),
            "rsi": state["rsi"],
            "previous_daily_rsi": state["previous_daily_rsi"],
        })
    compact_signals = []
    for signal in holdout_signals:
        row = dict(signal)
        row["signal_index"] = int(signal["signal_index"]) - holdout_start
        row["replay_eligible"] = int(signal["signal_index"]) + 1 < len(bars)
        compact_signals.append(row)
    source_timeframes = {
        timeframe: {
            "bars": len(source_bars),
            "first_time": int(source_bars[0]["time"]),
            "last_completed_close_time": int(source_bars[-1]["close_time"]),
        }
        for timeframe, source_bars in bars_by_timeframe.items()
    }
    development = combine_fold_performance(fold_rows)
    return {
        "schema_version": 3,
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "status": "RESEARCH_ONLY",
        "symbol": "ETHUSDT",
        "venue": "Binance Futures public candles",
        "interval": "4h",
        "scope": "exploratory_holdout_after_strategy_iteration",
        "strategy": {
            "name": "Deterministic multi-timeframe RSI swing reversal",
            "architecture": "explicit_rule",
            "input_only": "Wilder RSI",
            "direction": "long_only",
            "timeframes": list(TIMEFRAMES),
            "supported_rsi_periods": list(SUPPORTED_PERIODS),
            "trainable_parameters": 0,
            "selection": "Five chronological discovery folds; two later confirmation folds; 20 bp modeled round-trip cost",
        },
        "backtest_defaults": asdict(settings),
        "development_performance": {
            "total": development,
            "folds": [compact_performance(row) for row in fold_rows],
            "fold_returns_pct": development["fold_returns_pct"],
            "discovery_folds": 5,
            "confirmation_folds": 2,
        },
        "reported_performance": compact_performance(holdout_performance),
        "source": {
            "decision_bars": len(bars),
            "last_completed_close_time": int(bars[-1]["close_time"]),
            "holdout_start_time": int(bars[holdout_start]["time"]),
            "holdout_end_time": int(bars[-1]["time"]),
            "timeframes": source_timeframes,
        },
        "bars": compact_bars,
        "entry_signals": compact_signals,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--decision-json", type=Path, action="append", required=True)
    parser.add_argument("--source-1h", type=Path, action="append", required=True)
    parser.add_argument("--source-1d", type=Path, action="append", required=True)
    parser.add_argument("--source-1w", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, default=Path("reversal-transformer-holdout.json"))
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    bars = parse_saved_bars(args.decision_json, "4h")
    bars_by_timeframe = {
        "1h": parse_saved_bars(args.source_1h, "1h"),
        "1d": parse_saved_bars(args.source_1d, "1d"),
        "1w": parse_saved_bars(args.source_1w, "1w"),
    }
    states = build_states(bars, bars_by_timeframe)
    artifact = build_artifact(bars, bars_by_timeframe, states, SwingSettings())
    args.output.write_text(json.dumps(artifact, separators=(",", ":")) + "\n")
    print(json.dumps({
        "output": str(args.output),
        "development": artifact["development_performance"]["total"],
        "holdout": artifact["reported_performance"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
