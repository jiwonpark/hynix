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
import math
import os
import shutil
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import lighter_paper_comparison as paper


MODEL_VERSION = 2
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
# A realizing quote later than this past the horizon is a different move.
# It is counted and dropped, not trained as a 5 second label.
MAX_LABEL_LAG_MS = 5_000
# The paper learner can record a validated book this old. Execution freshness
# stays stricter in the runtime; this cap only keeps a stalled tick from
# erasing the quote the horizon is supposed to learn from.
MODEL_OBSERVE_MAX_AGE_MS = HORIZON_MS
MIN_MOVE_BPS = 0.20
CONFIDENCE_THRESHOLD = 0.45
DEFAULT_MIN_EXPECTED_EDGE_BPS = 0.50
LEARNING_RATE = 0.05
L2 = 0.0005
MAX_TAPE_ROWS = 100_000
MAX_TRADE_ROWS = 50
TAPE_COMPACTION_BATCH = 10_000
RECENT_WINDOW_MS = 300_000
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
    }


def _copy_weights(weights: Sequence[Sequence[float]]) -> List[List[float]]:
    return [[float(value) for value in row] for row in weights]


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
        "bids": [[_finite(level.price), _finite(level.size)] for level in bids[:depth_levels]],
        "asks": [[_finite(level.price), _finite(level.size)] for level in asks[:depth_levels]],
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


def _label(base_mid: float, future_mid: float) -> Tuple[int, float]:
    move_bps = (future_mid / base_mid - 1.0) * 10_000.0 if base_mid else 0.0
    if move_bps > MIN_MOVE_BPS:
        return 2, move_bps
    if move_bps < -MIN_MOVE_BPS:
        return 0, move_bps
    return 1, move_bps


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


def _action(probabilities: Sequence[float]) -> int:
    best = max(range(len(probabilities)), key=probabilities.__getitem__)
    if best == 1 or probabilities[best] < CONFIDENCE_THRESHOLD:
        return 0
    return 1 if best == 2 else -1


def _net_bps(sample: Mapping[str, Any], future: Mapping[str, Any], action: int) -> float:
    if not action:
        return 0.0
    base_bid = _finite(sample.get("best_bid"))
    base_ask = _finite(sample.get("best_ask"))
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
    metrics["correct"] += int(max(range(3), key=probabilities.__getitem__) == label)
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
    return {
        "samples": samples,
        "accuracy": (int(metrics.get("correct", 0)) / samples) if samples else None,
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
        self._state = self._default_state()
        self._recent: Deque[Tuple[int, int, int]] = deque()
        self._load()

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
            "frozen_metrics": _empty_metrics(),
            "adaptive_metrics": _empty_metrics(),
            "last_prediction": None,
        }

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
                        stream.seek(max(0, stream.tell() - 16_384))
                        tail = stream.read().splitlines()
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

    def configure_edge_filter(self, *, enabled: bool, min_expected_edge_bps: float) -> None:
        """Wire the shared evaluator's expected-edge condition into model actions."""

        threshold = float(min_expected_edge_bps)
        if not math.isfinite(threshold) or threshold < 0:
            raise ValueError("min_expected_edge_bps must be finite and non-negative")
        with self._lock:
            self._edge_filter_enabled = bool(enabled)
            self._min_expected_edge_bps = threshold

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
    ) -> Tuple[int, float, float, bool]:
        raw_action = _action(probabilities)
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
            label, move_bps = _label(_finite(sample["mid"]), _finite(future["mid"]))
            _score(
                self._state["frozen_metrics"], sample["frozen_probabilities"],
                label, sample, future, sample.get("frozen_action"),
            )
            _score(
                self._state["adaptive_metrics"], sample["adaptive_probabilities"],
                label, sample, future, sample.get("adaptive_action"),
            )
            paper.resolve(comparison, sample, now, label, move_bps)
            self._update(sample["features"], label)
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

    def observe(self, snapshot: Any, *, executable: bool = True) -> Dict[str, Any]:
        """Record one causal snapshot, score matured labels, then issue a forecast."""

        with self._lock:
            quote = _quote_from_snapshot(snapshot)
            if quote is None:
                return self.status()
            previous = self._state.get("last_observation_timestamp_ms")
            if previous is not None and int(quote["timestamp_ms"]) <= int(previous):
                return self.status()
            features = _features(quote, self._previous_mid)
            # A failed append must not score or enqueue the same quote twice.
            self._append_tape(quote, features)
            self._mature(quote)
            frozen_probabilities = self._predict(
                [[0.0] * len(FEATURE_NAMES) for _ in CLASS_NAMES], features
            )
            adaptive_probabilities = self._predict(self._weights(), features)
            frozen_action, frozen_expected_move, frozen_expected_edge, frozen_edge_passed = (
                self._action_with_edge(frozen_probabilities, quote)
            )
            adaptive_action, adaptive_expected_move, adaptive_expected_edge, adaptive_edge_passed = (
                self._action_with_edge(adaptive_probabilities, quote)
            )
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
                "frozen_action": frozen_action,
                "adaptive_action": adaptive_action,
            }
            if comparison:
                probabilities = {
                    "adaptive": adaptive_probabilities,
                    "anchor": self._predict(comparison["anchor_weights"], features),
                    "frozen": frozen_probabilities,
                }
                forecasts = {}
                for key, values in probabilities.items():
                    action, expected_move, expected_edge, edge_passed = self._action_with_edge(
                        values, quote
                    )
                    forecasts[key] = {
                        "class": max(range(3), key=values.__getitem__),
                        "action": action,
                        "raw_action": _action(values),
                        "probabilities": values,
                        "expected_move_bps": expected_move,
                        "expected_edge_bps": expected_edge,
                        "edge_filter_enabled": self._edge_filter_enabled,
                        "edge_filter_threshold_bps": self._min_expected_edge_bps,
                        "edge_filter_passed": edge_passed,
                    }
                    if key == "adaptive":
                        sample["adaptive_action"] = action
                    elif key == "frozen":
                        sample["frozen_action"] = action
                sample["comparison"] = paper.record(
                    comparison, quote, forecasts, executable, HORIZON_MS, MAX_LABEL_LAG_MS,
                )
                # Freeze the parameters that issued this forecast. The live matrix
                # mutates in place as soon as another label arrives.
                sample["comparison"]["trace"] = {
                    "features": features,
                    "weights": self.adaptive_weights,
                    "updates": int(self._state["adaptive_metrics"]["samples"]),
                }
            self._pending.append(sample)
            if self._state["started_timestamp_ms"] is None:
                self._state["started_timestamp_ms"] = quote["timestamp_ms"]
            self._state["last_observation_timestamp_ms"] = quote["timestamp_ms"]
            self._state["last_prediction"] = {
                "timestamp_ms": quote["timestamp_ms"],
                "class": CLASS_NAMES[best_class],
                "action": adaptive_action,
                "raw_action": _action(adaptive_probabilities),
                "expected_move_bps": adaptive_expected_move,
                "expected_edge_bps": adaptive_expected_edge,
                "edge_filter_enabled": self._edge_filter_enabled,
                "edge_filter_threshold_bps": self._min_expected_edge_bps,
                "edge_filter_passed": adaptive_edge_passed,
                "probabilities": {
                    name: float(probability)
                    for name, probability in zip(CLASS_NAMES, adaptive_probabilities)
                },
            }
            self._previous_mid = quote["mid"]
            self._dirty = True
            return self.status()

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
                "features": list(FEATURE_NAMES),
            })

    def status(self, *, dashboard: bool = False) -> Dict[str, Any]:
        with self._lock:
            frozen = _public_metrics(self._state["frozen_metrics"])
            adaptive = _public_metrics(self._state["adaptive_metrics"])
            samples = min(frozen["samples"], adaptive["samples"])
            counts = [int(value) for value in _label_counts(self._state)]
            majority_class, majority_accuracy = _majority(counts)
            cutoff = int(time.time() * 1000) - RECENT_WINDOW_MS
            recent = [row for row in self._recent if row[0] > cutoff]
            return {
                **({"comparison": copy.deepcopy(paper.report(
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
                "max_label_lag_ms": MAX_LABEL_LAG_MS,
                "observe_max_age_ms": MODEL_OBSERVE_MAX_AGE_MS,
                "min_move_bps": MIN_MOVE_BPS,
                "confidence_threshold": CONFIDENCE_THRESHOLD,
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
                "last_observation_timestamp_ms": self._state.get("last_observation_timestamp_ms"),
                "last_update_timestamp_ms": self._state.get("last_update_timestamp_ms"),
                "last_prediction": copy.deepcopy(self._state.get("last_prediction")),
                "frozen": frozen,
                "adaptive": adaptive,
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
                },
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
        frozen_metrics = _empty_metrics()
        adaptive_metrics = _empty_metrics()
        pending: Deque[Dict[str, Any]] = deque()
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
            ready, late = _pop_mature(pending, timestamp)
            late_labels += late
            for sample in ready:
                label, move_bps = _label(_finite(sample["mid"]), _finite(row["mid"]))
                _score(
                    frozen_metrics, sample["frozen_probabilities"], label,
                    sample, row, sample.get("frozen_action"),
                )
                _score(
                    adaptive_metrics, sample["adaptive_probabilities"], label,
                    sample, row, sample.get("adaptive_action"),
                )
                update(sample["features"], label)
                label_counts[label] += 1
                move_bps_sums[label] += move_bps
                move_bps_counts[label] += 1
            features = [float(value) for value in row["features"]]
            frozen_probabilities = _softmax(frozen_weights, features)
            adaptive_probabilities = _softmax(adaptive_weights, features)
            frozen_expected_move, frozen_expected_edge = self._expected_edge(
                frozen_probabilities, row, move_bps_sums, move_bps_counts
            )
            adaptive_expected_move, adaptive_expected_edge = self._expected_edge(
                adaptive_probabilities, row, move_bps_sums, move_bps_counts
            )
            frozen_raw_action = _action(frozen_probabilities)
            adaptive_raw_action = _action(adaptive_probabilities)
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
            pending.append({
                "timestamp_ms": timestamp,
                "mid": _finite(row["mid"]),
                "best_bid": _finite(row.get("best_bid")),
                "best_ask": _finite(row.get("best_ask")),
                "features": features,
                "frozen_probabilities": frozen_probabilities,
                "adaptive_probabilities": adaptive_probabilities,
                "frozen_action": frozen_action,
                "adaptive_action": adaptive_action,
            })
        majority_class, majority_accuracy = _majority(label_counts)
        return {
            "samples": min(int(frozen_metrics["samples"]), int(adaptive_metrics["samples"])),
            "late_labels": late_labels,
            "max_label_lag_ms": MAX_LABEL_LAG_MS,
            "label_counts": {
                name: label_counts[index] for index, name in enumerate(CLASS_NAMES)
            },
            "majority_class": majority_class,
            "majority_accuracy": majority_accuracy,
            "frozen": _public_metrics(frozen_metrics),
            "adaptive": _public_metrics(adaptive_metrics),
            "improvement": {
                "accuracy_delta_pp": (
                    (_public_metrics(adaptive_metrics)["accuracy"] - _public_metrics(frozen_metrics)["accuracy"]) * 100.0
                    if frozen_metrics["samples"] and adaptive_metrics["samples"] else None
                ),
                "brier_delta": (
                    _public_metrics(frozen_metrics)["brier"] - _public_metrics(adaptive_metrics)["brier"]
                    if frozen_metrics["samples"] and adaptive_metrics["samples"] else None
                ),
                "net_bps_delta": adaptive_metrics["net_bps"] - frozen_metrics["net_bps"],
            },
            "warmup": min(int(frozen_metrics["samples"]), int(adaptive_metrics["samples"])) < 20,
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
            "max_label_lag_ms": MAX_LABEL_LAG_MS,
        }
        return result

    def _save(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        document = dict(self._state)  # serialized while holding the model lock
        document["pending"] = list(self._pending)
        temporary = self.state_path.with_name(self.state_path.name + ".tmp")
        temporary.write_text(json.dumps(document, separators=(",", ":"), allow_nan=False), encoding="utf-8")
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
