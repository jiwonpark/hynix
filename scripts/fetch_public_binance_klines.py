#!/usr/bin/env python3
"""Download completed public Binance Futures candles for offline research.

The downloader uses only the unauthenticated market-data endpoint.  It has no
exchange credentials and no order capability.  Pages are de-duplicated and the
result is written as the raw Binance kline JSON expected by the research tools.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from pathlib import Path
from typing import Any, Dict, List

import requests


API_URL = "https://fapi.binance.com/fapi/v1/klines"
INTERVAL_MS: Dict[str, int] = {
    "1m": 60_000,
    "5m": 5 * 60_000,
    "1h": 60 * 60_000,
    "4h": 4 * 60 * 60_000,
    "1d": 24 * 60 * 60_000,
    "1w": 7 * 24 * 60 * 60_000,
}


def parse_time(value: str) -> int:
    """Parse an ISO-8601 time or millisecond epoch."""
    if value.isdigit():
        return int(value)
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return int(parsed.timestamp() * 1000)


def fetch_interval(
    session: requests.Session,
    *,
    symbol: str,
    interval: str,
    start_ms: int,
    end_ms: int,
    page_limit: int,
) -> List[List[Any]]:
    rows: Dict[int, List[Any]] = {}
    cursor = start_ms
    while cursor <= end_ms:
        response = session.get(
            API_URL,
            params={
                "symbol": symbol,
                "interval": interval,
                "startTime": cursor,
                "endTime": end_ms,
                "limit": page_limit,
            },
            timeout=30,
        )
        if response.status_code in {418, 429}:
            wait_seconds = max(1.0, float(response.headers.get("Retry-After", "2")))
            time.sleep(wait_seconds)
            continue
        response.raise_for_status()
        page = response.json()
        if not isinstance(page, list):
            raise ValueError(f"Unexpected Binance response for {interval}: {page!r}")
        if not page:
            break
        for row in page:
            if len(row) < 7:
                raise ValueError(f"Malformed {interval} kline: {row!r}")
            open_time = int(row[0])
            close_time = int(row[6])
            if open_time >= start_ms and close_time <= end_ms:
                rows[open_time] = row
        next_cursor = int(page[-1][0]) + INTERVAL_MS[interval]
        if next_cursor <= cursor:
            raise RuntimeError(f"Binance {interval} pagination did not advance")
        cursor = next_cursor
        if len(page) < page_limit:
            break
    return [rows[key] for key in sorted(rows)]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="ETHUSDT")
    parser.add_argument("--intervals", nargs="+", choices=tuple(INTERVAL_MS), required=True)
    parser.add_argument("--start", required=True, help="ISO-8601 UTC time or epoch milliseconds")
    parser.add_argument("--end", required=True, help="ISO-8601 UTC time or epoch milliseconds")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--page-limit", type=int, default=1000)
    args = parser.parse_args()

    start_ms = parse_time(args.start)
    end_ms = parse_time(args.end)
    if end_ms <= start_ms:
        raise ValueError("--end must be after --start")
    page_limit = max(100, min(1500, args.page_limit))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    with requests.Session() as session:
        session.headers["User-Agent"] = "skhynix-offline-rsi-research/1.0"
        for interval in args.intervals:
            rows = fetch_interval(
                session,
                symbol=args.symbol.upper(),
                interval=interval,
                start_ms=start_ms,
                end_ms=end_ms,
                page_limit=page_limit,
            )
            output = args.output_dir / f"{args.symbol.upper()}-{interval}.json"
            output.write_text(json.dumps(rows, separators=(",", ":")) + "\n")
            first = int(rows[0][0]) if rows else None
            last_close = int(rows[-1][6]) if rows else None
            print(f"{interval}: rows={len(rows)} first={first} last_close={last_close} output={output}", flush=True)


if __name__ == "__main__":
    main()
