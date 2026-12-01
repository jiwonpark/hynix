"""5-minute ETH policy with higher-timeframe context.

Locked before the holdout was scored. On each completed 5-minute bar the
signal is long, short, or flat. The same signal repeated holds that position
and pays nothing more. A change, including an exit to flat, pays 0.5 bp once.
The state uses the same 19 inputs on the 5-minute, 15-minute, 1-hour, 4-hour,
and daily spans. A higher-timeframe bar is used only after its close. Training and checkpoint selection use bars that open before 2026-06-01.
The later months are scored once.

This script reads a saved public candle file. It has no order path.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

from research_eth_mtf_alignment import parse_saved_klines, resample
from research_eth_rl_swing import HOLDOUT_START, MA_PERIOD, VALIDATION_SECONDS, features_for


FLAT = 0
LONG = 1
SHORT = -1
COST = 0.5 / 10_000.0
EPOCHS = 40
SEGMENT = 256
LEARNING_RATE = 0.05
GAMMA = 0.99
ENTROPY_COEF = 0.01
HIDDEN = 32
WEIGHT_SCALE = 0.05
GRAD_CLIP = 1.0
SEED = 7
FIVE_MINUTES = 5 * 60
CONTEXTS = (("15m", 15 * 60), ("1h", 60 * 60), ("4h", 4 * 60 * 60), ("1d", 24 * 60 * 60))


FEATURE_WIDTH = 19


def span_features(decision_close_times: Sequence[int], bars: Sequence[Dict[str, Any]]) -> List[List[float]]:
    """The same 19 inputs as the 5-minute bar, taken from the last closed bar of this span."""
    computed = features_for(bars)
    latest = [0.0] * FEATURE_WIDTH
    rows: List[List[float]] = []
    cursor = 0
    for decision in decision_close_times:
        while cursor < len(bars) and int(bars[cursor]["close_time"]) <= int(decision):
            if computed[cursor]:
                latest = list(computed[cursor])
            cursor += 1
        rows.append(list(latest))
    return rows


def build_frame(minute_bars: Sequence[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[List[float]]]:
    bars = resample(minute_bars, FIVE_MINUTES)
    base = features_for(bars)
    contexts = [span_features([int(bar["close_time"]) for bar in bars], resample(minute_bars, seconds)) for _, seconds in CONTEXTS]
    rows: List[List[float]] = []
    for index, base_row in enumerate(base):
        if not base_row:
            rows.append([])
            continue
        extra: List[float] = []
        for context in contexts:
            extra.extend(context[index])
        rows.append(list(base_row) + extra)
    return bars, rows


def fit_normalization(rows: Sequence[Sequence[float]], train_indexes: Sequence[int]) -> Tuple[List[float], List[float]]:
    """Training-set mean and spread. Later months reuse these frozen numbers."""
    width = len(rows[train_indexes[0] - 1])
    count = float(len(train_indexes))
    total = [0.0] * width
    for index in train_indexes:
        for column, value in enumerate(rows[index - 1]):
            total[column] += float(value)
    mean = [value / count for value in total]
    square = [0.0] * width
    for index in train_indexes:
        for column, value in enumerate(rows[index - 1]):
            delta = float(value) - mean[column]
            square[column] += delta * delta
    spread = []
    for value in square:
        sigma = math.sqrt(value / count)
        spread.append(1.0 if sigma < 1e-8 else sigma)
    return mean, spread


def apply_normalization(rows: Sequence[Sequence[float]], mean: Sequence[float], spread: Sequence[float]) -> List[List[float]]:
    normalized: List[List[float]] = []
    for row in rows:
        if not row:
            normalized.append([])
            continue
        normalized.append([(float(value) - center) / sigma for value, center, sigma in zip(row, mean, spread)])
    return normalized


def split_indexes(bars: Sequence[Dict[str, Any]]) -> Dict[str, List[int]]:
    validation_start = HOLDOUT_START - VALIDATION_SECONDS
    groups = {"train": [], "validation": [], "holdout": []}
    for index in range(MA_PERIOD + 1, len(bars)):
        opened = int(bars[index]["time"])
        if opened >= HOLDOUT_START:
            groups["holdout"].append(index)
        elif opened >= validation_start:
            groups["validation"].append(index)
        else:
            groups["train"].append(index)
    return groups


def bar_returns(bars: Sequence[Dict[str, Any]], indexes: Sequence[int]) -> List[float]:
    return [float(bars[index]["close"]) / float(bars[index - 1]["close"]) - 1.0 for index in indexes]


def simulate(returns: Sequence[float], signals: Sequence[int], starting: int = FLAT) -> Dict[str, Any]:
    """Hold while the signal stays the same. Charge 0.5 bp only when it changes."""
    equity = 1.0
    peak = 1.0
    drawdown = 0.0
    gross_equity = 1.0
    position = starting
    nets: List[float] = []
    grosses: List[float] = []
    changes = 0
    held = 0
    counts = {FLAT: 0, LONG: 0, SHORT: 0}
    for ret, signal in zip(returns, signals):
        changed = signal != position
        if changed:
            changes += 1
        else:
            held += 1
        gross = signal * ret
        net = gross - (COST if changed else 0.0)
        equity = max(0.0, equity * (1.0 + net))
        gross_equity *= 1.0 + gross
        peak = max(peak, equity)
        if peak > 0:
            drawdown = max(drawdown, (peak - equity) / peak)
        nets.append(net)
        grosses.append(gross)
        counts[signal] = counts.get(signal, 0) + 1
        position = signal
    return {
        "bars": len(signals),
        "changes": changes,
        "held": held,
        "flat_bars": counts.get(FLAT, 0),
        "long_bars": counts.get(LONG, 0),
        "short_bars": counts.get(SHORT, 0),
        "mean_net_bps": (sum(nets) / len(nets) * 10_000.0) if nets else 0.0,
        "mean_gross_bps": (sum(grosses) / len(grosses) * 10_000.0) if grosses else 0.0,
        "return_pct": (equity - 1.0) * 100.0,
        "gross_return_pct": (gross_equity - 1.0) * 100.0,
        "max_drawdown_pct": drawdown * 100.0,
        "ending_position": position,
        "nets": nets,
    }


def _softmax(logits: "Any") -> "Any":
    import numpy as np

    shifted = logits - logits.max(axis=1, keepdims=True)
    exp = np.exp(shifted)
    return exp / exp.sum(axis=1, keepdims=True)


class Policy:
    def __init__(self, width: int, seed: int = SEED) -> None:
        import numpy as np

        rng = np.random.RandomState(seed)
        self.w1 = rng.uniform(-WEIGHT_SCALE, WEIGHT_SCALE, size=(width, HIDDEN))
        self.b1 = np.zeros(HIDDEN)
        self.w2 = rng.uniform(-WEIGHT_SCALE, WEIGHT_SCALE, size=(HIDDEN, 3))
        self.b2 = np.zeros(3)

    def clone(self) -> "Policy":
        copied = Policy.__new__(Policy)
        copied.w1 = self.w1.copy()
        copied.b1 = self.b1.copy()
        copied.w2 = self.w2.copy()
        copied.b2 = self.b2.copy()
        return copied

    def forward(self, features: "Any") -> Tuple["Any", "Any"]:
        import numpy as np

        hidden = np.tanh(features @ self.w1 + self.b1)
        logits = hidden @ self.w2 + self.b2
        return hidden, _softmax(logits)


def _signals_from_actions(actions: "Any") -> List[int]:
    mapping = (FLAT, LONG, SHORT)
    return [mapping[int(action)] for action in actions]


def _choose(policy: Policy, rows: "Any", returns: "Any", sample: bool, starting: int, rng: "Any" = None) -> Dict[str, Any]:
    import numpy as np

    count = len(returns)
    cached = []
    for position_value in (0.0, 1.0, -1.0):
        column = np.full((count, 1), position_value)
        hidden, probability = policy.forward(np.concatenate([rows, column], axis=1))
        cached.append((hidden, probability))
    slot_for = {FLAT: 0, LONG: 1, SHORT: 2}
    position = starting
    actions = np.zeros(count, dtype=int)
    hidden_rows = np.zeros((count, HIDDEN))
    probs = np.zeros((count, 3))
    feature_rows = np.concatenate([rows, np.zeros((count, 1))], axis=1)
    for index in range(count):
        hidden, probability = cached[slot_for[position]]
        hidden_rows[index] = hidden[index]
        probs[index] = probability[index]
        feature_rows[index, -1] = float(position)
        if sample:
            action = int(rng.choice(3, p=probability[index]))
        else:
            action = int(probability[index].argmax())
        actions[index] = action
        position = (FLAT, LONG, SHORT)[action]
    result = simulate(returns, _signals_from_actions(actions), starting)
    result["actions"] = actions
    result["hidden"] = np.vstack(hidden_rows)
    result["probs"] = np.vstack(probs)
    result["features"] = np.vstack(feature_rows)
    return result


def _learn(policy: Policy, rollout: Dict[str, Any]) -> None:
    import numpy as np

    nets = np.array(rollout["nets"], dtype=float)
    count = len(nets)
    if count == 0:
        return
    goals = np.zeros(count)
    running = 0.0
    for index in range(count - 1, -1, -1):
        running = float(nets[index]) + GAMMA * running
        goals[index] = running
    advantage = goals - goals.mean()
    probability = rollout["probs"]
    chosen = np.zeros_like(probability)
    chosen[np.arange(count), rollout["actions"]] = 1.0
    safe = np.clip(probability, 1e-12, 1.0)
    entropy = -(safe * np.log(safe)).sum(axis=1)
    entropy_grad = probability * (-np.log(safe) - entropy[:, None])
    d_logits = (chosen - probability) * advantage[:, None] + ENTROPY_COEF * entropy_grad
    hidden = rollout["hidden"]
    features = rollout["features"]
    d_w2 = hidden.T @ d_logits / count
    d_b2 = d_logits.sum(axis=0) / count
    d_hidden = d_logits @ policy.w2.T
    d_pre = d_hidden * (1.0 - hidden * hidden)
    d_w1 = features.T @ d_pre / count
    d_b1 = d_pre.sum(axis=0) / count
    for grad in (d_w1, d_b1, d_w2, d_b2):
        np.clip(grad, -GRAD_CLIP, GRAD_CLIP, out=grad)
    policy.w2 += LEARNING_RATE * d_w2
    policy.b2 += LEARNING_RATE * d_b2
    policy.w1 += LEARNING_RATE * d_w1
    policy.b1 += LEARNING_RATE * d_b1


def _rows_for(rows: Sequence[Sequence[float]], indexes: Sequence[int]) -> "Any":
    import numpy as np

    return np.array([rows[index - 1] for index in indexes], dtype=float)


def train_policy(bars: Sequence[Dict[str, Any]], rows: Sequence[Sequence[float]], groups: Dict[str, List[int]]) -> Dict[str, Any]:
    import numpy as np

    train_rows = _rows_for(rows, groups["train"])
    train_returns = np.array(bar_returns(bars, groups["train"]), dtype=float)
    validation_rows = _rows_for(rows, groups["validation"])
    validation_returns = np.array(bar_returns(bars, groups["validation"]), dtype=float)
    policy = Policy(train_rows.shape[1] + 1, SEED)
    best = policy.clone()
    best_validation = -1e18
    history = []
    rng = __import__("numpy").random.RandomState(SEED)
    for epoch in range(1, EPOCHS + 1):
        position = FLAT
        for start in range(0, len(train_returns), SEGMENT):
            stop = min(len(train_returns), start + SEGMENT)
            rollout = _choose(policy, train_rows[start:stop], train_returns[start:stop], sample=True, starting=position, rng=rng)
            _learn(policy, rollout)
            position = int(rollout["ending_position"])
        validation = _choose(policy, validation_rows, validation_returns, sample=False, starting=FLAT)
        history.append({"epoch": epoch, "validation_return_pct": validation["return_pct"], "validation_mean_net_bps": validation["mean_net_bps"]})
        print(f"epoch={epoch} validation_return={validation['return_pct']:.2f} validation_mean={validation['mean_net_bps']:.2f}", flush=True)
        if validation["return_pct"] > best_validation:
            best_validation = validation["return_pct"]
            best = policy.clone()
    return {"policy": best, "history": history, "chosen_validation_return_pct": best_validation}


def _public(summary: Dict[str, Any], days: float) -> Dict[str, Any]:
    kept = {key: summary[key] for key in (
        "bars", "changes", "held", "flat_bars", "long_bars", "short_bars",
        "mean_net_bps", "mean_gross_bps", "return_pct", "gross_return_pct", "max_drawdown_pct",
    )}
    kept["days"] = days
    return kept


def _span_days(bars: Sequence[Dict[str, Any]], indexes: Sequence[int]) -> float:
    if not indexes:
        return 0.0
    return max(1, int(bars[indexes[-1]]["time"]) - int(bars[indexes[0]]["time"])) / 86_400.0


def _constant(bars: Sequence[Dict[str, Any]], indexes: Sequence[int], signal: int) -> Dict[str, Any]:
    summary = simulate(bar_returns(bars, indexes), [signal] * len(indexes), FLAT)
    return _public(summary, _span_days(bars, indexes))


def _score(policy: Policy, bars: Sequence[Dict[str, Any]], rows: Sequence[Sequence[float]], indexes: Sequence[int], starting: int) -> Dict[str, Any]:
    rollout = _choose(policy, _rows_for(rows, indexes), __import__("numpy").array(bar_returns(bars, indexes), dtype=float), sample=False, starting=starting)
    return _public(rollout, _span_days(bars, indexes)), int(rollout["ending_position"])


def evaluate(path: Path) -> Dict[str, Any]:
    print("loading candles", flush=True)
    minute_bars = parse_saved_klines(path)
    print(f"minutes={len(minute_bars)}", flush=True)
    bars, raw_rows = build_frame(minute_bars)
    groups = split_indexes(bars)
    mean, spread = fit_normalization(raw_rows, groups["train"])
    rows = apply_normalization(raw_rows, mean, spread)
    print(
        f"bars_5m={len(bars)} train={len(groups['train'])} validation={len(groups['validation'])} holdout={len(groups['holdout'])}",
        flush=True,
    )
    if not groups["train"] or not groups["validation"] or not groups["holdout"]:
        raise RuntimeError("The 5m tape does not cover train, validation, and holdout")
    trained = train_policy(bars, rows, groups)
    policy = trained["policy"]
    development_indexes = groups["train"] + groups["validation"]
    development, ending = _score(policy, bars, rows, development_indexes, FLAT)
    holdout, _ = _score(policy, bars, rows, groups["holdout"], ending)
    validation, _ = _score(policy, bars, rows, groups["validation"], FLAT)
    return {
        "status": "RESEARCH_ONLY",
        "symbol": "ETHUSDT",
        "interval": "5m",
        "contexts": [name for name, _ in CONTEXTS],
        "venue": "Binance Futures public 1m candles. Higher timeframes are completed bars only.",
        "seed": SEED,
        "epochs": EPOCHS,
        "flip_cost_bps": COST * 10_000.0,
        "holdout_start": HOLDOUT_START,
        "rule": "Each 5m bar signals long, short, or flat. A repeated signal holds the position. A change pays 0.5 bp. The 5m, 15m, 1h, 4h, and 1d spans each contribute the same 19 inputs from their last closed bar. Those inputs are normalized with the training-set mean and spread, and those numbers are frozen. The held position stays -1, 0, or 1. Checkpoint chosen on the pre-June-2026 validation window. Holdout scored once.",
        "normalization": {"mean": mean, "std": spread},
        "counts": {name: len(indexes) for name, indexes in groups.items()},
        "chosen_validation_return_pct": trained["chosen_validation_return_pct"],
        "history": trained["history"],
        "development": development,
        "validation": validation,
        "holdout": holdout,
        "benchmarks": {
            "holdout_long": _constant(bars, groups["holdout"], LONG),
            "holdout_short": _constant(bars, groups["holdout"], SHORT),
            "holdout_flat": _constant(bars, groups["holdout"], FLAT),
            "development_long": _constant(bars, development_indexes, LONG),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Train the 5m long/short/flat policy")
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    result = evaluate(Path(args.input))
    Path(args.output).write_text(json.dumps(result, indent=2), encoding="utf-8")
    holdout = result["holdout"]
    print(
        f"hold_return={holdout['return_pct']:.2f} hold_mean={holdout['mean_net_bps']:.2f} "
        f"changes={holdout['changes']} held={holdout['held']} flat={holdout['flat_bars']} "
        f"long_bench={result['benchmarks']['holdout_long']['return_pct']:.2f}"
    )


if __name__ == "__main__":
    main()
