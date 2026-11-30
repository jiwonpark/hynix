#!/usr/bin/env python3
"""Causal ETH trend-reversal neural-network research harness.

This script is deliberately offline-only: it reads saved public candle JSON,
does not import exchange clients, and cannot place orders.  It compares a small
MLP with a tiny causal Transformer using purged walk-forward predictions.  The
newest half-year is held back until model and probability-threshold selection
have completed on development folds.

PyTorch and NumPy are research dependencies and are intentionally not added to
the production backend requirements.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import math
import random
import statistics
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend import causal_ridge
from scripts.research_eth_improvement import HALF_YEAR_SECONDS, load_rows


SECONDS_PER_DAY = 86_400
DIRECTIONAL_FEATURES = {
    "return_1_bps",
    "return_6_bps",
    "momentum_accel_bps",
    "macd_hist_atr",
    "macd_hist_diff_atr",
    "rsi_centered",
    "rsi_delta",
    "price_ma_atr",
    "ma_spread_atr",
    "ma_slope_atr",
    "ma_ride_hang",
    "candle_body_atr",
    "candle_clv",
}


@dataclass(frozen=True)
class ReversalConfig:
    context_bars: int = 32
    trend_lookback: int = 18
    trend_persistence: int = 3
    min_trend_atr: float = 1.0
    horizon_bars: int = 6
    target_atr: float = 1.5
    stop_atr: float = 1.0
    cost_bps: float = 20.0


@dataclass(frozen=True)
class ReversalEvent:
    signal_index: int
    entry_index: int
    exit_index: int
    side: int
    trend_side: int
    entry_price: float
    exit_price: float
    atr: float
    reason: str
    label: int


@dataclass(frozen=True)
class Fold:
    name: str
    start: int
    end: int


def _linear_slope(values: Sequence[float]) -> float:
    """Least-squares slope with an implicit 0..N-1 x-axis."""
    size = len(values)
    if size < 2:
        return 0.0
    x_mean = (size - 1) / 2.0
    y_mean = statistics.fmean(values)
    denominator = sum((idx - x_mean) ** 2 for idx in range(size))
    if denominator <= 0:
        return 0.0
    return sum((idx - x_mean) * (float(value) - y_mean) for idx, value in enumerate(values)) / denominator


def causal_trend_states(
    bars: Sequence[Dict[str, Any]],
    atr: Sequence[Optional[float]],
    config: ReversalConfig,
) -> List[int]:
    """Return established trend direction using data no later than each bar."""
    closes = [float(bar["close"]) for bar in bars]
    raw = [0] * len(bars)
    lookback = config.trend_lookback
    for idx in range(lookback - 1, len(bars)):
        atr_value = atr[idx]
        if atr_value is None or float(atr_value) <= 0:
            continue
        slope = _linear_slope(closes[idx - lookback + 1 : idx + 1])
        total_move_atr = slope * (lookback - 1) / float(atr_value)
        if abs(total_move_atr) >= config.min_trend_atr:
            raw[idx] = 1 if total_move_atr > 0 else -1

    established = [0] * len(bars)
    persistence = max(1, config.trend_persistence)
    for idx in range(persistence - 1, len(bars)):
        direction = raw[idx]
        if direction and all(raw[pos] == direction for pos in range(idx - persistence + 1, idx + 1)):
            established[idx] = direction
    return established


def reversal_barrier_event(
    bars: Sequence[Dict[str, Any]],
    signal_index: int,
    trend_side: int,
    atr_value: float,
    config: ReversalConfig,
) -> Optional[ReversalEvent]:
    """Create a next-open, first-passage reversal event for one signal candle.

    If target and stop are both touched in the same candle, the stop is assumed
    to occur first.  This deliberately avoids favorable intrabar ordering.
    """
    entry_index = signal_index + 1
    last_index = entry_index + config.horizon_bars - 1
    if trend_side not in {-1, 1} or entry_index >= len(bars) or last_index >= len(bars):
        return None
    side = -trend_side
    entry = float(bars[entry_index]["open"])
    if entry <= 0 or atr_value <= 0:
        return None
    target = entry + side * config.target_atr * atr_value
    stop = entry - side * config.stop_atr * atr_value
    exit_index = last_index
    exit_price = float(bars[last_index]["close"])
    reason = "horizon"
    for idx in range(entry_index, last_index + 1):
        high = float(bars[idx]["high"])
        low = float(bars[idx]["low"])
        target_hit = high >= target if side > 0 else low <= target
        stop_hit = low <= stop if side > 0 else high >= stop
        if stop_hit:
            exit_index = idx
            exit_price = stop
            reason = "stop"
            break
        if target_hit:
            exit_index = idx
            exit_price = target
            reason = "target"
            break
    return ReversalEvent(
        signal_index=signal_index,
        entry_index=entry_index,
        exit_index=exit_index,
        side=side,
        trend_side=trend_side,
        entry_price=entry,
        exit_price=exit_price,
        atr=atr_value,
        reason=reason,
        label=1 if reason == "target" else 0,
    )


def build_dataset(
    bars: Sequence[Dict[str, Any]],
    config: ReversalConfig,
) -> Tuple[Any, Any, List[int], List[ReversalEvent], List[str]]:
    """Build trend-aligned sequences and labels without future input leakage."""
    import numpy as np

    settings = causal_ridge.normalize_settings({
        **causal_ridge.DEFAULT_SETTINGS,
        "interval": "4h",
        "use_momentum": True,
        "use_macd": True,
        "use_rsi": True,
        "use_ma": True,
        "use_volatility": True,
    })
    indicators, rows = causal_ridge.build_feature_rows(bars, settings)
    trends = causal_trend_states(bars, indicators["atr"], config)
    feature_names = next((list(row["names"]) for row in rows if row is not None), [])
    directional = [name in DIRECTIONAL_FEATURES for name in feature_names]
    sequences: List[List[List[float]]] = []
    labels: List[int] = []
    indices: List[int] = []
    events: List[ReversalEvent] = []
    earliest = max(config.context_bars - 1, config.trend_lookback + config.trend_persistence)
    for idx in range(earliest, len(bars)):
        trend_side = trends[idx]
        if not trend_side:
            continue
        start = idx - config.context_bars + 1
        context = rows[start : idx + 1]
        if len(context) != config.context_bars or any(row is None for row in context):
            continue
        atr_value = indicators["atr"][idx]
        if atr_value is None:
            continue
        event = reversal_barrier_event(bars, idx, trend_side, float(atr_value), config)
        if event is None:
            continue
        sequence: List[List[float]] = []
        for row in context:
            assert row is not None
            if list(row["names"]) != feature_names:
                raise ValueError("Feature schema changed inside the sequence")
            sequence.append([
                float(value) * trend_side if directional[pos] else float(value)
                for pos, value in enumerate(row["values"])
            ])
        sequences.append(sequence)
        labels.append(event.label)
        indices.append(idx)
        events.append(event)
    return (
        np.asarray(sequences, dtype=np.float32),
        np.asarray(labels, dtype=np.float32),
        indices,
        events,
        feature_names,
    )


def chronological_folds(
    bars: Sequence[Dict[str, Any]],
    holdout_start: int,
    initial_train_days: int = 365,
) -> List[Fold]:
    first_eval_time = int(bars[0]["time"]) + initial_train_days * SECONDS_PER_DAY
    holdout_time = int(bars[holdout_start]["time"])
    boundaries = [first_eval_time]
    while boundaries[-1] + HALF_YEAR_SECONDS < holdout_time:
        boundaries.append(boundaries[-1] + HALF_YEAR_SECONDS)
    boundaries.append(holdout_time)
    indices: List[int] = []
    cursor = 0
    for boundary in boundaries:
        while cursor < len(bars) and int(bars[cursor]["time"]) < boundary:
            cursor += 1
        indices.append(cursor)
    return [
        Fold(name=f"dev-{pos + 1}", start=indices[pos], end=indices[pos + 1])
        for pos in range(len(indices) - 1)
        if indices[pos + 1] - indices[pos] >= 300
    ]


def _model_classes(torch: Any) -> Tuple[Any, Any]:
    nn = torch.nn

    class MLP(nn.Module):
        def __init__(self, context: int, features: int) -> None:
            super().__init__()
            self.net = nn.Sequential(
                nn.Flatten(),
                nn.Linear(context * features, 64),
                nn.GELU(),
                nn.Dropout(0.20),
                nn.Linear(64, 24),
                nn.GELU(),
                nn.Dropout(0.10),
                nn.Linear(24, 1),
            )

        def forward(self, values: Any) -> Any:
            return self.net(values).squeeze(-1)

    class TinyCausalTransformer(nn.Module):
        def __init__(self, context: int, features: int) -> None:
            super().__init__()
            width = 32
            self.context = context
            self.input_projection = nn.Linear(features, width)
            self.position = nn.Parameter(torch.zeros(1, context, width))
            layer = nn.TransformerEncoderLayer(
                d_model=width,
                nhead=4,
                dim_feedforward=64,
                dropout=0.15,
                activation="gelu",
                batch_first=True,
                norm_first=True,
            )
            self.encoder = nn.TransformerEncoder(layer, num_layers=2)
            self.norm = nn.LayerNorm(width)
            self.head = nn.Linear(width, 1)
            nn.init.normal_(self.position, std=0.02)

        def forward(self, values: Any) -> Any:
            hidden = self.input_projection(values) + self.position
            causal_mask = torch.triu(
                torch.ones(self.context, self.context, dtype=torch.bool, device=values.device),
                diagonal=1,
            )
            encoded = self.encoder(hidden, mask=causal_mask)
            return self.head(self.norm(encoded[:, -1, :])).squeeze(-1)

    return MLP, TinyCausalTransformer


def _standardizer(train_x: Any) -> Tuple[Any, Any]:
    import numpy as np

    flat = train_x.reshape(-1, train_x.shape[-1]).astype(np.float64)
    mean = flat.mean(axis=0).astype(np.float32)
    scale = flat.std(axis=0).astype(np.float32)
    scale[scale < 1e-6] = 1.0
    return mean, scale


def _apply_standardizer(values: Any, mean: Any, scale: Any) -> Any:
    import numpy as np

    return np.clip((values - mean) / scale, -8.0, 8.0).astype(np.float32)


def train_predict(
    model_name: str,
    train_x: Any,
    train_y: Any,
    test_x: Any,
    *,
    seed: int,
    epochs: int,
    batch_size: int,
) -> Tuple[Any, Dict[str, Any]]:
    import numpy as np
    import torch

    torch.set_num_threads(min(6, max(1, torch.get_num_threads())))
    torch.manual_seed(seed)
    np.random.seed(seed)
    random.seed(seed)
    if len(train_x) < 300 or len(test_x) == 0:
        raise ValueError("Insufficient train/test samples")

    validation_size = max(80, int(len(train_x) * 0.15))
    validation_size = min(validation_size, len(train_x) - 200)
    core_x, validation_x = train_x[:-validation_size], train_x[-validation_size:]
    core_y, validation_y = train_y[:-validation_size], train_y[-validation_size:]
    mean, scale = _standardizer(core_x)
    core_x = _apply_standardizer(core_x, mean, scale)
    validation_x = _apply_standardizer(validation_x, mean, scale)
    standardized_test = _apply_standardizer(test_x, mean, scale)

    MLP, Transformer = _model_classes(torch)
    model = (MLP if model_name == "mlp" else Transformer)(train_x.shape[1], train_x.shape[2])
    positive = max(1.0, float(core_y.sum()))
    negative = max(1.0, float(len(core_y) - core_y.sum()))
    positive_weight = min(8.0, max(1.0, negative / positive))
    criterion = torch.nn.BCEWithLogitsLoss(pos_weight=torch.tensor(positive_weight))
    optimizer = torch.optim.AdamW(model.parameters(), lr=8e-4, weight_decay=2e-3)
    x_tensor = torch.from_numpy(core_x)
    y_tensor = torch.from_numpy(core_y)
    validation_tensor = torch.from_numpy(validation_x)
    validation_target = torch.from_numpy(validation_y)
    best_loss = math.inf
    best_epoch = 0
    best_state: Optional[Dict[str, Any]] = None
    patience = 4
    stale = 0
    generator = torch.Generator().manual_seed(seed)
    for epoch in range(max(1, epochs)):
        model.train()
        order = torch.randperm(len(x_tensor), generator=generator)
        for offset in range(0, len(order), batch_size):
            batch = order[offset : offset + batch_size]
            optimizer.zero_grad(set_to_none=True)
            loss = criterion(model(x_tensor[batch]), y_tensor[batch])
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
        model.eval()
        with torch.no_grad():
            validation_loss = float(criterion(model(validation_tensor), validation_target).item())
        if validation_loss < best_loss - 1e-5:
            best_loss = validation_loss
            best_epoch = epoch + 1
            best_state = copy.deepcopy(model.state_dict())
            stale = 0
        else:
            stale += 1
            if stale >= patience:
                break
    if best_state is None:
        raise RuntimeError("Neural model did not produce a checkpoint")
    model.load_state_dict(best_state)
    model.eval()
    test_tensor = torch.from_numpy(standardized_test)
    predictions: List[Any] = []
    with torch.no_grad():
        for offset in range(0, len(test_tensor), batch_size):
            logits = model(test_tensor[offset : offset + batch_size])
            predictions.append(torch.sigmoid(logits).cpu().numpy())
    probs = np.concatenate(predictions).astype(np.float64)
    return probs, {
        "best_epoch": best_epoch,
        "validation_loss": best_loss,
        "positive_weight": positive_weight,
        "train_samples": len(core_x),
        "validation_samples": len(validation_x),
    }


def average_precision(labels: Sequence[int], probabilities: Sequence[float]) -> float:
    positives = sum(int(value) for value in labels)
    if positives <= 0:
        return 0.0
    ordered = sorted(range(len(labels)), key=lambda idx: probabilities[idx], reverse=True)
    true_positives = 0
    precision_sum = 0.0
    for rank, idx in enumerate(ordered, start=1):
        if int(labels[idx]):
            true_positives += 1
            precision_sum += true_positives / rank
    return precision_sum / positives


def classification_metrics(labels: Sequence[int], probabilities: Sequence[float]) -> Dict[str, float]:
    if not labels:
        return {"samples": 0.0, "prevalence": 0.0, "average_precision": 0.0, "brier": 0.0}
    return {
        "samples": float(len(labels)),
        "prevalence": statistics.fmean(labels),
        "average_precision": average_precision(labels, probabilities),
        "brier": statistics.fmean((float(prob) - int(label)) ** 2 for label, prob in zip(labels, probabilities)),
    }


def simulate_compound(
    bars: Sequence[Dict[str, Any]],
    events: Sequence[ReversalEvent],
    probabilities: Sequence[float],
    threshold: float,
    cost_bps: float,
) -> Dict[str, Any]:
    """Compound one-at-a-time, 1x paper trades from position-independent signals."""
    candidates = sorted(zip(events, probabilities), key=lambda pair: pair[0].signal_index)
    equity = 1.0
    peak = 1.0
    max_drawdown = 0.0
    next_signal_index = -1
    dollar_pnls: List[float] = []
    trade_returns: List[float] = []
    selected: List[ReversalEvent] = []
    cost = cost_bps / 10_000.0
    for event, probability in candidates:
        if probability < threshold or event.signal_index < next_signal_index:
            continue
        starting_equity = equity
        for idx in range(event.entry_index, event.exit_index + 1):
            bar = bars[idx]
            adverse = float(bar["low"] if event.side > 0 else bar["high"])
            adverse_return = event.side * (adverse / event.entry_price - 1.0) - cost
            adverse_equity = max(0.0, starting_equity * (1.0 + adverse_return))
            if peak > 0:
                max_drawdown = max(max_drawdown, (peak - adverse_equity) / peak)
        net_return = event.side * (event.exit_price / event.entry_price - 1.0) - cost
        equity = max(0.0, starting_equity * (1.0 + net_return))
        pnl = equity - starting_equity
        dollar_pnls.append(pnl)
        trade_returns.append(net_return)
        selected.append(event)
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - equity) / peak)
        next_signal_index = event.exit_index
        if equity <= 0:
            break
    gains = sum(value for value in dollar_pnls if value > 0)
    losses = -sum(value for value in dollar_pnls if value < 0)
    if candidates:
        first_time = int(bars[candidates[0][0].signal_index]["time"])
        last_time = int(bars[candidates[-1][0].signal_index]["time"])
        days = max(1.0, (last_time - first_time) / SECONDS_PER_DAY)
    else:
        days = 1.0
    daily_compound = equity ** (1.0 / days) - 1.0 if equity > 0 else -1.0
    return {
        "trades": len(selected),
        "wins": sum(value > 0 for value in trade_returns),
        "win_rate_pct": (sum(value > 0 for value in trade_returns) / len(trade_returns) * 100.0) if trade_returns else None,
        "return_pct": (equity - 1.0) * 100.0,
        "daily_compound_pct": daily_compound * 100.0,
        "max_drawdown_pct": max_drawdown * 100.0,
        "profit_factor": gains / losses if losses > 0 else (math.inf if gains > 0 else 0.0),
        "worst_trade_pct": min(trade_returns) * 100.0 if trade_returns else 0.0,
        "target_exits": sum(event.reason == "target" for event in selected),
        "stop_exits": sum(event.reason == "stop" for event in selected),
        "horizon_exits": sum(event.reason == "horizon" for event in selected),
        "days": days,
    }


def threshold_score(fold_metrics: Sequence[Dict[str, Any]], total: Dict[str, Any]) -> float:
    if total["trades"] < 20:
        return -1_000.0 + total["trades"]
    positive = sum(row["return_pct"] > 0 for row in fold_metrics)
    worst = min((row["return_pct"] for row in fold_metrics), default=-100.0)
    pf = min(3.0, float(total["profit_factor"]))
    return (
        total["return_pct"] / max(5.0, total["max_drawdown_pct"])
        + 0.35 * positive
        + 0.25 * pf
        + 0.10 * worst
    )


def select_threshold(
    bars: Sequence[Dict[str, Any]],
    fold_predictions: Sequence[Dict[str, Any]],
    cost_bps: float,
) -> Dict[str, Any]:
    candidates = (0.50, 0.55, 0.60, 0.65, 0.70, 0.75)
    ranked: List[Dict[str, Any]] = []
    for threshold in candidates:
        fold_metrics = [
            simulate_compound(bars, row["events"], row["probabilities"], threshold, cost_bps)
            for row in fold_predictions
        ]
        all_events = [event for row in fold_predictions for event in row["events"]]
        all_probabilities = [prob for row in fold_predictions for prob in row["probabilities"]]
        total = simulate_compound(bars, all_events, all_probabilities, threshold, cost_bps)
        ranked.append({
            "threshold": threshold,
            "score": threshold_score(fold_metrics, total),
            "positive_folds": sum(row["return_pct"] > 0 for row in fold_metrics),
            "folds": fold_metrics,
            "total": total,
        })
    return max(ranked, key=lambda row: row["score"])


def _fmt(metrics: Dict[str, Any]) -> str:
    pf = metrics["profit_factor"]
    pf_text = "inf" if math.isinf(pf) else f"{pf:.2f}"
    return (
        f"ret={metrics['return_pct']:+.2f}% daily={metrics['daily_compound_pct']:+.4f}% "
        f"dd={metrics['max_drawdown_pct']:.2f}% PF={pf_text} "
        f"trades={metrics['trades']} win={metrics['win_rate_pct'] if metrics['win_rate_pct'] is not None else 0:.1f}%"
    )


def _json_safe(value: Any) -> Any:
    """Convert non-finite metrics to explicit strings for standards-compliant JSON."""
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, tuple):
        return [_json_safe(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return "Infinity" if value > 0 else "-Infinity"
    return value


def build_holdout_artifact(
    *,
    bars: Sequence[Dict[str, Any]],
    holdout_start: int,
    events: Sequence[ReversalEvent],
    probabilities: Sequence[float],
    selected_threshold: float,
    performance: Dict[str, Any],
    classification: Dict[str, float],
    config: ReversalConfig,
    seed: int,
    feature_names: Sequence[str],
) -> Dict[str, Any]:
    """Build the compact frozen artifact consumed by the research UI."""
    compact_bars = [
        {
            "time": int(bar["time"]),
            "close_time": int(bar["close_time"]),
            "open": float(bar["open"]),
            "high": float(bar["high"]),
            "low": float(bar["low"]),
            "close": float(bar["close"]),
            "volume": float(bar.get("volume", 0.0) or 0.0),
        }
        for bar in bars[holdout_start:]
    ]
    compact_signals = []
    for event, probability in zip(events, probabilities):
        compact_signals.append({
            "signal_index": int(event.signal_index - holdout_start),
            "time": int(bars[event.signal_index]["time"]),
            "probability": float(probability),
            "trend_side": int(event.trend_side),
            "side": int(event.side),
            "atr": float(event.atr),
            "trained_entry_time": int(bars[event.entry_index]["time"]),
            "trained_exit_time": int(bars[event.exit_index]["time"]),
            "trained_entry_price": float(event.entry_price),
            "trained_exit_price": float(event.exit_price),
            "trained_reason": event.reason,
            "label": int(event.label),
        })
    return {
        "schema_version": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "status": "RESEARCH_ONLY",
        "symbol": "ETHUSDT",
        "venue": "Binance Futures public candles",
        "interval": "4h",
        "scope": "reserved_holdout",
        "seed": int(seed),
        "selected_threshold": float(selected_threshold),
        "model": {
            "name": "Tiny causal reversal Transformer",
            "context_bars": config.context_bars,
            "input_features": len(feature_names),
            "feature_names": list(feature_names),
            "embedding_width": 32,
            "encoder_layers": 2,
            "attention_heads": 4,
            "feed_forward_width": 64,
            "dropout": 0.15,
            "output": "P(reversal target before continuation stop)",
        },
        "training_label": {
            "trend_lookback": config.trend_lookback,
            "trend_persistence": config.trend_persistence,
            "min_trend_atr": config.min_trend_atr,
            "horizon_bars": config.horizon_bars,
            "target_atr": config.target_atr,
            "stop_atr": config.stop_atr,
            "same_bar_ordering": "stop_first",
        },
        "backtest_defaults": {
            "threshold": float(selected_threshold),
            "horizon_bars": config.horizon_bars,
            "target_atr": config.target_atr,
            "stop_atr": config.stop_atr,
            "cost_bps": config.cost_bps,
            "leverage": 1.0,
            "fill_model": "next_bar_open",
        },
        "reported_performance": performance,
        "classification": classification,
        "source": {
            "total_bars": len(bars),
            "holdout_bars": len(compact_bars),
            "holdout_start_time": int(compact_bars[0]["time"]),
            "holdout_end_time": int(compact_bars[-1]["time"]),
            "last_completed_close_time": int(compact_bars[-1]["close_time"]),
        },
        "bars": compact_bars,
        "entry_signals": compact_signals,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--four-hour", nargs="+", type=Path, required=True)
    parser.add_argument("--models", nargs="+", choices=("mlp", "transformer"), default=("mlp", "transformer"))
    parser.add_argument("--context-bars", type=int, default=32)
    parser.add_argument("--trend-lookback", type=int, default=18)
    parser.add_argument("--trend-persistence", type=int, default=3)
    parser.add_argument("--min-trend-atr", type=float, default=1.0)
    parser.add_argument("--horizon-bars", type=int, default=6)
    parser.add_argument("--target-atr", type=float, default=1.5)
    parser.add_argument("--stop-atr", type=float, default=1.0)
    parser.add_argument("--cost-bps", type=float, default=20.0)
    parser.add_argument("--epochs", type=int, default=16)
    parser.add_argument("--batch-size", type=int, default=256)
    parser.add_argument("--seed", type=int, default=20261130)
    parser.add_argument("--json-output", type=Path)
    parser.add_argument(
        "--artifact-output",
        type=Path,
        help="Write a compact frozen Transformer holdout artifact for the research UI.",
    )
    args = parser.parse_args()

    config = ReversalConfig(
        context_bars=max(8, args.context_bars),
        trend_lookback=max(4, args.trend_lookback),
        trend_persistence=max(1, args.trend_persistence),
        min_trend_atr=max(0.0, args.min_trend_atr),
        horizon_bars=max(1, args.horizon_bars),
        target_atr=max(0.1, args.target_atr),
        stop_atr=max(0.1, args.stop_atr),
        cost_bps=max(0.0, args.cost_bps),
    )
    bars = causal_ridge.parse_binance_klines(load_rows(args.four_hour), "4h")
    if len(bars) < 2_000:
        raise ValueError("At least 2,000 completed 4h candles are required")
    features, labels, indices, events, feature_names = build_dataset(bars, config)
    holdout_time = int(bars[-1]["time"]) - HALF_YEAR_SECONDS
    holdout_start = next(idx for idx, bar in enumerate(bars) if int(bar["time"]) >= holdout_time)
    folds = chronological_folds(bars, holdout_start)
    print(
        f"bars={len(bars)} events={len(events)} positives={int(labels.sum())} "
        f"prevalence={labels.mean():.3f} features={len(feature_names)} context={config.context_bars} "
        f"dev_folds={len(folds)} holdout_bars={len(bars) - holdout_start}",
        flush=True,
    )
    print(f"config={json.dumps(asdict(config), sort_keys=True)}", flush=True)

    results: Dict[str, Any] = {
        "config": asdict(config),
        "bars": len(bars),
        "events": len(events),
        "positive_labels": int(labels.sum()),
        "prevalence": float(labels.mean()),
        "feature_names": feature_names,
        "development_folds": [asdict(fold) for fold in folds],
        "holdout": {"start": holdout_start, "end": len(bars)},
        "models": {},
    }
    indices_array = list(indices)
    for model_pos, model_name in enumerate(args.models):
        print(f"MODEL {model_name}", flush=True)
        dev_predictions: List[Dict[str, Any]] = []
        training_rows: List[Dict[str, Any]] = []
        for fold_pos, fold in enumerate(folds):
            train_positions = [
                pos for pos, idx in enumerate(indices_array)
                if idx + config.horizon_bars < fold.start
            ]
            test_positions = [pos for pos, idx in enumerate(indices_array) if fold.start <= idx < fold.end]
            if len(train_positions) < 300 or not test_positions:
                continue
            probs, training = train_predict(
                model_name,
                features[train_positions],
                labels[train_positions],
                features[test_positions],
                seed=args.seed + model_pos * 100 + fold_pos,
                epochs=args.epochs,
                batch_size=args.batch_size,
            )
            fold_labels = [int(labels[pos]) for pos in test_positions]
            metrics = classification_metrics(fold_labels, probs.tolist())
            row = {
                "fold": asdict(fold),
                "events": [events[pos] for pos in test_positions],
                "probabilities": probs.tolist(),
                "labels": fold_labels,
                "classification": metrics,
            }
            dev_predictions.append(row)
            training_rows.append({"fold": fold.name, **training})
            print(
                f"  {fold.name} train={len(train_positions)} test={len(test_positions)} "
                f"AP={metrics['average_precision']:.3f} base={metrics['prevalence']:.3f} "
                f"brier={metrics['brier']:.3f} epoch={training['best_epoch']}",
                flush=True,
            )
        if not dev_predictions:
            raise RuntimeError(f"No development predictions for {model_name}")
        selected = select_threshold(bars, dev_predictions, config.cost_bps)
        print(
            f"  SELECT threshold={selected['threshold']:.2f} positive_folds={selected['positive_folds']}/{len(dev_predictions)} "
            f"{_fmt(selected['total'])}",
            flush=True,
        )
        print(
            "  fold_returns=" + json.dumps([round(row["return_pct"], 3) for row in selected["folds"]]),
            flush=True,
        )

        holdout_train = [
            pos for pos, idx in enumerate(indices_array)
            if idx + config.horizon_bars < holdout_start
        ]
        holdout_positions = [pos for pos, idx in enumerate(indices_array) if holdout_start <= idx < len(bars)]
        holdout_probs, holdout_training = train_predict(
            model_name,
            features[holdout_train],
            labels[holdout_train],
            features[holdout_positions],
            seed=args.seed + model_pos * 100 + 99,
            epochs=args.epochs,
            batch_size=args.batch_size,
        )
        holdout_events = [events[pos] for pos in holdout_positions]
        holdout_labels = [int(labels[pos]) for pos in holdout_positions]
        holdout_classification = classification_metrics(holdout_labels, holdout_probs.tolist())
        holdout_performance = simulate_compound(
            bars,
            holdout_events,
            holdout_probs.tolist(),
            selected["threshold"],
            config.cost_bps,
        )
        print(
            f"  HOLDOUT AP={holdout_classification['average_precision']:.3f} "
            f"base={holdout_classification['prevalence']:.3f} brier={holdout_classification['brier']:.3f} "
            f"{_fmt(holdout_performance)}",
            flush=True,
        )
        results["models"][model_name] = {
            "selected_threshold": selected["threshold"],
            "development": {
                "positive_folds": selected["positive_folds"],
                "fold_count": len(dev_predictions),
                "folds": selected["folds"],
                "total": selected["total"],
                "classification": classification_metrics(
                    [label for row in dev_predictions for label in row["labels"]],
                    [prob for row in dev_predictions for prob in row["probabilities"]],
                ),
                "training": training_rows,
            },
            "holdout": {
                "classification": holdout_classification,
                "performance": holdout_performance,
                "training": holdout_training,
            },
        }
        if args.artifact_output and model_name == "transformer":
            artifact = build_holdout_artifact(
                bars=bars,
                holdout_start=holdout_start,
                events=holdout_events,
                probabilities=holdout_probs.tolist(),
                selected_threshold=selected["threshold"],
                performance=holdout_performance,
                classification=holdout_classification,
                config=config,
                seed=args.seed,
                feature_names=feature_names,
            )
            args.artifact_output.parent.mkdir(parents=True, exist_ok=True)
            args.artifact_output.write_text(json.dumps(_json_safe(artifact), separators=(",", ":")) + "\n")
            print(f"wrote {args.artifact_output}", flush=True)
    if args.json_output:
        args.json_output.parent.mkdir(parents=True, exist_ok=True)
        args.json_output.write_text(json.dumps(_json_safe(results), indent=2, allow_nan=False) + "\n")
        print(f"wrote {args.json_output}", flush=True)


if __name__ == "__main__":
    main()
