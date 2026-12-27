"""Compact per-day features and executable endpoints. No future quotes in inputs."""

from __future__ import annotations

import argparse
import heapq
import json
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .history import DATES, SECOND, SOURCES, STRIDE, book, decisions, digest, stream
from .large_moves import pretrained_bundle
from .multiscale import Context, Encoders
from .sequence import NETWORKS, library

TRAIN, VALID = DATES[:-1], DATES[-1:]
TEST = ("2026-10-01", "2026-11-01", "2026-12-01")
ALL = TRAIN + VALID + TEST


def with_context(events, contexts):
    context = Context()
    sec = last_book = None
    for t, trade, gap, line in events:
        current = t // SECOND
        if current != sec:
            if last_book is not None:
                context.add_book(sec, *book(last_book))
            last_book = None
            sec = current
            if sec % STRIDE == 0:
                contexts[sec] = context.features(sec)
        if line is not None:
            if trade:
                side, _, qty = line.rsplit(b",", 3)[1:]
                context.add_trade(sec, float(qty) * {b"buy": 1, b"sell": -1}[side])
            else:
                last_book = line
        yield t, trade, gap, line


def prepare(job):
    root, binary, output, date = job
    base = pretrained_bundle()
    encoders = Encoders(library(binary), base)
    midnight = int(datetime.fromisoformat(date).replace(tzinfo=timezone.utc).timestamp()) * SECOND
    stats = dict(date=date, base=base["id"], stride_s=STRIDE)
    sources = []
    for kind in SOURCES:
        path = root / date / (kind + ".csv.gz")
        stats[kind] = dict(sha256=digest(path), bytes=path.stat().st_size)
        sources.append(stream(path, kind == "trades", midnight, stats[kind]))
    contexts, quotes = {}, []
    channels = {k: [] for k in NETWORKS}
    feed = with_context(heapq.merge(*sources), contexts)
    for t, generation, x, fill, buy, sell in decisions(feed, midnight):
        # A quiet second with no events can still have a valid delayed fill.
        # Earlier origin would then be missing from the context grid.
        context = contexts.pop(t // SECOND, None)
        if context is None:
            continue
        quotes.append((t, generation, fill, buy, sell))
        for k, row in encoders.features(x, context).items():
            channels[k].append(row)
    if not quotes or quotes[0][0] - midnight > 300 * SECOND:
        raise ValueError("missing beginning of day")
    stats["endpoints"] = len(quotes)
    np.savez(output / (date + ".npz"), quotes=quotes, metadata=json.dumps(stats), **channels)
    print(date, len(quotes), "executable endpoints", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("binary", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("dates", nargs="*", default=ALL)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        list(
            pool.map(
                prepare, [(args.root, args.binary.resolve(), args.output, day) for day in args.dates]
            )
        )
