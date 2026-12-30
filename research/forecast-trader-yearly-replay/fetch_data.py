"""Fetch and cache 5.6-year (2021-06-01 .. 2026-12-30 UTC) Binance Futures klines & 8h funding.

Downloads exact 4h and 1d klines plus historical 8h funding rates for the 5-coin
4h Quant Trader universe (BTC, ETH, SOL, XRP, DOGE) into compact `.npz` files under
`research/forecast-trader-yearly-replay/cache/`.

Warmup begins 2021-06-01 00:00 UTC (214d = 1,284 completed 4h bars before 2022-01-01
00:00 UTC), giving the full 1,000-sample rolling Causal Ridge training window plus
indicator warmup before the 2022 calendar year begins.
"""

from __future__ import annotations

import gzip
import http.client
import json
import ssl
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

HERE = Path(__file__).resolve().parent
CACHE_DIR = HERE / "cache"
COINS: Tuple[str, ...] = ("BTC", "ETH", "SOL", "XRP", "DOGE")

# Warmup begins 2021-06-01 00:00 UTC (214d = 1,284 4H bars before 2022-01-01 00:00 UTC).
# End boundary is 2026-12-30 00:00 UTC (= 2026-12-30 09:00 KST) — exact completed-day cut.
START_MS = int(datetime(2021, 6, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
END_MS = int(datetime(2026, 12, 30, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)

FAPI_KLINES = "https://fapi.binance.com/fapi/v1/klines"
FAPI_FUNDING = "https://fapi.binance.com/fapi/v1/fundingRate"
SSL_CTX = ssl.create_default_context()


def _get_json(url: str, retries: int = 6, timeout: float = 25.0):
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "SKHynix-ForecastYearlyReplay/1.0", "Accept-Encoding": "gzip"},
            )
            with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip" or raw[:2] == b"\x1f\x8b":
                    raw = gzip.decompress(raw)
                return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last_err = exc
            if exc.code in (418, 429):
                ra = exc.headers.get("Retry-After") if exc.headers else None
                wait = max(12.0, float(ra) + 1.0) if (ra and ra.isdigit()) else min(45.0, 12.0 * (attempt + 1))
            else:
                wait = min(10.0, 0.5 * (2 ** attempt))
            time.sleep(wait)
        except (
            urllib.error.URLError,
            http.client.HTTPException,
            TimeoutError,
            OSError,
            ValueError,
        ) as exc:
            last_err = exc
            wait = min(10.0, 0.5 * (2 ** attempt))
            time.sleep(wait)
    raise RuntimeError(f"Failed fetching {url}: {last_err}")


def fetch_klines_range(symbol: str, interval: str, step_ms: int, start_ms: int, end_ms: int, workers: int = 3) -> np.ndarray:
    """Parallel paginated fetch returning float64 array [open_ms, close_ms, o, h, l, c, v]."""
    chunk_span = 1500 * step_ms
    chunks: List[Tuple[int, int]] = []
    cur = start_ms
    while cur < end_ms:
        nxt = min(end_ms - 1, cur + chunk_span - 1)
        chunks.append((cur, nxt))
        cur += chunk_span

    def _one(bounds: Tuple[int, int]) -> List[List]:
        s_ms, e_ms = bounds
        url = f"{FAPI_KLINES}?symbol={symbol}&interval={interval}&startTime={s_ms}&endTime={e_ms}&limit=1500"
        time.sleep(0.08)
        return _get_json(url) or []

    dedup: Dict[int, Tuple[int, int, float, float, float, float, float]] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = [pool.submit(_one, ch) for ch in chunks]
        for fut in as_completed(futs):
            for r in fut.result():
                oms = int(r[0])
                cms = int(r[6])
                if oms < start_ms or oms >= end_ms:
                    continue
                dedup[oms] = (oms, cms, float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5]))

    ordered = [dedup[k] for k in sorted(dedup)]
    if not ordered:
        raise RuntimeError(f"No klines returned for {symbol} {interval}")
    arr = np.array(ordered, dtype=np.float64)
    diffs = np.diff(arr[:, 0])
    gaps = int(np.sum(diffs != step_ms))
    if gaps > 0:
        print(f"  [warn] {symbol} {interval}: {gaps} non-standard step(s) across {len(arr)} bars", flush=True)
    return arr


def fetch_funding_range(symbol: str, start_ms: int, end_ms: int) -> Tuple[np.ndarray, np.ndarray]:
    """Sequential paginated fetch of historical 8h funding rates."""
    times: List[int] = []
    rates: List[float] = []
    cur = start_ms
    while cur < end_ms:
        url = f"{FAPI_FUNDING}?symbol={symbol}&startTime={cur}&endTime={end_ms}&limit=1000"
        rows = _get_json(url) or []
        if not rows:
            break
        for r in rows:
            ft = int(r["fundingTime"])
            if ft < start_ms or ft > end_ms:
                continue
            times.append(ft)
            rates.append(float(r["fundingRate"]))
        last_ft = int(rows[-1]["fundingTime"])
        if last_ft <= cur or len(rows) < 1000:
            break
        cur = last_ft + 1
    seen: Dict[int, float] = {}
    for ft, rt in zip(times, rates):
        seen[ft] = rt
    keys = sorted(seen)
    return np.array(keys, dtype=np.int64), np.array([seen[k] for k in keys], dtype=np.float64)


def fetch_coin(coin: str, force: bool = False) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    out_path = CACHE_DIR / f"{coin}.npz"
    if out_path.exists() and not force:
        print(f"[cache hit] {coin}: {out_path.name}", flush=True)
        return out_path
    t0 = time.time()
    sym = f"{coin}USDT"
    b4 = fetch_klines_range(sym, "4h", 4 * 3600 * 1000, START_MS, END_MS, workers=3)
    b1d = fetch_klines_range(sym, "1d", 24 * 3600 * 1000, START_MS, END_MS, workers=2)
    ft, fr = fetch_funding_range(sym, START_MS, END_MS)
    np.savez_compressed(out_path, b4=b4, b1d=b1d, fund_t=ft, fund_r=fr)
    print(
        f"[fetched] {coin:4s}: 4h={len(b4):5d} 1d={len(b1d):4d} fund={len(ft):5d} "
        f"({out_path.stat().st_size/1e6:.2f} MB in {time.time()-t0:.1f}s)",
        flush=True,
    )
    time.sleep(0.5)
    return out_path


def main() -> None:
    t0 = time.time()
    for coin in COINS:
        fetch_coin(coin)
    print(f"All {len(COINS)} coins cached in {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
