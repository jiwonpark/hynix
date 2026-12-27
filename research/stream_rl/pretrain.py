"""Fit and lock checkpoints before scoring the later dates. Offline only."""
from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path

import numpy as np

from .history import DATES, TRAIN, VALID, TEST, STRIDE
from .large_moves import Classifier, DURATIONS, Market, NEITHER, brier
from .paper import FEE_BP, SIZE, LATENCY_MS
from .sequence import NETWORKS, Window, library


def records(root, dates, disjoint, manifest):
    for day in dates:
        with np.load(root / (day + ".npz"), allow_pickle=False) as archive:
            meta = json.loads(str(archive["metadata"]))
            if meta["date"] != day or meta["stride_s"] != STRIDE:
                raise ValueError("incorrect sample day or stride")
            manifest[day] = meta
            x = archive["features"]
            index = {int(t): j for j, t in enumerate(archive["stamps"])}
            until = [0]*len(DURATIONS)
            for start, end, i, y, net in archive["samples"]:
                i = int(i)
                if disjoint and start < until[i]:
                    continue
                until[i] = end
                yield day, x[index[int(start)]], i, int(y), float(net)


def tensor(row):
    return Window.from_buffer_copy(row.astype(np.float64))


def auc(pairs):
    # Half credit for ties, including a constant event-frequency forecast.
    if not pairs:
        return None
    order = sorted(pairs)
    total = below = 0
    left = 0
    while left < len(order):
        right = left+1
        while right < len(order) and order[right][0] == order[left][0]:
            right += 1
        pos = sum(y for _, y in order[left:right])
        neg = right-left-pos
        total += pos*(below + .5*neg)
        below += neg
        left = right
    return total/(below*(len(order)-below)) if 0 < below < len(order) else None


def metrics(rows, market):
    counts = [0, 0, 0]
    for y, _, _ in rows:
        counts[y] += 1
    scores = {}
    for name in rows[0][2] if rows else ():
        loss = calls = hits = buys = wins = 0
        returns = 0.
        moves, directions = [], []
        for y, net, forecasts in rows:
            p = forecasts[name]
            loss += brier(p, y)
            vote = max(range(3), key=p.__getitem__)
            calls += vote != NEITHER
            hits += vote != NEITHER and vote == y
            if market.value(p) > 0:
                buys += 1
                wins += y == 0
                returns += net
            moves.append((1-p[NEITHER], y != NEITHER))
            if y != NEITHER:
                directions.append((p[0]/(p[0]+p[1]), y == 0))
        scores[name] = dict(brier=loss/len(rows), calls=calls, hits=hits, buys=buys,
                            wins=wins, sum_net_bp=returns, move_auc=auc(moves),
                            direction_auc=auc(directions))
    return dict(tests=len(rows), checks=counts, scores=scores)


def evaluate(data, nets, markets):
    # No training, online price updates, or use of a future test base rate.
    rows = {str(m.seconds): [] for m in markets}
    by_day = {}
    for date, row, i, y, net in data:
        x = tensor(row)
        h = str(DURATIONS[i])
        predictions = {name: model.predict(x)[i] for name, model in nets.items()}
        predictions["frequency"] = markets[i].freq
        point = (y, net, predictions)
        rows[h].append(point)
        by_day.setdefault(date, {str(m.seconds): [] for m in markets})[h].append(point)

    def summary(group):
        return {str(m.seconds): metrics(group[str(m.seconds)], m) for m in markets}
    return summary(rows), {k: summary(day) for k, day in by_day.items()}


def fit(lib, root, manifest):
    training = list(records(root, TRAIN, False, manifest))
    validation = list(records(root, VALID, True, manifest))
    markets = [Market(i) for i in range(len(DURATIONS))]
    for _, _, i, y, net in training:
        d = markets[i].data
        d["trained"][y] += 1
        d["totals"][y] += net
    for m in markets:
        m.refresh()
    stats = {str(m.seconds): {k: m.data[k] for k in ("trained", "totals")} for m in markets}
    print("Training counts and returns", stats, flush=True)
    nets = {k: Classifier(lib, k) for k in NETWORKS}
    rng = random.Random(701)
    selected, best, weights, validation_log = {}, {}, {}, []
    # Shuffle only within the training partition. Average checkpoints through
    # the second half of each pass to reduce sensitivity to the last few labels.
    for epoch in range(1, 4):
        rng.shuffle(training)
        sums = {k: np.zeros(net.size) for k, net in nets.items()}
        snapshots = 0
        for j, (_, row, i, y, _) in enumerate(training):
            x = tensor(row)
            for net in nets.values():
                net.train(x, i, y)
            if j >= len(training)//2 and j % 256 == 0:
                for k, net in nets.items():
                    sums[k] += np.asarray(net.weights)
                snapshots += 1
        candidates = {k: Classifier(lib, k) for k in NETWORKS}
        for k, net in candidates.items():
            net.weights[:] = sums[k]/snapshots
        scores, _ = evaluate(validation, candidates, markets)
        validation_log.append(scores)
        for k, model in candidates.items():
            loss = sum(s["scores"][k]["brier"] for s in scores.values())/len(scores)
            if k not in best or loss < best[k]:
                best[k], selected[k], weights[k] = loss, epoch, model.checkpoint()
        print("Validation", epoch, "best Brier", best, "selected", selected, flush=True)
    return dict(version=1, source="Tardis Binance Spot ETHUSDT", size=SIZE, fee_bp=FEE_BP,
                latency_ms=LATENCY_MS, stride_s=STRIDE, train=TRAIN, validation=VALID, test=TEST,
                stats=stats, selected=selected, weights=weights), validation_log, markets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("library", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    lib = library(args.library.resolve())
    if tuple(sorted(set(DATES))) != DATES or DATES != TRAIN + VALID + TEST:
        raise ValueError("overlapping or nonchronological partitions")
    manifest = {}
    frozen, log, markets = fit(lib, args.root, manifest)
    payload = json.dumps(frozen, sort_keys=True, allow_nan=False).encode()
    locked = args.output / "lock.json"
    locked.write_bytes(payload)
    artifact = json.loads(locked.read_bytes())
    artifact["id"] = hashlib.sha256(payload).hexdigest()
    print("Locked before final test", artifact["id"], flush=True)
    models = {k: Classifier(lib, k, artifact["weights"][k]) for k in NETWORKS}
    models.update({"cold_"+k: Classifier(lib, k) for k in NETWORKS})
    overall, daily = evaluate(records(args.root, TEST, True, manifest), models, markets)
    for k in NETWORKS:
        if models[k].checkpoint() != artifact["weights"][k]:
            raise ValueError("test mutated the checkpoint")
    artifact["heldout"] = overall
    report = {k: v for k, v in artifact.items() if k != "weights"}
    report.update(manifest=manifest, validation_scores=log, daily=daily)
    for name, body in (("pretrained", artifact), ("evaluation", report)):
        (args.output / (name + ".json")).write_text(
            json.dumps(body, sort_keys=True, allow_nan=False, indent=2) + "\n")
    print("Held out", overall, flush=True)


if __name__ == "__main__":
    main()
