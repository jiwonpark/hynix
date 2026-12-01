#!/usr/bin/env python3
"""Causal ETH multi-timeframe alignment research.

A completed 5-minute bar emits a long signal when the completed 5-minute,
1-hour, and 1-day closes are each above their own 20-bar average.  A short
signal requires all three to be below.  Higher-timeframe bars must already be
closed.  The paper fill is the next 5-minute open.  The position exits at the
next open after a completed 5-minute sign disagrees.  The daily sign blocks the
opposite entry and does not itself close the trade.

The MA length was chosen as the usual chart default and is not searched.
The latest six months are reported separately and are not used to change the
rule.  The script reads saved public 1-minute klines and has no order path.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


MA_PERIOD = 20
COST_BPS = 0.5
HOLDOUT_START = 1780272000  # 2026-06-01 00:00:00 UTC
HALF_YEAR_SECONDS = 182 * 86_400
WINDOW_SECONDS = 30 * 86_400
WARMUP_SECONDS = 45 * 86_400


@dataclass(frozen=True)
class AlignmentSettings:
    ma_period: int = MA_PERIOD
    use_5m: bool = True
    use_1h: bool = True
    use_1d: bool = True
    use_long: bool = True
    use_short: bool = True
    use_5m_exit: bool = True
    cost_bps: float = COST_BPS


def clamp(value: float, low: float, high: float) -> float:
    return min(high, max(low, float(value)))


def normalize_settings(raw: Optional[Dict[str, Any]] = None) -> AlignmentSettings:
    base = asdict(AlignmentSettings())
    merged = {**base, **(raw or {})}
    return AlignmentSettings(
        ma_period=int(round(clamp(merged.get("ma_period", MA_PERIOD), 2, 200))),
        use_5m=bool(merged.get("use_5m", True)),
        use_1h=bool(merged.get("use_1h", True)),
        use_1d=bool(merged.get("use_1d", True)),
        use_long=bool(merged.get("use_long", True)),
        use_short=bool(merged.get("use_short", True)),
        use_5m_exit=bool(merged.get("use_5m_exit", True)),
        cost_bps=clamp(merged.get("cost_bps", COST_BPS), 0, 50),
    )


def resample(bars: Sequence[Dict[str, Any]], seconds: int) -> List[Dict[str, Any]]:
    """Build completed bars.  A bucket is kept only when every minute is present."""
    width = seconds // 60
    grouped: Dict[int, List[Dict[str, Any]]] = {}
    for bar in bars:
        opened = int(bar["time"])
        key = opened - (opened % seconds)
        grouped.setdefault(key, []).append(bar)
    out: List[Dict[str, Any]] = []
    for key in sorted(grouped):
        chunk = sorted(grouped[key], key=lambda item: int(item["time"]))
        expected = [key + step * 60 for step in range(width)]
        if [int(item["time"]) for item in chunk] != expected:
            continue
        out.append({
            "time": key,
            "close_time": int(chunk[-1]["close_time"]),
            "open": float(chunk[0]["open"]),
            "high": max(float(item["high"]) for item in chunk),
            "low": min(float(item["low"]) for item in chunk),
            "close": float(chunk[-1]["close"]),
        })
    return out


def ma_signs(closes: Sequence[float], period: int) -> List[int]:
    signs = [0] * len(closes)
    running = 0.0
    for index, close in enumerate(closes):
        running += float(close)
        if index >= period:
            running -= float(closes[index - period])
        if index >= period - 1:
            average = running / period
            if close > average:
                signs[index] = 1
            elif close < average:
                signs[index] = -1
    return signs


def align_signs(
    decision_close_times: Sequence[int],
    source_bars: Sequence[Dict[str, Any]],
    source_signs: Sequence[int],
) -> List[int]:
    """Use the newest source bar whose close is at or before the decision close."""
    aligned = [0] * len(decision_close_times)
    cursor = -1
    for index, decision_close in enumerate(decision_close_times):
        while cursor + 1 < len(source_bars) and int(source_bars[cursor + 1]["close_time"]) <= int(decision_close):
            cursor += 1
        if cursor >= 0:
            aligned[index] = int(source_signs[cursor])
    return aligned


def build_frame(
    bars_1m: Sequence[Dict[str, Any]],
    ma_period: int,
) -> Dict[str, Any]:
    bars_5m = resample(bars_1m, 300)
    bars_1h = resample(bars_1m, 3600)
    bars_1d = resample(bars_1m, 86_400)
    sign_5m = ma_signs([float(bar["close"]) for bar in bars_5m], ma_period)
    sign_1h = align_signs(
        [int(bar["close_time"]) for bar in bars_5m],
        bars_1h,
        ma_signs([float(bar["close"]) for bar in bars_1h], ma_period),
    )
    sign_1d = align_signs(
        [int(bar["close_time"]) for bar in bars_5m],
        bars_1d,
        ma_signs([float(bar["close"]) for bar in bars_1d], ma_period),
    )
    return {"bars_5m": bars_5m, "bars_1h": bars_1h, "bars_1d": bars_1d, "sign_5m": sign_5m, "sign_1h": sign_1h, "sign_1d": sign_1d}


def evaluate_entry_signals(
    frame: Dict[str, Any],
    settings: AlignmentSettings,
    start: int = 0,
    end: Optional[int] = None,
) -> List[Dict[str, Any]]:
    bars = frame["bars_5m"]
    stop = len(bars) if end is None else min(end, len(bars))
    gates = []
    if settings.use_5m:
        gates.append(frame["sign_5m"])
    if settings.use_1h:
        gates.append(frame["sign_1h"])
    if settings.use_1d:
        gates.append(frame["sign_1d"])
    signals: List[Dict[str, Any]] = []
    if not gates or not (settings.use_long or settings.use_short):
        return signals
    for index in range(start, stop):
        values = [int(gate[index]) for gate in gates]
        side = 0
        if settings.use_long and all(value == 1 for value in values):
            side = 1
        elif settings.use_short and all(value == -1 for value in values):
            side = -1
        if side == 0:
            continue
        signals.append({
            "signal_index": index,
            "time": int(bars[index]["time"]),
            "side": side,
            "sign_5m": int(frame["sign_5m"][index]),
            "sign_1h": int(frame["sign_1h"][index]),
            "sign_1d": int(frame["sign_1d"][index]),
        })
    return signals


def simulate(
    frame: Dict[str, Any],
    settings: AlignmentSettings,
    start: int = 0,
    end: Optional[int] = None,
) -> Dict[str, Any]:
    bars = frame["bars_5m"]
    stop = len(bars) if end is None else min(end, len(bars))
    signals = evaluate_entry_signals(frame, settings, start, stop)
    by_index = {int(signal["signal_index"]): signal for signal in signals}
    trades: List[Dict[str, Any]] = []
    equity = 1.0
    peak = 1.0
    max_drawdown = 0.0
    gross_profit = 0.0
    gross_loss = 0.0
    position: Optional[Dict[str, Any]] = None
    pending_exit = False
    pending_side = 0
    equity_points: List[Dict[str, float]] = []
    if start < len(bars):
        equity_points.append({"time": int(bars[start]["time"]), "value": 100.0})

    def close_trade(exit_index: int, exit_price: float, reason: str) -> None:
        nonlocal equity, peak, max_drawdown, gross_profit, gross_loss, position
        assert position is not None
        side = int(position["side"])
        entry_price = float(position["entry_price"])
        cost = settings.cost_bps / 10_000.0
        net_return = side * (exit_price / entry_price - 1.0) - cost
        starting = equity
        equity = max(0.0, starting * (1.0 + net_return))
        dollar = equity - starting
        gross_profit += max(0.0, dollar)
        gross_loss += max(0.0, -dollar)
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - equity) / peak)
        trades.append({
            "signal_index": int(position["signal_index"]),
            "signal_time": int(position["signal_time"]),
            "entry_index": int(position["entry_index"]),
            "exit_index": exit_index,
            "entry_time": int(position["entry_time"]),
            "exit_time": int(bars[exit_index]["time"]),
            "side": side,
            "entry_price": entry_price,
            "exit_price": exit_price,
            "reason": reason,
            "fee_bps": settings.cost_bps,
            "net_return": net_return,
            "gross_return": side * (exit_price / entry_price - 1.0),
            "equity": equity,
        })
        equity_points.append({"time": int(bars[exit_index]["time"]), "value": equity * 100.0})
        position = None

    for index in range(start, stop):
        open_price = float(bars[index]["open"])
        if position is not None and pending_exit and open_price > 0:
            close_trade(index, open_price, "5m_flip")
            pending_exit = False
        if position is None and pending_side != 0 and open_price > 0:
            signal = by_index[index - 1]
            position = {
                "side": pending_side,
                "entry_index": index,
                "entry_price": open_price,
                "entry_time": int(bars[index]["time"]),
                "signal_index": int(signal["signal_index"]),
                "signal_time": int(signal["time"]),
            }
            pending_side = 0
        signal = by_index.get(index)
        if position is not None and settings.use_5m_exit and int(frame["sign_5m"][index]) != int(position["side"]):
            pending_exit = True
        if signal is not None and position is None:
            pending_side = int(signal["side"])
        elif signal is not None and pending_exit and int(signal["side"]) != int(position["side"] if position else 0):
            pending_side = int(signal["side"])
    if position is not None and stop - 1 >= int(position["entry_index"]):
        close_trade(stop - 1, float(bars[stop - 1]["close"]), "data_end")
    sliced = bars[start:stop]
    return {
        "signals": signals,
        "trades": trades,
        "equity_points": equity_points,
        "summary": summarize(sliced, signals, trades, equity, max_drawdown, gross_profit, gross_loss),
    }


def summarize(
    bars: Sequence[Dict[str, Any]],
    signals: Sequence[Dict[str, Any]],
    trades: Sequence[Dict[str, Any]],
    equity: float,
    max_drawdown: float,
    gross_profit: float,
    gross_loss: float,
) -> Dict[str, Any]:
    if len(bars) >= 2:
        days = max(1.0 / 288.0, (int(bars[-1]["time"]) - int(bars[0]["time"])) / 86_400.0)
    else:
        days = 1.0
    wins = sum(1 for trade in trades if float(trade["net_return"]) > 0)
    nets = [float(trade["net_return"]) * 10_000.0 for trade in trades]
    grosses = [float(trade["gross_return"]) * 10_000.0 for trade in trades]
    if gross_loss > 0:
        profit_factor: Optional[float] = gross_profit / gross_loss
    elif gross_profit > 0:
        profit_factor = None
    else:
        profit_factor = 0.0
    return {
        "entry_signals": len(signals),
        "trades": len(trades),
        "wins": wins,
        "win_rate_pct": (wins / len(trades) * 100.0) if trades else None,
        "return_pct": (equity - 1.0) * 100.0,
        "max_drawdown_pct": max_drawdown * 100.0,
        "profit_factor": profit_factor,
        "mean_net_bps": (sum(nets) / len(nets)) if nets else 0.0,
        "mean_gross_bps": (sum(grosses) / len(grosses)) if grosses else 0.0,
        "trades_per_week": len(trades) / (days / 7.0),
        "days": days,
    }


def _indexes_for_time(bars: Sequence[Dict[str, Any]], start_time: int, end_time: Optional[int] = None) -> Tuple[int, int]:
    start = next((index for index, bar in enumerate(bars) if int(bar["time"]) >= start_time), len(bars))
    if end_time is None:
        return start, len(bars)
    end = next((index for index, bar in enumerate(bars) if int(bar["time"]) >= end_time), len(bars))
    return start, end


def parse_saved_klines(path: Path) -> List[Dict[str, Any]]:
    rows = json.loads(path.read_text())
    bars: Dict[int, Dict[str, Any]] = {}
    for row in rows:
        opened = int(row[0]) // 1000
        bars[opened] = {
            "time": opened,
            "close_time": int(row[6]) // 1000,
            "open": float(row[1]),
            "high": float(row[2]),
            "low": float(row[3]),
            "close": float(row[4]),
        }
    return [bars[key] for key in sorted(bars)]


def _compact(summary: Dict[str, Any]) -> Dict[str, Any]:
    return {key: summary[key] for key in (
        "entry_signals", "trades", "wins", "win_rate_pct", "return_pct", "max_drawdown_pct",
        "profit_factor", "mean_net_bps", "mean_gross_bps", "trades_per_week", "days",
    )}


def _slice_summary(frame: Dict[str, Any], settings: AlignmentSettings, start: int, end: int) -> Dict[str, Any]:
    if end - start < 2:
        empty = summarize([], [], [], 1.0, 0.0, 0.0, 0.0)
        empty["start_time"] = None
        empty["end_time"] = None
        return empty
    result = simulate(frame, settings, start, end)
    summary = _compact(result["summary"])
    summary["start_time"] = int(frame["bars_5m"][start]["time"])
    summary["end_time"] = int(frame["bars_5m"][end - 1]["time"])
    return summary


def build_artifact(bars_1m: Sequence[Dict[str, Any]], settings: AlignmentSettings) -> Dict[str, Any]:
    frame = build_frame(bars_1m, settings.ma_period)
    bars = frame["bars_5m"]
    holdout_start, _ = _indexes_for_time(bars, HOLDOUT_START)
    development = _slice_summary(frame, settings, 0, holdout_start)
    folds = []
    if bars and holdout_start > 0:
        origin = int(bars[0]["time"])
        cursor = 0
        label = 1
        while cursor < holdout_start:
            fold_end_time = origin + label * HALF_YEAR_SECONDS
            fold_end, _ = _indexes_for_time(bars, fold_end_time)
            fold_end = min(fold_end, holdout_start)
            if fold_end > cursor:
                row = _slice_summary(frame, settings, cursor, fold_end)
                row["label"] = f"H{label}"
                folds.append(row)
            cursor = fold_end
            label += 1
    holdout = _slice_summary(frame, settings, holdout_start, len(bars))
    holdout["label"] = "HOLDOUT"
    last_time = int(bars[-1]["time"]) if bars else 0
    window_start_time = last_time - WINDOW_SECONDS
    warmup_time = window_start_time - WARMUP_SECONDS
    shipped_start, _ = _indexes_for_time(bars, warmup_time)
    replay_start, _ = _indexes_for_time(bars, window_start_time)
    window = _slice_summary(frame, settings, replay_start, len(bars))
    positive = sum(1 for fold in folds if float(fold["return_pct"]) > 0)
    disclosure = (
        f"Pre-specified MA{settings.ma_period} alignment. Development, before 2026-06-01, "
        f"had {development['trades']} fills ({development['trades_per_week']:.2f}/week) and a mean "
        f"{development['mean_net_bps']:+.2f} bp after {settings.cost_bps:.1f} bp round-trip cost "
        f"({development['mean_gross_bps']:+.2f} bp before cost). "
        f"{positive} of {len(folds)} development folds were positive. "
        f"The untouched six-month holdout had {holdout['trades']} fills "
        f"({holdout['trades_per_week']:.2f}/week) at {holdout['mean_net_bps']:+.2f} bp. "
        "The MA length was not searched. This is research evidence, not a live order path."
    )
    def ship(series: Sequence[Dict[str, Any]], start_time: int) -> List[Dict[str, Any]]:
        return [bar for bar in series if int(bar["time"]) >= start_time or int(bar["close_time"]) >= warmup_time]

    return {
        "schema_version": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "status": "RESEARCH_ONLY",
        "symbol": "ETHUSDT",
        "venue": "Binance Futures public 1m candles, resampled. Cost is a Lighter-style 0.5 bp round trip, not a Lighter fill.",
        "interval": "5m",
        "strategy": {
            "name": "ETH 5m / 1h / 1d alignment",
            "architecture": "explicit_rule",
            "trainable_parameters": 0,
            "direction": "with the aligned sign",
            "ma_period": settings.ma_period,
            "selection": "MA20 chosen as the chart default before scoring. Holdout from 2026-06-01 was not used to change the rule.",
        },
        "backtest_defaults": asdict(settings),
        "holdout_start": HOLDOUT_START,
        "development": development,
        "folds": folds,
        "holdout": holdout,
        "window_performance": window,
        "disclosure": disclosure,
        "source": {
            "bars_1m": len(bars_1m),
            "bars_5m": len(bars),
            "first_time": int(bars[0]["time"]) if bars else None,
            "last_time": int(bars[-1]["time"]) if bars else None,
            "replay_start_time": window_start_time,
            "warmup_time": warmup_time,
        },
        "bars_5m": [bar for bar in bars if int(bar["time"]) >= warmup_time],
        "bars_1h": ship(frame["bars_1h"], warmup_time),
        "bars_1d": ship(frame["bars_1d"], warmup_time),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("eth-mtf-alignment.json"))
    args = parser.parse_args()
    artifact = build_artifact(parse_saved_klines(args.input), AlignmentSettings())
    args.output.write_text(json.dumps(artifact, separators=(",", ":")) + "\n")
    dev = artifact["development"]
    hold = artifact["holdout"]
    print(
        f"5m={artifact['source']['bars_5m']} dev_trades={dev['trades']} "
        f"dev_per_week={dev['trades_per_week']:.2f} dev_mean={dev['mean_net_bps']:.2f} "
        f"hold_trades={hold['trades']} hold_per_week={hold['trades_per_week']:.2f} "
        f"hold_mean={hold['mean_net_bps']:.2f} output={args.output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
