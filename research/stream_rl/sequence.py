"""Online, event-level GRU and temporal convolution forecasts on one public feed."""
from __future__ import annotations

import base64
import ctypes as ct
import math
import struct
from collections import deque
from dataclasses import replace
from pathlib import Path

if __package__:
    from .comparison import HORIZONS, LATE_MS, Execution
    from .paper import HISTORY, Wallet, record_signal, targets
else:
    from comparison import HORIZONS, LATE_MS, Execution
    from paper import HISTORY, Wallet, record_signal, targets

STEPS, FEATURES = 32, 47
NETWORKS = ("gru", "tcn")
PREDICTORS = ("split", *NETWORKS)
POLICIES = ("original", *PREDICTORS)
SCALES = tuple(math.sqrt(h) for h in HORIZONS)
Window = ct.c_double * (STEPS * FEATURES)
Output = ct.c_double * len(HORIZONS)
Row = struct.Struct(f"={FEATURES}d")


def library(path=Path(__file__).with_name("native_sequence.so")):
    lib = ct.CDLL(str(path))
    ptr, integer = ct.POINTER(ct.c_double), ct.c_int
    lib.parameters.argtypes = [integer] * 4
    lib.parameters.restype = integer
    lib.initialize.argtypes = [integer, ptr]
    lib.forward.argtypes = [integer, ptr, ptr, ptr, integer, ptr]
    lib.train_one.argtypes = [integer, ptr, ptr, integer, ct.c_double]
    for operation in (lib.initialize, lib.forward, lib.train_one):
        operation.restype = None
    return lib


class Network:
    def __init__(self, lib, name, saved=None):
        self.lib, self.kind = lib, NETWORKS.index(name)
        self.size = lib.parameters(self.kind, STEPS, FEATURES, len(HORIZONS))
        if not self.size:
            raise ValueError("incompatible neural library")
        self.weights = (ct.c_double * self.size)()
        if saved is None:
            lib.initialize(self.kind, self.weights)
        else:
            values = struct.unpack(f"<{self.size}d", base64.b64decode(saved, validate=True))
            if not all(map(math.isfinite, values)):
                raise ValueError("non-finite network checkpoint")
            self.weights[:] = values

    def checkpoint(self):
        return base64.b64encode(struct.pack(f"<{self.size}d", *self.weights)).decode("ascii")

    def predict(self, x):
        out = Output()
        self.lib.forward(self.kind, self.weights, x, out, -1, None)
        return [v * scale for v, scale in zip(out, SCALES)]

    def train(self, x, index, actual):
        self.lib.train_one(self.kind, self.weights, x, index, actual / SCALES[index])


class Events:
    """Receipt order. Each print sees only the most recent valid book."""
    def __init__(self):
        self.rows = deque(maxlen=STEPS)
        self.last_ms = self.last_mid = self.levels = None

    def append(self, now, mid, bids, asks, trade):
        if trade is None or self.levels is None:
            self.levels = [v for price, qty in bids + asks
                           for v in (math.tanh(5000 * (price / mid - 1)), math.log1p(qty) / 4)]
        delta = 0 if self.last_ms is None else now - self.last_ms
        move = 0 if self.last_mid is None else mid / self.last_mid - 1
        stamp, price, signed = trade if trade is not None else (now, mid, 0.)
        self.rows.append(Row.pack(
            *self.levels, math.tanh(delta / 100), math.tanh(5000 * move),
            int(trade is not None), math.tanh(5000 * (price / mid - 1)),
            math.log1p(abs(signed)), (signed > 0) - (signed < 0), math.tanh((now - stamp) / 250)))
        self.last_ms, self.last_mid = now, mid
        if len(self.rows) == STEPS:
            # Immutable copy for all future labels issued at this event.
            return Window.from_buffer_copy(b"".join(self.rows))


class MatchedHorizon:
    def __init__(self, seconds, saved=None):
        self.seconds = seconds
        self.data = saved or dict(trained=0, dropped=0, tests=0, baseline=0., until=0,
                                  last=None, recent=[], scores={
                                      k: dict(absolute=0., hits=0, directions=0) for k in PREDICTORS})
        self.data["dropped"] += self.data.pop("outstanding", 0)
        self.pending = deque()

    def drop(self):
        self.data["dropped"] += len(self.pending)
        self.pending.clear()

    def mature(self, now, mid, index, networks):
        d = self.data
        deadline = now - 1000 * self.seconds
        while self.pending and self.pending[0][0] <= deadline:
            start, base, x, calls = self.pending.popleft()
            if deadline - start > LATE_MS:
                d["dropped"] += 1
                continue
            actual = 10000 * (mid - base) / base
            if calls is not None and start >= d["until"]:
                d["until"] = now
                d["tests"] += 1
                d["baseline"] += abs(actual)
                d["last"] = dict(issued=start, settled=now, calls=calls, actual=actual)
                recent = [abs(actual)]
                for name in PREDICTORS:
                    predicted = calls[name]
                    score = d["scores"][name]
                    score["absolute"] += abs(actual - predicted)
                    recent.append(abs(actual - predicted))
                    if actual and predicted:
                        score["directions"] += 1
                        score["hits"] += int(actual * predicted > 0)
                d["recent"].append(recent)
                del d["recent"][:-100]
            # Train on every timely label, even when no policy trades.
            for net in networks.values():
                net.train(x, index, actual)
            d["trained"] += 1

    def report(self, index, predictions):
        d = self.data
        n = d["tests"]
        scores = {}
        for col, name in enumerate(PREDICTORS, 1):
            s = d["scores"][name]
            def skill(rows):
                baseline = sum(r[0] for r in rows)
                if len(rows) == 50 and baseline:
                    return 100 * (1 - sum(r[col] for r in rows) / baseline)

            scores[name] = dict(prediction=predictions[name][index] if predictions else None,
                                mae=s["absolute"] / n if n else None,
                                hits=s["hits"], directions=s["directions"],
                                recent_skill=skill(d["recent"][-50:]),
                                previous_skill=skill(d["recent"][:-50]))
        return dict(seconds=self.seconds, tests=n, last=d["last"], trained=d["trained"],
                    dropped=d["dropped"], pending=len(self.pending), scores=scores,
                    zero_mae=d["baseline"] / n if n else None)


class SequenceTrial:
    """Fresh matched scoring and wallets, leaving both incumbent runs intact."""
    def __init__(self, lib, saved=None, *, large=None):
        self.large = large
        s = saved or {}
        if s and s.get("version") != 1:
            raise ValueError("incompatible sequence trial")
        self.nets = {k: Network(lib, k, s.get("weights", {}).get(k)) for k in NETWORKS}
        self.execution = {k: Execution(s.get("execution", {}).get(k)) for k in NETWORKS}
        self.wallets = {k: Wallet(s.get("wallets", {}).get(k)) for k in (*POLICIES, "hold")}
        self.horizons = [MatchedHorizon(h, s.get("horizons", {}).get(str(h))) for h in HORIZONS]
        self.stats = s.get("stats") or dict(started=None, ready_ms=None, books=0, prints=0,
                                            eligible=0, samples=0, signals={k: 0 for k in POLICIES})
        self.signals = {k: deque(s.get("entry_signals", {}).get(k, []), maxlen=HISTORY+2)
                        for k in POLICIES}
        self.suspend()

    def checkpoint(self):
        return dict(version=1, stats=self.stats, weights={k: n.checkpoint() for k, n in self.nets.items()},
                    **({"large": self.large.checkpoint()} if self.large else {}),
                    execution={k: e.data for k, e in self.execution.items()},
                    wallets={k: vars(w) for k, w in self.wallets.items()},
                    horizons={str(h.seconds): dict(h.data, outstanding=len(h.pending)) for h in self.horizons},
                    entry_signals={k: list(v) for k, v in self.signals.items()})

    @property
    def fill_count(self):
        return sum(w.count for w in self.wallets.values()) + (self.large.fill_count if self.large else 0)

    def cancel(self):
        self.pending = None
        if self.large:
            self.large.pending = None
        for e in self.execution.values():
            e.previous = None

    def suspend(self):
        self.cancel()
        if self.large:
            self.large.suspend()
        self.events = Events()
        self.predictions = self.readings = None
        for h in self.horizons:
            h.drop()

    def observe(self, reading, mid, bids, asks, trade, issue, linear, split, sample):
        now, source = reading["ms"], reading["source"]
        stats = self.stats
        if stats["started"] is None:
            stats["started"] = now
        if source == "depth":
            for i, h in enumerate(self.horizons):
                h.mature(now, mid, i, self.nets)

        x = None
        if source != "candle":
            stats["books" if source == "depth" else "prints"] += 1
            x = self.events.append(now, mid, bids, asks, trade)
            if x is None:
                return
            ready = split is not None and all(h.data["trained"] for h in self.horizons)
            if ready:
                self.predictions = {k: net.predict(x) for k, net in self.nets.items()}
                if stats["ready_ms"] is None:
                    stats["ready_ms"] = now
            if issue:
                for i, h in enumerate(self.horizons):
                    calls = ({k: v[i] for k, v in self.predictions.items()} | {"split": linear[i]}
                             if ready else None)
                    h.pending.append((now, mid, x, calls))

        if self.predictions is None or split is None:
            return
        # A candle triggers a fresh policy evaluation with the latest book/print
        # prediction. No candle is injected into the neural sequence.
        self.predictions["split"] = linear
        stats["eligible"] += 1
        self.readings = {"original": reading, "split": split}
        decisions = {}
        for k, e in self.execution.items():
            key = e.key(self.predictions[k])
            forecast = self.predictions[k][-1]
            q = e.values(key, forecast)
            choices = targets(q)
            self.readings[k] = dict(ms=now, source=source, key=key, q=q,
                                    entry=bool(choices[0]), exit=not choices[1])
            decisions[k] = key, forecast, choices
        for k, r in self.readings.items():
            if r["entry"]:
                stats["signals"][k] += 1
                record_signal(self.signals[k], now, source)
        if sample:
            self.pending = now, decisions
        if self.large:
            self.large.observe(reading, mid, x, self.readings, sample)

    def settle(self, step, split_step, split_choices):
        pending, self.pending = self.pending, None
        if not pending or pending[0] != step.decision_ms:
            return
        self.stats["samples"] += 1
        if self.large:
            self.large.settle(step)
        self.wallets["original"].execute(step, step.online)
        self.wallets["split"].execute(split_step, split_choices)
        self.wallets["hold"].execute(step, (1, 1))
        for k, (key, forecast, choices) in pending[1].items():
            current = replace(step, key=key)
            self.execution[k].settle(current, forecast)
            self.wallets[k].execute(current, choices)

    def report(self, now, mid):
        return dict(**self.stats, steps=STEPS, buffered=len(self.events.rows),
                    **({"large": self.large.report(now, mid)} if self.large else {}),
                    input_ms=self.events.last_ms if mid else None,
                    readings=self.readings if mid else None,
                    parameters={k: n.size for k, n in self.nets.items()},
                    execution_updates={k: e.data["updates"] for k, e in self.execution.items()},
                    forecasts=[h.report(i, self.predictions if mid else None)
                               for i, h in enumerate(self.horizons)],
                    wallets={k: w.report(mid) for k, w in self.wallets.items()},
                    entry_signals={k: [r for r in rows if r[0] > now - HISTORY*1000]
                                   for k, rows in self.signals.items()})
