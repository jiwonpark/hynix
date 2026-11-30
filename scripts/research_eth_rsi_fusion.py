#!/usr/bin/env python3
"""Strictly causal multi-timeframe RSI reversal research.

The signal model receives RSI values only.  For each completed ETHUSDT 4h
decision candle it evaluates both a long and a short candidate from completed
5m, 1h, 1d, and 1w candles.  Candidate inputs are direction-aligned, so a high
value always means RSI is stretched against the proposed reversal direction.

ATR is used only to define the future target/stop label and paper exits.  It is
never included in the model input.  The script is offline-only: it reads saved
public candle JSON and has no exchange client or order path.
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
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend import causal_ridge
from scripts.research_eth_improvement import HALF_YEAR_SECONDS, load_rows
from scripts.research_eth_reversal_nn import (
    Fold,
    ReversalEvent,
    _fmt,
    _json_safe,
    chronological_folds,
    classification_metrics,
    reversal_barrier_event,
    simulate_compound,
    threshold_score,
)


TIMEFRAMES = ("5m", "1h", "1d", "1w")
SECONDS_PER_DAY = 86_400


@dataclass(frozen=True)
class RsiFusionConfig:
    rsi_periods: Tuple[int, ...] = (2, 3, 5, 7, 9, 14, 21, 28)
    history_5m: int = 24
    history_1h: int = 24
    history_1d: int = 16
    history_1w: int = 12
    atr_period: int = 14
    horizon_bars: int = 6
    target_atr: float = 1.5
    stop_atr: float = 1.0
    cost_bps: float = 20.0
    branch_width: int = 16
    fusion_width: int = 32
    dropout: float = 0.15
    architecture: str = "linear"

    def histories(self) -> Dict[str, int]:
        return {
            "5m": self.history_5m,
            "1h": self.history_1h,
            "1d": self.history_1d,
            "1w": self.history_1w,
        }

    def input_values(self) -> int:
        return len(self.rsi_periods) * sum(self.histories().values())


def parse_saved_bars(paths: Sequence[Path], interval: str) -> List[Dict[str, Any]]:
    rows = load_rows(paths)
    if not rows:
        return []
    newest_close = max(int(float(row[6])) for row in rows if len(row) > 6) // 1000
    return causal_ridge.parse_binance_klines(rows, interval, now_seconds=newest_close + 1)


def completed_source_indices(
    decision_bars: Sequence[Dict[str, Any]],
    source_bars: Sequence[Dict[str, Any]],
) -> List[int]:
    """Index the newest source candle completed by each decision close."""
    result = [-1] * len(decision_bars)
    cursor = -1
    for decision_index, decision in enumerate(decision_bars):
        decision_close = int(decision["close_time"])
        while cursor + 1 < len(source_bars) and int(source_bars[cursor + 1]["close_time"]) <= decision_close:
            cursor += 1
        result[decision_index] = cursor
    return result


def rsi_tables(
    bars_by_timeframe: Dict[str, Sequence[Dict[str, Any]]],
    periods: Sequence[int],
) -> Dict[str, Dict[int, List[Optional[float]]]]:
    return {
        timeframe: {
            int(period): causal_ridge.wilder_rsi([float(bar["close"]) for bar in bars], int(period))
            for period in periods
        }
        for timeframe, bars in bars_by_timeframe.items()
    }


def aligned_rsi_input(
    *,
    side: int,
    decision_index: int,
    source_indices: Dict[str, Sequence[int]],
    tables: Dict[str, Dict[int, Sequence[Optional[float]]]],
    config: RsiFusionConfig,
) -> Optional[List[float]]:
    """Flatten oldest-to-newest RSI branches into one bounded model vector.

    A short candidate preserves raw RSI; a long candidate flips it as 100-RSI.
    Therefore +1 always represents maximum exhaustion against the candidate
    direction and -1 represents maximum momentum with it.
    """
    if side not in {-1, 1}:
        raise ValueError("side must be -1 or 1")
    values: List[float] = []
    for timeframe in TIMEFRAMES:
        latest = int(source_indices[timeframe][decision_index])
        history = config.histories()[timeframe]
        start = latest - history + 1
        if start < 0:
            return None
        for index in range(start, latest + 1):
            for period in config.rsi_periods:
                raw = tables[timeframe][int(period)][index]
                if raw is None or not math.isfinite(float(raw)):
                    return None
                aligned = float(raw) if side < 0 else 100.0 - float(raw)
                values.append((aligned - 50.0) / 50.0)
    if len(values) != config.input_values():
        raise RuntimeError(f"Expected {config.input_values()} RSI values, got {len(values)}")
    return values


def build_dataset(
    decision_bars: Sequence[Dict[str, Any]],
    bars_by_timeframe: Dict[str, Sequence[Dict[str, Any]]],
    config: RsiFusionConfig,
) -> Tuple[Any, Any, List[int], List[ReversalEvent], Dict[int, Dict[str, Any]]]:
    """Build two position-independent candidate samples per eligible candle."""
    import numpy as np

    missing = [timeframe for timeframe in TIMEFRAMES if not bars_by_timeframe.get(timeframe)]
    if missing:
        raise ValueError(f"Missing timeframe bars: {', '.join(missing)}")
    source_indices = {
        timeframe: completed_source_indices(decision_bars, bars_by_timeframe[timeframe])
        for timeframe in TIMEFRAMES
    }
    tables = rsi_tables(bars_by_timeframe, config.rsi_periods)
    atr = causal_ridge.wilder_atr(decision_bars, config.atr_period)
    inputs: List[List[float]] = []
    labels: List[int] = []
    indices: List[int] = []
    events: List[ReversalEvent] = []
    metadata: Dict[int, Dict[str, Any]] = {}
    for decision_index in range(len(decision_bars)):
        atr_value = atr[decision_index]
        if atr_value is None or float(atr_value) <= 0:
            continue
        per_side: Dict[int, List[float]] = {}
        for side in (1, -1):
            vector = aligned_rsi_input(
                side=side,
                decision_index=decision_index,
                source_indices=source_indices,
                tables=tables,
                config=config,
            )
            if vector is None:
                per_side = {}
                break
            per_side[side] = vector
        if not per_side:
            continue
        latest_rsi = {
            timeframe: {
                str(period): float(tables[timeframe][period][source_indices[timeframe][decision_index]])
                for period in config.rsi_periods
            }
            for timeframe in TIMEFRAMES
        }
        metadata[decision_index] = {
            "candidate_inputs": per_side,
            "atr": float(atr_value),
            "source_close_times": {
                timeframe: int(bars_by_timeframe[timeframe][source_indices[timeframe][decision_index]]["close_time"])
                for timeframe in TIMEFRAMES
            },
            "latest_rsi": latest_rsi,
        }
        for side in (1, -1):
            event = reversal_barrier_event(
                decision_bars,
                decision_index,
                trend_side=-side,
                atr_value=float(atr_value),
                config=config,  # type: ignore[arg-type]
            )
            if event is None:
                continue
            inputs.append(per_side[side])
            labels.append(event.label)
            indices.append(decision_index)
            events.append(event)
    return (
        np.asarray(inputs, dtype=np.float32),
        np.asarray(labels, dtype=np.float32),
        indices,
        events,
        metadata,
    )


def model_class(torch: Any, config: RsiFusionConfig) -> Any:
    nn = torch.nn
    branch_sizes = [config.histories()[timeframe] * len(config.rsi_periods) for timeframe in TIMEFRAMES]

    class MultiTimeframeRsiFusion(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.branch_sizes = branch_sizes
            self.branches = nn.ModuleList([
                nn.Sequential(
                    nn.Linear(size, config.branch_width),
                    nn.GELU(),
                    nn.LayerNorm(config.branch_width),
                )
                for size in branch_sizes
            ])
            self.fusion = nn.Sequential(
                nn.Linear(config.branch_width * len(TIMEFRAMES), config.fusion_width),
                nn.GELU(),
                nn.LayerNorm(config.fusion_width),
                nn.Dropout(config.dropout),
                nn.Linear(config.fusion_width, 1),
            )

        def forward(self, values: Any) -> Any:
            outputs = []
            offset = 0
            for size, branch in zip(self.branch_sizes, self.branches):
                outputs.append(branch(values[:, offset : offset + size]))
                offset += size
            return self.fusion(torch.cat(outputs, dim=1)).squeeze(-1)

    class LinearRsiBaseline(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.head = nn.Linear(config.input_values(), 1)

        def forward(self, values: Any) -> Any:
            return self.head(values).squeeze(-1)

    if config.architecture == "linear":
        return LinearRsiBaseline
    if config.architecture != "fusion":
        raise ValueError(f"Unknown architecture: {config.architecture}")
    return MultiTimeframeRsiFusion


def train_predict(
    train_x: Any,
    train_y: Any,
    test_x: Any,
    *,
    config: RsiFusionConfig,
    seed: int,
    epochs: int,
    batch_size: int,
) -> Tuple[Any, Dict[str, Any]]:
    import numpy as np
    import torch

    if len(train_x) < 500 or len(test_x) == 0:
        raise ValueError("Insufficient train/test samples")
    torch.set_num_threads(min(6, max(1, torch.get_num_threads())))
    torch.manual_seed(seed)
    np.random.seed(seed)
    random.seed(seed)
    model = model_class(torch, config)()
    positive = max(1.0, float(train_y.sum()))
    negative = max(1.0, float(len(train_y) - train_y.sum()))
    positive_weight = 1.0 if config.architecture == "linear" else min(6.0, max(1.0, negative / positive))
    criterion = torch.nn.BCEWithLogitsLoss(pos_weight=torch.tensor(positive_weight))
    if config.architecture == "linear":
        for parameter in model.parameters():
            torch.nn.init.zeros_(parameter)
        x_tensor = torch.from_numpy(train_x)
        y_tensor = torch.from_numpy(train_y)
        optimizer = torch.optim.LBFGS(
            model.parameters(),
            lr=1.0,
            max_iter=80,
            tolerance_grad=1e-7,
            tolerance_change=1e-9,
            line_search_fn="strong_wolfe",
        )

        def closure() -> Any:
            optimizer.zero_grad(set_to_none=True)
            logits = model(x_tensor)
            penalty = sum(parameter.square().sum() for parameter in model.parameters())
            loss = criterion(logits, y_tensor) + 5e-4 * penalty
            loss.backward()
            return loss

        final_loss = float(optimizer.step(closure).item())
        model.eval()
        test_tensor = torch.from_numpy(test_x)
        predictions = []
        with torch.no_grad():
            for offset in range(0, len(test_tensor), batch_size):
                predictions.append(torch.sigmoid(model(test_tensor[offset : offset + batch_size])).cpu().numpy())
        state = optimizer.state.get(next(iter(model.parameters())), {})
        return np.concatenate(predictions).astype(np.float64), {
            "seed": 0,
            "optimizer": "deterministic full-batch L-BFGS",
            "best_epoch": int(state.get("n_iter", 0)),
            "validation_loss": final_loss,
            "positive_weight": positive_weight,
            "train_samples": len(train_x),
            "validation_samples": 0,
            "trainable_parameters": sum(parameter.numel() for parameter in model.parameters() if parameter.requires_grad),
        }

    validation_size = max(160, int(len(train_x) * 0.15))
    validation_size = min(validation_size, len(train_x) - 400)
    core_x, validation_x = train_x[:-validation_size], train_x[-validation_size:]
    core_y, validation_y = train_y[:-validation_size], train_y[-validation_size:]
    positive = max(1.0, float(core_y.sum()))
    negative = max(1.0, float(len(core_y) - core_y.sum()))
    positive_weight = min(6.0, max(1.0, negative / positive))
    criterion = torch.nn.BCEWithLogitsLoss(pos_weight=torch.tensor(positive_weight))
    optimizer = torch.optim.AdamW(model.parameters(), lr=7e-4, weight_decay=3e-3)
    x_tensor = torch.from_numpy(core_x)
    y_tensor = torch.from_numpy(core_y)
    validation_tensor = torch.from_numpy(validation_x)
    validation_target = torch.from_numpy(validation_y)
    best_loss = math.inf
    best_epoch = 0
    best_state: Optional[Dict[str, Any]] = None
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
            if stale >= 4:
                break
    if best_state is None:
        raise RuntimeError("RSI model did not produce a checkpoint")
    model.load_state_dict(best_state)
    model.eval()
    test_tensor = torch.from_numpy(test_x)
    predictions = []
    with torch.no_grad():
        for offset in range(0, len(test_tensor), batch_size):
            predictions.append(torch.sigmoid(model(test_tensor[offset : offset + batch_size])).cpu().numpy())
    return np.concatenate(predictions).astype(np.float64), {
        "seed": seed,
        "best_epoch": best_epoch,
        "validation_loss": best_loss,
        "positive_weight": positive_weight,
        "train_samples": len(core_x),
        "validation_samples": len(validation_x),
        "trainable_parameters": sum(parameter.numel() for parameter in model.parameters() if parameter.requires_grad),
    }


def ensemble_predict(
    train_x: Any,
    train_y: Any,
    test_x: Any,
    *,
    config: RsiFusionConfig,
    seeds: Sequence[int],
    epochs: int,
    batch_size: int,
) -> Tuple[Any, List[Dict[str, Any]]]:
    import numpy as np

    if config.architecture == "linear":
        seeds = tuple(seeds[:1])
    predictions = []
    training = []
    for seed in seeds:
        probabilities, details = train_predict(
            train_x,
            train_y,
            test_x,
            config=config,
            seed=seed,
            epochs=epochs,
            batch_size=batch_size,
        )
        predictions.append(probabilities)
        training.append(details)
    return np.mean(np.stack(predictions, axis=0), axis=0), training


def best_side_per_candle(
    events: Sequence[ReversalEvent],
    probabilities: Sequence[float],
) -> Tuple[List[ReversalEvent], List[float], List[int]]:
    """Keep one independent model signal per candle, before position logic."""
    winners: Dict[int, Tuple[ReversalEvent, float]] = {}
    for event, probability in zip(events, probabilities):
        current = winners.get(event.signal_index)
        if current is None or float(probability) > current[1]:
            winners[event.signal_index] = (event, float(probability))
    ordered = [winners[index] for index in sorted(winners)]
    return (
        [row[0] for row in ordered],
        [row[1] for row in ordered],
        [int(row[0].label) for row in ordered],
    )


def select_rsi_threshold(
    bars: Sequence[Dict[str, Any]],
    fold_predictions: Sequence[Dict[str, Any]],
    cost_bps: float,
) -> Dict[str, Any]:
    """Select a calibrated RSI probability gate on development folds only."""
    ranked = []
    for threshold in (0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65):
        fold_metrics = [
            simulate_compound(bars, row["events"], row["probabilities"], threshold, cost_bps)
            for row in fold_predictions
        ]
        all_events = [event for row in fold_predictions for event in row["events"]]
        all_probabilities = [probability for row in fold_predictions for probability in row["probabilities"]]
        total = simulate_compound(bars, all_events, all_probabilities, threshold, cost_bps)
        min_fold_trades = min((row["trades"] for row in fold_metrics), default=0)
        activity_pass = total["trades"] >= 100 and min_fold_trades >= 10
        ranked.append({
            "threshold": threshold,
            "score": threshold_score(fold_metrics, total) if activity_pass else -10_000.0 + total["trades"],
            "activity_pass": activity_pass,
            "min_fold_trades": min_fold_trades,
            "positive_folds": sum(row["return_pct"] > 0 for row in fold_metrics),
            "folds": fold_metrics,
            "total": total,
        })
    winner = max(ranked, key=lambda row: row["score"])
    winner["candidates"] = [
        {
            "threshold": row["threshold"],
            "activity_pass": row["activity_pass"],
            "min_fold_trades": row["min_fold_trades"],
            "positive_folds": row["positive_folds"],
            "trades": row["total"]["trades"],
            "return_pct": row["total"]["return_pct"],
            "profit_factor": row["total"]["profit_factor"],
            "max_drawdown_pct": row["total"]["max_drawdown_pct"],
        }
        for row in ranked
    ]
    return winner


def build_holdout_artifact(
    *,
    decision_bars: Sequence[Dict[str, Any]],
    bars_by_timeframe: Dict[str, Sequence[Dict[str, Any]]],
    holdout_start: int,
    events: Sequence[ReversalEvent],
    probabilities: Sequence[float],
    unmatured_signals: Sequence[Dict[str, Any]],
    metadata: Dict[int, Dict[str, Any]],
    selected_threshold: float,
    performance: Dict[str, Any],
    classification: Dict[str, float],
    development: Dict[str, Any],
    training: Sequence[Dict[str, Any]],
    config: RsiFusionConfig,
    seeds: Sequence[int],
) -> Dict[str, Any]:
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
        for bar in decision_bars[holdout_start:]
    ]
    signals = []
    for event, probability in zip(events, probabilities):
        signal_metadata = metadata[event.signal_index]
        signals.append({
            "signal_index": int(event.signal_index - holdout_start),
            "time": int(decision_bars[event.signal_index]["time"]),
            "probability": float(probability),
            "side": int(event.side),
            "atr": float(event.atr),
            "replay_eligible": True,
            "source_close_times": signal_metadata["source_close_times"],
            "latest_rsi": signal_metadata["latest_rsi"],
            "trained_entry_time": int(decision_bars[event.entry_index]["time"]),
            "trained_exit_time": int(decision_bars[event.exit_index]["time"]),
            "trained_entry_price": float(event.entry_price),
            "trained_exit_price": float(event.exit_price),
            "trained_reason": event.reason,
            "label": int(event.label),
        })
    for row in unmatured_signals:
        signal_index = int(row["signal_index"])
        signal_metadata = metadata[signal_index]
        signals.append({
            "signal_index": signal_index - holdout_start,
            "time": int(decision_bars[signal_index]["time"]),
            "probability": float(row["probability"]),
            "side": int(row["side"]),
            "atr": float(signal_metadata["atr"]),
            "replay_eligible": False,
            "source_close_times": signal_metadata["source_close_times"],
            "latest_rsi": signal_metadata["latest_rsi"],
            "trained_entry_time": None,
            "trained_exit_time": None,
            "trained_entry_price": None,
            "trained_exit_price": None,
            "trained_reason": "outcome_unmatured",
            "label": None,
        })
    signals.sort(key=lambda row: int(row["signal_index"]))
    trainable_parameters = int(training[0]["trainable_parameters"]) if training else 0
    source_timeframes = {
        timeframe: {
            "bars": len(bars),
            "first_time": int(bars[0]["time"]),
            "last_completed_close_time": int(bars[-1]["close_time"]),
        }
        for timeframe, bars in bars_by_timeframe.items()
    }
    reported_performance = dict(performance)
    full_holdout_days = max(
        1.0,
        (int(compact_bars[-1]["time"]) - int(compact_bars[0]["time"])) / SECONDS_PER_DAY,
    )
    final_equity = max(0.0, 1.0 + float(reported_performance["return_pct"]) / 100.0)
    reported_performance["days"] = full_holdout_days
    reported_performance["daily_compound_pct"] = (
        (final_equity ** (1.0 / full_holdout_days) - 1.0) * 100.0 if final_equity > 0 else -100.0
    )
    return {
        "schema_version": 2,
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "status": "RESEARCH_ONLY",
        "symbol": "ETHUSDT",
        "venue": "Binance Futures public candles",
        "interval": "4h",
        "scope": "exploratory_holdout_after_model_iteration",
        "seeds": [0] if config.architecture == "linear" else [int(seed) for seed in seeds],
        "selected_threshold": float(selected_threshold),
        "model": {
            "name": "Deterministic multi-timeframe RSI logistic model" if config.architecture == "linear" else "Multi-timeframe RSI fusion ensemble",
            "architecture": config.architecture,
            "input_only": "Wilder RSI",
            "timeframes": list(TIMEFRAMES),
            "rsi_periods": list(config.rsi_periods),
            "history_values": config.histories(),
            "input_values": config.input_values(),
            "candidate_sides": ["long", "short"],
            "side_selection": "higher probability per completed 4h candle",
            "direction_alignment": "short: RSI; long: 100-RSI; normalized to [-1,1]",
            "branch_width": config.branch_width,
            "fusion_width": config.fusion_width,
            "dropout": config.dropout,
            "trainable_parameters_per_member": trainable_parameters,
            "ensemble_members": len(training),
            "output": "P(1.5 ATR target before 1.0 ATR stop within 6 completed 4h bars)",
        },
        "training_label": {
            "horizon_bars": config.horizon_bars,
            "target_atr": config.target_atr,
            "stop_atr": config.stop_atr,
            "same_bar_ordering": "stop_first",
            "atr_is_model_input": False,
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
        "development_performance": development,
        "reported_performance": reported_performance,
        "classification": classification,
        "training": list(training),
        "source": {
            "total_decision_bars": len(decision_bars),
            "holdout_bars": len(compact_bars),
            "holdout_start_time": int(compact_bars[0]["time"]),
            "holdout_end_time": int(compact_bars[-1]["time"]),
            "last_completed_close_time": int(compact_bars[-1]["close_time"]),
            "timeframes": source_timeframes,
        },
        "bars": compact_bars,
        "entry_signals": signals,
    }


def parse_periods(value: str) -> Tuple[int, ...]:
    periods = tuple(int(part.strip()) for part in value.split(",") if part.strip())
    if not periods or any(period < 2 or period > 100 for period in periods):
        raise argparse.ArgumentTypeError("RSI periods must be comma-separated integers from 2 to 100")
    return periods


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--four-hour", nargs="+", type=Path, required=True)
    parser.add_argument("--five-minute", nargs="+", type=Path, required=True)
    parser.add_argument("--one-hour", nargs="+", type=Path, required=True)
    parser.add_argument("--daily", nargs="+", type=Path, required=True)
    parser.add_argument("--weekly", nargs="+", type=Path, required=True)
    parser.add_argument("--rsi-periods", type=parse_periods, default=(2, 3, 5, 7, 9, 14, 21, 28))
    parser.add_argument("--architecture", choices=("linear", "fusion"), default="linear")
    parser.add_argument("--epochs", type=int, default=18)
    parser.add_argument("--batch-size", type=int, default=512)
    parser.add_argument("--seeds", type=int, nargs="+", default=(20261130, 20261131, 20261132))
    parser.add_argument("--development-only", action="store_true")
    parser.add_argument("--json-output", type=Path)
    parser.add_argument("--artifact-output", type=Path)
    args = parser.parse_args()

    config = RsiFusionConfig(rsi_periods=tuple(args.rsi_periods), architecture=args.architecture)
    decision_bars = parse_saved_bars(args.four_hour, "4h")
    bars_by_timeframe = {
        "5m": parse_saved_bars(args.five_minute, "5m"),
        "1h": parse_saved_bars(args.one_hour, "1h"),
        "1d": parse_saved_bars(args.daily, "1d"),
        "1w": parse_saved_bars(args.weekly, "1w"),
    }
    if len(decision_bars) < 2_000:
        raise ValueError("At least 2,000 completed 4h candles are required")
    features, labels, indices, events, metadata = build_dataset(decision_bars, bars_by_timeframe, config)
    holdout_time = int(decision_bars[-1]["time"]) - HALF_YEAR_SECONDS
    holdout_start = next(index for index, bar in enumerate(decision_bars) if int(bar["time"]) >= holdout_time)
    folds = chronological_folds(decision_bars, holdout_start)
    print(
        f"periods={config.rsi_periods} decisions={len(decision_bars)} candidates={len(events)} "
        f"positives={int(labels.sum())} prevalence={labels.mean():.3f} inputs={config.input_values()} "
        f"folds={len(folds)} holdout_bars={len(decision_bars) - holdout_start}",
        flush=True,
    )
    indices_array = list(indices)
    development_rows = []
    training_rows = []
    for fold_position, fold in enumerate(folds):
        train_positions = [
            position for position, index in enumerate(indices_array)
            if index + config.horizon_bars < fold.start
        ]
        test_positions = [
            position for position, index in enumerate(indices_array)
            if fold.start <= index < fold.end
        ]
        if len(train_positions) < 500 or not test_positions:
            continue
        fold_seeds = [int(seed) + fold_position * 1000 for seed in args.seeds]
        probabilities, training = ensemble_predict(
            features[train_positions],
            labels[train_positions],
            features[test_positions],
            config=config,
            seeds=fold_seeds,
            epochs=args.epochs,
            batch_size=args.batch_size,
        )
        best_events, best_probabilities, best_labels = best_side_per_candle(
            [events[position] for position in test_positions], probabilities.tolist()
        )
        metrics = classification_metrics(best_labels, best_probabilities)
        development_rows.append({
            "fold": asdict(fold),
            "events": best_events,
            "probabilities": best_probabilities,
            "labels": best_labels,
            "classification": metrics,
        })
        training_rows.append({"fold": fold.name, "members": training})
        print(
            f"  {fold.name} train={len(train_positions)} candidates={len(test_positions)} decisions={len(best_events)} "
            f"AP={metrics['average_precision']:.3f} base={metrics['prevalence']:.3f} "
            f"brier={metrics['brier']:.3f} epochs={[row['best_epoch'] for row in training]}",
            flush=True,
        )
    if not development_rows:
        raise RuntimeError("No development predictions")
    selected = select_rsi_threshold(decision_bars, development_rows, config.cost_bps)
    print(
        f"SELECT threshold={selected['threshold']:.2f} positive_folds={selected['positive_folds']}/{len(development_rows)} "
        f"{_fmt(selected['total'])}",
        flush=True,
    )
    print("fold_returns=" + json.dumps([round(row["return_pct"], 3) for row in selected["folds"]]), flush=True)
    print("thresholds=" + json.dumps(selected["candidates"], separators=(",", ":")), flush=True)
    results: Dict[str, Any] = {
        "config": asdict(config),
        "candidate_events": len(events),
        "candidate_prevalence": float(labels.mean()),
        "selected_threshold": selected["threshold"],
        "threshold_candidates": selected["candidates"],
        "development": {
            "positive_folds": selected["positive_folds"],
            "fold_count": len(development_rows),
            "folds": selected["folds"],
            "total": selected["total"],
            "classification": classification_metrics(
                [label for row in development_rows for label in row["labels"]],
                [probability for row in development_rows for probability in row["probabilities"]],
            ),
            "training": training_rows,
        },
    }
    if not args.development_only:
        holdout_train = [
            position for position, index in enumerate(indices_array)
            if index + config.horizon_bars < holdout_start
        ]
        holdout_positions = [
            position for position, index in enumerate(indices_array)
            if holdout_start <= index < len(decision_bars)
        ]
        holdout_probabilities, holdout_training = ensemble_predict(
            features[holdout_train],
            labels[holdout_train],
            features[holdout_positions],
            config=config,
            seeds=args.seeds,
            epochs=args.epochs,
            batch_size=args.batch_size,
        )
        holdout_events, holdout_probabilities_list, holdout_labels = best_side_per_candle(
            [events[position] for position in holdout_positions], holdout_probabilities.tolist()
        )
        matured_indices = {event.signal_index for event in holdout_events}
        unmatured_indices = [
            index for index in sorted(metadata)
            if holdout_start <= index < len(decision_bars) and index not in matured_indices
        ]
        unmatured_features = []
        unmatured_sides = []
        unmatured_signal_indices = []
        for signal_index in unmatured_indices:
            for side in (1, -1):
                unmatured_features.append(metadata[signal_index]["candidate_inputs"][side])
                unmatured_sides.append(side)
                unmatured_signal_indices.append(signal_index)
        unmatured_signals: List[Dict[str, Any]] = []
        if unmatured_features:
            import numpy as np

            unmatured_probabilities, _ = ensemble_predict(
                features[holdout_train],
                labels[holdout_train],
                np.asarray(unmatured_features, dtype=np.float32),
                config=config,
                seeds=args.seeds,
                epochs=args.epochs,
                batch_size=args.batch_size,
            )
            winners: Dict[int, Dict[str, Any]] = {}
            for signal_index, side, probability in zip(
                unmatured_signal_indices, unmatured_sides, unmatured_probabilities.tolist()
            ):
                current = winners.get(signal_index)
                if current is None or float(probability) > float(current["probability"]):
                    winners[signal_index] = {
                        "signal_index": signal_index,
                        "side": side,
                        "probability": float(probability),
                    }
            unmatured_signals = [winners[index] for index in sorted(winners)]
        holdout_classification = classification_metrics(holdout_labels, holdout_probabilities_list)
        holdout_performance = simulate_compound(
            decision_bars,
            holdout_events,
            holdout_probabilities_list,
            selected["threshold"],
            config.cost_bps,
        )
        print(
            f"HOLDOUT AP={holdout_classification['average_precision']:.3f} "
            f"base={holdout_classification['prevalence']:.3f} brier={holdout_classification['brier']:.3f} "
            f"{_fmt(holdout_performance)}",
            flush=True,
        )
        results["holdout"] = {
            "classification": holdout_classification,
            "performance": holdout_performance,
            "training": holdout_training,
        }
        if args.artifact_output:
            artifact = build_holdout_artifact(
                decision_bars=decision_bars,
                bars_by_timeframe=bars_by_timeframe,
                holdout_start=holdout_start,
                events=holdout_events,
                probabilities=holdout_probabilities_list,
                unmatured_signals=unmatured_signals,
                metadata=metadata,
                selected_threshold=selected["threshold"],
                performance=holdout_performance,
                classification=holdout_classification,
                development={
                    "positive_folds": selected["positive_folds"],
                    "fold_count": len(development_rows),
                    "fold_returns_pct": [row["return_pct"] for row in selected["folds"]],
                    "total": selected["total"],
                },
                training=holdout_training,
                config=config,
                seeds=args.seeds,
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
