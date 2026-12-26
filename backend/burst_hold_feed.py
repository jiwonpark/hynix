"""Public Binance candles only. Isolated from the execution process and credentials."""

import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np

HOME = Path(__file__).resolve().parent
CACHE = Path(os.environ.get("BURST_HOLD_DATA", HOME / "data" / "burst_hold"))
SYMBOLS = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT", "DOGEUSDT")
DAYS = 656


def public(resource, **params):
    url = "https://fapi.binance.com/fapi/v1/" + resource + "?" + urllib.parse.urlencode(params)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=12) as response:
                rows = json.load(response)
            if not isinstance(rows, list):
                raise TypeError("Unexpected market response")
            return rows
        except urllib.error.HTTPError as exc:
            if exc.code < 500:
                raise
        except OSError:
            if attempt == 2:
                raise
        time.sleep(2**attempt)
    raise ValueError("Public data unavailable")


def save(path, values):
    tmp = path.with_suffix(".tmp")
    with tmp.open("wb") as f:
        np.save(f, values, allow_pickle=False)
    tmp.replace(path)


def update(symbol, end, days=DAYS):
    path = CACHE / (symbol + ".npy")
    first = end - days * 86400
    if path.exists():
        old = np.load(path, allow_pickle=False)
        old = old[(old[:, 0] >= first) & (old[:, 0] < end)]

    else:
        old = np.empty((0, 9))
    nxt = first
    parts = []
    pages = 0
    while nxt < end:
        if len(old) and nxt == old[0, 0]:
            parts.append(old)
            nxt = int(old[-1, 0]) + 300
            continue
        stop = int(old[0, 0]) if len(old) and nxt < old[0, 0] else end
        data = public(
            "klines",
            symbol=symbol,
            interval="5m",
            startTime=nxt * 1000,
            endTime=stop * 1000 - 1,
            limit=min(1000, (stop - nxt) // 300),
        )
        block = np.asarray(
            [[int(row[0]) / 1000, *row[1:6], row[7], row[9], row[10]] for row in data], dtype="f8"
        )
        if not len(block) or not np.array_equal(block[:, 0], nxt + np.arange(len(block)) * 300):
            raise ValueError(f"{symbol} missing candles at {nxt}")
        if (
            not np.isfinite(block).all()
            or block[:, 1:5].min() <= 0
            or (block[:, 5:7] < block[:, 7:]).any()
            or block[:, 7:].min() < 0
        ):
            raise ValueError(f"{symbol} invalid OHLCV")
        parts.append(block)
        nxt = int(block[-1, 0]) + 300
        pages += 1
        if pages % 25 == 0 and stop == end:
            save(path, np.concatenate(parts))
        if nxt < end:
            time.sleep(0.32)
    full = np.concatenate(parts)
    if not np.array_equal(full[:, 0], np.arange(first, end, 300)):
        raise ValueError(f"Non-contiguous {symbol} history")
    if pages:
        save(path, full)
    fund = CACHE / (symbol + "-funding.npy")
    rates = np.load(fund, allow_pickle=False) if fund.exists() else np.empty((0, 3))
    rates = rates[(rates[:, 0] >= first) & (rates[:, 0] <= end)]
    if len(rates) and rates[0, 0] > first + 28800:
        rates = rates[:0]
    start = int(rates[-1, 0]) + 1 if len(rates) else first
    while start < end:
        rows = public(
            "fundingRate", symbol=symbol, startTime=start * 1000, endTime=end * 1000 + 999, limit=1000
        )
        if not rows:
            break
        batch = np.array(
            [[int(row["fundingTime"]) // 1000, row["fundingRate"], row["markPrice"]] for row in rows],
            dtype="f8",
        )
        if batch[0, 0] < start or not np.isfinite(batch).all() or batch[:, 2].min() <= 0:
            raise ValueError(f"Invalid funding {symbol}")
        rates = np.vstack((rates, batch))
        start = int(rates[-1, 0]) + 1
        if len(rows) < 1000:
            break
    gaps = np.diff(np.r_[first, rates[:, 0], end])
    if np.any(gaps > 28801) or np.any(gaps[1:-1] <= 0):
        raise ValueError(f"Funding gap {symbol}")
    save(fund, rates)
    print(symbol, len(full), "completed 5m candles through", end, len(rates), "funding records", flush=True)


def refresh(end):
    CACHE.mkdir(exist_ok=True, parents=True)
    for sym in SYMBOLS:
        update(sym, end)


if __name__ == "__main__":
    refresh(int(time.time() // 3600) * 3600)
