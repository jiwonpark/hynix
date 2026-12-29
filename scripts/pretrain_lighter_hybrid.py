"""Train on a chronological prefix and evaluate once on later Lighter books.

Run python -m scripts.pretrain_lighter_hybrid TAPE.jsonl.gz SEED.json
from the repository root. No network, credentials or wallet access.
"""
import argparse
import gzip
import hashlib
import json
import time
from pathlib import Path

import numpy as np

from backend import lighter_hybrid as net


def load_tape(path):
    times, mids, frames = [], [], []
    depth, prints = {}, 0
    opener = gzip.open if path.suffix == ".gz" else open
    digest = hashlib.sha256()
    with opener(path, "rb") as source:
        for line in source:
            row = json.loads(line)
            digest.update(line)
            now = int(row["timestamp_ms"])
            if times and now <= times[-1]:
                raise ValueError("Input books must have increasing timestamps")
            frames.append(net.encode(row, (times[-1], mids[-1]) if times else None))
            times.append(now)
            mids.append(row["mid"])
            n = min(len(row["bids"]), len(row["asks"]))
            depth[str(n)] = depth.get(str(n), 0) + 1
            prints += min(net.PRINTS, sum(p["timestamp_ms"] <= now for p in row["trades"]))
    return (np.array(times), np.array(mids), np.stack(frames),
            dict(sha256=digest.hexdigest(), books=len(times), levels=depth, print_slots=prints))


def dataset(times, mids, boundary):
    gaps = np.cumsum(np.r_[False, np.diff(times) > net.MAX_GAP])
    rv = np.cumsum(np.r_[0., np.square(10000 * np.diff(mids) / mids[:-1])])
    idx = np.arange(net.WINDOW-1, len(times))
    idx = idx[gaps[idx] == gaps[idx-net.WINDOW+1]]
    targets = np.zeros((len(idx), len(net.HORIZONS), 2), "f")
    masks = np.zeros(targets.shape[:2], "f")
    for j, ms in enumerate(net.HORIZONS):
        due = times[idx] + ms
        end = np.searchsorted(times, due).clip(max=len(times)-1)
        ok = ((times[end] >= due) & (times[end] <= due + net.MAX_GAP)
              & (gaps[end] == gaps[idx]))
        # Neither the earliest input nor the last label quote can cross the split.
        ok &= (times[end] < boundary) | (times[idx-net.WINDOW+1] >= boundary)
        masks[:, j] = ok
        targets[:, j, 0] = (mids[end] / mids[idx] - 1.) * 10000.
        targets[:, j, 1] = np.sqrt(rv[end] - rv[idx])
    usable = masks.sum(axis=1) > 0
    return idx[usable], targets[usable], masks[usable]


def evaluate(raw, targets, masks):
    prob, sizes = net.outputs(raw)
    result = {}
    for j, ms in enumerate(net.HORIZONS):
        keep = masks[:, j].astype(bool)
        p = prob[keep, j]
        truth = targets[keep, j]
        delta = truth[:, 0]
        labels = (delta > net.FLAT_BPS).astype(int) + (delta >= -net.FLAT_BPS)
        calls = np.argmax(p, axis=1)
        up = p[:, 2] > p[:, 0]
        down = labels == 0
        rise = labels == 2
        moves = rise | down
        if not rise.any() or not down.any():
            raise ValueError("Insufficient directional holdout labels")
        result[str(ms)] = dict(
            samples=len(p), nonflat=int(moves.sum()), accuracy=float((calls == labels).mean()),
            brier=float(np.square(p - np.eye(3)[labels]).sum(axis=1).mean()),
            direction=float((up[moves] == rise[moves]).mean()),
            balanced=float(.5 * (up[rise].mean() + (~up[down]).mean())),
            always_down=float(down[moves].mean()), up_recall=float(up[rise].mean()),
            down_recall=float((~up[down]).mean()),
            mae_bps=np.abs(sizes[keep, j] - np.abs(truth)).mean(axis=0).tolist())
    return result


def train(path, output, epochs=2, batch=128, seed=29):
    start = time.monotonic()
    times, mids, frames, info = load_tape(path)
    boundary = int(times[int(.8 * len(times))])
    idx, targets, valid = dataset(times, mids, boundary)
    train_idx, test_idx = np.where(times[idx] < boundary)[0], np.where(times[idx] >= boundary)[0]
    info.update(start_ms=int(times[0]), split_ms=boundary, end_ms=int(times[-1]),
                train_windows=len(train_idx), test_windows=len(test_idx),
                train_labels=valid[train_idx].sum(axis=0).astype(int).tolist(),
                epochs=epochs, seed=seed, batch=batch, horizons_ms=list(net.HORIZONS))
    print(info, flush=True)
    params = net.initialize(seed)
    rng = np.random.default_rng(seed)
    first = {k: np.zeros_like(v) for k, v in params.items()}
    second = {k: np.zeros_like(v) for k, v in params.items()}
    windows = np.lib.stride_tricks.sliding_window_view(frames, net.WINDOW, axis=0).swapaxes(1, 2)
    offsets = idx - net.WINDOW+1
    step = 0
    for epoch in range(epochs):
        rng.shuffle(train_idx)
        losses = []
        for start_i in range(0, len(train_idx), batch):
            i = train_idx[start_i:start_i+batch]
            loss, grad = net.gradients(params, windows[offsets[i]], targets[i], valid[i])
            step += 1
            losses.append(loss)
            for k, g in grad.items():
                first[k] = .9 * first[k] + .1 * g
                second[k] = .999 * second[k] + .001 * g*g
                params[k] -= .002 * first[k] / (1-.9**step) / (np.sqrt(second[k]/(1-.999**step)) + 1e-8)
        print("Epoch", epoch+1, "loss", np.mean(losses), "seconds", time.monotonic()-start, flush=True)
    predictions = np.concatenate([
        net.forward(params, windows[offsets[test_idx[i:i+batch]]])[0]
        for i in range(0, len(test_idx), batch)])
    info["holdout"] = evaluate(predictions, targets[test_idx], valid[test_idx])
    info["parameters"] = sum(v.size for v in params.values())
    print(json.dumps(info, indent=2), flush=True)
    checkpoint = {"version": net.VERSION, "weights": net.serialize(params), "pretrain": info}
    with output.open("x") as stream:
        json.dump(checkpoint, stream, separators=(",", ":"), allow_nan=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tape", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    train(args.tape, args.output)
