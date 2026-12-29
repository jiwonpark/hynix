"""Small CPU-only CNN / trade GRU / causal TCN shared by offline and online training.

The GRU resets per book and reads its trailing tape chronologically. The TCN
combines those encodings across books. No features use a fitted normalizer.
"""
from __future__ import annotations

import math
from typing import Mapping

import numpy as np

from .lighter_paper_comparison import FLAT_BPS

VERSION = 1
DEPTH, PRINTS, WINDOW = 10, 8, 8
HORIZONS = (5000, 15000, 30000, 60000)
MAX_GAP = 5000
CHANNELS, UNITS, WIDTH = 6, 8, 16
FRAME = 4 * DEPTH + 4 * PRINTS + 2
HEADS = 4  # move, conditional up, log absolute move, log realized volatility


def encode(row, previous=None):
    """Preserve individual price, size, direction and timing, with zero padding."""
    mid, now = row["mid"], row["timestamp_ms"]
    price = lambda p: max(-5., min(5., (p / mid - 1.) * 5000.))
    size = lambda q: math.log1p(max(0., q) * 1000.) / 5.
    frame = np.zeros(FRAME, dtype=np.float32)
    for offset, side in ((0, "bids"), (2, "asks")):
        for i, (p, q) in enumerate(row[side][:DEPTH]):
            frame[i * 4 + offset] = price(p)
            frame[i * 4 + offset + 1] = size(q)
    prints = sorted((p for p in row["trades"] if p["timestamp_ms"] <= now),
                    key=lambda p: p["timestamp_ms"])[-PRINTS:]
    for i, p in enumerate(prints, start=PRINTS - len(prints)):
        j = 4 * (DEPTH + i)
        frame[j:j+4] = [price(p["price"]), size(p["size"]),
                        1. if p["aggressor_side"].lower() == "buy" else -1.,
                        math.log1p(now - p["timestamp_ms"]) / 8.]
    if previous and 0 < now - previous[0] <= MAX_GAP:
        frame[-2:] = [-price(previous[1]), (now - previous[0]) / 1000.]
    if not np.isfinite(frame).all():
        raise ValueError("non-finite order flow")
    return frame


def initialize(seed=29):
    rng = np.random.default_rng(seed)
    params = {}

    def layer(name, n, m, bias=True):
        params[name] = rng.normal(0, 1 / math.sqrt(n), (n, m)).astype("f")
        if bias:
            params[name + "_b"] = np.zeros(m, "f")

    layer("cnn", 8, CHANNELS)
    layer("gru", 4, UNITS * 3, False)
    layer("gru_rec", UNITS, UNITS * 3, False)
    dim = 2 * CHANNELS + UNITS + 2
    for d in (1, 2, 4):
        layer(f"tcn{d}", dim * 2, WIDTH)
        dim = WIDTH
    layer("out", WIDTH, len(HORIZONS) * HEADS)
    return params


def sigmoid(x):
    return 1 / (1 + np.exp(-np.clip(x, -40., 40.)))


def forward(params, frames):
    """Compute only the last timestep of the causal kernel-2 dilation stack."""
    batch = len(frames)
    x = frames.reshape(batch * WINDOW, FRAME)
    levels = x[:, :4*DEPTH].reshape(len(x), DEPTH, 4)
    # Shared convolution across neighboring price levels. Mask missing pairs
    # before pooling the first four and remaining five receptive fields.
    pairs = np.concatenate((levels[:, :-1], levels[:, 1:]), axis=2)
    mask = (levels[:, 1:, 1:2] + levels[:, 1:, 3:4] > 0).astype("f")
    conv = np.tanh(pairs.reshape(-1, 8) @ params["cnn"] + params["cnn_b"])
    conv = conv.reshape(len(x), DEPTH-1, CHANNELS)
    pooled = [(conv[:, s] * mask[:, s]).mean(axis=1) for s in (slice(4), slice(4, None))]
    prints = x[:, 4*DEPTH:-2].reshape(len(x), PRINTS, 4)
    projected = (prints.reshape(-1, 4) @ params["gru"]).reshape(len(x), PRINTS, -1)
    h = np.zeros((len(x), UNITS), "f")
    steps = []
    for i in range(PRINTS):
        u = h @ params["gru_rec"]
        a = projected[:, i]
        z, r = np.split(sigmoid(a[:, :2*UNITS] + u[:, :2*UNITS]), 2, axis=1)
        n = np.tanh(a[:, 2*UNITS:] + r * u[:, 2*UNITS:])
        steps.append((h, z, r, n, u[:, 2*UNITS:]))
        # No biases in the GRU. A zero prefix leaves the initial state zero.
        h = (1-z) * h + z * n
    y = np.concatenate((*pooled, h, x[:, -2:]), axis=1)
    layers = []
    for d in (1, 2, 4):
        name = f"tcn{d}"
        # Only t, t-2d, ... are read by the subsequent dilation.
        inputs = y.reshape(len(y)//2, -1)
        y = np.tanh(inputs @ params[name] + params[name+"_b"])
        layers.append((name, inputs, y))
    raw = (y @ params["out"] + params["out_b"]).reshape(batch, len(HORIZONS), HEADS)
    return raw, (pairs, mask, conv, prints, steps, layers)


def outputs(raw):
    move, up = np.moveaxis(sigmoid(raw[..., :2]), -1, 0)
    prob = np.stack((move*(1-up), 1-move, move*up), axis=-1)
    return prob, np.expm1(np.clip(raw[..., 2:], 0., 10.))


def loss_gradient(raw, targets, valid):
    """Masked cross entropy and Huber losses. Each target is (signed bps, RV)."""
    delta = targets[..., 0]
    moves = (np.abs(delta) > FLAT_BPS).astype("f")
    classes = np.stack((moves, (delta > 0).astype("f")), axis=-1)
    logits = raw[..., :2]
    mask = np.stack((valid, valid*moves), axis=-1)
    err = raw[..., 2:] - np.log1p(np.abs(targets))
    clipped = np.clip(err, -1., 1.)
    scale = max(float(valid.sum()), 1.)
    huber = clipped * (err - 0.5 * clipped)
    loss = (((np.logaddexp(0., logits) - logits * classes) * mask).sum()
            + .2 * (huber * valid[..., None]).sum()) / scale
    grad = np.concatenate(((sigmoid(logits) - classes) * mask,
                           .2 * clipped * valid[..., None]), axis=-1)
    return loss, grad / scale


def gradients(params, frames, targets, valid):
    raw, (pairs, mask, conv, prints, steps, layers) = forward(params, frames)
    loss, dy = loss_gradient(raw, targets, valid)
    dy = dy.reshape(len(raw), -1)
    grad = {"out": layers[-1][2].T @ dy, "out_b": dy.sum(axis=0)}
    dy = dy @ params["out"].T
    for name, inputs, y in reversed(layers):
        local = dy * (1-y*y)
        grad[name] = inputs.T @ local
        grad[name+"_b"] = local.sum(axis=0)
        dy = (local @ params[name].T).reshape(len(y)*2, -1)
    dconv = np.empty_like(conv)
    dconv[:, :4] = dy[:, None, :CHANNELS] / 4.
    dconv[:, 4:] = dy[:, None, CHANNELS:2*CHANNELS] / (DEPTH-5)
    dconv = (dconv * mask * (1-conv*conv)).reshape(-1, CHANNELS)
    grad["cnn"] = pairs.reshape(-1, 8).T @ dconv
    grad["cnn_b"] = dconv.sum(axis=0)
    dh = dy[:, 2*CHANNELS:-2]
    grad["gru_rec"] = np.zeros_like(params["gru_rec"])
    grad["gru"] = np.zeros_like(params["gru"])
    for i in reversed(range(PRINTS)):
        prev, z, r, n, un = steps[i]
        dn = dh * z * (1-n*n)
        dz = dh * (n-prev) * z * (1-z)
        dr = dn * un * r * (1-r)
        du = np.concatenate((dz, dr, dn*r), axis=1)
        grad["gru_rec"] += prev.T @ du
        grad["gru"] += prints[:, i].T @ np.concatenate((dz, dr, dn), axis=1)
        dh = dh * (1-z) + du @ params["gru_rec"].T
    return loss, grad


def restore(values: Mapping):
    dims = initialize()
    params = {k: np.asarray(values[k], dtype="f") for k in dims}
    if any(v.shape != dims[k].shape or not np.isfinite(v).all() for k, v in params.items()):
        raise ValueError("Invalid hybrid parameters")
    return params


def serialize(params):
    return {k: v.tolist() for k, v in params.items()}


class OnlineHybrid:
    """Score the stored forecast, then update the entire net on matured heads only."""

    def __init__(self, state):
        if state["version"] != VERSION or state["pretrain"]["horizons_ms"] != list(HORIZONS):
            raise ValueError("Incompatible hybrid checkpoint")
        self.params = restore(state["weights"])
        self.pretrain = state["pretrain"]
        self.steps = state.get("steps", 0)
        self.last_update = state.get("last_update")
        self.last_change = state.get("last_change", {})
        self.records = state.get("records", [])
        self.metrics = state.get("metrics") or [
            dict(samples=0, missed=0, moves=0, hits=0, correct=0, brier=0.,
                 abs_error=0., rv_error=0., down=0, down_hits=0) for _ in HORIZONS
        ]
        self.latest = state.get("latest")

    def checkpoint(self):
        return dict(version=VERSION, pretrain=self.pretrain, weights=serialize(self.params),
                    steps=self.steps, last_update=self.last_update, last_change=self.last_change,
                    records=self.records, metrics=self.metrics, latest=self.latest)

    def _train(self, windows, targets, masks, now):
        _, grad = gradients(self.params, np.asarray(windows, "f"), np.asarray(targets, "f"),
                            np.asarray(masks, "f"))
        norm = math.sqrt(sum(float((g*g).sum()) for g in grad.values()))
        if not math.isfinite(norm):
            raise ValueError("Invalid hybrid gradient")
        rate = .001 / max(1., norm)
        changes = dict(cnn=0., gru=0., tcn=0., out=0.)
        for k, g in grad.items():
            family = k[:3]
            before = self.params[k]
            after = before - rate * g
            changes[family] += float(np.square(after-before).sum())
            self.params[k] = after
        self.last_change = {k: math.sqrt(v) for k, v in changes.items()}
        self.steps += 1
        self.last_update = now

    def _mature(self, now, mid, lag):
        if not self.records:
            return
        last = self.records[-1]
        rv2 = (10000. * (mid / last["mid"] - 1.)) ** 2
        windows, targets, masks = [], [], []
        for i, row in enumerate(self.records):
            if row["next"] == len(HORIZONS):
                continue
            row["rv2"] += rv2
            age = now - row["time"]
            while row["next"] < len(HORIZONS) and age >= HORIZONS[row["next"]]:
                j = row["next"]
                row["next"] += 1
                score = self.metrics[j]
                if age > HORIZONS[j]+lag or now-last["time"] > MAX_GAP:
                    score["missed"] += 1
                    continue
                move = (mid/row["mid"] - 1.) * 10000.
                rv = math.sqrt(row["rv2"])
                p, size, vol = row["estimates"][j]
                label = 0 if move < -FLAT_BPS else 2 if move > FLAT_BPS else 1
                score["samples"] += 1
                score["correct"] += int(max(range(3), key=p.__getitem__) == label)
                score["brier"] += sum((q-int(k == label))**2 for k, q in enumerate(p))
                score["abs_error"] += abs(size-abs(move))
                score["rv_error"] += abs(vol-rv)
                if label != 1:
                    hit = .5 if p[0] == p[2] else float((p[2] > p[0]) == (label == 2))
                    score["moves"] += 1
                    score["hits"] += hit
                    if label == 0:
                        score["down"] += 1
                        score["down_hits"] += hit
                windows.append([r["frame"] for r in self.records[i-WINDOW+1:i+1]])
                masks.append([int(k == j) for k in range(len(HORIZONS))])
                targets.append([(move, rv) if k == j else (0., 0.) for k in range(len(HORIZONS))])
        if windows:
            self._train(windows, targets, masks, now)
        # Discard incomplete paths across an outage. Keep the leading context
        # needed to reconstruct each pending example exactly across restarts.
        if now-last["time"] > MAX_GAP:
            for row in self.records:
                for j in range(row["next"], len(HORIZONS)):
                    self.metrics[j]["missed"] += 1
            self.records.clear()
        else:
            while len(self.records) >= WINDOW and self.records[WINDOW-1]["next"] == len(HORIZONS):
                self.records.pop(0)

    def observe(self, quote, lag):
        now, mid = quote["timestamp_ms"], quote["mid"]
        if now <= self.pretrain["end_ms"] or (self.records and now <= self.records[-1]["time"]):
            return None
        self._mature(now, mid, lag)
        prev = self.records[-1] if self.records else None
        frame = encode(quote, (prev["time"], prev["mid"]) if prev else None)
        row = dict(time=now, mid=mid, frame=frame.tolist(), next=len(HORIZONS), rv2=0.)
        self.records.append(row)
        if len(self.records) < WINDOW:
            self.latest = None
            return None
        frames = np.array([[r["frame"] for r in self.records[-WINDOW:]]], "f")
        raw, cache = forward(self.params, frames)
        # Capture the selected forecast's actual activations, not mutable weights.
        layers = cache[-1]
        last = layers[0][1][-1].reshape(2, -1)[-1]
        activations = dict(cnn=last[:2*CHANNELS], gru=last[2*CHANNELS:-2], tcn=layers[-1][2][-1])
        probabilities, sizes = outputs(raw[0])
        if not np.isfinite(raw).all():
            raise ValueError("Invalid hybrid output")
        row["estimates"] = [[p.tolist(), float(m), float(v)] for p, (m, v) in zip(probabilities, sizes)]
        row["next"] = 0
        self.latest = dict(time_ms=now, updates=self.steps,
                           activations={k: [round(float(x), 5) for x in v] for k, v in activations.items()},
                           levels=min(DEPTH, len(quote["bids"]), len(quote["asks"])),
                           prints=min(PRINTS, len(quote["trades"])),
                           forecasts=[dict(horizon_ms=h, probabilities=p, magnitude_bps=m, volatility_bps=v)
                                      for h, (p, m, v) in zip(HORIZONS, row["estimates"])])
        return self.latest

    def status(self):
        scores = []
        for j, s in enumerate(self.metrics):
            n, moves, down = s["samples"], s["moves"], s["down"]
            balanced = (.5*(s["down_hits"]/down + (s["hits"]-s["down_hits"])/(moves-down))
                        if 0 < down < moves else None)
            scores.append(dict(
                horizon_ms=HORIZONS[j], scored=n, missed=s["missed"], moves=moves,
                accuracy=s["correct"]/n if n else None, brier=s["brier"]/n if n else None,
                up_down_accuracy=s["hits"]/moves if moves else None, balanced=balanced,
                magnitude_mae_bps=s["abs_error"]/n if n else None,
                volatility_mae_bps=s["rv_error"]/n if n else None))
        return dict(steps=self.steps, last_update_ms=self.last_update, last_change=self.last_change,
                    latest=self.latest, scores=scores, pretrain=self.pretrain,
                    context=min(len(self.records), WINDOW), window=WINDOW)
