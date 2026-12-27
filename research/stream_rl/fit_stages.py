"""Fit separate event and conditional sign heads, sharing the original input transform."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit

from .fit_horizons import TRAIN, VALID, TEST, PENALTIES, Payoffs, load, samples
from .horizon_trial import load_bundle
from .large_moves import NEITHER, UP, logistic, pretrained_bundle
from .multiscale import HORIZONS, inputs
from .pretrain import metrics
from .sequence import NETWORKS
from .stages import STAGES, MODELS, predict, separate


def binary(x, y, penalty):
    if not 0 < y.sum() < len(y):
        raise ValueError("both classes required for binary training")
    initial = np.zeros(x.shape[1])
    initial[0] = np.log(y.mean() / (1 - y.mean()))

    def objective(w):
        z = x @ w
        loss = (np.logaddexp(0, z) - y * z).mean() + penalty * 0.5 * (w[1:] @ w[1:])
        gradient = (expit(z) - y) @ x / len(y)
        gradient[1:] += penalty * w[1:]
        return loss, gradient

    solved = minimize(
        objective, initial, jac=True, method="L-BFGS-B", options=dict(maxiter=300, gtol=1e-6)
    )
    if not solved.success:
        raise ValueError(solved.message)
    return solved.x


def matrix(rows, k, params):
    return np.array([inputs(features[k], params) for _, features, _, _, _ in rows])


def target(x, rows, stage):
    y = np.array([r[2] for r in rows])
    if stage == "move":
        return x, (y != NEITHER).astype(float)
    valid = y != NEITHER
    return x[valid], (y[valid] == UP).astype(float)


def fit(training, validation, base):
    stats, selection = {}, {}
    for h in HORIZONS:
        train = samples(training, h, False)
        valid = samples(validation, h, True)
        label = str(h)
        expected = base["stats"][label]
        assert np.bincount([r[2] for r in train], minlength=3).tolist() == expected["trained"]
        stats[label] = {}
        selection[label] = {}
        for k in NETWORKS:
            params = expected["models"][k]
            train_x, valid_x = matrix(train, k, params), matrix(valid, k, params)
            stats[label][k] = {}
            selection[label][k] = {}
            for stage in STAGES:
                x, y = target(train_x, train, stage)
                vx, vy = target(valid_x, valid, stage)
                if not len(vy):
                    raise ValueError("empty validation stage")
                candidates = {}
                for penalty in PENALTIES:
                    w = binary(x, y, penalty)
                    error = float(np.square(expit(vx @ w) - vy).mean())
                    candidates[penalty] = (error, w.tolist())
                best = min(candidates, key=lambda v: candidates[v][0])
                stats[label][k][stage] = candidates[best][1]
                selection[label][k][stage] = dict(
                    train=len(y),
                    valid=len(vy),
                    selected=best,
                    brier={str(p): v[0] for p, v in candidates.items()},
                )
        print(
            h,
            len(train),
            sum(r[2] != NEITHER for r in train),
            "move and direction training examples",
            flush=True,
        )
    return stats, selection


def evaluate(rows, params, stages):
    records = []
    for _, features, y, net, gap in rows:
        calls = {}
        for k in NETWORKS:
            joint = params["models"][k]
            x = inputs(features[k], joint)
            calls[k] = logistic(joint["weights"], x)
            calls["split_" + k] = predict(stages[k], x)
        records.append((y, net, calls))
    result = metrics(records, Payoffs(params))
    result["interrupted"] = sum(int(r[-1]) for r in rows)
    for model in MODELS:
        pairs = [(*separate(p[model]), y) for y, _, p in records]
        signs = [(up, y == UP) for _, up, y in pairs if y != NEITHER]
        result["scores"][model].update(
            move_brier=sum((prob - (y != NEITHER)) ** 2 for prob, _, y in pairs) / len(pairs),
            direction_brier=sum((up - y) ** 2 for up, y in signs) / len(signs) if signs else None,
            direction_correct=sum(0.5 if up == 0.5 else int((up > 0.5) == y) for up, y in signs),
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    base = load_bundle(pretrained_bundle())
    if (list(TRAIN), list(VALID), list(TEST)) != (base["train"], base["validation"], base["test"]):
        raise ValueError("incompatible partitions")
    manifest = {}

    def read(days):
        return load(args.cache, days, base["base"], manifest)

    stats, selection = fit(read(TRAIN), read(VALID), base)
    lock = dict(version=1, base=base["id"], stats=stats)
    raw = json.dumps(lock, sort_keys=True, allow_nan=False).encode()
    args.output.mkdir(exist_ok=True, parents=True)
    path = args.output / "stage-lock.json"
    path.write_bytes(raw)
    package = json.loads(path.read_bytes())
    package["id"] = hashlib.sha256(raw).hexdigest()
    print("Locked", package["id"], flush=True)
    test = read(TEST)
    report = dict(
        id=package["id"],
        base=base["id"],
        selection=selection,
        continuous={},
        daily={day: {} for day in TEST},
    )
    package["heldout"] = {}
    for h in HORIZONS:
        label = str(h)
        rows = samples(test, h, True)
        params = base["stats"][label]
        models = package["stats"][label]
        all_scores = evaluate(rows, params, models)
        reference = base["heldout"][label]
        assert all_scores["checks"] == reference["checks"]
        for k in NETWORKS:
            assert reference["scores"][k].items() <= all_scores["scores"][k].items()
        package["heldout"][label] = all_scores
        report["continuous"][label] = evaluate([r for r in rows if not r[-1]], params, models)
        for day in TEST:
            report["daily"][day][label] = evaluate([r for r in rows if r[0] == day], params, models)
        print(
            h,
            all_scores["checks"],
            [
                (k, round(s["move_auc"], 4), round(s["direction_auc"], 4), s["buys"])
                for k, s in all_scores["scores"].items()
            ],
            flush=True,
        )
    assert package["stats"] == stats
    for filename, data in [("stage_models", package), ("stage_evaluation", report)]:
        (args.output / (filename + ".json")).write_text(
            json.dumps(data, sort_keys=True, indent=2, allow_nan=False) + "\n"
        )


if __name__ == "__main__":
    main()
