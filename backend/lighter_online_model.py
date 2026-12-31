"""Causal online quote-overturn classifier for the Lighter microstructure lab.

This module is deliberately independent of account state and order execution.
It records a compact top-of-book/trade feature tape, predicts the next quote
move, and updates only after a later quote lands inside the horizon window.
A quote older than that window is dropped instead of being trained as a
5 second label.  The same tape can be replayed walk-forward to compare a
frozen baseline with the adaptive classifier without using future features
or simulated positions.
"""

from __future__ import annotations

import copy
import json
import logging
import math
import os
import shutil
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import lighter_paper_comparison as paper
from . import lighter_hybrid as hybrid
from .snapshot_json import encode, public_copy


MODEL_VERSION = 3
CLASS_NAMES = ("down", "flat", "up")
FEATURE_NAMES = (
    "depth_imbalance",
    "microprice_displacement",
    "trade_flow_imbalance",
    "spread_bps",
    "recent_mid_move",
    "top_size_balance",
)
HORIZON_MS = 5_000
# Standard Lighter taker orders have a published 300 ms latency. The paper
# model adds 50 ms of local processing/transport allowance, so its label must
# use the first executable quote after the same 350 ms delay. A model trained
# on the signal-time midpoint would learn an edge that is not available to the
# strategy.
ENTRY_EXECUTION_DELAY_MS = 350
MAX_ENTRY_QUOTE_LAG_MS = 1_000
# A realizing quote later than this past the horizon is a different move.
# It is counted and dropped, not trained as a 5 second label.
MAX_LABEL_LAG_MS = 5_000
# The paper learner can record a validated book this old. Execution freshness
# stays stricter in the runtime; this cap only keeps a stalled tick from
# erasing the quote the horizon is supposed to learn from.
MODEL_OBSERVE_MAX_AGE_MS = HORIZON_MS
MIN_MOVE_BPS = paper.FLAT_BPS
CONFIDENCE_THRESHOLD = 0.45
DEFAULT_MIN_EXPECTED_EDGE_BPS = 0.50
LEARNING_RATE = 0.05
L2 = 0.0005
SEQUENCE_LENGTH = 16
MLP_HIDDEN_UNITS = 24
MLP_LEARNING_RATE = 0.01
MLP_L2 = 0.0005
MAX_TAPE_ROWS = 100_000
MAX_TRADE_ROWS = 50
TAPE_COMPACTION_BATCH = 10_000
RECENT_WINDOW_MS = 300_000
ACCURACY_GUARD_MIN_SAMPLES = 20
REGIME_PRIOR_WINDOW = 160
PERSIST_INTERVAL_SECONDS = 15.0


def _finite(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _softmax(weights: Sequence[Sequence[float]], features: Sequence[float]) -> List[float]:
    scores = [sum(float(weight) * float(feature) for weight, feature in zip(row, features))
              for row in weights]
    maximum = max(scores)
    exponentials = [math.exp(max(-60.0, min(60.0, score - maximum))) for score in scores]
    total = sum(exponentials) or 1.0
    return [value / total for value in exponentials]


def _empty_metrics() -> Dict[str, float]:
    return {
        "samples": 0,
        "correct": 0,
        "brier_sum": 0.0,
        "net_bps": 0.0,
        "trades": 0,
        "wins": 0,
        "class_correct": [0, 0, 0],
        "class_total": [0, 0, 0],
    }


def _copy_weights(weights: Sequence[Sequence[float]]) -> List[List[float]]:
    return [[float(value) for value in row] for row in weights]


def _initial_mlp_state() -> Dict[str, Any]:
    """Deterministic, symmetry-broken starting point for the sequence MLP."""

    input_size = SEQUENCE_LENGTH * len(FEATURE_NAMES)
    input_weights = [
        [0.02 * math.sin((hidden + 1) * 0.73 + (index + 1) * 1.19)
         for index in range(input_size)]
        for hidden in range(MLP_HIDDEN_UNITS)
    ]
    output_weights = [
        [0.02 * math.cos((klass + 1) * 0.91 + (hidden + 1) * 0.47)
         for hidden in range(MLP_HIDDEN_UNITS)]
        for klass in range(len(CLASS_NAMES))
    ]
    return {
        "input_weights": input_weights,
        "hidden_bias": [0.0] * MLP_HIDDEN_UNITS,
        "output_weights": output_weights,
        "output_bias": [0.0] * len(CLASS_NAMES),
    }


def _valid_mlp_state(state: Any) -> bool:
    if not isinstance(state, dict):
        return False
    input_weights = state.get("input_weights")
    output_weights = state.get("output_weights")
    return (
        isinstance(input_weights, list)
        and len(input_weights) == MLP_HIDDEN_UNITS
        and all(isinstance(row, list) and len(row) == SEQUENCE_LENGTH * len(FEATURE_NAMES)
                for row in input_weights)
        and isinstance(state.get("hidden_bias"), list)
        and len(state["hidden_bias"]) == MLP_HIDDEN_UNITS
        and isinstance(output_weights, list)
        and len(output_weights) == len(CLASS_NAMES)
        and all(isinstance(row, list) and len(row) == MLP_HIDDEN_UNITS
                for row in output_weights)
        and isinstance(state.get("output_bias"), list)
        and len(state["output_bias"]) == len(CLASS_NAMES)
    )


def _copy_mlp_state(state: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "input_weights": _copy_weights(state["input_weights"]),
        "hidden_bias": [float(value) for value in state["hidden_bias"]],
        "output_weights": _copy_weights(state["output_weights"]),
        "output_bias": [float(value) for value in state["output_bias"]],
    }


def _sequence_with_current(history: Sequence[Sequence[float]], current: Sequence[float]) -> List[float]:
    rows = [list(map(float, row)) for row in list(history)[-(SEQUENCE_LENGTH - 1):]]
    rows.append([float(value) for value in current])
    padding = [[0.0] * len(FEATURE_NAMES) for _ in range(SEQUENCE_LENGTH - len(rows))]
    return [value for row in padding + rows for value in row]


def _mlp_forward(state: Mapping[str, Any], sequence: Sequence[float]) -> Tuple[List[float], List[float], List[float]]:
    flat = [float(value) for value in sequence]
    hidden_pre = [
        sum(float(weight) * value for weight, value in zip(row, flat)) + float(bias)
        for row, bias in zip(state["input_weights"], state["hidden_bias"])
    ]
    hidden = [max(0.0, value) for value in hidden_pre]
    scores = [
        sum(float(weight) * value for weight, value in zip(row, hidden)) + float(bias)
        for row, bias in zip(state["output_weights"], state["output_bias"])
    ]
    maximum = max(scores)
    exponentials = [math.exp(max(-60.0, min(60.0, score - maximum))) for score in scores]
    total = sum(exponentials) or 1.0
    return [value / total for value in exponentials], hidden_pre, hidden


def _network_trace(mlp, sequence, hidden, updates):
    """Save the strongest input per unit in each view, plus the full output layer."""
    incoming = []
    for weights in mlp["input_weights"]:
        by_weight = max(range(len(weights)), key=lambda i: abs(weights[i]))
        by_effect = max(range(len(weights)), key=lambda i: abs(weights[i] * sequence[i]))
        incoming.append([by_weight, round(weights[by_weight], 6),
                         by_effect, round(weights[by_effect] * sequence[by_effect], 6)])
    return {
        "inputs": [round(x, 5) for x in sequence],
        "incoming": incoming,
        "hidden": [round(x, 6) for x in hidden],
        "weights": [[round(x, 6) for x in row] for row in mlp["output_weights"]],
        "bias": [round(x, 6) for x in mlp["output_bias"]],
        "updates": int(updates),
    }


def _mlp_update(state: Dict[str, Any], sequence: Sequence[float], label: int) -> None:
    probabilities, hidden_pre, hidden = _mlp_forward(state, sequence)
    flat = [float(value) for value in sequence]
    output_errors = [
        (1.0 if klass == label else 0.0) - probabilities[klass]
        for klass in range(len(CLASS_NAMES))
    ]
    hidden_errors = [0.0] * MLP_HIDDEN_UNITS
    for hidden_index in range(MLP_HIDDEN_UNITS):
        hidden_errors[hidden_index] = sum(
            output_errors[klass] * float(state["output_weights"][klass][hidden_index])
            for klass in range(len(CLASS_NAMES))
        ) * (1.0 if hidden_pre[hidden_index] > 0 else 0.0)
    for klass, row in enumerate(state["output_weights"]):
        for hidden_index, value in enumerate(hidden):
            row[hidden_index] = float(row[hidden_index]) + MLP_LEARNING_RATE * (
                output_errors[klass] * value - MLP_L2 * float(row[hidden_index])
            )
        state["output_bias"][klass] = float(state["output_bias"][klass]) + MLP_LEARNING_RATE * output_errors[klass]
    for hidden_index, row in enumerate(state["input_weights"]):
        for feature_index, value in enumerate(flat):
            row[feature_index] = float(row[feature_index]) + MLP_LEARNING_RATE * (
                hidden_errors[hidden_index] * value - MLP_L2 * float(row[feature_index])
            )
        state["hidden_bias"][hidden_index] = float(state["hidden_bias"][hidden_index]) + MLP_LEARNING_RATE * hidden_errors[hidden_index]


def _quote_from_snapshot(snapshot: Any, depth_levels: int = 5) -> Optional[Dict[str, Any]]:
    bids = sorted(snapshot.bids, key=lambda row: float(row.price), reverse=True)
    asks = sorted(snapshot.asks, key=lambda row: float(row.price))
    if not bids or not asks:
        return None
    bid = _finite(bids[0].price)
    ask = _finite(asks[0].price)
    if bid <= 0 or ask <= bid:
        return None
    mid = (bid + ask) / 2.0
    bid_depth = sum(max(0.0, _finite(level.size)) for level in bids[:depth_levels])
    ask_depth = sum(max(0.0, _finite(level.size)) for level in asks[:depth_levels])
    total_depth = bid_depth + ask_depth
    depth_imbalance = (bid_depth - ask_depth) / total_depth if total_depth else 0.0
    top_total = max(1e-12, _finite(bids[0].size) + _finite(asks[0].size))
    microprice = (ask * _finite(bids[0].size) + bid * _finite(asks[0].size)) / top_total
    # The latest trade may have arrived after the book we are predicting from.
    trades = [row for row in snapshot.trades if row.timestamp_ms <= snapshot.timestamp_ms]
    flow_buy = sum(max(0.0, _finite(row.size)) for row in trades
                   if str(row.aggressor_side).lower() == "buy")
    flow_sell = sum(max(0.0, _finite(row.size)) for row in trades
                    if str(row.aggressor_side).lower() == "sell")
    flow_total = flow_buy + flow_sell
    return {
        "timestamp_ms": int(snapshot.timestamp_ms),
        "sequence": snapshot.sequence,
        "best_bid": bid,
        "best_ask": ask,
        "mid": mid,
        "spread_bps": (ask - bid) / mid * 10_000.0,
        "depth_imbalance": depth_imbalance,
        "microprice_displacement": (microprice - mid) / mid * 10_000.0,
        "trade_flow_imbalance": (flow_buy - flow_sell) / flow_total if flow_total else 0.0,
        "flow_buy": flow_buy,
        "flow_sell": flow_sell,
        "trade_count": len(trades),
        "top_size_balance": (_finite(bids[0].size) - _finite(asks[0].size)) / top_total,
        "bids": [[_finite(level.price), _finite(level.size)] for level in bids[:hybrid.DEPTH]],
        "asks": [[_finite(level.price), _finite(level.size)] for level in asks[:hybrid.DEPTH]],
        "trades": [
            {
                "timestamp_ms": int(row.timestamp_ms),
                "price": _finite(row.price),
                "size": _finite(row.size),
                "aggressor_side": str(row.aggressor_side),
            }
            for row in trades[-MAX_TRADE_ROWS:]
        ],
    }


def _features(quote: Mapping[str, Any], previous_mid: Optional[float]) -> List[float]:
    recent_move = 0.0
    if previous_mid and _finite(previous_mid) > 0:
        recent_move = (_finite(quote["mid"]) / _finite(previous_mid) - 1.0) * 10_000.0
    return [
        max(-1.0, min(1.0, _finite(quote["depth_imbalance"]))),
        max(-5.0, min(5.0, _finite(quote["microprice_displacement"])) / 5.0),
        max(-1.0, min(1.0, _finite(quote["trade_flow_imbalance"]))),
        max(-1.0, min(1.0, _finite(quote["spread_bps"]) / 10.0)),
        max(-1.0, min(1.0, recent_move / 10.0)),
        max(-1.0, min(1.0, _finite(quote["top_size_balance"]))),
    ]


def _executable_label(sample: Mapping[str, Any], future: Mapping[str, Any]) -> Optional[Tuple[int, float]]:
    """Label a forecast using the prices the delayed strategy could trade.

    A long enters at the delayed ask and exits at the future bid. A short
    enters at the delayed bid and exits at the future ask. If the delayed
    entry quote was not observed, the sample is unusable rather than silently
    falling back to a signal-time midpoint.
    """

    entry_bid = _finite(sample.get("entry_best_bid"))
    entry_ask = _finite(sample.get("entry_best_ask"))
    future_bid = _finite(future.get("best_bid"))
    future_ask = _finite(future.get("best_ask"))
    if min(entry_bid, entry_ask, future_bid, future_ask) <= 0 or entry_ask <= entry_bid:
        return None
    long_move = (future_bid / entry_ask - 1.0) * 10_000.0
    short_move = (entry_bid / future_ask - 1.0) * 10_000.0
    if long_move > MIN_MOVE_BPS and long_move >= short_move:
        return 2, long_move
    if short_move > MIN_MOVE_BPS and short_move > long_move:
        return 0, -short_move
    entry_mid = (entry_bid + entry_ask) / 2.0
    future_mid = (future_bid + future_ask) / 2.0
    return 1, (future_mid / entry_mid - 1.0) * 10_000.0


def _capture_entry_quotes(pending: Deque[Dict[str, Any]], quote: Mapping[str, Any]) -> None:
    """Attach the first valid quote available after each sample's delay."""

    now = int(quote["timestamp_ms"])
    for sample in pending:
        due = int(sample["timestamp_ms"]) + ENTRY_EXECUTION_DELAY_MS
        if now < due:
            continue
        if "entry_best_bid" in sample or sample.get("entry_unavailable"):
            continue
        lag = now - due
        sample["entry_capture_lag_ms"] = lag
        bid = _finite(quote.get("best_bid"))
        ask = _finite(quote.get("best_ask"))
        if lag > MAX_ENTRY_QUOTE_LAG_MS:
            sample["entry_unavailable"] = True
            continue
        if bid <= 0 or ask <= bid:
            # A malformed/stale frame is not an executable quote. Keep
            # waiting while the freshness window is still open.
            continue
        sample["entry_timestamp_ms"] = now
        sample["entry_best_bid"] = bid
        sample["entry_best_ask"] = ask


def _pop_mature(
    pending: Deque[Dict[str, Any]], future_timestamp_ms: int,
    missed: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[List[Dict[str, Any]], int]:
    """Separate on-time 5 second labels from quotes that arrived too late."""

    ready: List[Dict[str, Any]] = []
    late = 0
    now = int(future_timestamp_ms)
    while pending and now - int(pending[0]["timestamp_ms"]) >= HORIZON_MS:
        sample = pending.popleft()
        elapsed = now - int(sample["timestamp_ms"])
        if elapsed > HORIZON_MS + MAX_LABEL_LAG_MS:
            late += 1
            if missed is not None:
                missed.append(sample)
            continue
        ready.append(sample)
    return ready, late


def _label_counts(state: Dict[str, Any]) -> List[int]:
    raw = state.get("label_counts")
    if not isinstance(raw, list) or len(raw) != len(CLASS_NAMES):
        raw = [0, 0, 0]
        state["label_counts"] = raw
    return raw


def _majority(counts: Sequence[int]) -> Tuple[Optional[str], Optional[float]]:
    total = sum(int(count) for count in counts)
    if total <= 0:
        return None, None
    best = max(range(len(counts)), key=lambda index: int(counts[index]))
    return CLASS_NAMES[best], int(counts[best]) / total


def _accuracy_guard(
    counts: Sequence[int], adaptive: Mapping[str, Any], sequence_mlp: Mapping[str, Any],
    regime_prior: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Choose the highest observed raw-accuracy policy without overclaiming skill."""

    majority_class, majority_accuracy = _majority(counts)
    samples = int(adaptive.get("samples", 0))
    candidates = [
        ("adaptive", float(adaptive.get("accuracy") or 0.0)),
        ("sequence_mlp", float(sequence_mlp.get("accuracy") or 0.0)),
    ]
    if regime_prior is not None:
        candidates.append(("regime_prior", float(regime_prior.get("accuracy") or 0.0)))
    best_model, best_accuracy = max(candidates, key=lambda item: item[1])
    majority_wins = bool(
        majority_class is not None
        and majority_accuracy is not None
        and majority_accuracy >= best_accuracy
    )
    selected = "majority_floor" if majority_wins else best_model
    active = bool(samples >= ACCURACY_GUARD_MIN_SAMPLES and selected != "adaptive")
    return {
        "active": active,
        "policy": selected if active else "adaptive",
        "class": majority_class if active and selected == "majority_floor" else None,
        "baseline_accuracy": majority_accuracy,
        "selected_accuracy": best_accuracy if selected != "majority_floor" else majority_accuracy,
        "min_samples": ACCURACY_GUARD_MIN_SAMPLES,
        "reason": (
            "completed-label majority is at least as accurate as every candidate"
            if active and selected == "majority_floor"
            else f"{selected} has the highest completed-label accuracy"
            if active
            else "adaptive model is the highest-accuracy candidate"
            if selected == "adaptive" and samples >= ACCURACY_GUARD_MIN_SAMPLES
            else f"selector waiting for {ACCURACY_GUARD_MIN_SAMPLES} completed labels"
        ),
    }


def _action(probabilities: Sequence[float], threshold: float = CONFIDENCE_THRESHOLD) -> int:
    best = max(range(len(probabilities)), key=probabilities.__getitem__)
    if best == 1 or probabilities[best] < threshold:
        return 0
    return 1 if best == 2 else -1


def _net_bps(sample: Mapping[str, Any], future: Mapping[str, Any], action: int) -> float:
    if not action:
        return 0.0
    base_bid = _finite(sample.get("entry_best_bid", sample.get("best_bid")))
    base_ask = _finite(sample.get("entry_best_ask", sample.get("best_ask")))
    future_bid = _finite(future.get("best_bid"))
    future_ask = _finite(future.get("best_ask"))
    if min(base_bid, base_ask, future_bid, future_ask) <= 0:
        return 0.0
    # Lighter exchange fee is configured as zero here. Crossing the bid/ask is
    # still charged naturally by entering at one touch and exiting at the other.
    if action > 0:
        return (future_bid / base_ask - 1.0) * 10_000.0
    return (base_bid / future_ask - 1.0) * 10_000.0


def _score(metrics: Dict[str, float], probabilities: Sequence[float], label: int,
           sample: Mapping[str, Any], future: Mapping[str, Any],
           action: Optional[int] = None) -> None:
    metrics["samples"] += 1
    predicted = max(range(3), key=probabilities.__getitem__)
    hit = int(predicted == label)
    metrics["correct"] += hit
    class_correct = metrics.setdefault("class_correct", [0, 0, 0])
    class_total = metrics.setdefault("class_total", [0, 0, 0])
    class_total[label] += 1
    class_correct[label] += hit
    metrics["brier_sum"] += sum(
        (float(probability) - (1.0 if index == label else 0.0)) ** 2
        for index, probability in enumerate(probabilities)
    )
    action = _action(probabilities) if action is None else int(action)
    if action:
        net = _net_bps(sample, future, action)
        metrics["trades"] += 1
        metrics["wins"] += int(net > 0)
        metrics["net_bps"] += net


def _public_metrics(metrics: Mapping[str, float]) -> Dict[str, Any]:
    samples = int(metrics.get("samples", 0))
    trades = int(metrics.get("trades", 0))
    class_correct = list(metrics.get("class_correct") or [0, 0, 0])
    class_total = list(metrics.get("class_total") or [0, 0, 0])
    recalls = [
        (int(correct) / int(total)) if int(total) else None
        for correct, total in zip(class_correct, class_total)
    ]
    valid_recalls = [value for value in recalls if value is not None]
    return {
        "samples": samples,
        "accuracy": (int(metrics.get("correct", 0)) / samples) if samples else None,
        "balanced_accuracy": (sum(valid_recalls) / len(valid_recalls)) if valid_recalls else None,
        "per_class_recall": dict(zip(CLASS_NAMES, recalls)),
        "brier": (float(metrics.get("brier_sum", 0.0)) / samples) if samples else None,
        "net_bps": float(metrics.get("net_bps", 0.0)),
        "trades": trades,
        "win_rate": (int(metrics.get("wins", 0)) / trades) if trades else None,
    }


class LighterOnlineQuoteModel:
    """Online softmax classifier with a persisted compact market-data tape."""

    def __init__(self, state_path: Path, tape_path: Path):
        self.state_path = Path(state_path)
        self.tape_path = Path(tape_path)
        self._lock = threading.RLock()
        self._dirty = False
        self._last_persist_monotonic = time.monotonic()
        self._previous_mid: Optional[float] = None
        self._pending: Deque[Dict[str, Any]] = deque()
        # Standalone model instances keep the research comparison unchanged;
        # the runtime wires this gate to the authenticated evaluator condition.
        self._edge_filter_enabled = False
        self._min_expected_edge_bps = DEFAULT_MIN_EXPECTED_EDGE_BPS
        self._hybrid_confidence = CONFIDENCE_THRESHOLD
        self._hybrid_confidence_enabled = True
        self._feature_history: Deque[List[float]] = deque(maxlen=SEQUENCE_LENGTH - 1)
        self._state = self._default_state()
        self._recent: Deque[Tuple[int, int, int]] = deque()
        self._hybrid = None
        self._hybrid_error = None
        self._load()
        self._ensure_regime_prior()
        self._backfill_regime_prior_pending()
        # Optional migration data is display-only. A damaged archive must not
        # enter the checkpoint reset path or affect any learner or portfolio.
        comparison = self._state.get("comparison")
        archive = self.state_path.with_name("lighter_paper_equity_history.json")
        if comparison and not comparison.get("equity_archive") and archive.is_file():
            try:
                if paper.restore_equity_history(comparison, json.loads(archive.read_text(encoding="utf-8"))):
                    self._dirty = True
            except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
                logging.getLogger(__name__).warning("Skipping unreadable Lighter equity history")
        # Load separately from legacy checkpoint migration. A damaged seed must
        # never reset the other learners, outstanding labels or portfolios.
        source = self.state_path.with_name("lighter_hybrid_seed.json")
        try:
            if "hybrid" in self._state:
                self._hybrid = hybrid.OnlineHybrid(self._state["hybrid"])
                del self._state["hybrid"]
            elif source.is_file():
                self._hybrid = hybrid.OnlineHybrid(json.loads(source.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError, KeyError, IndexError) as error:
            self._hybrid_error = str(error)[:180]

    @staticmethod
    def _default_state() -> Dict[str, Any]:
        return {
            "version": MODEL_VERSION,
            "started_timestamp_ms": None,
            "last_observation_timestamp_ms": None,
            "last_update_timestamp_ms": None,
            "recorded_events": 0,
            "dropped_events": 0,
            "late_labels": 0,
            "label_counts": [0, 0, 0],
            "move_bps_sums": [0.0, 0.0, 0.0],
            "move_bps_counts": [0, 0, 0],
            "adaptive_weights": [[0.0] * len(FEATURE_NAMES) for _ in CLASS_NAMES],
            "sequence_mlp": _initial_mlp_state(),
            "frozen_metrics": _empty_metrics(),
            "adaptive_metrics": _empty_metrics(),
            "sequence_mlp_metrics": _empty_metrics(),
            "regime_prior_counts": [REGIME_PRIOR_WINDOW / 3.0] * len(CLASS_NAMES),
            "regime_prior_history": [],
            "regime_prior_metrics": _empty_metrics(),
            "last_prediction": None,
        }

    def _ensure_regime_prior(self) -> None:
        counts = self._state.get("regime_prior_counts")
        history = self._state.get("regime_prior_history")
        valid_counts = (
            isinstance(counts, list)
            and len(counts) == len(CLASS_NAMES)
            and all(math.isfinite(_finite(value, float("nan"))) for value in counts)
            and sum(max(0.0, float(value)) for value in counts) > 0
        )
        valid_history = (
            isinstance(history, list)
            and len(history) <= REGIME_PRIOR_WINDOW
            and all(isinstance(value, int) and 0 <= value < len(CLASS_NAMES) for value in history)
        )
        if not valid_counts:
            labels = _label_counts(self._state)
            total = sum(max(0, int(value)) for value in labels)
            if total:
                counts = [REGIME_PRIOR_WINDOW * max(0, int(value)) / total for value in labels]
            else:
                counts = [REGIME_PRIOR_WINDOW / len(CLASS_NAMES)] * len(CLASS_NAMES)
            self._state["regime_prior_counts"] = counts
            self._dirty = True
        else:
            self._state["regime_prior_counts"] = [max(0.0, float(value)) for value in counts]
        if not valid_history:
            self._state["regime_prior_history"] = []
            self._dirty = True
        if not isinstance(self._state.get("regime_prior_metrics"), dict):
            self._state["regime_prior_metrics"] = _empty_metrics()
            self._dirty = True

    def _regime_prior_probabilities(self) -> List[float]:
        counts = self._state.get("regime_prior_counts") or []
        values = [max(0.0, _finite(value)) for value in counts[:len(CLASS_NAMES)]]
        if len(values) != len(CLASS_NAMES) or sum(values) <= 0:
            return [1.0 / len(CLASS_NAMES)] * len(CLASS_NAMES)
        total = sum(values)
        return [value / total for value in values]

    def _update_regime_prior(self, label: int) -> None:
        history = self._state.setdefault("regime_prior_history", [])
        counts = self._state.setdefault(
            "regime_prior_counts", [REGIME_PRIOR_WINDOW / 3.0] * len(CLASS_NAMES)
        )
        if len(history) >= REGIME_PRIOR_WINDOW:
            old = int(history.pop(0))
            counts[old] = max(0.0, float(counts[old]) - 1.0)
        history.append(int(label))
        counts[label] = float(counts[label]) + 1.0

    def _backfill_regime_prior_pending(self) -> None:
        probabilities = self._regime_prior_probabilities()
        changed = False
        for sample in self._pending:
            if "regime_prior_probabilities" not in sample:
                sample["regime_prior_probabilities"] = list(probabilities)
                sample["regime_prior_action"] = _action(probabilities)
                changed = True
        if changed:
            self._dirty = True

    def _load(self) -> None:
        reset = False
        if self.state_path.exists():
            try:
                loaded = json.loads(self.state_path.read_text(encoding="utf-8"))
                if loaded.get("version") != MODEL_VERSION:
                    raise ValueError("incompatible online model state")
                self._state.update(loaded)
                self._pending.extend(self._state.pop("pending", None) or [])
                weights = loaded.get("adaptive_weights")
                if not isinstance(weights, list) or len(weights) != len(CLASS_NAMES):
                    raise ValueError("adaptive weights have the wrong shape")
                if not _valid_mlp_state(self._state.get("sequence_mlp")):
                    self._state["sequence_mlp"] = _initial_mlp_state()
                    self._dirty = True
                if not isinstance(self._state.get("sequence_mlp_metrics"), dict):
                    self._state["sequence_mlp_metrics"] = _empty_metrics()
                    self._dirty = True
                for sample in self._pending:
                    if "sequence_mlp_probabilities" not in sample:
                        sequence = _sequence_with_current([], sample.get("features", []))
                        probabilities, _hidden_pre, _hidden = _mlp_forward(
                            self._state["sequence_mlp"], sequence
                        )
                        sample["sequence_mlp"] = sequence
                        sample["sequence_mlp_probabilities"] = probabilities
                        sample["sequence_mlp_action"] = 0
                        self._dirty = True
                _label_counts(self._state)
                if paper.migrate_class_stats(self._state.get("comparison")):
                    self._dirty = True
                if paper.migrate_move_stats(self._state.get("comparison")):
                    self._dirty = True
            except Exception:
                # Version 1 learned on whatever quote arrived after 5 seconds,
                # including gaps of minutes. Those weights are not a 5 second model.
                self._state = self._default_state()
                self._pending.clear()
                reset = True
        if reset:
            self._dirty = True
            self._save()
        if self.tape_path.exists():
            try:
                with self.tape_path.open("rb") as stream:
                    stream.seek(0, os.SEEK_END)
                    if stream.tell():
                        stream.seek(max(0, stream.tell() - 196_608))
                        tail = stream.read().splitlines()
                        for raw in tail[-SEQUENCE_LENGTH:]:
                            row = json.loads(raw.decode("utf-8"))
                            features = row.get("features")
                            if isinstance(features, list) and len(features) == len(FEATURE_NAMES):
                                self._feature_history.append([_finite(value) for value in features])
                        if tail:
                            row = json.loads(tail[-1].decode("utf-8"))
                            self._previous_mid = _finite(row.get("mid")) or None
            except Exception:
                self._previous_mid = None

    @property
    def adaptive_weights(self) -> List[List[float]]:
        return _copy_weights(self._state["adaptive_weights"])

    def _weights(self) -> List[List[float]]:
        return self._state["adaptive_weights"]

    def _predict(self, weights: Sequence[Sequence[float]], features: Sequence[float]) -> List[float]:
        return _softmax(weights, features)

    def _update(self, features: Sequence[float], label: int) -> None:
        weights = self._weights()
        probabilities = self._predict(weights, features)
        for klass, row in enumerate(weights):
            error = (1.0 if klass == label else 0.0) - probabilities[klass]
            for index, feature in enumerate(features):
                row[index] = float(row[index]) + LEARNING_RATE * (
                    error * float(feature) - L2 * float(row[index])
                )

    def configure_edge_filter(self, *, enabled: bool, min_expected_edge_bps: float,
                              hybrid_confidence: float = CONFIDENCE_THRESHOLD,
                              use_hybrid_confidence: bool = True) -> None:
        """Wire the shared evaluator's expected-edge condition into model actions."""

        threshold = float(min_expected_edge_bps)
        if not math.isfinite(threshold) or threshold < 0:
            raise ValueError("min_expected_edge_bps must be finite and non-negative")
        if not 0 <= hybrid_confidence <= 1:
            raise ValueError("hybrid_confidence must be between zero and one")
        with self._lock:
            self._edge_filter_enabled = bool(enabled)
            self._min_expected_edge_bps = threshold
            self._hybrid_confidence = hybrid_confidence
            self._hybrid_confidence_enabled = use_hybrid_confidence

    def _hybrid_threshold(self):
        return self._hybrid_confidence if self._hybrid_confidence_enabled else 0.

    def _multi_horizon(self, forecasts, spread):
        """Choose one execution horizon from the same pre-update predictions.

        Size is trained on all returns, including flat labels. Restore the
        conditional up/down bias so move probability isn't counted twice.
        """
        candidates = []
        for f in forecasts:
            down, flat, up = probs = f["probabilities"]
            magnitude = f["magnitude_bps"]
            move = magnitude * ((up - down) / (up + down)) if up + down else 0.
            edge = abs(move) - spread
            raw = _action(probs, self._hybrid_threshold()) if up != down else 0
            passed = not self._edge_filter_enabled or edge >= self._min_expected_edge_bps
            candidates.append({
                "horizon_ms": f["horizon_ms"], "probabilities": probs,
                "magnitude_bps": magnitude, "expected_move_bps": move,
                "expected_edge_bps": edge, "raw_action": raw,
                "edge_filter_passed": passed, "action": raw if passed else 0,
            })
        # Break ties in favour of the shorter hold. With no eligible class,
        # retain the strongest rejected estimate for inspection only.
        best = max(candidates, key=lambda c: (
            bool(c["raw_action"]), c["expected_edge_bps"], -c["horizon_ms"]))
        decision = dict(best, spread_bps=spread,
                        confidence_threshold=self._hybrid_threshold(),
                        confidence_enabled=self._hybrid_confidence_enabled,
                        edge_filter_enabled=self._edge_filter_enabled,
                        edge_filter_threshold_bps=self._min_expected_edge_bps)
        return decision, candidates

    @staticmethod
    def _expected_edge(
        probabilities: Sequence[float], quote: Mapping[str, Any],
        move_bps_sums: Sequence[float], move_bps_counts: Sequence[int],
    ) -> Tuple[float, float]:
        """Estimate gross directional move and net edge after the observed spread."""

        means = []
        for index in range(len(CLASS_NAMES)):
            count = int(move_bps_counts[index]) if index < len(move_bps_counts) else 0
            total = float(move_bps_sums[index]) if index < len(move_bps_sums) else 0.0
            means.append(
                total / count if count else (MIN_MOVE_BPS if index != 1 else 0.0)
            )
        expected_move = (
            float(probabilities[2]) * means[2]
            + float(probabilities[0]) * means[0]
        )
        spread = _finite(quote.get("spread_bps"))
        if spread <= 0:
            bid = _finite(quote.get("best_bid"))
            ask = _finite(quote.get("best_ask"))
            mid = (bid + ask) / 2.0
            spread = (ask - bid) / mid * 10_000.0 if bid > 0 and ask > bid else 0.0
        return expected_move, abs(expected_move) - max(0.0, spread)

    def _action_with_edge(
        self, probabilities: Sequence[float], quote: Mapping[str, Any],
        threshold: float = CONFIDENCE_THRESHOLD,
    ) -> Tuple[int, float, float, bool]:
        raw_action = _action(probabilities, threshold)
        expected_move, expected_edge = self._expected_edge(
            probabilities,
            quote,
            self._state.get("move_bps_sums", [0.0, 0.0, 0.0]),
            self._state.get("move_bps_counts", [0, 0, 0]),
        )
        passed = (
            not self._edge_filter_enabled
            or not raw_action
            or expected_edge >= self._min_expected_edge_bps
        )
        return raw_action if passed else 0, expected_move, expected_edge, passed

    def _mature(self, future: Mapping[str, Any]) -> None:
        now = int(future["timestamp_ms"])
        comparison = self._state.get("comparison")
        missed = []
        _capture_entry_quotes(self._pending, future)
        ready, late = _pop_mature(self._pending, now, missed)
        for sample in missed:
            paper.resolve(comparison, sample, now)
        self._recent.append((now, len(ready), late))
        while self._recent and self._recent[0][0] <= now - RECENT_WINDOW_MS:
            self._recent.popleft()
        if late:
            self._state["late_labels"] = int(self._state.get("late_labels") or 0) + late
            self._dirty = True
        if not ready:
            return
        counts = _label_counts(self._state)
        move_sums = self._state.setdefault("move_bps_sums", [0.0, 0.0, 0.0])
        move_counts = self._state.setdefault("move_bps_counts", [0, 0, 0])
        for sample in ready:
            labeled = _executable_label(sample, future)
            if labeled is None:
                paper.resolve(comparison, sample, now)
                self._state["late_labels"] = int(self._state.get("late_labels") or 0) + 1
                continue
            label, move_bps = labeled
            _score(
                self._state["frozen_metrics"], sample["frozen_probabilities"],
                label, sample, future, sample.get("frozen_action"),
            )
            _score(
                self._state["adaptive_metrics"], sample["adaptive_probabilities"],
                label, sample, future, sample.get("adaptive_action"),
            )
            _score(
                self._state["sequence_mlp_metrics"], sample["sequence_mlp_probabilities"],
                label, sample, future, sample.get("sequence_mlp_action"),
            )
            _score(
                self._state["regime_prior_metrics"],
                sample.get("regime_prior_probabilities", self._regime_prior_probabilities()),
                label, sample, future, sample.get("regime_prior_action"),
            )
            paper.resolve(comparison, sample, now, label, move_bps)
            self._update(sample["features"], label)
            _mlp_update(self._state["sequence_mlp"], sample["sequence_mlp"], label)
            self._update_regime_prior(label)
            counts[label] = int(counts[label]) + 1
            move_sums[label] = float(move_sums[label]) + move_bps
            move_counts[label] = int(move_counts[label]) + 1
            sample["label"] = CLASS_NAMES[label]
            sample["move_bps"] = move_bps
        self._state["last_update_timestamp_ms"] = int(future["timestamp_ms"])
        self._dirty = True

    def _append_tape(self, quote: Mapping[str, Any], features: Sequence[float]) -> None:
        if int(self._state.get("recorded_events", 0)) >= MAX_TAPE_ROWS + TAPE_COMPACTION_BATCH:
            # Copy raw lines, not 100k decoded order books in RAM.
            temporary = self.tape_path.with_name(self.tape_path.name + ".tmp")
            with self.tape_path.open("rb") as source, temporary.open("wb") as stream:
                for _ in range(TAPE_COMPACTION_BATCH):
                    source.readline()
                shutil.copyfileobj(source, stream, length=1024 * 1024)
                stream.flush()
                os.fsync(stream.fileno())
            temporary.replace(self.tape_path)
            self._state["recorded_events"] -= TAPE_COMPACTION_BATCH
            self._state["dropped_events"] += TAPE_COMPACTION_BATCH
        self.tape_path.parent.mkdir(parents=True, exist_ok=True)
        row = dict(quote)
        row["features"] = [float(value) for value in features]
        with self.tape_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n")
        self._state["recorded_events"] = int(self._state.get("recorded_events", 0)) + 1

    def observe(self, snapshot: Any, *, executable: bool = True,
                include_status: bool = True) -> Optional[Dict[str, Any]]:
        """Record one causal snapshot, score matured labels, then issue a forecast."""

        with self._lock:
            quote = _quote_from_snapshot(snapshot)
            if quote is None:
                return self.status() if include_status else None
            previous = self._state.get("last_observation_timestamp_ms")
            if previous is not None and int(quote["timestamp_ms"]) <= int(previous):
                return self.status() if include_status else None
            features = _features(quote, self._previous_mid)
            # A failed append must not score or enqueue the same quote twice.
            self._append_tape(quote, features)
            self._mature(quote)
            sequence = _sequence_with_current(self._feature_history, features)
            self._feature_history.append(list(features))
            frozen_probabilities = self._predict(
                [[0.0] * len(FEATURE_NAMES) for _ in CLASS_NAMES], features
            )
            adaptive_probabilities = self._predict(self._weights(), features)
            sequence_mlp_probabilities, _hidden_pre, hidden = _mlp_forward(
                self._state["sequence_mlp"], sequence
            )
            regime_prior_probabilities = self._regime_prior_probabilities()
            predictions = {
                "adaptive": adaptive_probabilities,
                "frozen": frozen_probabilities,
                "sequence_mlp": sequence_mlp_probabilities,
            }
            hybrid_trace = None
            if self._hybrid and not self._hybrid_error:
                try:
                    hybrid_trace = self._hybrid.observe(quote, MAX_LABEL_LAG_MS)
                except Exception as error:
                    self._hybrid_error = str(error)[:180] or type(error).__name__
            if hybrid_trace:
                predictions["hybrid"] = hybrid_trace["forecasts"][0]["probabilities"]
            decisions = {key: self._action_with_edge(
                values, quote, self._hybrid_threshold() if key == "hybrid" else CONFIDENCE_THRESHOLD)
                         for key, values in predictions.items()}
            (adaptive_action, adaptive_expected_move,
             adaptive_expected_edge, adaptive_edge_passed) = decisions["adaptive"]
            (sequence_mlp_action, sequence_mlp_expected_move,
             sequence_mlp_expected_edge, sequence_mlp_edge_passed) = decisions["sequence_mlp"]
            best_class = max(range(3), key=adaptive_probabilities.__getitem__)
            comparison = self._state.get("comparison")
            if comparison is None and executable:
                comparison = paper.start(quote["timestamp_ms"], self.adaptive_weights)
                self._state["comparison"] = comparison
            sample = {
                "timestamp_ms": quote["timestamp_ms"],
                "mid": quote["mid"],
                "best_bid": quote["best_bid"],
                "best_ask": quote["best_ask"],
                "features": features,
                "frozen_probabilities": frozen_probabilities,
                "adaptive_probabilities": adaptive_probabilities,
                "sequence_mlp": sequence,
                "sequence_mlp_probabilities": sequence_mlp_probabilities,
                "regime_prior_probabilities": regime_prior_probabilities,
                "frozen_action": decisions["frozen"][0],
                "adaptive_action": adaptive_action,
                "sequence_mlp_action": sequence_mlp_action,
                "regime_prior_action": _action(regime_prior_probabilities),
            }
            if comparison:
                predictions["anchor"] = self._predict(comparison["anchor_weights"], features)
                decisions["anchor"] = self._action_with_edge(predictions["anchor"], quote)
                forecasts = {}
                for key, values in predictions.items():
                    # Legacy sessions join on the first executable book.
                    if key in ("sequence_mlp", "hybrid") and not executable and key not in comparison["models"]:
                        continue
                    action, expected_move, expected_edge, edge_passed = decisions[key]
                    forecasts[key] = {
                        "class": max(range(3), key=values.__getitem__),
                        "action": action,
                        "raw_action": _action(values, self._hybrid_threshold() if key == "hybrid" else CONFIDENCE_THRESHOLD),
                        "probabilities": values,
                        "expected_move_bps": expected_move,
                        "expected_edge_bps": expected_edge,
                        "edge_filter_enabled": self._edge_filter_enabled,
                        "edge_filter_threshold_bps": self._min_expected_edge_bps,
                        "edge_filter_passed": edge_passed,
                    }
                if "hybrid" in forecasts and (executable or "hybrid_execution" in comparison):
                    forecasts["hybrid_multi"], candidates = self._multi_horizon(
                        hybrid_trace["forecasts"], quote["spread_bps"])
                    hybrid_trace = dict(hybrid_trace, candidates=candidates)
                # Keep the exact five-level execution book used before the
                # ten-level learner joined. All wallets use this same book.
                book = dict(quote, bids=quote["bids"][:5], asks=quote["asks"][:5])
                sample["comparison"] = paper.record(
                    comparison, book, forecasts, executable, HORIZON_MS, MAX_LABEL_LAG_MS,
                )
                # Freeze the parameters that issued this forecast. The live matrix
                # mutates in place as soon as another label arrives.
                sample["comparison"]["trace"] = {
                    "features": features,
                    "weights": self.adaptive_weights,
                    "updates": int(self._state["adaptive_metrics"]["samples"]),
                }
                if "hybrid" in forecasts:
                    sample["comparison"]["trace"]["hybrid"] = hybrid_trace
                if "sequence_mlp" in forecasts:
                    # Keep a compact forecast-time view, never a reference to
                    # mutable weights. Avoid shipping all 2,304 input weights.
                    sample["comparison"]["trace"]["mlp"] = _network_trace(
                        self._state["sequence_mlp"], sequence, hidden,
                        self._state["sequence_mlp_metrics"]["samples"],
                    )
            self._pending.append(sample)
            if self._state["started_timestamp_ms"] is None:
                self._state["started_timestamp_ms"] = quote["timestamp_ms"]
            self._state["last_observation_timestamp_ms"] = quote["timestamp_ms"]
            current_adaptive = _public_metrics(self._state["adaptive_metrics"])
            current_mlp = _public_metrics(self._state["sequence_mlp_metrics"])
            current_regime_prior = _public_metrics(self._state["regime_prior_metrics"])
            accuracy_guard = _accuracy_guard(
                _label_counts(self._state), current_adaptive, current_mlp,
                current_regime_prior,
            )
            selected_class = best_class
            selected_probabilities = adaptive_probabilities
            selected_action = adaptive_action
            if accuracy_guard["active"]:
                if accuracy_guard["policy"] == "majority_floor":
                    selected_class = CLASS_NAMES.index(accuracy_guard["class"])
                    selected_probabilities = [
                        1.0 if index == selected_class else 0.0
                        for index in range(len(CLASS_NAMES))
                    ]
                elif accuracy_guard["policy"] == "sequence_mlp":
                    selected_probabilities = sequence_mlp_probabilities
                    selected_class = max(range(3), key=selected_probabilities.__getitem__)
                elif accuracy_guard["policy"] == "regime_prior":
                    selected_probabilities = self._regime_prior_probabilities()
                    selected_class = max(range(3), key=selected_probabilities.__getitem__)
                selected_action = 0
                accuracy_guard["class"] = CLASS_NAMES[selected_class]
                accuracy_guard["probabilities"] = {
                    name: float(probability)
                    for name, probability in zip(CLASS_NAMES, selected_probabilities)
                }
            self._state["last_prediction"] = {
                "timestamp_ms": quote["timestamp_ms"],
                "class": CLASS_NAMES[selected_class],
                "action": selected_action,
                "raw_action": _action(selected_probabilities),
                "expected_move_bps": 0.0 if accuracy_guard["active"] else adaptive_expected_move,
                "expected_edge_bps": 0.0 if accuracy_guard["active"] else adaptive_expected_edge,
                "edge_filter_enabled": self._edge_filter_enabled,
                "edge_filter_threshold_bps": self._min_expected_edge_bps,
                "edge_filter_passed": True if accuracy_guard["active"] else adaptive_edge_passed,
                "probabilities": {
                    name: float(probability)
                    for name, probability in zip(CLASS_NAMES, selected_probabilities)
                },
                "accuracy_guard": accuracy_guard,
                "sequence_mlp": {
                    "class": CLASS_NAMES[max(range(3), key=sequence_mlp_probabilities.__getitem__)],
                    "action": sequence_mlp_action,
                    "raw_action": _action(sequence_mlp_probabilities),
                    "expected_move_bps": sequence_mlp_expected_move,
                    "expected_edge_bps": sequence_mlp_expected_edge,
                    "edge_filter_passed": sequence_mlp_edge_passed,
                    "probabilities": {
                        name: float(probability)
                        for name, probability in zip(CLASS_NAMES, sequence_mlp_probabilities)
                    },
                },
                "regime_prior": {
                    "class": CLASS_NAMES[max(range(3), key=self._regime_prior_probabilities().__getitem__)],
                    "action": _action(self._regime_prior_probabilities()),
                    "raw_action": _action(self._regime_prior_probabilities()),
                    "probabilities": {
                        name: float(probability)
                        for name, probability in zip(CLASS_NAMES, self._regime_prior_probabilities())
                    },
                },
            }
            self._previous_mid = quote["mid"]
            self._dirty = True
            return self.status() if include_status else None

    def forecast_batch(self, after_ms: int = 0) -> Optional[Dict[str, Any]]:
        """One atomic cut of newly issued and newly resolved matched forecasts."""
        with self._lock:
            state = self._state.get("comparison")
            if not state or state["as_of_ms"] <= after_ms:
                return None
            rows = [
                row for row in paper.forecast_rows(state, self._pending)
                if "trace" in row and (
                    row["time_ms"] > after_ms or row.get("resolved_ms", 0) > after_ms
                )
            ]
            if not rows:
                return None
            return copy.deepcopy({
                "started_ms": state["started_ms"], "as_of_ms": state["as_of_ms"],
                "anchor_weights": state["anchor_weights"], "predictions": rows,
                "horizon_ms": HORIZON_MS, "max_label_lag_ms": MAX_LABEL_LAG_MS,
                "entry_execution_delay_ms": ENTRY_EXECUTION_DELAY_MS,
                "label_definition": "executable delayed entry to future exit",
                "features": list(FEATURE_NAMES),
            })

    def status(self, *, dashboard: bool = False) -> Dict[str, Any]:
        with self._lock:
            frozen = _public_metrics(self._state["frozen_metrics"])
            adaptive = _public_metrics(self._state["adaptive_metrics"])
            sequence_mlp = _public_metrics(self._state["sequence_mlp_metrics"])
            regime_prior = _public_metrics(self._state["regime_prior_metrics"])
            # Coverage uses all resolved labels, including those before MLP launch.
            samples = int(adaptive["samples"])
            sequence_mlp_comparison_ready = (
                sequence_mlp["samples"] > 0
                and sequence_mlp["samples"] == adaptive["samples"]
            )
            counts = [int(value) for value in _label_counts(self._state)]
            majority_class, majority_accuracy = _majority(counts)
            accuracy_guard = _accuracy_guard(counts, adaptive, sequence_mlp, regime_prior)
            last_prediction = self._state.get("last_prediction")
            if accuracy_guard["active"] and isinstance(last_prediction, dict):
                previous_guard = last_prediction.get("accuracy_guard")
                if isinstance(previous_guard, dict) and previous_guard.get("active"):
                    accuracy_guard["class"] = last_prediction.get("class")
                    accuracy_guard["probabilities"] = copy.deepcopy(
                        last_prediction.get("probabilities")
                    )
            cutoff = int(time.time() * 1000) - RECENT_WINDOW_MS
            recent = [row for row in self._recent if row[0] > cutoff]
            return {
                **({"comparison": public_copy(paper.report(
                    self._state.get("comparison"), self._pending,
                ))} if dashboard else {}),
                "recent": {
                    "window_ms": RECENT_WINDOW_MS,
                    "observations": len(recent),
                    "labeled_samples": sum(row[1] for row in recent),
                    "late_labels": sum(row[2] for row in recent),
                    "max_gap_ms": max((b[0] - a[0] for a, b in zip(recent, recent[1:])), default=None),
                },
                "name": "online_quote_overturn",
                "version": MODEL_VERSION,
                "mode": "PAPER_ONLY",
                "source": "LIGHTER_PUBLIC_WS_ORDER_BOOK_TRADE",
                "features": list(FEATURE_NAMES),
                "classes": list(CLASS_NAMES),
                "horizon_ms": HORIZON_MS,
                "entry_execution_delay_ms": ENTRY_EXECUTION_DELAY_MS,
                "max_entry_quote_lag_ms": MAX_ENTRY_QUOTE_LAG_MS,
                "label_definition": "long: future bid / delayed entry ask; short: delayed entry bid / future ask",
                "max_label_lag_ms": MAX_LABEL_LAG_MS,
                "observe_max_age_ms": MODEL_OBSERVE_MAX_AGE_MS,
                "min_move_bps": MIN_MOVE_BPS,
                "confidence_threshold": CONFIDENCE_THRESHOLD,
                "hybrid_confidence": {"enabled": self._hybrid_confidence_enabled,
                                      "threshold": self._hybrid_confidence},
                "edge_filter": {
                    "enabled": self._edge_filter_enabled,
                    "min_expected_edge_bps": self._min_expected_edge_bps,
                    "cost": "observed spread; Lighter exchange fee 0 bps",
                },
                "exchange_fee_bps": 0.0,
                "spread_included": True,
                "recorded_events": int(self._state.get("recorded_events", 0)),
                "dropped_events": int(self._state.get("dropped_events", 0)),
                "pending_labels": len(self._pending),
                "labeled_samples": samples,
                "late_labels": int(self._state.get("late_labels") or 0),
                "label_counts": {
                    name: counts[index] for index, name in enumerate(CLASS_NAMES)
                },
                "majority_class": majority_class,
                "majority_accuracy": majority_accuracy,
                "accuracy_guard": accuracy_guard,
                "last_observation_timestamp_ms": self._state.get("last_observation_timestamp_ms"),
                "last_update_timestamp_ms": self._state.get("last_update_timestamp_ms"),
                "last_prediction": copy.deepcopy(self._state.get("last_prediction")),
                "frozen": frozen,
                "adaptive": adaptive,
                "hybrid": copy.deepcopy(self._hybrid.status()) if self._hybrid else None,
                "hybrid_error": self._hybrid_error,
                "sequence_mlp": sequence_mlp,
                "regime_prior": regime_prior,
                "regime_prior_window": REGIME_PRIOR_WINDOW,
                "architecture": {
                    "linear": f"{len(FEATURE_NAMES)} features → {len(CLASS_NAMES)} softmax logits",
                    "sequence_mlp": f"{SEQUENCE_LENGTH} snapshots × {len(FEATURE_NAMES)} features → {MLP_HIDDEN_UNITS} ReLU units → {len(CLASS_NAMES)} logits",
                    "sequence_length": SEQUENCE_LENGTH,
                    "hidden_units": MLP_HIDDEN_UNITS,
                    "update": "causal online SGD after each matured label",
                    "hybrid": "10-level CNN + trailing 8-print GRU → 8-book causal TCN → 5/15/30/60s",
                    "regime_prior": f"rolling {REGIME_PRIOR_WINDOW}-label class-frequency prior",
                    "role": "Independent paper wallets, shared five-second execution rules",
                },
                "improvement": {
                    "accuracy_delta_pp": (
                        (adaptive["accuracy"] - frozen["accuracy"]) * 100.0
                        if adaptive["accuracy"] is not None and frozen["accuracy"] is not None else None
                    ),
                    "brier_delta": (
                        frozen["brier"] - adaptive["brier"]
                        if adaptive["brier"] is not None and frozen["brier"] is not None else None
                    ),
                    "net_bps_delta": adaptive["net_bps"] - frozen["net_bps"],
                    "sequence_mlp_accuracy_delta_pp": (
                        (sequence_mlp["accuracy"] - adaptive["accuracy"]) * 100.0
                        if sequence_mlp_comparison_ready
                        and sequence_mlp["accuracy"] is not None and adaptive["accuracy"] is not None else None
                    ),
                    "sequence_mlp_net_bps_delta": (
                        sequence_mlp["net_bps"] - adaptive["net_bps"]
                        if sequence_mlp_comparison_ready else None
                    ),
                },
                "sequence_mlp_comparison_ready": sequence_mlp_comparison_ready,
                "warmup": samples < 20,
                "tape": {
                    "persisted": True,
                    "format": "compact_top5_book_and_trades_jsonl",
                    "backtest_limit": MAX_TAPE_ROWS,
                },
            }

    def _read_tape(self, limit: int) -> List[Dict[str, Any]]:
        if not self.tape_path.exists():
            return []
        # Read a fixed prefix boundary on one inode. Concurrent appends and
        # atomic rotation cannot extend this replay or block the collector.
        count = max(1, min(MAX_TAPE_ROWS, int(limit)))
        rows = []
        with self.tape_path.open("rb") as stream:
            end = stream.seek(0, os.SEEK_END)
            remainder = b""
            while end and len(rows) < count:
                start = max(0, end - 65_536)
                stream.seek(start)
                lines = (stream.read(end - start) + remainder).split(b"\n")
                end = start
                remainder = lines.pop(0) if start else b""
                for line in reversed(lines):
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except (TypeError, ValueError):
                        continue
                    if (isinstance(row, dict) and row.get("features")
                            and all(key in row for key in ("timestamp_ms", "mid", "best_bid", "best_ask"))):
                        rows.append({key: row[key] for key in
                                     ("timestamp_ms", "mid", "best_bid", "best_ask",
                                      "spread_bps", "features") if key in row})
                        if len(rows) == count:
                            break
        rows.reverse()
        return rows

    def _backtest_rows(self, rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        frozen_weights = [[0.0] * len(FEATURE_NAMES) for _ in CLASS_NAMES]
        adaptive_weights = [[0.0] * len(FEATURE_NAMES) for _ in CLASS_NAMES]
        sequence_mlp_state = _initial_mlp_state()
        frozen_metrics = _empty_metrics()
        adaptive_metrics = _empty_metrics()
        sequence_mlp_metrics = _empty_metrics()
        regime_prior_metrics = _empty_metrics()
        pending: Deque[Dict[str, Any]] = deque()
        feature_history: Deque[List[float]] = deque(maxlen=SEQUENCE_LENGTH - 1)
        regime_prior_history: Deque[int] = deque(maxlen=REGIME_PRIOR_WINDOW)
        regime_prior_counts = [REGIME_PRIOR_WINDOW / len(CLASS_NAMES)] * len(CLASS_NAMES)
        late_labels = 0
        label_counts = [0, 0, 0]
        move_bps_sums = [0.0, 0.0, 0.0]
        move_bps_counts = [0, 0, 0]

        def update(features: Sequence[float], label: int) -> None:
            probabilities = _softmax(adaptive_weights, features)
            for klass, row in enumerate(adaptive_weights):
                error = (1.0 if klass == label else 0.0) - probabilities[klass]
                for index, feature in enumerate(features):
                    row[index] += LEARNING_RATE * (error * float(feature) - L2 * row[index])

        for row in rows:
            timestamp = int(row["timestamp_ms"])
            _capture_entry_quotes(pending, row)
            ready, late = _pop_mature(pending, timestamp)
            late_labels += late
            for sample in ready:
                labeled = _executable_label(sample, row)
                if labeled is None:
                    late_labels += 1
                    continue
                label, move_bps = labeled
                _score(
                    frozen_metrics, sample["frozen_probabilities"], label,
                    sample, row, sample.get("frozen_action"),
                )
                _score(
                    adaptive_metrics, sample["adaptive_probabilities"], label,
                    sample, row, sample.get("adaptive_action"),
                )
                _score(
                    sequence_mlp_metrics, sample["sequence_mlp_probabilities"], label,
                    sample, row, sample.get("sequence_mlp_action"),
                )
                _score(
                    regime_prior_metrics, sample["regime_prior_probabilities"], label,
                    sample, row, sample.get("regime_prior_action"),
                )
                update(sample["features"], label)
                _mlp_update(sequence_mlp_state, sample["sequence_mlp"], label)
                if len(regime_prior_history) == REGIME_PRIOR_WINDOW:
                    regime_prior_counts[regime_prior_history.popleft()] -= 1.0
                regime_prior_history.append(label)
                regime_prior_counts[label] += 1.0
                label_counts[label] += 1
                move_bps_sums[label] += move_bps
                move_bps_counts[label] += 1
            features = [float(value) for value in row["features"]]
            sequence = _sequence_with_current(feature_history, features)
            feature_history.append(list(features))
            frozen_probabilities = _softmax(frozen_weights, features)
            adaptive_probabilities = _softmax(adaptive_weights, features)
            sequence_mlp_probabilities, _hidden_pre, _hidden = _mlp_forward(
                sequence_mlp_state, sequence
            )
            regime_prior_total = sum(regime_prior_counts) or 1.0
            regime_prior_probabilities = [
                value / regime_prior_total for value in regime_prior_counts
            ]
            frozen_expected_move, frozen_expected_edge = self._expected_edge(
                frozen_probabilities, row, move_bps_sums, move_bps_counts
            )
            adaptive_expected_move, adaptive_expected_edge = self._expected_edge(
                adaptive_probabilities, row, move_bps_sums, move_bps_counts
            )
            sequence_mlp_expected_move, sequence_mlp_expected_edge = self._expected_edge(
                sequence_mlp_probabilities, row, move_bps_sums, move_bps_counts
            )
            frozen_raw_action = _action(frozen_probabilities)
            adaptive_raw_action = _action(adaptive_probabilities)
            sequence_mlp_raw_action = _action(sequence_mlp_probabilities)
            frozen_action = (
                frozen_raw_action
                if (
                    not self._edge_filter_enabled
                    or not frozen_raw_action
                    or frozen_expected_edge >= self._min_expected_edge_bps
                ) else 0
            )
            adaptive_action = (
                adaptive_raw_action
                if (
                    not self._edge_filter_enabled
                    or not adaptive_raw_action
                    or adaptive_expected_edge >= self._min_expected_edge_bps
                ) else 0
            )
            sequence_mlp_action = (
                sequence_mlp_raw_action
                if (
                    not self._edge_filter_enabled
                    or not sequence_mlp_raw_action
                    or sequence_mlp_expected_edge >= self._min_expected_edge_bps
                ) else 0
            )
            pending.append({
                "timestamp_ms": timestamp,
                "mid": _finite(row["mid"]),
                "best_bid": _finite(row.get("best_bid")),
                "best_ask": _finite(row.get("best_ask")),
                "features": features,
                "frozen_probabilities": frozen_probabilities,
                "adaptive_probabilities": adaptive_probabilities,
                "sequence_mlp": sequence,
                "sequence_mlp_probabilities": sequence_mlp_probabilities,
                "regime_prior_probabilities": regime_prior_probabilities,
                "frozen_action": frozen_action,
                "adaptive_action": adaptive_action,
                "sequence_mlp_action": sequence_mlp_action,
                "regime_prior_action": _action(regime_prior_probabilities),
            })
        majority_class, majority_accuracy = _majority(label_counts)
        public_frozen = _public_metrics(frozen_metrics)
        public_adaptive = _public_metrics(adaptive_metrics)
        public_mlp = _public_metrics(sequence_mlp_metrics)
        public_regime_prior = _public_metrics(regime_prior_metrics)
        return {
            "samples": min(
                int(frozen_metrics["samples"]),
                int(adaptive_metrics["samples"]),
                int(sequence_mlp_metrics["samples"]),
            ),
            "late_labels": late_labels,
            "max_label_lag_ms": MAX_LABEL_LAG_MS,
            "label_counts": {
                name: label_counts[index] for index, name in enumerate(CLASS_NAMES)
            },
            "majority_class": majority_class,
            "majority_accuracy": majority_accuracy,
            "frozen": public_frozen,
            "adaptive": public_adaptive,
            "sequence_mlp": public_mlp,
            "regime_prior": public_regime_prior,
            "architecture": {
                "linear": f"{len(FEATURE_NAMES)} features → {len(CLASS_NAMES)} softmax logits",
                "sequence_mlp": f"{SEQUENCE_LENGTH} snapshots × {len(FEATURE_NAMES)} features → {MLP_HIDDEN_UNITS} ReLU units → {len(CLASS_NAMES)} logits",
                "sequence_length": SEQUENCE_LENGTH,
                "hidden_units": MLP_HIDDEN_UNITS,
                "update": "causal walk-forward SGD after each matured label",
            },
            "improvement": {
                "accuracy_delta_pp": (
                    (public_adaptive["accuracy"] - public_frozen["accuracy"]) * 100.0
                    if frozen_metrics["samples"] and adaptive_metrics["samples"] else None
                ),
                "brier_delta": (
                    public_frozen["brier"] - public_adaptive["brier"]
                    if frozen_metrics["samples"] and adaptive_metrics["samples"] else None
                ),
                "net_bps_delta": adaptive_metrics["net_bps"] - frozen_metrics["net_bps"],
                "sequence_mlp_accuracy_delta_pp": (
                    (public_mlp["accuracy"] - public_adaptive["accuracy"]) * 100.0
                    if public_mlp["accuracy"] is not None and public_adaptive["accuracy"] is not None else None
                ),
                "sequence_mlp_net_bps_delta": public_mlp["net_bps"] - public_adaptive["net_bps"],
                "regime_prior_accuracy_delta_pp": (
                    (public_regime_prior["accuracy"] - public_adaptive["accuracy"]) * 100.0
                    if public_regime_prior["accuracy"] is not None and public_adaptive["accuracy"] is not None else None
                ),
                "regime_prior_net_bps_delta": public_regime_prior["net_bps"] - public_adaptive["net_bps"],
            },
            "warmup": min(
                int(frozen_metrics["samples"]),
                int(adaptive_metrics["samples"]),
                int(sequence_mlp_metrics["samples"]),
            ) < 20,
        }

    def backtest(self, limit: int = MAX_TAPE_ROWS) -> Dict[str, Any]:
        rows = self._read_tape(limit)
        result = self._backtest_rows(rows)
        result["source"] = {
            "type": "PERSISTED_COMPACT_L2_TRADE_TAPE",
            "persisted": True,
            "event_count": len(rows),
            "first_timestamp_ms": rows[0]["timestamp_ms"] if rows else None,
            "latest_timestamp_ms": rows[-1]["timestamp_ms"] if rows else None,
            "horizon_ms": HORIZON_MS,
            "entry_execution_delay_ms": ENTRY_EXECUTION_DELAY_MS,
            "max_entry_quote_lag_ms": MAX_ENTRY_QUOTE_LAG_MS,
            "label_definition": "executable delayed entry to future exit",
            "max_label_lag_ms": MAX_LABEL_LAG_MS,
        }
        return result

    def _save(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        document = dict(self._state)  # serialized while holding the model lock
        document["pending"] = list(self._pending)
        if self._hybrid:
            document["hybrid"] = self._hybrid.checkpoint()
        temporary = self.state_path.with_name(self.state_path.name + ".tmp")
        temporary.write_bytes(encode(document))
        with temporary.open("rb") as stream:
            os.fsync(stream.fileno())
        temporary.replace(self.state_path)
        self._dirty = False
        self._last_persist_monotonic = time.monotonic()

    def flush_if_due(self) -> None:
        with self._lock:
            if self._dirty and time.monotonic() - self._last_persist_monotonic >= PERSIST_INTERVAL_SECONDS:
                self._save()

    def flush(self) -> None:
        with self._lock:
            if self._dirty:
                self._save()


__all__ = ["LighterOnlineQuoteModel"]
