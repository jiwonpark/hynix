"""Research 67 inventory regression and 132 funded swing features, no account state."""

import ctypes as ct
from functools import lru_cache
from pathlib import Path

import numpy as np


@lru_cache(1)
def curves():
    lib = ct.CDLL(str(Path(__file__).with_name("burst_hold_curve.so")))
    lib.center.argtypes = [ct.c_int] * 3 + [ct.c_void_p] * 4
    lib.center.restype = ct.c_int
    lib.trace.argtypes = [ct.c_int, ct.c_void_p, ct.c_int, ct.c_void_p, ct.c_void_p]
    lib.trace.restype = None
    return lib


def cs(a):
    return np.concatenate((np.zeros_like(a[:1]), a.cumsum(0)))


def directional(price, flow, funding, t):
    # Only the isolated hourly feed needs pandas.
    import pandas as pd

    r = np.diff(np.log(price), axis=0)

    def peer(a):
        return a.mean(axis=1, keepdims=True)

    def delta(a, k):
        c = cs(a)
        return c[t] - c[t - k]

    w = delta(flow.sum(2), 2016)
    mass = delta(abs(r), 2016)
    path, impacts = [], []
    side = np.array([1.0, -1.0])
    downside = np.maximum(-r[..., None] * side, 0.0)
    residual = np.maximum(-(r - peer(r))[..., None] * side, 0.0)
    for k in (48, 288, 2016):
        var = delta(r * r, k).clip(1.0e-14)
        turnover = delta(flow, k)
        move = np.log(price[t] / price[t - k]) / np.sqrt(var)
        loss = delta(downside**2, k) / var[..., None]
        peak = (
            pd.DataFrame(downside.reshape(len(r), 12)).rolling(k).max().to_numpy()[t - 1].reshape(-1, 6, 2)
        )
        imbalance = (turnover[..., 0] - turnover[..., 1]) / turnover.sum(2).clip(1)

        def diff(a):
            return (a[..., 0] - a[..., 1]) * 0.5

        path.extend(
            [move, np.broadcast_to(peer(move), move.shape), diff(loss), diff(peak) / np.sqrt(var), imbalance]
        )
        scale = turnover[..., ::-1] / w[..., None] + 0.01 * k / 2016

        def impact(a, k=k, scale=scale):
            return np.log(0.05 + delta(a, k) / mass[..., None] / scale)

        scores = impact(downside)
        impacts.extend([diff(scores), diff(scores - peer(scores)), diff(impact(residual))])
    carry = delta(funding / price[:-1], 2016)
    return np.stack([*path, carry, *impacts], axis=-1)


def inventory(price, flow, funding, hours):
    """Only the first 72 hours of each curve can enter the predictors."""
    mark = price[hours]
    paid = cs(funding)[hours]
    lots = np.diff(cs(flow)[hours], axis=0).clip(0) / mark[1:, :, None] / 4
    vol = cs(lots.sum(2))
    size = (vol[168:] - vol[:-168]) / (2 * 168)
    sq = cs(np.diff(np.log(mark), axis=0) ** 2)
    sigma = np.sqrt((sq[168:] - sq[:-168]) * 72 / 168).clip(0.001)
    quote = np.rint((mark[..., None] * [1.0005, 0.9995] - paid[..., None]) * 1e8).astype("i8")[1:]
    ref = np.rint((mark - paid) * 1e8).astype("i8")
    # Zero padding is exclusively for unlabeled hours. Past slopes do not
    # consult the second curve, including for those last 72 hours.
    quote = np.pad(quote, ((0, 72), (0, 0), (0, 0)))
    lots = np.pad(lots, ((0, 72), (0, 0), (0, 0)))
    path = directional(price, flow, funding, hours[168:])
    cols = []
    for limit in (12, 48):
        results = []
        for left in range(168, len(mark), 128):
            at = np.arange(left, min(left + 128, len(mark)))
            ix = at[:, None] + np.arange(-72, 72)
            px = np.ascontiguousarray(quote[ix].transpose(0, 2, 1, 3))
            amount = lots[ix].transpose(0, 2, 1, 3)
            qty = (
                np.floor(amount * 100000 / (size[at - 168, :, None, None] * limit))
                .clip(0, 200000)
                .astype("i8")
            )
            qty = np.ascontiguousarray(qty)
            base = np.ascontiguousarray(ref[at])
            out = np.empty((len(at), 6, 7), "i8")
            if curves().center(len(at) * 6, 72, 100000, *(a.ctypes.data for a in (px, qty, base, out))):
                raise ValueError("Invalid inventory inputs")
            results.append(out)
        past = np.concatenate(results)
        q = past[:, :, 0] / 1.0e5
        den = 1.0e8 * mark[168:] * sigma
        cols.extend(
            [
                q,
                (past[:, :, 3] + past[:, :, 4]) / (2 * den),
                (past[:, :, 5] + past[:, :, 6]) / (2 * den),
                np.broadcast_to(q.mean(1, keepdims=True), q.shape),
                q * abs(q),
                q * np.log(sigma / 0.05),
                q
                * np.log(
                    (
                        (cs(flow.sum(2))[hours[168:]] - cs(flow.sum(2))[hours[168:] - 48])
                        * 42
                        / (cs(flow.sum(2))[hours[168:]] - cs(flow.sum(2))[hours[168:] - 2016])
                    ).clip(0.001)
                ),
                q * (past[:, :, 5] - past[:, :, 6]) / den,
                q - np.roll(q, 4, 0),
                q - np.roll(q, 24, 0),
            ]
        )
    X = np.concatenate([path, np.stack(cols, -1)], axis=2)[24:]
    return X, past[24:, :, 1] / 1.0e5


def fit_inventory(times, x, y, starts):
    # The midpoint label needs 72 more hours, plus a seven-day purge.
    scores = np.empty((len(starts), 6))
    fold = 28 * 86400
    anchor = 29923980 * 60  # last archived 28-day refit, UTC seconds
    clock = anchor + (starts - anchor) // fold * fold
    maturity = times + 72 * 3600
    for at in np.unique(clock):
        train = (maturity <= at - 7 * 86400) & (maturity > at - 372 * 86400)
        test = clock == at
        if train.sum() != 365 * 24 or not np.isfinite(y[train]).all():
            raise ValueError("Incomplete inventory training year")
        w = np.repeat(np.exp2((maturity[train] - at) / (90 * 86400)), 6)
        w /= w.sum()
        raw = x[train].reshape(len(w), 45).astype("d")
        std = np.sqrt(w @ (raw * raw)).clip(1.0e-9)
        X = np.clip(raw / std, -5, 5)
        W = X.T * w
        coef = np.linalg.solve(W @ X + 0.03 * np.eye(45), W @ y[train].ravel())
        scores[test] = np.clip(x[np.searchsorted(times, starts[test])] / std, -5, 5) @ coef
    return scores
