"""Shared, causal ETH event and longer-window inputs for paper forecasting."""

from __future__ import annotations

import ctypes as ct
import math

if __package__:
    from .sequence import NETWORKS, Network
else:
    from sequence import NETWORKS, Network

HORIZONS = (60, 180, 300, 600, 900)
LOOKBACKS = (10, 60, 300)
WIDTH = 8
Encoded = ct.c_double * WIDTH


class Encoders:
    def __init__(self, lib, bundle):
        self.models = {k: Network(lib, k, bundle["weights"][k]) for k in NETWORKS}
        ptr = ct.POINTER(ct.c_double)
        lib.representation.argtypes = [ct.c_int, ptr, ptr, ptr, ct.c_int]
        lib.representation.restype = ct.c_int
        self.forward = lib.representation

    def features(self, x, context):
        channels = {}
        for k, model in self.models.items():
            out = Encoded()
            if self.forward(model.kind, model.weights, x, out, WIDTH) != WIDTH:
                raise ValueError("incompatible representation")
            channels[k] = (*out, *context)
        return channels


class Context:
    """Final observed depth and all individual prints per receipt second."""

    def __init__(self):
        self.rows = {}

    def bucket(self, sec):
        row = self.rows.get(sec)
        if row is None:
            while self.rows and next(iter(self.rows)) < sec - max(LOOKBACKS):
                del self.rows[next(iter(self.rows))]
            row = self.rows[sec] = [None, 0.0, 0.0, 0.0, 0]
        return row

    def add_book(self, sec, bids, asks):
        row = self.bucket(sec)
        bid, ask = sum(q for _, q in bids), sum(q for _, q in asks)
        row[0] = (bids[0][0] + asks[0][0]) / 2
        row[1] = (bid - ask) / (bid + ask)

    def add_trade(self, sec, signed):
        row = self.bucket(sec)
        row[2] += signed
        row[3] += abs(signed)
        row[4] += 1

    def features(self, sec):
        # Exclude the partial second and skip missing observations. Return
        # volatility uses adjacent seconds only. Coverage is a separate input.
        prev = None
        books = trades = 0
        tilt = signed = volume = change = variance = 0.0
        values = []
        for back in range(1, max(LOOKBACKS) + 1):
            row = self.rows.get(sec - back)
            if row:
                mid, imbalance, delta, qty, count = row
                signed += delta
                volume += qty
                trades += count
                if mid:
                    tilt += imbalance
                    books += 1
                    if prev:
                        move = 1e4 * (prev / mid - 1)
                        change += move
                        variance += move * move
                prev = mid
            else:
                prev = None
            if back in LOOKBACKS:
                n = max(1, books)
                values.extend(
                    (
                        books / back,
                        tilt / n,
                        signed / (volume + 0.01),
                        math.log1p(volume / n) / 5,
                        math.log1p(trades / n) / 5,
                        math.tanh(change / (2 * math.sqrt(n))),
                        math.log1p(math.sqrt(variance / n)),
                    )
                )
        return tuple(values)


def inputs(row, params):
    return (
        1.0,
        *(max(-6.0, min(6.0, (x - u) / s)) for x, u, s in zip(row, params["mean"], params["scale"])),
    )
