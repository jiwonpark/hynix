"""Reinforcement learning on completed ETH 4h candles.

The method below was fixed before the holdout was scored. Every completed
4-hour bar is either long or short. There is no flat action. The policy sees
only trailing prices. Its reward is the next bar's return after a 0.5 bp
charge when the side changes. Training and checkpoint selection use only bars
that open before 2026-06-01 UTC. The months after that are scored once.

This script reads a saved public candle file. It has no exchange credentials
and no order path.
"""

from __future__ import annotations

import argparse
import json
import math
import random
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

from research_eth_mtf_alignment import parse_saved_klines, resample


HOLDOUT_START = 1780272000  # 2026-06-01 00:00 UTC
VALIDATION_SECONDS = 182 * 24 * 60 * 60
FOUR_HOURS = 4 * 60 * 60
SEED = 7
EPOCHS = 40
SEGMENT = 256
LEARNING_RATE = 0.05
GAMMA = 0.99
ENTROPY_COEF = 0.01
HIDDEN = 32
RETURN_WINDOW = 16
MA_PERIOD = 20
FLIP_COST_BPS = 0.5
WEIGHT_SCALE = 0.05
GRAD_CLIP = 1.0


def build_bars(path: Path) -> List[Dict[str, Any]]:
    return resample(parse_saved_klines(path), FOUR_HOURS)


def features_for(bars: Sequence[Dict[str, Any]]) -> List[List[float]]:
    """Row i is known at the close of bar i. It does not use bar i + 1."""
    closes = [float(bar["close"]) for bar in bars]
    rows: List[List[float]] = []
    for index in range(len(bars)):
        if index < MA_PERIOD:
            rows.append([])
            continue
        window = []
        for step in range(RETURN_WINDOW):
            left = index - RETURN_WINDOW + step
            right = left + 1
            window.append(closes[right] / closes[left] - 1.0)
        vol = math.sqrt(sum(value * value for value in window) / len(window))
        average = sum(closes[index - MA_PERIOD + 1:index + 1]) / MA_PERIOD
        high = float(bars[index]["high"])
        low = float(bars[index]["low"])
        span = high - low
        location = 0.5 if span <= 0 else (closes[index] - low) / span
        rows.append([value * 100.0 for value in window] + [vol * 100.0, (closes[index] / average - 1.0) * 10.0, location])
    return rows


def _sigmoid(logit: float) -> float:
    if logit >= 20.0:
        return 1.0
    if logit <= -20.0:
        return 0.0
    return 1.0 / (1.0 + math.exp(-logit))


class Policy:
    def __init__(self, width: int, hidden: int, rng: random.Random) -> None:
        self.width = width
        self.hidden = hidden

        def draw() -> float:
            return (rng.random() * 2.0 - 1.0) * WEIGHT_SCALE

        self.w1 = [[draw() for _ in range(width)] for _ in range(hidden)]
        self.b1 = [0.0 for _ in range(hidden)]
        self.w2 = [draw() for _ in range(hidden)]
        self.b2 = 0.0

    def clone(self) -> "Policy":
        copied = Policy.__new__(Policy)
        copied.width = self.width
        copied.hidden = self.hidden
        copied.w1 = [row[:] for row in self.w1]
        copied.b1 = self.b1[:]
        copied.w2 = self.w2[:]
        copied.b2 = self.b2
        return copied

    def forward(self, features: Sequence[float]) -> Tuple[List[float], float, float]:
        hidden = []
        for row, bias in zip(self.w1, self.b1):
            total = bias + sum(weight * value for weight, value in zip(row, features))
            hidden.append(math.tanh(total))
        logit = self.b2 + sum(weight * value for weight, value in zip(self.w2, hidden))
        return hidden, logit, _sigmoid(logit)

    def action(self, features: Sequence[float], rng: random.Random, sample: bool) -> Tuple[int, List[float], float, float]:
        hidden, logit, probability = self.forward(features)
        if sample:
            side = 1 if rng.random() < probability else -1
        else:
            side = 1 if probability >= 0.5 else -1
        return side, hidden, logit, probability


def bar_return(bars: Sequence[Dict[str, Any]], index: int) -> float:
    previous = float(bars[index - 1]["close"])
    return float(bars[index]["close"]) / previous - 1.0


def run_policy(
    bars: Sequence[Dict[str, Any]],
    rows: Sequence[Sequence[float]],
    indexes: Sequence[int],
    policy: Policy,
    rng: random.Random,
    sample: bool,
    starting_side: int = 0,
) -> Dict[str, Any]:
    equity = 1.0
    peak = 1.0
    drawdown = 0.0
    gross_equity = 1.0
    side = starting_side
    nets: List[float] = []
    grosses: List[float] = []
    flips = 0
    trace: List[Dict[str, Any]] = []
    for index in indexes:
        chosen, hidden, logit, probability = policy.action(rows[index - 1], rng, sample)
        flip = chosen != side
        if flip:
            flips += 1
        cost = (FLIP_COST_BPS / 10_000.0) if flip else 0.0
        gross = chosen * bar_return(bars, index)
        net = gross - cost
        equity = max(0.0, equity * (1.0 + net))
        gross_equity *= 1.0 + gross
        peak = max(peak, equity)
        if peak > 0:
            drawdown = max(drawdown, (peak - equity) / peak)
        nets.append(net)
        grosses.append(gross)
        trace.append({
            "index": index,
            "side": chosen,
            "hidden": hidden,
            "logit": logit,
            "probability": probability,
            "net": net,
        })
        side = chosen
    return summarize(bars, indexes, nets, grosses, equity, gross_equity, drawdown, flips, trace, side)


def summarize(
    bars: Sequence[Dict[str, Any]],
    indexes: Sequence[int],
    nets: Sequence[float],
    grosses: Sequence[float],
    equity: float,
    gross_equity: float,
    drawdown: float,
    flips: int,
    trace: List[Dict[str, Any]],
    ending_side: int,
) -> Dict[str, Any]:
    if indexes:
        span = max(1, int(bars[indexes[-1]]["time"]) - int(bars[indexes[0]]["time"]))
    else:
        span = 1
    return {
        "bars": len(indexes),
        "flips": flips,
        "mean_net_bps": (sum(nets) / len(nets) * 10_000.0) if nets else 0.0,
        "mean_gross_bps": (sum(grosses) / len(grosses) * 10_000.0) if grosses else 0.0,
        "return_pct": (equity - 1.0) * 100.0,
        "gross_return_pct": (gross_equity - 1.0) * 100.0,
        "max_drawdown_pct": drawdown * 100.0,
        "days": span / 86_400.0,
        "ending_side": ending_side,
        "trace": trace,
    }


def _returns_to_go(trace: Sequence[Dict[str, Any]]) -> List[float]:
    goal = 0.0
    values = [0.0] * len(trace)
    for index in range(len(trace) - 1, -1, -1):
        goal = float(trace[index]["net"]) + GAMMA * goal
        values[index] = goal
    return values


def _apply(policy: Policy, gradients: Dict[str, Any], scale: float) -> None:
    for row, grow, bias, gbias in zip(policy.w1, gradients["w1"], policy.b1, gradients["b1"]):
        for index, value in enumerate(grow):
            row[index] += LEARNING_RATE * max(-GRAD_CLIP, min(GRAD_CLIP, value * scale))
        # bias is a float in the list; update through the list slot below
    for index, value in enumerate(gradients["b1"]):
        policy.b1[index] += LEARNING_RATE * max(-GRAD_CLIP, min(GRAD_CLIP, value * scale))
    for index, value in enumerate(gradients["w2"]):
        policy.w2[index] += LEARNING_RATE * max(-GRAD_CLIP, min(GRAD_CLIP, value * scale))
    policy.b2 += LEARNING_RATE * max(-GRAD_CLIP, min(GRAD_CLIP, gradients["b2"] * scale))


def _blank(policy: Policy) -> Dict[str, Any]:
    return {
        "w1": [[0.0 for _ in row] for row in policy.w1],
        "b1": [0.0 for _ in policy.b1],
        "w2": [0.0 for _ in policy.w2],
        "b2": 0.0,
    }


def learn_segment(policy: Policy, trace: Sequence[Dict[str, Any]], rows: Sequence[Sequence[float]]) -> None:
    if not trace:
        return
    goals = _returns_to_go(trace)
    baseline = sum(goals) / len(goals)
    gradients = _blank(policy)
    for step, goal in zip(trace, goals):
        advantage = goal - baseline
        probability = float(step["probability"])
        logit = float(step["logit"])
        direction = 1.0 if step["side"] == 1 else 0.0
        # d log π(a) / d logit is (1-p) for a long and -p for a short.
        signal = (direction - probability) * advantage + ENTROPY_COEF * (-logit * probability * (1.0 - probability))
        hidden = step["hidden"]
        for index, activation in enumerate(hidden):
            gradients["w2"][index] += signal * activation
        gradients["b2"] += signal
        for hidden_index, activation in enumerate(hidden):
            back = signal * policy.w2[hidden_index] * (1.0 - activation * activation)
            gradients["b1"][hidden_index] += back
            feature_row = rows[int(step["index"]) - 1]
            for feature_index, feature in enumerate(feature_row):
                gradients["w1"][hidden_index][feature_index] += back * feature
    _apply(policy, gradients, 1.0 / len(trace))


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


def train(bars: Sequence[Dict[str, Any]], rows: Sequence[Sequence[float]], groups: Dict[str, List[int]]) -> Dict[str, Any]:
    rng = random.Random(SEED)
    width = len(rows[groups["train"][0] - 1])
    policy = Policy(width, HIDDEN, rng)
    best = policy.clone()
    best_validation = -10**9
    history = []
    train_indexes = groups["train"]
    for epoch in range(1, EPOCHS + 1):
        for start in range(0, len(train_indexes), SEGMENT):
            chunk = train_indexes[start:start + SEGMENT]
            # Each training chunk starts flat, so the first bar of a chunk pays the
            # entry cost. The reported evaluation path is one continuous position.
            rollout = run_policy(bars, rows, chunk, policy, rng, sample=True, starting_side=0)
            learn_segment(policy, rollout["trace"], rows)
        validation = run_policy(bars, rows, groups["validation"], policy, rng, sample=False)
        history.append({"epoch": epoch, "validation_return_pct": validation["return_pct"], "validation_mean_net_bps": validation["mean_net_bps"]})
        if validation["return_pct"] > best_validation:
            best_validation = validation["return_pct"]
            best = policy.clone()
    return {"policy": best, "history": history, "chosen_validation_return_pct": best_validation}


def public_summary(summary: Dict[str, Any]) -> Dict[str, Any]:
    return {key: summary[key] for key in (
        "bars", "flips", "mean_net_bps", "mean_gross_bps", "return_pct", "gross_return_pct", "max_drawdown_pct", "days",
    )}


def benchmark(bars: Sequence[Dict[str, Any]], indexes: Sequence[int], side: int) -> Dict[str, Any]:
    class Fixed(Policy):
        def action(self, features: Sequence[float], rng: random.Random, sample: bool):  # type: ignore[override]
            return side, [], 0.0, 1.0 if side == 1 else 0.0

    result = run_policy(bars, [[] for _ in bars], indexes, Fixed(1, 1, random.Random(0)), random.Random(0), sample=False)
    return public_summary(result)


def evaluate(path: Path) -> Dict[str, Any]:
    bars = build_bars(path)
    rows = features_for(bars)
    groups = split_indexes(bars)
    if not groups["train"] or not groups["validation"] or not groups["holdout"]:
        raise RuntimeError("The 4h tape does not cover train, validation, and holdout")
    trained = train(bars, rows, groups)
    policy = trained["policy"]
    development_indexes = groups["train"] + groups["validation"]
    development = run_policy(bars, rows, development_indexes, policy, random.Random(0), sample=False)
    holdout = run_policy(
        bars, rows, groups["holdout"], policy, random.Random(0), sample=False,
        starting_side=int(development["ending_side"]),
    )
    validation = run_policy(bars, rows, groups["validation"], policy, random.Random(0), sample=False)
    return {
        "status": "RESEARCH_ONLY",
        "symbol": "ETHUSDT",
        "interval": "4h",
        "venue": "Binance Futures public candles, resampled to completed 4h bars",
        "seed": SEED,
        "epochs": EPOCHS,
        "flip_cost_bps": FLIP_COST_BPS,
        "holdout_start": HOLDOUT_START,
        "rule": "Long or short on every completed 4h candle. Checkpoint chosen by validation return before 2026-06-01. Holdout scored once.",
        "counts": {name: len(indexes) for name, indexes in groups.items()},
        "chosen_validation_return_pct": trained["chosen_validation_return_pct"],
        "history": trained["history"],
        "development": public_summary(development),
        "validation": public_summary(validation),
        "holdout": public_summary(holdout),
        "benchmarks": {
            "development_long": benchmark(bars, development_indexes, 1),
            "holdout_long": benchmark(bars, groups["holdout"], 1),
            "development_short": benchmark(bars, development_indexes, -1),
            "holdout_short": benchmark(bars, groups["holdout"], -1),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Train the pre-specified ETH 4h long/short policy")
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    result = evaluate(Path(args.input))
    Path(args.output).write_text(json.dumps(result, indent=2), encoding="utf-8")
    holdout = result["holdout"]
    development = result["development"]
    print(
        f"dev_return={development['return_pct']:.2f} dev_mean={development['mean_net_bps']:.2f} "
        f"hold_return={holdout['return_pct']:.2f} hold_mean={holdout['mean_net_bps']:.2f} "
        f"hold_long={result['benchmarks']['holdout_long']['return_pct']:.2f}"
    )


if __name__ == "__main__":
    main()
