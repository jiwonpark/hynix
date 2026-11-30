#!/usr/bin/env python3
"""Compare causal no-MA Ridge horizons before execution-rule optimization.

The newest six months are reported separately and never participate in ranking.
This script reads candle snapshots only and cannot contact exchange endpoints.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import math
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend import causal_ridge
from scripts.research_eth_improvement import HALF_YEAR_SECONDS, correlation, fold_boundaries, load_rows, ranks


def alpha_metrics(
    signals: Sequence[Dict[str, Any]],
    bars: Sequence[Dict[str, Any]],
    start: int,
    end: int,
    horizon: int,
) -> Dict[str, float]:
    predicted: List[float] = []
    realized: List[float] = []
    signed: List[float] = []
    for signal in signals:
        idx = int(signal["index"])
        if idx < start or idx + horizon >= end:
            continue
        forecast = float(signal["expected_bps"])
        actual = math.log(float(bars[idx + horizon]["close"]) / float(bars[idx]["close"])) * 10_000.0
        predicted.append(forecast)
        realized.append(actual)
        signed.append((1.0 if forecast > 0 else -1.0) * actual)
    return {
        "rank_ic": correlation(ranks(predicted), ranks(realized)),
        "pearson": correlation(predicted, realized),
        "edge_bps": statistics.fmean(signed) if signed else 0.0,
        "count": float(len(predicted)),
    }


def sampled_forecasts(
    bars: Sequence[Dict[str, Any]],
    settings: Dict[str, Any],
    stride: int,
) -> List[Dict[str, Any]]:
    indicators, rows = causal_ridge.build_feature_rows(bars, settings)
    samples = causal_ridge.make_samples(bars, rows, indicators, settings)
    first_valid = next((idx for idx, row in enumerate(rows) if row is not None), 0)
    earliest = max(first_valid, int(settings["min_train_samples"]) + int(settings["horizon_bars"]))
    signals: List[Dict[str, Any]] = []
    cursor = 0
    for idx in range(earliest, len(bars), max(1, stride)):
        row = rows[idx]
        if row is None:
            continue
        while cursor < len(samples) and int(samples[cursor]["target_index"]) <= idx:
            cursor += 1
        eligible = samples[max(0, cursor - int(settings["train_window"])) : cursor]
        step = causal_ridge.forecast_step_from_eligible(bars, indicators, row, eligible, settings, idx)
        if step is not None:
            signals.append({"index": idx, "expected_bps": float(step["expected_bps"])})
    return signals


def evaluate(payload: Tuple[int, int, List[Dict[str, Any]], List[Dict[str, Any]], List[Tuple[int, int]], int]) -> Dict[str, Any]:
    horizon, stride, bars, daily_bars, folds, holdout_start = payload
    settings = {
        **causal_ridge.DEFAULT_SETTINGS,
        "horizon_bars": horizon,
        "train_window": 1000,
        "ridge_lambda": 400.0,
        "use_momentum": True,
        "use_macd": True,
        "use_rsi": True,
        "use_ma": False,
        "use_volatility": True,
        "use_confidence_gate": False,
        "use_expected_edge_gate": False,
        "use_daily_trend_filter": False,
        "entry_direction_mode": "two_way",
    }
    signals = sampled_forecasts(bars, settings, stride)
    development = alpha_metrics(signals, bars, folds[0][0], holdout_start, horizon)
    fold_rows = [alpha_metrics(signals, bars, start, end, horizon) for start, end in folds]
    holdout = alpha_metrics(signals, bars, holdout_start, len(bars), horizon)
    return {"horizon": horizon, "development": development, "folds": fold_rows, "holdout": holdout}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--four-hour", nargs="+", type=Path, required=True)
    parser.add_argument("--daily", nargs="+", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--stride", type=int, default=6, help="Evaluate every Nth 4h bar during horizon screening")
    args = parser.parse_args()

    bars = causal_ridge.parse_binance_klines(load_rows(args.four_hour), "4h")
    daily_bars = causal_ridge.parse_binance_klines(load_rows(args.daily), "1d")
    holdout_time = int(bars[-1]["time"]) - HALF_YEAR_SECONDS
    holdout_start = next(idx for idx, bar in enumerate(bars) if int(bar["time"]) >= holdout_time)
    folds = fold_boundaries(bars, int(bars[holdout_start]["time"]))
    horizons = (1, 2, 3, 4, 6, 9, 12)
    print(f"bars={len(bars)} folds={len(folds)} horizons={horizons} stride={args.stride}", flush=True)
    payloads = [(horizon, args.stride, bars, daily_bars, folds, holdout_start) for horizon in horizons]
    results: List[Dict[str, Any]] = []
    with concurrent.futures.ProcessPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {pool.submit(evaluate, payload): payload[0] for payload in payloads}
        for future in concurrent.futures.as_completed(futures):
            row = future.result()
            results.append(row)
            dev = row["development"]
            print(f"done h={row['horizon']} devIC={dev['rank_ic']:+.4f} edge={dev['edge_bps']:+.2f}bp", flush=True)
    results.sort(key=lambda row: row["development"]["rank_ic"], reverse=True)
    print("RANKED_ON_DEVELOPMENT")
    for row in results:
        dev = row["development"]
        holdout = row["holdout"]
        folds_ic = [round(item["rank_ic"], 4) for item in row["folds"]]
        positive_folds = sum(item["rank_ic"] > 0 for item in row["folds"])
        print(
            f"h={row['horizon']} devIC={dev['rank_ic']:+.4f} devPearson={dev['pearson']:+.4f} "
            f"devEdge={dev['edge_bps']:+.2f}bp positiveIC={positive_folds}/{len(folds_ic)} "
            f"foldIC={folds_ic} holdIC={holdout['rank_ic']:+.4f} holdEdge={holdout['edge_bps']:+.2f}bp"
        )


if __name__ == "__main__":
    main()
