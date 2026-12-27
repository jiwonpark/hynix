"""Independent five-horizon ETH spot experiment. No exchange or order credentials."""

from __future__ import annotations

import hashlib
import json
from collections import deque
from pathlib import Path

if __package__:
    from .large_moves import conditional_means, grade, learn, logistic, result
    from .multiscale import HORIZONS, LOOKBACKS, Context, Encoders, inputs
    from .paper import (
        FEE_BP,
        HISTORY,
        LATENCY_MS,
        SIZE,
        Step,
        Wallet,
        record_signal,
        vwap,
    )
    from .sequence import NETWORKS, STEPS, Events
else:
    from large_moves import conditional_means, grade, learn, logistic, result
    from multiscale import HORIZONS, LOOKBACKS, Context, Encoders, inputs
    from paper import (
        FEE_BP,
        HISTORY,
        LATENCY_MS,
        SIZE,
        Step,
        Wallet,
        record_signal,
        vwap,
    )
    from sequence import NETWORKS, STEPS, Events

ARMS = {f"{k}_{h}": (k, h) for h in HORIZONS for k in NETWORKS}
MAX_DELAY = 1000


def load_bundle(base, path=Path(__file__).with_name("five_models.json")):
    bundle = json.loads(path.read_text())
    payload = {k: v for k, v in bundle.items() if k not in ("id", "heldout")}
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, allow_nan=False).encode()).hexdigest()
    if (
        bundle["version"] != 1
        or digest != bundle["id"]
        or bundle["base"] != base["id"]
        or bundle["size"] != SIZE
        or bundle["fee_bp"] != FEE_BP
        or bundle["latency_ms"] != LATENCY_MS
        or set(bundle["stats"]) != {str(h) for h in HORIZONS}
        or tuple(bundle["lookbacks"]) != LOOKBACKS
        or bundle["stride_s"] != 10
    ):
        raise ValueError("incompatible five-horizon bundle")
    return bundle


def expected(means, probs):
    return sum(v * p for v, p in zip(means, probs))


class Readout:
    def __init__(self, seconds, params, saved):
        self.seconds = seconds
        self.params = params
        self.data = saved or dict(
            weights={k: [row[:] for row in p["weights"]] for k, p in params["models"].items()},
            updates=[0, 0, 0],
            checks=[0, 0, 0],
            totals=[0.0, 0.0, 0.0],
            until=0,
            last=None,
            dropped=0,
            interrupted=0,
            interrupted_checks=0,
            scores={
                k: dict(brier=0.0, calls=0, hits=0, buys=0, wins=0, continuous=0.0)
                for k in (*NETWORKS, "frequency")
            },
        )
        self.data["dropped"] += self.data.pop("outstanding", 0)
        self.queue = deque()
        self.refresh()

    def refresh(self):
        combined = {
            key: [a + b for a, b in zip(self.params[key], self.data[field])]
            for key, field in (("trained", "updates"), ("totals", "totals"))
        }
        self.means = conditional_means(combined)

    def predict(self, channels):
        x = {k: inputs(channels[k], self.params["models"][k]) for k in NETWORKS}
        calls = {k: logistic(self.data["weights"][k], x[k]) for k in NETWORKS}
        calls["frequency"] = self.params["frequency"]
        return x, calls, {k: expected(self.means, p) for k, p in calls.items()}

    def mature(self, now, buy, sell, segment):
        d = self.data
        while self.queue and self.queue[0][0] + self.seconds * 1000 + LATENCY_MS <= now:
            start, origin, ask, bid, (x, calls, values) = self.queue.popleft()
            if now - start - self.seconds * 1000 > MAX_DELAY or not buy or not sell:
                d["dropped"] += 1
                continue
            y, net = result(ask, bid, buy, sell)
            interrupted = origin != segment
            if start >= d["until"]:
                d["until"] = now
                d["checks"][y] += 1
                d["interrupted_checks"] += int(interrupted)
                d["last"] = dict(
                    issued=start,
                    settled=now,
                    outcome=y,
                    net_bp=net,
                    interrupted=interrupted,
                    calls=calls,
                )
                for k, p in calls.items():
                    row = d["scores"][k]
                    before = row["brier"]
                    grade(row, p, y, values[k])
                    if not interrupted:
                        row["continuous"] += row["brier"] - before
            d["updates"][y] += 1
            d["totals"][y] += net
            d["interrupted"] += int(interrupted)
            for k in NETWORKS:
                # Bounded normalized step on the original, pre-outcome features.
                rate = 0.025 / max(1.0, sum(v * v for v in x[k]))
                learn(d["weights"][k], x[k], y, rate)
            self.refresh()

    def report(self, current):
        d = self.data
        n = sum(d["checks"])
        continuous = n - d["interrupted_checks"]
        scores = {}
        for k, row in d["scores"].items():
            scores[k] = dict(
                row,
                brier=row["brier"] / n if n else None,
                continuous=row["continuous"] / continuous if continuous else None,
                p=current[1][k] if current else None,
                value=current[2][k] if current else None,
            )
        return dict(
            seconds=self.seconds,
            tests=n,
            checks=d["checks"],
            trained=self.params["trained"],
            updates=d["updates"],
            interrupted=d["interrupted"],
            continuous=continuous,
            dropped=d["dropped"],
            pending=len(self.queue),
            last=d["last"],
            scores=scores,
        )


class HorizonTrial:
    """One shared decision per eligible closed second. Score fixed, delayed endpoints."""

    def __init__(self, lib, base, bundle, saved=None):
        state = saved or {}
        if state and state.get("id") != bundle["id"]:
            raise ValueError("five-horizon run requires its original bundle")
        self.bundle = bundle
        self.encoders = Encoders(lib, base)
        self.heads = {
            str(h): Readout(h, bundle["stats"][str(h)], state.get("heads", {}).get(str(h)))
            for h in HORIZONS
        }
        self.stats = state.get("stats") or dict(
            ready_ms=None, decisions=0, quoted=0, issued=0, signals={k: 0 for k in ARMS}
        )
        self.wallets = {k: Wallet(state.get("wallets", {}).get(k)) for k in ARMS}
        self.exits = state.get("exits", {})
        self.signals = {
            k: deque(state.get("entry_signals", {}).get(k, []), maxlen=HISTORY + 2) for k in ARMS
        }
        self.context = Context()
        self.raw = deque(maxlen=STEPS + 1)
        self.segment = 0
        self.issued = self.reading = self.current = self.order = None

    @property
    def fill_count(self):
        return sum(w.count for w in self.wallets.values())

    def checkpoint(self):
        return dict(
            id=self.bundle["id"],
            stats=self.stats,
            exits=self.exits,
            heads={h: dict(head.data, outstanding=len(head.queue)) for h, head in self.heads.items()},
            wallets={k: vars(w) for k, w in self.wallets.items()},
            entry_signals={k: list(v) for k, v in self.signals.items()},
        )

    def suspend(self):
        # A fixed-time outcome can still be observed on a fresh, timely exit.
        # Never retain an unfilled entry, stale forecast or partial raw window.
        self.segment += 1
        self.raw.clear()
        self.reading = self.current = self.order = None

    def observe(self, now, source, bids, asks, trade):
        if source == "candle":
            if len(self.raw) == STEPS + 1:
                events = Events()
                for stamp, b, a, print_row in self.raw:
                    x = events.append(stamp, (b[0][0] + a[0][0]) / 2, b, a, print_row)
                self.decide(now, x)
            return
        self.raw.append((now, bids, asks, trade))
        if source == "trade":
            self.context.add_trade(now // 1000, trade[2])
        else:
            self.context.add_book(now // 1000, bids, asks)
            self.settle(now, bids, asks)

    def decide(self, now, window):
        context = self.context.features(now // 1000)
        channels = self.encoders.features(window, context)
        calls = {h: head.predict(channels) for h, head in self.heads.items()}
        self.current = calls
        self.reading = dict(ms=now, source="candle", coverage=context[::7])
        if self.stats["ready_ms"] is None:
            self.stats["ready_ms"] = now
        self.stats["decisions"] += 1
        entries = set()
        for key, (k, h) in ARMS.items():
            if calls[str(h)][2][k] > 0:
                entries.add(key)
                self.stats["signals"][key] += 1
                record_signal(self.signals[key], now, "candle")
        self.order = now, entries, calls

    def settle(self, now, bids, asks):
        buy, sell = vwap(asks), vwap(bids)
        for head in self.heads.values():
            head.mature(now, buy, sell, self.segment)
        order = self.order
        if order and now >= order[0] + LATENCY_MS:
            self.order = None
        else:
            order = None
        if not buy or not sell:
            return
        mid = (bids[0][0] + asks[0][0]) / 2
        closed = set()
        for key, due in list(self.exits.items()):
            if now >= due + LATENCY_MS:
                step = Step(key, due, "depth", (), (), mid, buy, sell, now)
                self.wallets[key].execute(step, (0, 0))
                del self.exits[key]
                closed.add(key)
        if not order or now - order[0] > MAX_DELAY:
            return
        start, entries, calls = order
        self.stats["quoted"] += 1
        if self.issued is None or start - self.issued >= self.bundle["stride_s"] * 1000:
            self.issued = start
            self.stats["issued"] += 1
            for h, head in self.heads.items():
                head.queue.append((start, self.segment, buy, sell, calls[h]))
        for key in entries - closed:
            wallet = self.wallets[key]
            before = wallet.count
            wallet.execute(Step(key, start, "candle", (), (), mid, buy, sell, now), (1, 1))
            if before != wallet.count:
                self.exits[key] = start + ARMS[key][1] * 1000

    def report(self, now, mid):
        current = self.current if mid else None
        return dict(
            **self.stats,
            reading=self.reading if current else None,
            id=self.bundle["id"],
            stride_s=self.bundle["stride_s"],
            history={k: self.bundle[k] for k in ("train", "validation", "test", "heldout")},
            forecasts=[head.report(current[h] if current else None) for h, head in self.heads.items()],
            exits=self.exits,
            wallets={k: w.report(mid) for k, w in self.wallets.items()},
            entry_signals={
                k: [r for r in rows if r[0] > now - HISTORY * 1000] for k, rows in self.signals.items()
            },
        )
