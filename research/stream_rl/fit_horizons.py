"""Train five readouts per frozen encoder. Select on September, lock, then test."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter
from pathlib import Path

import numpy as np
from scipy.optimize import minimize

from .history import SECOND, STRIDE
from .large_moves import conditional_means, logistic, pretrained_bundle, result
from .multiscale import HORIZONS, LOOKBACKS, inputs
from .paper import FEE_BP, LATENCY_MS, SIZE
from .prepare_horizons import ALL, TEST, TRAIN, VALID
from .pretrain import metrics
from .sequence import NETWORKS

PENALTIES = (0.001, 0.01, 0.1)


def load(root, days, encoder, manifest):
    data = []
    for day in days:
        with np.load(root / (day + ".npz"), allow_pickle=False) as f:
            meta = json.loads(str(f["metadata"]))
            if meta["date"] != day or meta["base"] != encoder or meta["stride_s"] != STRIDE:
                raise ValueError("cache mismatch")
            manifest[day] = meta
            data.append((day, f["quotes"], {k: f[k] for k in NETWORKS}))
    return data


def samples(days, seconds, disjoint):
    # A fixed endpoint target needs valid executable quotes at both ends.
    # Count interior interruptions separately. Never infer prices inside a gap.
    rows = []
    for date, quotes, channels in days:
        index = {int(t): j for j, t in enumerate(quotes[:, 0])}
        until = 0
        for j, (t, generation, _, buy, sell) in enumerate(quotes):
            end = index.get(int(t) + seconds * SECOND)
            if end is None or (disjoint and t < until):
                continue
            _, last, until, ask, bid = quotes[end]
            outcome, net = result(buy, sell, ask, bid)
            rows.append((date, {k: x[j] for k, x in channels.items()}, outcome, net, last != generation))
    return rows


def fit(x, labels, penalty):
    # Penalized 3-class softmax. Neutral logit is fixed at zero as in live inference.
    n, width = x.shape
    initial = np.zeros((2, width))
    initial[:, 0] = np.log(labels[:, :2].sum(axis=0) / labels[:, 2].sum())

    def objective(flat):
        w = flat.reshape((2, width))
        logits = np.zeros((n, 3))
        logits[:, :2] = np.einsum("ij,kj->ik", x, w)
        logits -= logits.max(axis=1, keepdims=True)
        p = np.exp(logits)
        denom = p.sum(axis=1, keepdims=True)
        loss = (np.log(denom).sum() - np.sum(logits * labels)) / n
        gradient = np.einsum("ij,ik->jk", (p / denom - labels)[:, :2], x) / n
        gradient[:, 1:] += penalty * w[:, 1:]
        return loss + 0.5 * penalty * np.sum(w[:, 1:] ** 2), gradient.ravel()

    solved = minimize(
        objective, initial.ravel(), jac=True, method="L-BFGS-B", options=dict(maxiter=300, gtol=1e-6)
    )
    if not solved.success:
        raise ValueError(solved.message)
    return solved.x.reshape((2, width)).tolist()


class Payoffs:
    def __init__(self, stats):
        self.means = conditional_means(stats)

    def value(self, p):
        return sum(v * q for v, q in zip(self.means, p))


def score(rows, params):
    calls = []
    for _, features, y, net, _ in rows:
        probs = {
            k: logistic(model["weights"], inputs(features[k], model))
            for k, model in params["models"].items()
        }
        calls.append((y, net, dict(probs, frequency=params["frequency"])))
    return dict(metrics(calls, Payoffs(params)), interrupted=sum(int(r[-1]) for r in rows))


def train(training, validation):
    stats, history = {}, {}
    for h in HORIZONS:
        rows = samples(training, h, False)
        val = samples(validation, h, True)
        counts = Counter(r[2] for r in rows)
        totals = [math.fsum(r[3] for r in rows if r[2] == y) for y in range(3)]
        targets = np.eye(3)[[r[2] for r in rows]]
        params = dict(
            trained=[counts[y] for y in range(3)],
            totals=totals,
            models={},
            frequency=[counts[y] / len(rows) for y in range(3)],
            interrupted=sum(int(r[-1]) for r in rows),
        )
        history[str(h)] = {}
        for k in NETWORKS:
            x = np.stack([r[1][k] for r in rows])
            mean, scale = x.mean(axis=0), x.std(axis=0).clip(0.01)
            z = np.column_stack((np.ones(len(x)), ((x - mean) / scale).clip(-6, 6)))
            candidates = []
            for penalty in PENALTIES:
                head = dict(
                    mean=mean.tolist(),
                    scale=scale.tolist(),
                    penalty=penalty,
                    weights=fit(z, targets, penalty),
                )
                report = score(val, dict(params, models={k: head}))
                candidates.append((report["scores"][k]["brier"], head, report))
            params["models"][k] = min(candidates, key=lambda c: c[0])[1]
            history[str(h)][k] = {str(c[1]["penalty"]): c[2] for c in candidates}
        stats[str(h)] = params
        print(
            h,
            params["trained"],
            len(val),
            "validation checks",
            {k: p["penalty"] for k, p in params["models"].items()},
            flush=True,
        )
    return stats, history


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if tuple(sorted(set(ALL))) != ALL or not TRAIN or not VALID or not TEST:
        raise ValueError("partitions must be chronological and disjoint")
    base = pretrained_bundle()["id"]
    manifest = {}
    stats, val = train(load(args.cache, TRAIN, base, manifest), load(args.cache, VALID, base, manifest))
    lock = dict(
        version=1,
        base=base,
        train=TRAIN,
        validation=VALID,
        test=TEST,
        stats=stats,
        size=SIZE,
        fee_bp=FEE_BP,
        latency_ms=LATENCY_MS,
        stride_s=STRIDE,
        lookbacks=LOOKBACKS,
    )
    args.output.mkdir(exist_ok=True, parents=True)
    payload = json.dumps(lock, sort_keys=True, allow_nan=False).encode()
    path = args.output / "five-lock.json"
    path.write_bytes(payload)
    frozen = json.loads(path.read_bytes())
    frozen["id"] = hashlib.sha256(payload).hexdigest()
    print("Locked", frozen["id"], flush=True)
    test = load(args.cache, TEST, base, manifest)
    daily = {date: {} for date in TEST}
    heldout, continuous = {}, {}
    for h in HORIZONS:
        rows = samples(test, h, True)
        trained = frozen["stats"][str(h)]
        heldout[str(h)] = score(rows, trained)
        continuous[str(h)] = score([r for r in rows if not r[-1]], trained)
        for date, summary in daily.items():
            summary[str(h)] = score([r for r in rows if r[0] == date], trained)
        print(
            h,
            len(rows),
            "tests",
            [
                (k, round(r["brier"], 5), r["calls"], r["buys"])
                for k, r in heldout[str(h)]["scores"].items()
            ],
            flush=True,
        )
    if frozen["stats"] != stats:
        raise ValueError("test changed model parameters")
    frozen["heldout"] = heldout
    report = {k: v for k, v in frozen.items() if k != "stats"}
    report.update(manifest=manifest, daily=daily, validation_trials=val, continuous=continuous)
    for name, obj in (("five_models", frozen), ("five_evaluation", report)):
        (args.output / (name + ".json")).write_text(
            json.dumps(obj, sort_keys=True, allow_nan=False, indent=2) + "\n"
        )


if __name__ == "__main__":
    main()
