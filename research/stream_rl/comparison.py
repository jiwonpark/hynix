"""Parallel paper trial. Forecast targets are independent of costs and wallets."""
from __future__ import annotations

import math
from collections import deque
from dataclasses import replace

if __package__:
    from .paper import FEE_BP, HISTORY, Wallet, backup_values, record_signal, sign, targets
else:  # The standalone systemd service runs feed.py in /opt/skhynix-rl.
    from paper import FEE_BP, HISTORY, Wallet, backup_values, record_signal, sign, targets

HORIZONS = (1, 5, 15, 30, 60)
WIDTH = 7
LATE_MS = 500


def features(r, bids, asks, flow, mid):
    """Continuous bounded inputs. The last two features use closed prices."""
    bid, ask = bids[0][1], asks[0][1]
    gross = sum(abs(q) for _, q in flow)
    last = flow[-1][1] if flow else 0.0
    move = math.tanh(1e4 * r["move"] / mid / 5)
    return (r["depth"], (bid - ask) / (bid + ask),
            r["flow"] / (gross + .01), math.tanh(r["flow"]),
            math.tanh(last * 10), move, abs(move) * r["depth"])


class Horizon:
    """Predict on receipt, score the saved estimate at maturity, then train."""

    def __init__(self, seconds, saved=None):
        self.seconds = seconds
        self.data = saved or dict(weights=[0.0] * WIDTH, trained=0, dropped=0,
                                  tests=0, absolute=0., baseline=0., hits=0,
                                  directions=0, up=0, tested_until=0, last=None)
        self.pending = deque()
        # A checkpoint never supplies quotes for the interval while disconnected.
        self.data["dropped"] += self.data.pop("outstanding", 0)

    def predict(self, x):
        return sum(a * b for a, b in zip(self.data["weights"], x))

    def mature(self, now, mid):
        d = self.data
        deadline = now - self.seconds * 1000
        while self.pending and self.pending[0][0] <= deadline:
            start, base, x, estimate = self.pending.popleft()
            if deadline - start > LATE_MS:
                d["dropped"] += 1
                continue
            actual = 1e4 * (mid - base) / base
            # Overlapping targets may train. Count only disjoint windows in
            # reported skill, including flat moves for the error comparison.
            if estimate is not None:
                d["last"] = dict(issued=start, settled=now, estimate=estimate, actual=actual)
                if start >= d["tested_until"]:
                    d["tested_until"] = now
                    d["tests"] += 1
                    d["absolute"] += abs(actual - estimate)
                    d["baseline"] += abs(actual)
                    if actual and estimate:
                        d["directions"] += 1
                        d["up"] += int(actual > 0)
                        d["hits"] += int(estimate * actual > 0)
            # Normalized online least squares gradient on the ORIGINAL inputs
            # with the CURRENT weights. Never rescore using updated parameters.
            step = .03 * (actual - self.predict(x)) / (1 + sum(a * a for a in x))
            d["weights"] = [w + step * a for w, a in zip(d["weights"], x)]
            d["trained"] += 1

    def drop(self):
        self.data["dropped"] += len(self.pending)
        self.pending.clear()

    def report(self, estimate):
        d = self.data
        n = d["tests"]
        return dict(seconds=self.seconds, prediction=estimate, trained=d["trained"],
                    dropped=d["dropped"], pending=len(self.pending), tests=n,
                    mae=d["absolute"] / n if n else None,
                    zero_mae=d["baseline"] / n if n else None,
                    hits=d["hits"], directions=d["directions"], up=d["up"],
                    last=d["last"])


class Execution:
    """Q-learning on the forecast vector, including hypothetical switch costs."""

    def __init__(self, saved=None):
        self.data = saved or dict(offsets={}, updates=0, last_ms=None)
        self.previous = None

    @staticmethod
    def key(predictions):
        # Preserve direction at every horizon and coarse scale at one minute.
        band = min(2, int(abs(predictions[-1]) / FEE_BP))
        return "".join(str(sign(p) + 1) for p in predictions) + str(band)

    def values(self, key, forecast):
        # The 60s gross return provides a continuous starting estimate for
        # ETH. TD corrections learn execution and continuation values.
        base = (0., forecast - FEE_BP, -FEE_BP, forecast)
        delta = self.data["offsets"].get(key, (0.,) * 4)
        return [a + b for a, b in zip(base, delta)]

    def settle(self, step, forecast):
        if self.previous:
            old, old_forecast = self.previous
            if 0 < step.ms - old.ms <= 2000:
                before = self.values(old.key, old_forecast)
                after = self.values(step.key, forecast)
                updated, _ = backup_values(old, step, before, after)
                offsets = self.data["offsets"].setdefault(old.key, [0.] * 4)
                self.data["offsets"][old.key] = [
                    a + (v - b) for a, v, b in zip(offsets, updated, before)]
                self.data["updates"] += 1
                self.data["last_ms"] = step.ms
        self.previous = step, forecast


class Comparison:
    """Use the incumbent's exact decision and fill clocks for all fresh wallets."""

    def __init__(self, saved=None, *, trial=None):
        s = saved or {}
        self.trial = trial
        self.models = [Horizon(h, s.get("models", {}).get(str(h))) for h in HORIZONS]
        self.execution = Execution(s.get("execution"))
        self.wallets = {k: Wallet(s.get("wallets", {}).get(k))
                        for k in ("original", "split", "frozen", "hold")}
        self.stats = s.get("stats") or dict(started=None, events=0, ready_ms=None,
                                             eligible=0, signals=0, original_signals=0)
        self.signals = deque(s.get("entry_signals", []), maxlen=HISTORY + 2)
        self.suspend()

    @property
    def fill_count(self):
        return sum(w.count for w in self.wallets.values()) + (self.trial.fill_count if self.trial else 0)

    def checkpoint(self):
        return dict(stats=self.stats, wallets={k: vars(v) for k, v in self.wallets.items()},
                    models={str(m.seconds): dict(m.data, outstanding=len(m.pending))
                            for m in self.models}, execution=self.execution.data,
                    entry_signals=list(self.signals),
                    **({"sequence": self.trial.checkpoint()} if self.trial else {}))

    def cancel(self):
        self.pending = self.execution.previous = None
        if self.trial:
            self.trial.cancel()

    def suspend(self):
        self.cancel()
        self.issued = self.reading = None
        self.predictions = [None] * len(self.models)
        for m in self.models:
            m.drop()
        if self.trial:
            self.trial.suspend()

    def observe(self, reading, bids, asks, flow, sample, trade=None):
        now, source = reading["ms"], reading["source"]
        if self.stats["started"] is None:
            self.stats["started"] = now
        mid = (bids[0][0] + asks[0][0]) / 2
        x = features(reading, bids, asks, flow, mid)
        self.stats["events"] += 1
        if source == "depth":
            for m in self.models:
                m.mature(now, mid)
        self.predictions = [m.predict(x) if m.data["trained"] else None for m in self.models]
        issue = source == "depth" and (self.issued is None or now - self.issued >= 1000)
        if issue:
            self.issued = now
            for m, estimate in zip(self.models, self.predictions):
                m.pending.append((now, mid, x, estimate))

        if None not in self.predictions:
            self._evaluate(reading, sample)
        if self.trial:
            self.trial.observe(reading, mid, bids, asks, trade, issue,
                               self.predictions, self.reading, sample)

    def _evaluate(self, reading, sample):
        now, source = reading["ms"], reading["source"]
        # No wallet, pending order, or fill check before evaluating either row.
        if self.stats["ready_ms"] is None:
            self.stats["ready_ms"] = now
        self.stats["eligible"] += 1
        self.stats["original_signals"] += int(reading["entry"])
        key = self.execution.key(self.predictions)
        value = self.predictions[-1]
        q = self.execution.values(key, value)
        choices = targets(q)
        self.reading = dict(ms=now, source=source, key=key, q=q,
                            entry=bool(choices[0]), exit=not choices[1])
        if choices[0]:
            record_signal(self.signals, now, source)
            self.stats["signals"] += 1
        if sample:
            self.pending = now, key, value, choices

    def settle(self, step):
        if self.stats["ready_ms"] is None or step.decision_ms < self.stats["ready_ms"]:
            return  # All four comparison wallets wait through the same cold start.
        # The original policy may already own ETH in its lifetime wallet.
        # Apply its independent conditional action to a separate flat start.
        self.wallets["original"].execute(step, step.online)
        self.wallets["frozen"].execute(step, step.frozen)
        self.wallets["hold"].execute(step, (1, 1))
        pending, self.pending = self.pending, None
        if pending and pending[0] == step.decision_ms:
            _, key, forecast, choices = pending
            split = replace(step, key=key)
            self.execution.settle(split, forecast)
            self.wallets["split"].execute(split, choices)
            if self.trial:
                self.trial.settle(step, split, choices)

    def report(self, now, mid):
        execution = self.execution.data
        return dict(**self.stats, execution_updates=execution["updates"],
                    last_execution_ms=execution["last_ms"], states=len(execution["offsets"]),
                    reading=self.reading if mid else None,
                    forecasts=[m.report(p if mid else None)
                               for m, p in zip(self.models, self.predictions)],
                    wallets={k: w.report(mid) for k, w in self.wallets.items()},
                    entry_signals=[r for r in self.signals if r[0] > now - HISTORY * 1000],
                    **({"sequence": self.trial.report(now, mid)} if self.trial else {}))
