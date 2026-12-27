"""Offline only. Merge Tardis Binance Spot ETHUSDT CSVs by collector receipt time."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import heapq
import json
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

from .large_moves import DURATIONS, result
from .paper import CLOCK_SKEW_MS, LATENCY_MS, positive, side, vwap
from .sequence import Events, STEPS

SECOND = 1_000_000
STRIDE = 10
SOURCES = ("book_snapshot_25", "trades")
TRAIN = ("2025-12-01", *(f"2026-{m:02d}-01" for m in range(1, 6)))
VALID = ("2026-06-01",)
TEST = ("2026-07-01", "2026-08-01", "2026-09-01")
DATES = TRAIN + VALID + TEST


def stream(path, trade, midnight, stats):
    previous = seq = None
    rows = gaps = 0
    with gzip.open(path, "rb") as f:
        header = next(f).strip().split(b",")
        prefix = [b"exchange", b"symbol", b"timestamp", b"local_timestamp"]
        expected = ([b"id", b"side", b"price", b"amount"] if trade else
                    [f"{s}[{i}].{k}".encode() for i in range(10)
                     for s in ("asks", "bids") for k in ("price", "amount")])
        if header[:len(prefix + expected)] != prefix + expected:
            raise ValueError(f"unexpected schema in {path}")
        for line in f:
            fields = line.split(b",", 5 if trade else 4)
            t = int(fields[3])
            if fields[0] != b"binance" or fields[1] != b"ETHUSDT" or (
                    previous is not None and t < previous):
                raise ValueError(f"bad instrument or out-of-order receipt in {path} at {t}")
            if not midnight <= t < midnight + 86400*SECOND:
                continue
            gap = previous is not None and t - previous > (15 if trade else 1)*SECOND
            if trade:
                order = int(fields[4])
                gap |= seq is not None and order != seq+1
                seq = order
                lag = t//1000 - int(fields[2])//1000
                if not -CLOCK_SKEW_MS <= lag <= 2000:
                    gap = True
                    line = None
            rows += 1
            gaps += gap
            previous = t
            yield t, trade, gap, line
    if previous is None or midnight + 86400*SECOND - previous > 60*SECOND:
        raise ValueError(f"incomplete day in {path}")
    stats.update(rows=rows, gaps=gaps)


def book(line):
    fields = line.split(b",", 44)
    asks, bids = [side(((fields[i], fields[i+1]) for i in range(j, 44, 4)), j == 6)
                  for j in (4, 6)]
    if bids[0][0] >= asks[0][0]:
        raise ValueError("crossed historical book")
    return bids, asks


def window(rows):
    # The extra event supplies the preceding mid and elapsed time for row one.
    events = Events()
    for t, depth, print_row in rows:
        trade = None
        if print_row is not None:
            f = print_row.split(b",")
            signed = positive(f[7]) * {b"buy": 1, b"sell": -1}[f[5]]
            trade = int(f[2])//1000, positive(f[6]), signed
        if trade is None or events.levels is None:
            bids, asks = book(depth)
            mid = (bids[0][0] + asks[0][0])/2
        x = events.append(t//1000, mid, bids, asks, trade)
    return x


def decisions(events, midnight):
    """Yield fixed grid decisions with a future execution quote kept separate."""
    rows = deque(maxlen=STEPS+1)
    origin = midnight + 60*SECOND
    last_book = last_trade = generation = 0
    depth = pending = None
    for t, trade, gap, line in events:
        while t > origin:
            pending = None
            if (len(rows) == STEPS+1 and origin-last_book <= SECOND and
                    origin-last_trade <= 15*SECOND):
                pending = (origin, generation, window(rows))
            origin += STRIDE*SECOND
        if gap:
            rows.clear()
            generation += 1
            last_book = last_trade = 0
            depth = pending = None
        if line is None:
            continue
        if trade:
            last_trade = t
        else:
            depth, last_book = line, t
            if pending and t >= pending[0] + LATENCY_MS*1000:
                if t <= pending[0] + SECOND:
                    bids, asks = book(line)
                    buy, sell = vwap(asks), vwap(bids)
                    if buy and sell:
                        yield (*pending, t, buy, sell)
                pending = None
        if depth is not None:
            rows.append((t, depth, line if trade else None))


def labels(decision_rows):
    prior = {}
    for t, generation, x, fill, buy, sell in decision_rows:
        prior[t] = (generation, x, buy, sell)
        for i, h in enumerate(DURATIONS):
            start = t - h*SECOND
            entry = prior.get(start)
            if entry and entry[0] == generation:
                outcome, net = result(entry[2], entry[3], buy, sell)
                yield start, fill, entry[1], i, outcome, net
        for old in list(prior):
            if old <= t - max(DURATIONS)*SECOND:
                del prior[old]


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            sha.update(chunk)
    return sha.hexdigest()


def prepare(root, date):
    import numpy as np
    midnight = int(datetime.fromisoformat(date).replace(tzinfo=timezone.utc).timestamp())*SECOND
    stats = {}
    sources = []
    for kind in SOURCES:
        path = root / date / (kind + ".csv.gz")
        stats[kind] = dict(sha256=digest(path), bytes=path.stat().st_size)
        sources.append(stream(path, kind == "trades", midnight, stats[kind]))
    frames, samples = {}, []
    for t, end, x, i, y, net in labels(decisions(heapq.merge(*sources), midnight)):
        if t not in frames:
            frames[t] = np.asarray(x, dtype=np.float32)
        samples.append((t, end, i, y, net))
    stamps = sorted(frames)
    if not stamps or stamps[0] - midnight > 300*SECOND:
        raise ValueError(f"missing start of day {date}")
    features = np.stack([frames[t] for t in stamps])
    if not np.isfinite(features).all():
        raise ValueError("non-finite input")
    stats.update(date=date, windows=len(frames), labels=len(samples), stride_s=STRIDE)
    np.savez(root / (date + ".npz"), features=features, stamps=stamps, samples=samples,
             metadata=json.dumps(stats))
    print(date, stats["windows"], "windows", stats["labels"], "labels", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dates", nargs="*", default=DATES)
    args = parser.parse_args()
    for date in args.dates:
        prepare(args.root, date)
