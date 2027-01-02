"""Public, per-scan Lighter snapshots and historical settlements for paper shorts."""
from __future__ import annotations

import asyncio
import logging
import math
import threading
import time

LOG = logging.getLogger("skhynix-daemon")
HOUR = 3_600_000
SOURCE = "LIGHTER_BOOK"
LEGACY = {"LIGHTER_0BP (BN fut proxy)", "LIGHTER_SPOT_PROXY"}
WS = "wss://mainnet.zklighter.elliot.ai/stream"
RATES = "https://mainnet.zklighter.elliot.ai/api/v1/funding-rates"
FUNDINGS = "https://mainnet.zklighter.elliot.ai/api/v1/fundings"


def _number(raw):
    try:
        x = float(raw)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def update_book(previous, msg):
    """Apply a contiguous delta in place. Discard the connection on any gap."""
    data = msg["order_book"]
    nonce, stamp = int(data["nonce"]), int(msg["timestamp"])
    if data["code"] != 0 or nonce < 0:
        raise ValueError("bad book response")
    if msg["type"] == "subscribed/order_book":
        book = {"bid": {}, "ask": {}}
    elif (previous and msg["type"] == "update/order_book"
          and int(data["begin_nonce"]) == previous["nonce"] <= nonce):
        book = previous
    else:
        raise ValueError("book sequence gap")
    for side in ("bid", "ask"):
        for level in data[side + "s"]:
            price, size = _number(level.get("price")), _number(level.get("size"))
            if not price or price < 0 or size is None or size < 0:
                raise ValueError("invalid price or size")
            if size:
                book[side][price] = size
            else:
                book[side].pop(price, None)
        # Each subscription starts at 100 levels. Bound drift on long-lived
        # connections, retaining a buffer beyond the 50 levels used for fills.
        if len(book[side]) > 200:
            prices = sorted(book[side], reverse=side == "bid")[:100]
            book[side] = {p: book[side][p] for p in prices}
    book.update(nonce=nonce, book_ms=stamp)
    return book


class LighterBooks:
    """One read-only public stream shared by all inventory accounts."""

    def __init__(self, stop, window=None):
        self.window = window
        self.stop = stop
        self.lock = threading.Lock()
        self.ready = threading.Event()
        self.markets = {}
        self.books = {}
        self.thread = None

    def subscribe(self, markets):
        with self.lock:
            if self.markets != markets:
                self.markets = markets.copy()
                self.books.clear()
                self.ready.clear()
                if self.window:
                    self.window.reset("lighter")
            if markets and (self.thread is None or not self.thread.is_alive()):
                self.thread = threading.Thread(target=self._run, name="lighter-paper", daemon=True)
                self.thread.start()

    def _run(self):
        delay = 2
        while not self.stop.is_set():
            started = time.monotonic()
            try:
                asyncio.run(self._listen(self.markets))
                delay = 2
            except Exception as exc:
                LOG.warning("Lighter paper stream reconnecting (%s)", type(exc).__name__)
                delay = 2 if time.monotonic()-started > 60 else min(delay*2, 40)
            finally:
                with self.lock:
                    self.books.clear()
                    self.ready.clear()
                    if self.window:
                        self.window.reset("lighter")
            if not self.markets or self.stop.wait(delay):
                return

    async def _listen(self, markets):
        import aiohttp
        async with aiohttp.ClientSession() as session, session.ws_connect(WS) as socket:
            for mid in markets.values():
                await socket.send_json({"type": "subscribe", "channel": f"order_book/{mid}"})
            start = time.monotonic()
            while not self.stop.is_set() and markets is self.markets:
                msg = await socket.receive_json(timeout=5)
                kind = msg.get("type")
                if kind == "ping":
                    await socket.send_json({"type": "pong"})
                elif kind in ("subscribed/order_book", "update/order_book"):
                    mid = int(msg["channel"].split(":")[-1])
                    with self.lock:
                        try:
                            if markets is not self.markets:
                                return
                            raw = self.books[mid] = update_book(self.books.get(mid), msg)
                            if self.window:
                                # Deltas mutate both sides in place. Freeze them before the next one.
                                frozen = dict(raw, bid=raw["bid"].copy(), ask=raw["ask"].copy())
                                self.window.put("lighter", mid, raw["book_ms"], frozen,
                                                int(time.time()*1000), initial=kind == "subscribed/order_book")
                        except Exception:
                            self.books.pop(mid, None)
                            raise
                        if len(self.books) == len(markets):
                            self.ready.set()
                elif "error" in msg:
                    raise ValueError("subscription error")
                if not self.ready.is_set() and time.monotonic() - start > 10:
                    raise ValueError("incomplete subscription")

    def snapshot(self, markets, rates, fx, now, versions=None):
        result = {}
        with self.lock:
            for sym, mid in markets.items():
                raw = self.books.get(mid) if versions is None else versions.get(mid, (0, None))[1]
                if not raw or sym not in rates:
                    continue
                rate, stamp = rates[sym]
                if not (0 <= now-raw["book_ms"] <= 30_000 and 0 <= now-stamp <= 10_000):
                    continue
                levels = {s: [(p * fx, q) for p, q in sorted(raw[s].items(), reverse=s=="bid")[:50]]
                          for s in ("bid", "ask")}
                if not levels["bid"] or not levels["ask"] or levels["bid"][0][0] >= levels["ask"][0][0]:
                    continue
                result[sym] = dict(levels, market_id=mid, book_ms=raw["book_ms"], funding_ms=stamp,
                                   usdc_usdt=fx, funding_1h_pct=rate)
        return result


def short_payments(rows, first, last):
    """One signed USDC amount per base coin and settlement hour. Direction is payer."""
    payments = {}
    for row in rows:
        hour = int(row["timestamp"]) * 1000
        amount = _number(row.get("value"))
        side = row.get("direction")
        if first <= hour <= last and hour % HOUR == 0 and amount is not None and amount >= 0:
            if side in ("long", "short") or amount == 0:
                payments[hour] = amount if side == "long" else -amount
    return payments


def current_rates(rows, markets, stamp):
    rates = {}
    for r in rows:
        symbol = r.get("symbol")
        value = _number(r.get("rate"))
        if (r.get("exchange") == "lighter" and symbol in markets
                and markets[symbol] == r.get("market_id") and value is not None):
            # REST reports decimal 8h equivalent. Websocket current_funding_rate
            # and the settlement API use hourly percentage points.
            rates[symbol] = (round(value * 100 / 8, 8), stamp)
    return rates


async def _rates(session, markets, result):
    async with session.get(RATES) as response:
        response.raise_for_status()
        raw = await response.json()
        result.update(current_rates(raw["funding_rates"], markets, int(time.time()*1000)))


async def _history(session, sym, mid, first, last, result):
    # Catch up in bounded pages after downtime. No estimates across missing hours.
    end = min(first + 95 * HOUR, last)
    params = dict(market_id=mid, resolution="1h", start_timestamp=first//1000-1,
                  end_timestamp=end//1000+1, count_back=(end-first)//HOUR+1)
    async with session.get(FUNDINGS, params=params) as response:
        response.raise_for_status()
        payload = await response.json()
        result[sym] = short_payments(payload["fundings"], first, end)


async def fetch_funding(markets, due):
    """No exchange credentials. Share each symbol's funding query across all books."""
    import aiohttp

    rates, payments = {}, {}
    hour = int(time.time() * 1000) // HOUR * HOUR
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=8)) as session:
        jobs = [_rates(session, markets, rates)]
        jobs.extend(_history(session, sym, markets[sym], first, hour, payments)
                    for sym, first in due.items() if first <= hour and sym in markets)
        try:
            results = await asyncio.wait_for(asyncio.gather(*jobs, return_exceptions=True), 4)
            errors = [e for e in results if isinstance(e, Exception)]
            if errors:
                LOG.warning("Lighter paper feed: %d batches failed (%s)", len(errors), type(errors[0]).__name__)
        except asyncio.TimeoutError:
            LOG.warning("Lighter paper snapshot deadline reached")
    return rates, payments
