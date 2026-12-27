"""Chronological held-out grid replay with live learning. Uses public archives only."""

from __future__ import annotations

import argparse
import heapq
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .encoder_training import PAIRS
from .fit_horizons import TEST, load
from .history import SECOND, SOURCES, decisions, stream
from .horizon_trial import HorizonTrial, load_bundle
from .large_moves import brier, pretrained_bundle
from .pretrain import auc
from .sequence import library
from .stages import load_stages, separate


def inputs_for_day(root, date, quotes):
    midnight = int(datetime.fromisoformat(date).replace(tzinfo=timezone.utc).timestamp()) * SECOND
    streams = [stream(root / date / (k + ".csv.gz"), k == "trades", midnight, {}) for k in SOURCES]
    count = 0
    for t, generation, x, fill, buy, sell in decisions(heapq.merge(*streams), midnight):
        if count == len(quotes) or t != int(quotes[count][0]):
            continue
        if (t, generation, fill, buy, sell) != tuple(quotes[count]):
            raise ValueError("archive quotes do not match feature cache")
        count += 1
        yield t, generation, x, fill, buy, sell
    if count != len(quotes):
        raise ValueError("archive missing cached decisions")


def mean_error(pairs):
    return sum((p - y) ** 2 for p, y in pairs) / len(pairs) if pairs else None


def metrics(rows):
    n = len(rows)
    data = {
        "n": n,
        "classes": [sum(row["outcome"] == y for row in rows) for y in (0, 1, 2)],
        "scores": {},
    }
    for key in PAIRS:
        calls = [(row["calls"][key], row["outcome"]) for row in rows]
        m = [(separate(p)[0], y != 2) for p, y in calls]
        d = [(separate(p)[1], y == 0) for p, y in calls if y != 2]
        data["scores"][key] = dict(
            move_auc=auc(m),
            direction_auc=auc(d),
            move_brier=mean_error(m),
            direction_brier=mean_error(d),
            brier=sum(brier(p, y) for p, y in calls) / n if n else None,
            correct=sum(0.5 if p == 0.5 else int((p > 0.5) == y) for p, y in d),
        )
    return data


def replay(trial, rows, channels):
    checks = {h: [] for h in trial.tuning.heads}
    last = None
    for j, (t, seg, x, fill, ask, bid) in enumerate(rows):
        if seg != last:
            trial.suspend()
        last = seg
        context = tuple(map(float, channels["gru"][j, 8:]))
        features = trial.encoders.features(x, context)
        for key in features:
            if not np.allclose(features[key], channels[key][j], rtol=1e-7, atol=1e-9):
                raise ValueError("cached and reconstructed encoder inputs differ")
        # Forecast first. Previously issued outcomes at this grid point can
        # only teach after their delayed quotes have arrived.
        trial.predict(t // 1000, x, context, features)
        trial.settle(fill // 1000, [(bid, 1.0)], [(ask, 1.0)])
        for h, head in trial.tuning.heads.items():
            r = head.data["last"]
            if r and (not checks[h] or checks[h][-1] is not r):
                checks[h].append(r)
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("cache", type=Path)
    parser.add_argument("binary", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    base = pretrained_bundle()
    bundle = load_bundle(base)
    stages = load_stages(bundle)
    lib = library(args.binary.resolve())
    result = {"days": {}, "all": {}, "continuous": {}}
    all_checks = {h: [] for h in bundle["stats"]}
    for date, quotes, channels in load(args.cache, TEST, base["id"], {}):
        # Reset all parameters, queues and wallets between non-adjacent days.
        trial = HorizonTrial(lib, base, bundle, stages=stages, tune=True)
        checks = replay(trial, inputs_for_day(args.archive, date, quotes), channels)
        for h, rows in checks.items():
            all_checks[h].extend(rows)
        s = trial.tuning.stats
        result["days"][date] = dict(
            grid=len(quotes),
            issued=s["issued"],
            signals=s["signals"],
            wallets={
                k: dict(fills=w.count, closed=w.closed, realized=w.realized, open=bool(w.cost))
                for k, w in trial.tuning.wallets.items()
            },
            scores={h: metrics(rows) for h, rows in checks.items()},
            encoders=trial.adaptive.stats,
        )
        print(
            date,
            s["issued"],
            "issued",
            sum(s["signals"].values()),
            "signals",
            trial.tuning.fill_count,
            "fills",
            flush=True,
        )
    for h, rows in all_checks.items():
        result["all"][h] = metrics(rows)
        result["continuous"][h] = metrics([r for r in rows if not r["interrupted"]])
        if result["all"][h]["classes"] != stages["heldout"][h]["checks"]:
            raise ValueError("scored windows differ from the locked historical comparison")
    args.output.write_text(json.dumps(result, allow_nan=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
