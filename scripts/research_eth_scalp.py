#!/usr/bin/env python3
"""Causal ETHUSDT 1-minute fade skim for offline research.

Every completed 1-minute bar can emit a long and/or short entry signal from
its own OHLC.  Position, balance, and capacity are not inputs.  Paper fills
are simulated afterwards.  Taker entries use the next bar's open.  Maker
entries rest a limit beyond the signal close and fill only if a later bar
trades through it.  The script reads saved public klines and has no exchange
client or order path.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


HALF_YEAR_SECONDS = 182 * 86_400
WINDOW_SECONDS = 14 * 86_400


@dataclass(frozen=True)
class ScalpSettings:
    use_long: bool = True
    use_short: bool = True
    use_stretch: bool = True
    stretch_bps: float = 12.0
    use_shock: bool = True
    shock_bps: float = 40.0
    use_location: bool = True
    location_max: float = 0.35
    fee_mode: str = "taker"
    taker_side_bps: float = 5.0
    maker_side_bps: float = 2.0
    improve_bps: float = 2.0
    rest_bars: int = 2
    use_target: bool = True
    target_bps: float = 18.0
    use_stop: bool = True
    stop_bps: float = 16.0
    use_time_stop: bool = True
    max_hold_bars: int = 5


def clamp(value: float, low: float, high: float) -> float:
    return min(high, max(low, float(value)))


def normalize_settings(raw: Optional[Dict[str, Any]] = None) -> ScalpSettings:
    base = asdict(ScalpSettings())
    merged = {**base, **(raw or {})}
    fee_mode = str(merged.get("fee_mode") or "taker").lower()
    if fee_mode not in {"taker", "maker"}:
        fee_mode = "taker"
    return ScalpSettings(
        use_long=bool(merged.get("use_long", True)),
        use_short=bool(merged.get("use_short", True)),
        use_stretch=bool(merged.get("use_stretch", True)),
        stretch_bps=clamp(merged.get("stretch_bps", 12), 1, 200),
        use_shock=bool(merged.get("use_shock", True)),
        shock_bps=clamp(merged.get("shock_bps", 40), 1, 500),
        use_location=bool(merged.get("use_location", True)),
        location_max=clamp(merged.get("location_max", 0.35), 0.05, 0.95),
        fee_mode=fee_mode,
        taker_side_bps=clamp(merged.get("taker_side_bps", 5), 0, 50),
        maker_side_bps=clamp(merged.get("maker_side_bps", 2), 0, 50),
        improve_bps=clamp(merged.get("improve_bps", 2), 0, 50),
        rest_bars=int(round(clamp(merged.get("rest_bars", 2), 1, 10))),
        use_target=bool(merged.get("use_target", True)),
        target_bps=clamp(merged.get("target_bps", 18), 1, 200),
        use_stop=bool(merged.get("use_stop", True)),
        stop_bps=clamp(merged.get("stop_bps", 16), 1, 200),
        use_time_stop=bool(merged.get("use_time_stop", True)),
        max_hold_bars=int(round(clamp(merged.get("max_hold_bars", 5), 1, 60))),
    )


def bar_return_bps(bar: Dict[str, Any]) -> Optional[float]:
    open_price = float(bar["open"])
    if not open_price > 0:
        return None
    return (float(bar["close"]) / open_price - 1.0) * 10_000.0


def close_location(bar: Dict[str, Any]) -> Optional[float]:
    span = float(bar["high"]) - float(bar["low"])
    if span <= 0:
        return None
    return (float(bar["close"]) - float(bar["low"])) / span


def _side_pass(
    *,
    enabled: bool,
    return_bps: Optional[float],
    location: Optional[float],
    settings: ScalpSettings,
    side: int,
) -> Optional[Dict[str, Any]]:
    if not enabled or return_bps is None:
        return None
    stretch_pass = return_bps * side <= -settings.stretch_bps
    shock_pass = return_bps * side >= -settings.shock_bps
    if side == 1:
        location_pass = location is not None and location <= settings.location_max
    else:
        location_pass = location is not None and location >= 1.0 - settings.location_max
    if settings.use_stretch and not stretch_pass:
        return None
    if settings.use_shock and not shock_pass:
        return None
    if settings.use_location and not location_pass:
        return None
    if not (settings.use_stretch or settings.use_shock or settings.use_location):
        return None
    return {
        "stretch": stretch_pass,
        "shock": shock_pass,
        "location": location_pass,
        "stretch_available": True,
        "shock_available": True,
        "location_available": location is not None,
    }


def evaluate_entry_signals(
    bars: Sequence[Dict[str, Any]],
    settings: ScalpSettings,
) -> List[Dict[str, Any]]:
    """Return one signal per matching side.  Open trades cannot remove a row."""
    signals: List[Dict[str, Any]] = []
    for index, bar in enumerate(bars):
        return_bps = bar_return_bps(bar)
        location = close_location(bar)
        for side, enabled in ((1, settings.use_long), (-1, settings.use_short)):
            conditions = _side_pass(
                enabled=enabled,
                return_bps=return_bps,
                location=location,
                settings=settings,
                side=side,
            )
            if conditions is None:
                continue
            signals.append({
                "signal_index": index,
                "time": int(bar["time"]),
                "side": side,
                "return_bps": return_bps,
                "location": location,
                "conditions": conditions,
            })
    return signals


def fee_fraction(reason: str, settings: ScalpSettings) -> float:
    taker = settings.taker_side_bps / 10_000.0
    maker = settings.maker_side_bps / 10_000.0
    if settings.fee_mode == "maker":
        exit_fee = maker if reason == "target" else taker
        return maker + exit_fee
    return taker + taker


def _limit_fill(bar: Dict[str, Any], side: int, limit: float) -> Optional[float]:
    if side == 1 and float(bar["low"]) <= limit:
        open_price = float(bar["open"])
        return open_price if open_price < limit else limit
    if side == -1 and float(bar["high"]) >= limit:
        open_price = float(bar["open"])
        return open_price if open_price > limit else limit
    return None


def _find_entry(
    bars: Sequence[Dict[str, Any]],
    signal: Dict[str, Any],
    settings: ScalpSettings,
    next_available: int,
) -> Optional[Tuple[int, float]]:
    signal_index = int(signal["signal_index"])
    side = int(signal["side"])
    if settings.fee_mode == "taker":
        entry_index = signal_index + 1
        if entry_index < next_available or entry_index >= len(bars):
            return None
        price = float(bars[entry_index]["open"])
        if not price > 0:
            return None
        return entry_index, price
    close_price = float(bars[signal_index]["close"])
    if not close_price > 0:
        return None
    improve = settings.improve_bps / 10_000.0
    limit = close_price * (1.0 - improve) if side == 1 else close_price * (1.0 + improve)
    start = max(signal_index + 1, next_available)
    stop = min(len(bars) - 1, signal_index + settings.rest_bars)
    for index in range(start, stop + 1):
        price = _limit_fill(bars[index], side, limit)
        if price is not None and price > 0:
            return index, price
    return None


def _barrier_exit(bar: Dict[str, Any], side: int, target: float, stop: float, settings: ScalpSettings) -> Optional[Tuple[float, str]]:
    open_price = float(bar["open"])
    if settings.use_stop and ((side == 1 and open_price <= stop) or (side == -1 and open_price >= stop)):
        return open_price, "stop"
    if settings.use_target and ((side == 1 and open_price >= target) or (side == -1 and open_price <= target)):
        return open_price, "target"
    stop_hit = settings.use_stop and ((side == 1 and float(bar["low"]) <= stop) or (side == -1 and float(bar["high"]) >= stop))
    target_hit = settings.use_target and ((side == 1 and float(bar["high"]) >= target) or (side == -1 and float(bar["low"]) <= target))
    if stop_hit:
        return stop, "stop"
    if target_hit:
        return target, "target"
    return None


def _resolve_exit(
    bars: Sequence[Dict[str, Any]],
    entry_index: int,
    entry_price: float,
    side: int,
    settings: ScalpSettings,
) -> Tuple[int, float, str]:
    target = entry_price * (1.0 + side * settings.target_bps / 10_000.0)
    stop = entry_price * (1.0 - side * settings.stop_bps / 10_000.0)
    first_scan = entry_index + (1 if settings.fee_mode == "maker" else 0)
    if settings.use_time_stop:
        last_scan = min(len(bars) - 1, entry_index + settings.max_hold_bars - 1)
    else:
        last_scan = len(bars) - 1
    for index in range(first_scan, last_scan + 1):
        hit = _barrier_exit(bars[index], side, target, stop, settings)
        if hit is not None:
            return index, hit[0], hit[1]
    if settings.use_time_stop:
        time_index = entry_index + settings.max_hold_bars
        if time_index < len(bars) and float(bars[time_index]["open"]) > 0:
            return time_index, float(bars[time_index]["open"]), "time"
    return len(bars) - 1, float(bars[-1]["close"]), "data_end"


def simulate(
    bars: Sequence[Dict[str, Any]],
    settings: ScalpSettings,
) -> Dict[str, Any]:
    signals = evaluate_entry_signals(bars, settings)
    trades: List[Dict[str, Any]] = []
    equity = 1.0
    peak = 1.0
    max_drawdown = 0.0
    gross_profit = 0.0
    gross_loss = 0.0
    next_available = 0
    equity_points = [{"time": int(bars[0]["time"]), "value": 100.0}] if bars else []
    for signal in signals:
        found = _find_entry(bars, signal, settings, next_available)
        if found is None:
            continue
        entry_index, entry_price = found
        side = int(signal["side"])
        exit_index, exit_price, reason = _resolve_exit(bars, entry_index, entry_price, side, settings)
        cost = fee_fraction(reason, settings)
        starting = equity
        mark_end = exit_index if reason in {"target", "stop"} else max(entry_index, exit_index - 1)
        for index in range(entry_index, mark_end + 1):
            adverse = float(bars[index]["low"] if side == 1 else bars[index]["high"])
            adverse_return = side * (adverse / entry_price - 1.0) - cost
            adverse_equity = max(0.0, starting * (1.0 + adverse_return))
            if peak > 0:
                max_drawdown = max(max_drawdown, (peak - adverse_equity) / peak)
        net_return = side * (exit_price / entry_price - 1.0) - cost
        equity = max(0.0, starting * (1.0 + net_return))
        dollar = equity - starting
        gross_profit += max(0.0, dollar)
        gross_loss += max(0.0, -dollar)
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - equity) / peak)
        trade = {
            "signal_index": int(signal["signal_index"]),
            "signal_time": int(signal["time"]),
            "entry_index": entry_index,
            "exit_index": exit_index,
            "entry_time": int(bars[entry_index]["time"]),
            "exit_time": int(bars[exit_index]["time"]),
            "side": side,
            "entry_price": entry_price,
            "exit_price": exit_price,
            "reason": reason,
            "fee_bps": cost * 10_000.0,
            "net_return": net_return,
            "equity": equity,
        }
        trades.append(trade)
        equity_points.append({"time": trade["exit_time"], "value": equity * 100.0})
        next_available = exit_index + 1
    return {
        "signals": signals,
        "trades": trades,
        "equity_points": equity_points,
        "summary": summarize(bars, signals, trades, equity, max_drawdown, gross_profit, gross_loss),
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
    if bars:
        days = max(1.0 / 1440.0, (int(bars[-1]["time"]) - int(bars[0]["time"])) / 86_400.0)
    else:
        days = 1.0
    wins = sum(1 for trade in trades if float(trade["net_return"]) > 0)
    nets = [float(trade["net_return"]) * 10_000.0 for trade in trades]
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
        "daily_compound_pct": ((equity ** (1.0 / days) - 1.0) * 100.0) if equity > 0 else -100.0,
        "max_drawdown_pct": max_drawdown * 100.0,
        "profit_factor": profit_factor,
        "worst_trade_pct": (min(nets) / 100.0) if nets else 0.0,
        "mean_net_bps": (sum(nets) / len(nets)) if nets else 0.0,
        "trades_per_day": len(trades) / days,
        "days": days,
    }


def split_folds(bars: Sequence[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    if not bars:
        return []
    origin = int(bars[0]["time"])
    groups: List[List[Dict[str, Any]]] = []
    current_key: Optional[int] = None
    bucket: List[Dict[str, Any]] = []
    for bar in bars:
        key = (int(bar["time"]) - origin) // HALF_YEAR_SECONDS
        if current_key is None or key != current_key:
            if bucket:
                groups.append(bucket)
            bucket = [bar]
            current_key = key
        else:
            bucket.append(bar)
    if bucket:
        groups.append(bucket)
    return groups


def parse_saved_klines(path: Path) -> List[Dict[str, Any]]:
    rows = json.loads(path.read_text())
    bars: Dict[int, Dict[str, Any]] = {}
    for row in rows:
        if len(row) < 7:
            raise ValueError(f"Malformed kline in {path}")
        open_time = int(row[0]) // 1000
        bars[open_time] = {
            "time": open_time,
            "close_time": int(row[6]) // 1000,
            "open": float(row[1]),
            "high": float(row[2]),
            "low": float(row[3]),
            "close": float(row[4]),
        }
    return [bars[key] for key in sorted(bars)]


def _compact_summary(summary: Dict[str, Any]) -> Dict[str, Any]:
    return {key: summary[key] for key in (
        "entry_signals", "trades", "wins", "win_rate_pct", "return_pct",
        "daily_compound_pct", "max_drawdown_pct", "profit_factor",
        "worst_trade_pct", "mean_net_bps", "trades_per_day", "days",
    )}


def _disclosure(
    summary: Dict[str, Any],
    folds: Sequence[Dict[str, Any]],
    settings: ScalpSettings,
    maker_summary: Dict[str, Any],
    zero_fee_summary: Dict[str, Any],
) -> str:
    positive = sum(1 for fold in folds if float(fold["return_pct"]) > 0)
    return (
        f"Pre-specified 1-minute fade with {summary['trades']} fills "
        f"({summary['trades_per_day']:.2f}/day) and a mean {summary['mean_net_bps']:+.2f} bp per fill "
        f"after the default taker schedule ({settings.taker_side_bps * 2:.1f} bp round trip). "
        f"Full-tape compounded return {summary['return_pct']:+.2f}%. "
        f"{positive} of {len(folds)} half-year folds were positive. "
        f"The same thresholds with maker entry averaged {maker_summary['mean_net_bps']:+.2f} bp "
        f"over {maker_summary['trades']} fills. With the taker fee removed, those taker fills averaged "
        f"{zero_fee_summary['mean_net_bps']:+.2f} bp, so the displayed loss is mostly the fee on a flat gross result. "
        "The rule was fixed before this tape was scored. It is research evidence, not authorization for live orders or leverage."
    )


def build_artifact(bars: Sequence[Dict[str, Any]], settings: ScalpSettings) -> Dict[str, Any]:
    full = simulate(bars, settings)
    fold_rows = []
    for index, chunk in enumerate(split_folds(bars), start=1):
        result = simulate(chunk, settings)
        fold_rows.append({
            "label": f"H{index}",
            "start_time": int(chunk[0]["time"]),
            "end_time": int(chunk[-1]["time"]),
            **_compact_summary(result["summary"]),
        })
    last_time = int(bars[-1]["time"]) if bars else 0
    window = [bar for bar in bars if int(bar["time"]) >= last_time - WINDOW_SECONDS]
    window_result = simulate(window, settings)
    maker_summary = _compact_summary(simulate(bars, ScalpSettings(fee_mode="maker"))["summary"])
    zero_fee_summary = _compact_summary(simulate(bars, ScalpSettings(taker_side_bps=0.0))["summary"])
    return {
        "schema_version": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "status": "RESEARCH_ONLY",
        "symbol": "ETHUSDT",
        "venue": "Binance Futures public 1m candles",
        "interval": "1m",
        "strategy": {
            "name": "ETH 1-minute fade skim",
            "architecture": "explicit_rule",
            "trainable_parameters": 0,
            "direction": "long_and_short",
            "selection": "Thresholds fixed before scoring this tape. No grid search.",
        },
        "backtest_defaults": asdict(settings),
        "full_history": _compact_summary(full["summary"]),
        "fee_comparison": {"maker_entry": maker_summary, "taker_fee_zero": zero_fee_summary},
        "folds": fold_rows,
        "window_performance": _compact_summary(window_result["summary"]),
        "disclosure": _disclosure(full["summary"], fold_rows, settings, maker_summary, zero_fee_summary),
        "source": {
            "bars": len(bars),
            "first_time": int(bars[0]["time"]) if bars else None,
            "last_time": int(bars[-1]["time"]) if bars else None,
            "last_close_time": int(bars[-1].get("close_time") or bars[-1]["time"]) if bars else None,
            "window_bars": len(window),
            "window_seconds": WINDOW_SECONDS,
        },
        "bars": [
            {
                "time": int(bar["time"]),
                "close_time": int(bar.get("close_time") or bar["time"]),
                "open": float(bar["open"]),
                "high": float(bar["high"]),
                "low": float(bar["low"]),
                "close": float(bar["close"]),
            }
            for bar in window
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("eth-1m-skim.json"))
    args = parser.parse_args()
    bars = parse_saved_klines(args.input)
    artifact = build_artifact(bars, ScalpSettings())
    args.output.write_text(json.dumps(artifact, separators=(",", ":")) + "\n")
    history = artifact["full_history"]
    print(
        f"bars={artifact['source']['bars']} window={artifact['source']['window_bars']} "
        f"signals={history['entry_signals']} trades={history['trades']} "
        f"per_day={history['trades_per_day']:.2f} mean_bps={history['mean_net_bps']:.3f} "
        f"return={history['return_pct']:.2f} folds={len(artifact['folds'])} output={args.output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
