"""Prospective ETH paper trials for rare moves that pay for crossing twice."""
from __future__ import annotations

import ctypes as ct
import math
from collections import deque
from dataclasses import replace

if __package__:
    from .paper import FEE_BP, HISTORY, Wallet, record_signal
    from .sequence import NETWORKS, POLICIES, Network, Output
else:
    from paper import FEE_BP, HISTORY, Wallet, record_signal
    from sequence import NETWORKS, POLICIES, Network, Output

DURATIONS = (60, 180)
UP, DOWN, NEITHER = range(3)
BASE = (*NETWORKS, "flow")
MODELS = (*BASE, "blend", "probe")
REFERENCE = "frequency"
ARMS = {f"{model}_{seconds}": (model, seconds) for seconds in DURATIONS for model in MODELS}
KEYS = (*ARMS, *POLICIES)
FEE = FEE_BP / 10000
MAX_LATE_MS = 1000
# Symmetric weak priors for the three classes, in up/down/neither order.
PRIORS = ((.01, .01, .98), (.05, .05, .90))
BLOCK = 20
# Each run changes the inputs or step size of an independent paper classifier.
# The incumbent models and the continuous blend never use its results.
PROBES = (("Depth only", (0, 1), .02), ("Trade flow only", (0, 2, 4), .02),
          ("Price momentum", (0, 3, 5), .02), ("Depth × flow", (0, 1, 2, 6), .02),
          ("Fast adaptation", tuple(range(7)), .08), ("Slow adaptation", tuple(range(7)), .005))


def fresh_probe(index, start, generation):
    prior = PRIORS[index]
    name, columns, _ = PROBES[generation % len(PROBES)]
    return dict(name=name, start=start, generation=generation, tests=0, loss=0., control=0.,
                rows=[[math.log(p/prior[2])] + [0.]*(len(columns)-1) for p in prior[:2]])


def probabilities(a, b):
    top = max(a, b, 0.)
    v = (math.exp(a-top), math.exp(b-top), math.exp(-top))
    total = sum(v)
    return tuple(x / total for x in v)


def result(entry_buy, entry_sell, exit_buy, exit_sell):
    """Round-trip proceeds relative to outlay, in basis points."""
    paid = entry_buy * (1 + FEE)
    proceeds = exit_sell * (1 - FEE)
    long_bp = 10000 * (proceeds - paid) / paid
    if proceeds > paid:
        return UP, long_bp
    if entry_sell * (1 - FEE) > exit_buy * (1 + FEE):
        return DOWN, long_bp
    return NEITHER, long_bp


class Classifier(Network):
    """Fresh network. Two logits per duration, neutral logit fixed to zero."""
    def __init__(self, lib, name, saved=None):
        super().__init__(lib, name, saved)
        lib.train_event.argtypes = [ct.c_int, ct.POINTER(ct.c_double), ct.POINTER(ct.c_double),
                                    ct.c_int, ct.c_int]
        lib.train_event.restype = None
        if saved is None:
            # The final dense layer has eight inputs and a bias per row.
            for i, (u, d, n) in enumerate(PRIORS):
                self.weights[-45 + i*18 + 8] = math.log(u/n)
                self.weights[-45 + i*18 + 17] = math.log(d/n)

    def predict(self, x):
        out = Output()
        self.lib.forward(self.kind, self.weights, x, out, -1, None)
        return [probabilities(out[2*i], out[2*i+1]) for i in range(len(DURATIONS))]

    def train(self, x, index, outcome):
        self.lib.train_event(self.kind, self.weights, x, index, outcome)


def flow_features(r, mid):
    tilt = r["depth"]
    flow = math.tanh(r["flow"])
    move = math.tanh(2000 * r["move"] / mid)
    return (1., tilt, flow, move, abs(flow), abs(move), tilt * flow)


def brier(p, outcome):
    return sum((prob - int(j == outcome))**2 for j, prob in enumerate(p))


def logistic(rows, features):
    return probabilities(*(sum(v*w for v, w in zip(features, row)) for row in rows))


def learn(rows, features, outcome, rate):
    current = logistic(rows, features)
    for j, row in enumerate(rows):
        delta = rate * (int(j == outcome) - current[j])
        for i, v in enumerate(features):
            row[i] += delta * v


class Market:
    """One horizon. Freeze calls at decision time and grade on delayed quotes."""
    def __init__(self, index, saved=None):
        self.index = index
        self.seconds = DURATIONS[index]
        prior = PRIORS[index]
        self.data = saved or dict(
            trained=[0, 0, 0], checks=[0, 0, 0], until=0, dropped=0, last=None,
            totals=[0., 0., 0.], loss={k: 0. for k in BASE},
            probe=fresh_probe(index, 0, 0), completed=[],
            flow=[[math.log(p/prior[2])] + [0.]*6 for p in prior[:2]],
            scores={k: dict(brier=0., calls=0, hits=0, buys=0, wins=0)
                    for k in (*MODELS, REFERENCE)})
        self.data["dropped"] += self.data.pop("outstanding", 0)
        self.pending = deque()
        self.refresh()

    def refresh(self):
        d = self.data
        # Reweight only after disjoint checks, using discounted log loss.
        best = min(d["loss"].values())
        weights = {k: math.exp(best-loss) for k, loss in d["loss"].items()}
        total = sum(weights.values())
        self.weights = {k: v/total for k, v in weights.items()}
        n = sum(d["trained"])
        self.freq = tuple((v + 10*p)/(n+10) for v, p in zip(d["trained"], PRIORS[self.index]))
        # Estimate conditional long returns on ALL timely labels. Shrink each
        # class toward its boundary / flat market cost while data is scarce.
        anchors = (0., -4*FEE_BP, -2*FEE_BP)
        self.means = tuple((x + anchor)/(count+1)
                           for x, count, anchor in zip(d["totals"], d["trained"], anchors))

    def inputs(self, features):
        probe = self.data["probe"]
        _, columns, rate = PROBES[probe["generation"] % len(PROBES)]
        return probe["rows"], tuple(features[i] for i in columns), rate

    def predict(self, neural, features):
        calls = {k: neural[k][self.index] for k in NETWORKS}
        calls["flow"] = logistic(self.data["flow"], features)
        rows, inputs, _ = self.inputs(features)
        calls["probe"] = logistic(rows, inputs)
        calls["blend"] = tuple(sum(self.weights[k] * calls[k][j] for k in BASE) for j in range(3))
        calls[REFERENCE] = self.freq
        return calls

    def value(self, probs):
        return sum(p*v for p, v in zip(probs, self.means))

    def drop(self):
        self.data["dropped"] += len(self.pending)
        self.pending.clear()

    def score(self, start, end, calls, outcome, net, values):
        d = self.data
        d["until"] = end
        d["checks"][outcome] += 1
        d["last"] = dict(issued=start, settled=end, outcome=outcome, net_bp=net, calls=calls)
        for k, p in calls.items():
            row = d["scores"][k]
            row["brier"] += brier(p, outcome)
            vote = max(range(3), key=p.__getitem__)
            if vote != NEITHER:
                row["calls"] += 1
                row["hits"] += int(vote == outcome)
            if values[k] > 0:
                row["buys"] += 1
                row["wins"] += int(outcome == UP)
            if k in BASE:
                d["loss"][k] = .97*d["loss"][k] - math.log(max(p[outcome], 1e-12))
        # Subtract a common constant for stable weights over long runs.
        floor = min(d["loss"].values())
        d["loss"] = {k: min(30., v-floor) for k, v in d["loss"].items()}
        probe = d["probe"]
        probe["tests"] += 1
        probe["loss"] += brier(calls["probe"], outcome)
        probe["control"] += brier(calls["flow"], outcome)
        if probe["tests"] == BLOCK:
            d["completed"].insert(0, dict(name=probe["name"], ended=end,
                                         brier=probe["loss"]/BLOCK, flow=probe["control"]/BLOCK))
            del d["completed"][len(PROBES):]
            d["probe"] = fresh_probe(self.index, end, probe["generation"] + 1)

    def mature(self, step, networks):
        d = self.data
        cutoff = step.decision_ms - self.seconds*1000
        while self.pending and self.pending[0][0] <= cutoff:
            start, buy, sell, x, features, calls, values = self.pending.popleft()
            if cutoff - start > MAX_LATE_MS:
                d["dropped"] += 1
                continue
            outcome, net = result(buy, sell, step.buy, step.sell)
            if start >= d["until"]:
                self.score(start, step.ms, calls, outcome, net, values)
            d["trained"][outcome] += 1
            d["totals"][outcome] += net
            for model in networks.values():
                model.train(x, self.index, outcome)
            learn(d["flow"], features, outcome, .02)
            # All pending calls from the retired probe predate the new
            # scoring window. Never use their labels to train its successor.
            if start >= d["probe"]["start"]:
                rows, inputs, rate = self.inputs(features)
                learn(rows, inputs, outcome, rate)
            self.refresh()

    def report(self, calls):
        d = self.data
        n = sum(d["checks"])
        reference = d["scores"][REFERENCE]["brier"]
        scores = {}
        for k, row in d["scores"].items():
            scores[k] = dict(**row)
            scores[k].update(brier=row["brier"]/n if n else None,
                             skill=100*(1-row["brier"]/reference) if reference else None,
                             p=calls[k] if calls else None,
                             value=self.value(calls[k]) if calls else None)
        return dict(seconds=self.seconds, trained=d["trained"], checks=d["checks"],
                    tests=n, dropped=d["dropped"], pending=len(self.pending), last=d["last"],
                    weights=self.weights, scores=scores, completed=d["completed"],
                    probe={k: v for k, v in d["probe"].items() if k != "rows"}, block=BLOCK)


class LargeMoves:
    """Parallel fixed-duration trades. No access to the incumbent wallets."""
    def __init__(self, lib, saved=None):
        s = saved or {}
        if s and s.get("version") != 1:
            raise ValueError("incompatible large-move checkpoint")
        self.nets = {k: Classifier(lib, k, s.get("weights", {}).get(k)) for k in NETWORKS}
        self.markets = [Market(i, s.get("markets", {}).get(str(h))) for i, h in enumerate(DURATIONS)]
        self.stats = s.get("stats") or dict(ready_ms=None, samples=0, events=0,
                                            signals={k: 0 for k in KEYS})
        self.wallets = {k: Wallet(s.get("wallets", {}).get(k)) for k in (*KEYS, "hold")}
        self.exits = s.get("exits", {})
        self.signals = {k: deque(s.get("entry_signals", {}).get(k, []), maxlen=HISTORY+2)
                        for k in KEYS}
        self.suspend()

    def checkpoint(self):
        return dict(version=1, stats=self.stats, exits=self.exits,
                    markets={str(m.seconds): dict(m.data, outstanding=len(m.pending)) for m in self.markets},
                    weights={k: n.checkpoint() for k, n in self.nets.items()},
                    wallets={k: vars(w) for k, w in self.wallets.items()},
                    entry_signals={k: list(v) for k, v in self.signals.items()})

    @property
    def fill_count(self):
        return sum(w.count for w in self.wallets.values())

    def suspend(self):
        self.x = self.pending = self.issued = self.calls = self.reading = None
        for market in self.markets:
            market.drop()

    def observe(self, r, mid, x, readings, sample):
        if x is not None:
            self.x = x
        if self.x is None:
            return
        now, source = r["ms"], r["source"]
        if self.stats["ready_ms"] is None:
            self.stats["ready_ms"] = now
        self.stats["events"] += 1
        self.reading = dict(ms=now, source=source)
        features = flow_features(r, mid)
        neural = {k: net.predict(self.x) for k, net in self.nets.items()}
        self.calls = []
        choices = {k: (int(readings[k]["entry"]), int(not readings[k]["exit"])) for k in POLICIES}
        for market in self.markets:
            calls = market.predict(neural, features)
            values = {k: market.value(p) for k, p in calls.items()}
            self.calls.append((calls, values))
            for k in MODELS:
                # Cash earns zero. The learned alternative already includes both fees.
                choices[f"{k}_{market.seconds}"] = (int(values[k] > 0), 1)
        for k, action in choices.items():
            if action[0]:
                self.stats["signals"][k] += 1
                record_signal(self.signals[k], now, source)
        if sample:
            self.pending = now, choices, self.x, features, self.calls

    def settle(self, step):
        order, self.pending = self.pending, None
        if not order or order[0] != step.decision_ms:
            return
        now, choices, x, features, forecasts = order
        self.stats["samples"] += 1
        issue = self.issued is None or now - self.issued >= 1000
        if issue:
            self.issued = now
        for market, (calls, values) in zip(self.markets, forecasts):
            market.mature(step, self.nets)
            if issue:
                market.pending.append((now, step.buy, step.sell, x, features, calls, values))
        for k, action in choices.items():
            wallet = self.wallets[k]
            if k in ARMS:
                # Only execution reads prior fills. Close at the first shared
                # executable decision at or after the selected holding period.
                before = wallet.count
                due = self.exits.get(k)
                if due is not None and now >= due:
                    action = (action[0], 0)
                wallet.execute(replace(step, key=k), action)
                if wallet.count != before:
                    if wallet.cost:
                        self.exits[k] = now + ARMS[k][1]*1000
                    else:
                        self.exits.pop(k, None)
            else:
                wallet.execute(replace(step, key=k), action)
        self.wallets["hold"].execute(step, (1, 1))

    def report(self, now, mid):
        current = self.calls if mid else None
        return dict(**self.stats, reading=self.reading if current else None,
                    forecasts=[m.report(current[i][0] if current else None)
                               for i, m in enumerate(self.markets)],
                    exits=self.exits, wallets={k: w.report(mid) for k, w in self.wallets.items()},
                    entry_signals={k: [r for r in rows if r[0] > now-HISTORY*1000]
                                   for k, rows in self.signals.items()})
