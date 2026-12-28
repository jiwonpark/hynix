"""Event-driven ETH spot experiment. Only public market observations enter here."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math

SYMBOL = "ETHUSDT"
BOOK = "ethusdt@depth10@100ms"
TRADE = "ethusdt@trade"
BAR = "ethusdt@kline_1s"
STREAMS = (BOOK, TRADE, BAR)
START = 1000.0
SIZE = 0.05  # ETH
FEE_BP = 10.0  # Assumed cost per side, not an account quote.
LATENCY_MS = 100
SAMPLE_MS = 250
HISTORY = 600
VERSION = 1
CLOCK_SKEW_MS = 250  # Exchange clock may lead receipt clock on local workstations.
MAX_EVENT_AGE_MS = 2000


class FeedGap(ValueError):
    """Discard the current sequence, but the socket can still deliver fresh data."""


def check_time(source, now, stamp):
    age = now - stamp
    if age > MAX_EVENT_AGE_MS:
        raise FeedGap(f"late {source}")
    if age < -CLOCK_SKEW_MS:
        raise FeedGap(f"future {source}")


def positive(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError("bad price or size")
    return number


def side(levels, descending):
    rows = [(positive(p), positive(q)) for p, q in levels]
    if len(rows) != 10 or any((a[0] <= b[0] if descending else a[0] >= b[0])
                              for a, b in zip(rows, rows[1:])):
        raise ValueError("incomplete or unordered book")
    return rows


def vwap(levels):
    left = SIZE
    paid = 0.0
    for price, size in levels:
        take = min(size, left)
        paid += take * price
        left -= take
        if left < 1e-12:
            return paid / SIZE
    return None  # No extrapolation beyond visible liquidity.


def prior(key):
    # An intentionally simple, untrained directional prior, in bp. Frozen twin
    # has precisely the same initialization and never receives a TD update.
    book, flow, trend = (int(x) - 1 for x in key)
    value = 5 * book + 6 * flow + 2 * trend
    return [0.0, value - FEE_BP, -FEE_BP, float(value)]


def targets(q):
    # Q[previous hypothetical inventory, target inventory]. Ties stay put.
    return (int(q[1] > q[0]), int(q[3] >= q[2]))


@dataclass
class Step:
    key: str
    decision_ms: int
    source: str
    online: tuple
    frozen: tuple
    mid: float = 0
    buy: float = 0
    sell: float = 0
    ms: int = 0


def backup_values(old, new, before, after):
    """One transition trains all four choices without reading either paper wallet.

    Assume our tiny simulated trade leaves the next book unchanged. Buying
    crosses asks, selling crosses bids. Each target earns its own mid-to-mid
    change and bootstraps from the best next action for that inventory.
    """
    discount = 0.99 ** ((new.ms - old.ms) / 1000)
    cash = discount * max(after[:2])
    move = 1e4 * (new.mid / old.mid - 1)
    held = move + discount * max(after[2:])
    buy = 1e4 * (old.buy / old.mid - 1) + FEE_BP * old.buy / old.mid
    sell = 1e4 * (1 - old.sell / old.mid) + FEE_BP * old.sell / old.mid
    backup = (cash, held - buy, cash - sell, held)
    updated = [a + 0.04 * (b - a) for a, b in zip(before, backup)]
    return updated, (0.0, move - buy, -sell, move)


def learn(table, old, new):
    before = table.get(old.key, prior(old.key))
    after = table.get(new.key, prior(new.key))
    table[old.key], rewards = backup_values(old, new, before, after)
    return rewards


def record_signal(history, now, source):
    second = now // 1000 * 1000
    if not history or history[-1][0] != second:
        history.append([second, 0, 0, 0])
    history[-1][{"depth": 1, "trade": 2, "candle": 3}[source]] += 1


class Wallet:
    def __init__(self, saved=None):
        self.cash = START
        self.cost = self.fees = self.realized = 0.0
        self.closed = self.count = self.blocked = 0
        self.fills = []
        if saved:
            self.__dict__.update(saved)

    def execute(self, step, choices):
        held = int(self.cost > 0)
        target = choices[held]
        if held == target:
            return
        price = step.buy if target else step.sell
        value = SIZE * price
        fee = value * FEE_BP / 1e4
        net = None
        if target:
            if self.cash < value + fee:
                self.blocked += 1
                return
            self.cost = value + fee
            self.cash -= self.cost
        else:
            self.cash += value - fee
            net = value - fee - self.cost
            self.realized += net
            self.closed += 1
            self.cost = 0.0
        self.count += 1
        self.fees += fee
        self.fills.insert(0, dict(ms=step.ms, decision_ms=step.decision_ms,
                                  source=step.source, key=step.key,
                                  side="BUY" if target else "SELL",
                                  price=price, fee=fee, net=net))
        del self.fills[30:]

    def report(self, mid):
        qty = SIZE if self.cost else 0.0
        return {**vars(self), "qty": qty,
                "equity": self.cash + qty * mid if mid else None,
                "open": qty * mid - self.cost if mid else None}


def sign(x):
    return int(x > 0) - int(x < 0)


class Experiment:
    def __init__(self, now, saved=None, *, comparison=None, horizons=None):
        if saved is not None and saved.get("version") != VERSION:
            raise ValueError("incompatible paper checkpoint")
        self.comparison = comparison
        self.horizons = horizons
        self.data = {k: v for k, v in saved.items() if k not in ("comparison", "horizons")} if saved is not None else dict(
            version=VERSION, started=now, q={}, updates=0, books=0, prints=0,
            candles=0, events=0, signals=0, samples=0, gaps=0,
            book_id=0, trade_id=0, trade_ms=0, close_ms=0,
            by_source={"depth": 0, "trade": 0, "candle": 0})
        self.online = Wallet(self.data.get("online"))
        self.frozen = Wallet(self.data.get("frozen"))
        self.bars = deque(self.data.get("bars", []), maxlen=HISTORY)
        self.signals = deque(self.data.get("entry_signals", []), maxlen=HISTORY + 2)
        self.reset()

    def reset(self):
        if self.horizons:
            self.horizons.suspend()
        if self.comparison:
            self.comparison.suspend()
        self.bids = self.asks = []
        self.tape = deque(maxlen=24)
        self.flow = deque()
        self.bar_run = 0
        self.book_ms = self.print_ms = self.bar_ms = self.sample_ms = 0
        self.previous = self.pending = self.reading = None

    def checkpoint(self):
        return {**self.data, "online": vars(self.online), "frozen": vars(self.frozen),
                **({"horizons": self.horizons.checkpoint()} if self.horizons else {}),
                **({"comparison": self.comparison.checkpoint()} if self.comparison else {}),
                "bars": list(self.bars), "entry_signals": list(self.signals)}

    @property
    def fill_count(self):
        return (self.online.count + self.frozen.count
                + (self.horizons.fill_count if self.horizons else 0)
                + (self.comparison.fill_count if self.comparison else 0))

    def _pause(self):
        self.pending = self.previous = self.reading = None
        if self.horizons:
            self.horizons.suspend()
        if self.comparison:
            self.comparison.suspend()

    def waiting(self, now):
        if not self.book_ms or not 0 <= now - self.book_ms <= 1000:
            return "Waiting for fresh depth"
        if not self.print_ms or not -CLOCK_SKEW_MS <= now - self.print_ms <= 15000:
            return "Waiting for a fresh trade"
        if not self.bar_ms or not -CLOCK_SKEW_MS <= now - self.bar_ms <= 2500 or self.bar_run < 6:
            return "Waiting for six consecutive closed seconds"
        return ""

    def ingest(self, message, now):
        stream, payload = message["stream"], message["data"]
        d = self.data
        if self.waiting(now):
            self._pause()
        if stream == BOOK:
            seq = int(payload["lastUpdateId"])
            if seq <= d["book_id"]:
                return
            bids, asks = side(payload["bids"], True), side(payload["asks"], False)
            if bids[0][0] >= asks[0][0]:
                raise ValueError("crossed depth")
            self.bids, self.asks = bids, asks
            d["book_id"], self.book_ms = seq, now
            d["books"] += 1
            source = "depth"
        elif stream == TRADE and payload["s"] == SYMBOL and payload["e"] == "trade":
            seq, stamp = int(payload["t"]), int(payload["T"])
            if seq <= d["trade_id"]:
                return
            check_time("trade", now, stamp)
            if stamp < d["trade_ms"]:
                raise FeedGap("trade time reversed")
            if self.print_ms and seq != d["trade_id"] + 1:
                raise FeedGap("missing trade")
            if type(payload["m"]) is not bool:
                raise ValueError("missing aggressor side")
            px, qty = positive(payload["p"]), positive(payload["q"])
            signed = -qty if payload["m"] else qty
            self.flow.append((stamp, signed))
            self.tape.appendleft([stamp, px, signed])
            d["trade_id"], d["trade_ms"], self.print_ms = seq, stamp, stamp
            d["prints"] += 1
            source = "trade"
        elif stream == BAR and payload["s"] == SYMBOL and payload["e"] == "kline":
            k = payload["k"]
            if k["x"] is not True or int(k["T"]) <= d["close_ms"]:
                return
            stamp = int(k["T"])
            if (k["i"] != "1s" or k["s"] != SYMBOL or stamp % 1000 != 999
                    or stamp - int(k["t"]) != 999):
                raise ValueError("invalid closed candle")
            check_time("candle", now, stamp)
            op, hi, lo, cl = [positive(k[key]) for key in "ohlc"]
            if not lo <= min(op, cl) <= max(op, cl) <= hi:
                raise ValueError("invalid candle range")
            self.bar_run = self.bar_run + 1 if stamp == self.bar_ms + 1000 else 1
            self.bars.append([int(k["t"]), op, hi, lo, cl])
            d["close_ms"], self.bar_ms = stamp, stamp
            d["candles"] += 1
            source = "candle"
        else:
            raise ValueError("unexpected stream")

        while self.flow and self.flow[0][0] < now - 3000:
            self.flow.popleft()
        if self.waiting(now):
            self._pause()
            return
        if source == "depth":
            self._settle(now)
        self._evaluate(now, source)
        if self.horizons:
            self.horizons.observe(now, source, self.bids, self.asks,
                                  self.tape[0] if source == "trade" else None)

    def _settle(self, now):
        step = self.pending
        if not step or now - step.decision_ms < LATENCY_MS:
            return
        self.pending = None
        buy, sell = vwap(self.asks), vwap(self.bids)
        if now - step.decision_ms > 1000 or not buy or not sell:
            self.previous = None
            if self.comparison:
                self.comparison.cancel()
            self.data["gaps"] += 1
            return
        step.ms, step.buy, step.sell = now, buy, sell
        step.mid = (self.bids[0][0] + self.asks[0][0]) / 2
        if self.previous and 0 < now - self.previous.ms <= 2000:
            rewards = learn(self.data["q"], self.previous, step)
            self.data["updates"] += 1
            self.data["last_update"] = dict(ms=now, key=self.previous.key,
                                            from_ms=self.previous.ms, rewards=rewards)
        self.previous = step
        self.online.execute(step, step.online)
        self.frozen.execute(step, step.frozen)
        if self.comparison:
            self.comparison.settle(step)

    def _evaluate(self, now, source):
        d = self.data
        bid = sum(q for _, q in self.bids)
        ask = sum(q for _, q in self.asks)
        net = math.fsum(q for _, q in self.flow)
        move = self.bars[-1][4] - self.bars[-6][4]
        key = "".join(str(sign(x) + 1) for x in (bid - ask, net, move))
        q = d["q"].get(key, prior(key))
        choice = targets(q)
        d["events"] += 1
        self.reading = dict(ms=now, key=key, source=source, q=q,
                            depth=(bid - ask) / (bid + ask), flow=net, move=move,
                            entry=bool(choice[0]), exit=not choice[1])
        if choice[0]:
            # Lossless counts per receipt second for chart aggregation. Every
            # qualifying event counts, even when an earlier fill is pending.
            d["signals"] += 1
            record_signal(self.signals, now, source)
        sample = not self.pending and now - self.sample_ms >= SAMPLE_MS
        if sample:
            self.pending = Step(key, now, source, choice, targets(prior(key)))
            self.sample_ms = now
            d["samples"] += 1
            d["by_source"][source] += 1
        if self.comparison:
            self.comparison.observe(self.reading, self.bids, self.asks, self.flow, sample,
                                    self.tape[0] if source == "trade" else None)

    def snapshot(self, now, error=""):
        status = error or self.waiting(now)
        d = self.data
        mid = None if status else (self.bids[0][0] + self.asks[0][0]) / 2
        return {**({"horizons": self.horizons.report(now, mid)} if self.horizons else {}),
                **{k: v for k, v in d.items() if k not in
                   ("q", "online", "frozen", "bars", "entry_signals")},
                "ms": now, "waiting": status, "mid": mid, "book_ms": self.book_ms,
                "size": SIZE, "fee_bp": FEE_BP, "start_cash": START,
                "latency_ms": LATENCY_MS, "sample_ms": SAMPLE_MS,
                "states": len(d["q"]), "reading": self.reading if not status else None,
                "bids": self.bids if not status else [], "asks": self.asks if not status else [],
                "tape": list(self.tape), "bars": list(self.bars),
                "entry_signals": [r for r in self.signals if r[0] > now - HISTORY * 1000],
                "online": self.online.report(mid), "frozen": self.frozen.report(mid),
                **({"comparison": self.comparison.report(now, mid)} if self.comparison else {})}
