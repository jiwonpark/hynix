"""Hourly public data job. Only the validated panel crosses into the trading daemon."""

import gc
import time

import numpy as np

from .burst_gb_strategy import extract_features_from_klines
from .burst_hold_feed import CACHE, DAYS, SYMBOLS, refresh
from .burst_hold_inventory import cs, curves, fit_inventory, inventory
from .burst_hold_models import classify

DEPTH = 230 * 24
BOUNDS = np.array([3000, 12000, 48000, 192000, 768000], dtype="i8")


def atomic(name, **payload):
    dest = CACHE / name
    with dest.with_suffix(".tmp").open("wb") as stream:
        np.savez(stream, **payload)
    dest.with_suffix(".tmp").replace(dest)


def read_cache(name):
    if (CACHE / name).exists():
        with np.load(CACHE / name, allow_pickle=False) as f:
            return dict(f)
    return {}


class Market:
    def __init__(self, end):
        self.end = end
        self.start = end - DAYS * 86400
        self.coins = [np.load(CACHE / (s + ".npy"), mmap_mode="r") for s in SYMBOLS]
        self.rates = [np.load(CACHE / (s + "-funding.npy")) for s in SYMBOLS]
        for data in self.coins:
            if not np.array_equal(data[:, 0], np.arange(self.start, end, 300)):
                raise ValueError("Missing or stale data")

    def read(self, first, end, tape=False):
        lo, hi = (first - self.start) // 300, (end - self.start) // 300
        if not (0 < lo < hi <= len(self.coins[0])):
            raise ValueError("Out of range market slice")
        price = np.column_stack([a[lo - 1 : hi, 4] for a in self.coins])
        funding = np.zeros_like(price[:-1])
        flow = np.empty((*funding.shape, 2))
        qty = np.empty_like(flow) if tape else None
        for j, (series, rates) in enumerate(zip(self.coins, self.rates)):
            b = series[lo:hi]
            flow[:, j, 0], flow[:, j, 1] = b[:, 8], b[:, 6] - b[:, 8]
            if tape:
                qty[:, j, 0], qty[:, j, 1] = b[:, 7], b[:, 5] - b[:, 7]
            x = rates[(rates[:, 0] >= first) & (rates[:, 0] < end)]
            funding[((x[:, 0] - first) // 300).astype(int), j] = x[:, 1] * x[:, 2]
        return price, flow, funding, qty

    def burst(self, first, end):
        # Prepend 32 days for the 30-day shock estimates and the long MA.
        lo = (first - 32 * 86400 - self.start) // 300
        hi = (end - self.start) // 300
        one, five, rates = {}, {}, {}
        for sym, data, fund in zip(SYMBOLS, self.coins, self.rates):
            b = data[lo:hi]

            def bar(row):
                return [int(row[0]) * 1000, *row[1:5], 0, 0, row[6], 0, 0, row[8]]

            five[sym] = [bar(r) for r in b]
            u = b.reshape(-1, 12, 9)
            one[sym] = [
                [
                    int(r[0, 0]) * 1000,
                    r[0, 1],
                    r[:, 2].max(),
                    r[:, 3].min(),
                    r[-1, 4],
                    0,
                    0,
                    r[:, 6].sum(),
                    0,
                    0,
                    r[:, 8].sum(),
                ]
                for r in u
            ]
            rates[sym] = [{"fundingTime": int(t) * 1000, "fundingRate": f} for t, f, _ in fund if t <= end]
        feat = extract_features_from_klines(one, five, rates, end)
        if feat["close_s"][-1] != end or not feat["has_5m_full"][-1]:
            raise ValueError("Incomplete classifier bars")
        keys = [
            "close_s",
            "O1",
            "H1",
            "L1",
            "C1",
            "ema12",
            "ema48",
            "sma7d",
            "r1_l",
            "r1_s",
            "z4",
            "qr4_raw",
            "r4",
            "room_raw",
            "room_sgn",
            "ofi4",
            "v1",
            "va5",
            "X_dir",
            "X_und",
        ]
        window = {k: feat[k][32 * 24 :] for k in keys}
        window["prob"] = classify(window)
        del window["X_dir"], window["X_und"]
        return window


def roll(name, left, right, overlap, chunk, fetch):
    old = read_cache(name)
    parts = []
    if old:
        t = old["time"]
        n = np.searchsorted(t, left)
        if n < len(t) and t[n] == left:
            m = min(len(t) - overlap, np.searchsorted(t, right))
            if m > n:
                parts.append({k: v[n:m] for k, v in old.items()})
    nxt = int(parts[-1]["time"][-1] + 3600) if parts else left
    while nxt < right:
        end = min(nxt + chunk * 86400, right)
        a = fetch(nxt, end)
        a["time"] = np.arange(nxt, end, 3600)
        parts.append(a)
        nxt = end
        gc.collect()
    merged = {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}
    if not np.array_equal(merged["time"], np.arange(left, right, 3600)):
        raise ValueError("Model clock discontinuity")
    atomic(name, **merged)
    return merged


def ridge(market, starts):
    def fetch(left, right):
        p, v, f, _ = market.read(left - 192 * 3600, right - 3600)
        x, y = inventory(p, v, f, np.arange(0, len(p), 12))
        return {"x": x, "y": y}

    data = roll("teacher.npz", int(starts[0]) - 405 * 86400, market.end + 3600, 72, 16, fetch)
    return fit_inventory(data["time"], data["x"], data["y"], starts)


def lag(x, k):
    return np.concatenate([np.repeat(x[:1], k, axis=0), x[:-k]])


def channel(v, n):
    # All highs must follow all lows (or vice versa). The test point is excluded.
    out = np.zeros_like(v, dtype="i1")
    history = np.lib.stride_tricks.sliding_window_view(v[:-1], n, axis=0)
    pos = history.argmax(2) > n - 1 - history[:, :, ::-1].argmin(2)
    neg = history.argmin(2) > n - 1 - history[:, :, ::-1].argmax(2)
    out[n:] = pos.astype("i1") - neg
    return out


def swing_features(p, flow, funding, h):
    r = np.diff(np.log(p), axis=0) - funding / p[:-1]
    m = (h - 2).clip(min=0)
    levels = np.rint(cs(r) * 1.0e6).astype("i8")
    v = levels[m]
    q = np.empty((len(v), 6, 4))
    for j, path in enumerate(np.ascontiguousarray(levels.T)):
        out = np.empty((len(path), len(BOUNDS)), dtype="i4")
        curves().trace(len(path), path.ctypes.data, len(BOUNDS), BOUNDS.ctypes.data, out.ctypes.data)
        q[:, j] = np.diff(out[m], axis=1) / np.diff(BOUNDS)

    def peer(a):
        return (a.sum(1, keepdims=True) - a) / 5

    def rich(u):
        t = np.arange(len(v))[:, None, None]
        age = t - np.maximum.accumulate(np.where(np.sign(u) != np.sign(lag(u, 1)), t, 0), axis=0)
        return [
            u,
            u - lag(u, 1),
            u - lag(u, 4),
            u - lag(u, 24),
            peer(u),
            np.sign(u) * np.log1p(age).clip(0, 5),
            u[:, :, :-1] * u[:, :, 1:],
        ]

    changes = np.stack([np.tanh((v - lag(v, k)) / (1.0e4 * np.sqrt(k))) for k in (1, 4, 16, 64)], axis=2)
    vol = cs(r * r)
    money = cs(flow)
    cols = []
    for k in (4, 24, 168):
        ix = (m - 12 * k).clip(min=0)
        a = money[m] - money[ix]
        total = a.sum(2)
        imb = (a[:, :, 0] - a[:, :, 1]) / total.clip(1.0)
        cols.extend([np.sqrt((vol[m] - vol[ix]).clip(min=0) / k), imb, peer(imb), np.log1p(total / k)])
    features = np.concatenate(
        [*rich(q), *rich(changes), np.broadcast_to(np.eye(6), (len(h), 6, 6)), np.stack(cols, axis=2)],
        axis=2,
    )

    def imbalance(a):
        return (a[:, :, 0] - a[:, :, 1]) / a.sum(2).clip(min=1)

    prev = (h - 48).clip(min=0)
    pressure = imbalance(money[h] - money[prev]) - imbalance(money[prev] - money[(h - 2064).clip(min=0)])
    pressure[h < 2064] = 0
    return {
        "context": features,
        "levels": v,
        "pressure": np.sign(pressure - pressure.mean(1, keepdims=True)),
    }


def build(end):
    x = Market(end)
    starts = np.arange(end - DEPTH * 3600 + 3600, end + 1, 3600)
    inv = ridge(x, starts)
    print("Inventory predictions ready", flush=True)
    frame = roll(
        "breakouts.npz", int(starts[0]), end + 3600, 0, 12, lambda a, b: x.burst(a - 3600, b - 3600)
    )
    if not np.array_equal(frame.pop("time"), frame["close_s"]):
        raise ValueError("Breakout clock mismatch")
    p, flow, f, qty = x.read(int(starts[0]) - 8 * 86400, end, True)
    h = np.arange(8 * 288, len(p), 12)
    swing = swing_features(p, flow, f, h)
    # Settlement during the 5 minutes starting at :05, used only in matured
    # hold training labels. The final row has no available future trade.
    ix = h[:-1] + 1
    prices = np.divide(flow[ix], qty[ix], out=np.zeros_like(flow[ix]), where=qty[ix] > 0)
    # Turnover for the completed hour, ending at each decision timestamp.
    money = cs(flow.sum(axis=2))
    frame["turnover_1h"] = money[h] - money[h - 12]
    frame.update(inventory=inv, price=p[h[0] :], funding=f[h[0] :], quotes=prices, **swing)
    if not all(np.isfinite(a).all() for a in frame.values()):
        raise ValueError("Invalid Hold inputs")
    atomic("panel.npz", **frame)
    print("Hold panel through", end, flush=True)


if __name__ == "__main__":
    cutoff = int(time.time() // 3600) * 3600
    refresh(cutoff)
    build(cutoff)
