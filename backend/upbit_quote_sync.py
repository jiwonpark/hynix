"""Continuous public book feeds and a single exchange-time cut for Kimchi paper trades."""
from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import threading
import time

LOG = logging.getLogger("skhynix-daemon")
URLS = {
    "upbit": "wss://api.upbit.com/websocket/v1",
    "spot": "wss://stream.binance.com:9443/stream",
    "futures": "wss://fstream.binance.com/public/stream",
}
# These are feed integrity limits, not strategy rules. An unchanged quote can
# remain firm on an uninterrupted subscription. Never advance its event time.
QUIET_MS = {"upbit": 300_000, "spot": 180_000, "futures": 90_000, "lighter": 30_000}
MAX_DELAY_MS = 1000
SETTLE_MS = 350


def clock_ms():
    return time.time_ns() // 1_000_000


class SyncUnavailable(RuntimeError):
    """A fresh cut failed. The connections can still be healthy on the next attempt."""


class QuoteWindow:
    """Keep the latest immutable books and one copy-on-write scan in progress."""

    def __init__(self):
        self.lock = threading.Lock()
        self.latest = {v: {} for v in QUIET_MS}
        self.progress = {v: 0 for v in QUIET_MS}
        self.pending_spot = {}
        self.confirmed_ms = {}
        self.cutoff = None
        self.frozen = None

    def reset(self, venue):
        with self.lock:
            if venue == "spot":
                self.pending_spot.clear()
            self.latest[venue].clear()
            self.progress[venue] = 0
            # A new connection cannot confirm the old one's final prices.
            self.frozen = None

    def pending(self, symbol, seq, stamp):
        with self.lock:
            if seq > self.pending_spot.get(symbol, (0,))[0]:
                self.pending_spot[symbol] = (seq, stamp)
                if self.frozen and stamp <= self.cutoff:
                    self.frozen["spot"].pop(symbol, None)

    def put(self, venue, symbol, event_ms, book, received_ms, *, initial=False):
        with self.lock:
            if venue == "spot" and symbol in self.pending_spot:
                if book["lastUpdateId"] >= self.pending_spot[symbol][0]:
                    del self.pending_spot[symbol]
                else:
                    return
            cache = self.latest[venue]
            # Subscription snapshots can describe a quiet market. Only timely
            # real-time messages confirm progress on the current connection.
            age = received_ms - event_ms
            if (not event_ms or age < -100 or age > (QUIET_MS[venue] if initial else MAX_DELAY_MS)
                    or event_ms < cache.get(symbol, (0,))[0]):
                cache.pop(symbol, None)
                if self.frozen:
                    self.frozen[venue].pop(symbol, None)
                return
            if not initial:
                self.progress[venue] = max(self.progress[venue], event_ms)
            cache[symbol] = (event_ms, book)
            if self.frozen and event_ms <= self.cutoff:
                self.frozen[venue][symbol] = cache[symbol]

    def begin(self):
        with self.lock:
            self.cutoff = clock_ms()
            self.frozen = {v: books.copy() for v, books in self.latest.items()}
            for sym in self.pending_spot:
                self.frozen["spot"].pop(sym, None)
            return self.cutoff

    def read(self, required):
        with self.lock:
            books, self.frozen = self.frozen, None
            if books is None:
                raise SyncUnavailable("Paper stream reset during synchronization")
            if not 0 <= clock_ms() - self.cutoff <= MAX_DELAY_MS:
                raise SyncUnavailable("Paper quote synchronization deadline exceeded")
            behind = [v for v in required if self.progress[v] < self.cutoff]
            if behind:
                raise SyncUnavailable("Waiting for synchronized " + ", ".join(behind) + " quotes")
            self.confirmed_ms = {v: self.progress[v] for v in required}
            return {v: {sym: point for sym, point in books[v].items()
                        if 0 <= self.cutoff - point[0] <= QUIET_MS[v]} for v in required}

    def capture(self, required):
        # Include late packets up to the cut, never a price from after it.
        cutoff = self.begin()
        time.sleep(SETTLE_MS / 1000)
        while clock_ms() - cutoff < MAX_DELAY_MS - 30:
            with self.lock:
                if all(self.progress[v] >= cutoff for v in required):
                    break
            time.sleep(.02)
        return cutoff, self.read(required)


class SpotPairs:
    """Binance spot partial depth lacks E. Its matching diff supplies E by update ID."""

    def __init__(self):
        self.pending = {}

    def match(self, sym, row):
        full = "lastUpdateId" in row
        seq = int(row["lastUpdateId" if full else "u"])
        pending = self.pending.setdefault(sym, {})
        other = pending.pop(seq, None)
        if other is None or full == ("lastUpdateId" in other):
            if len(pending) >= 4:
                pending.pop(next(iter(pending)))
            pending[seq] = row
            return None
        book, diff = (row, other) if full else (other, row)
        return int(diff["E"]), book


# A busy feed sends thousands of levels between scans. Keep Binance messages
# serialized until the cut to avoid allocating (and collecting) all of them.
_STREAM = re.compile(r'"stream"\s*:\s*"([^"@]+)usdt@')
_FIELDS = re.compile(r'"(E|u|lastUpdateId)"\s*:\s*(\d+)')


def binance_header(message):
    stream = _STREAM.search(message)
    if not stream:
        if "result" in json.loads(message):
            return None, None
        raise ValueError("missing stream")
    fields = {k: int(v) for k, v in _FIELDS.findall(message, 0, 400)}
    if "lastUpdateId" in fields or "u" in fields and "E" in fields:
        return stream[1].upper(), dict(fields, message=message)
    raise ValueError("missing depth event header")


def binance_books(versions):
    """Project top and depth from the exact same partial-depth message."""
    out = {}
    for sym, (stamp, raw) in versions.items():
        try:
            if "message" in raw:
                raw = json.loads(raw["message"])["data"]
            sides = {}
            for side in ("bid", "ask"):
                levels = raw[side+"s"] if side+"s" in raw else raw[side[0]]
                parsed = [(float(p), float(q)) for p, q in levels]
                if not parsed or any(not (0 < v < math.inf) for pair in parsed for v in pair):
                    raise ValueError("invalid depth")
                prices = [p for p, _ in parsed]
                if prices != sorted(set(prices), reverse=side == "bid"):
                    raise ValueError("unsorted depth")
                sides[side] = parsed
            bid, bq = sides["bid"][0]
            ask, aq = sides["ask"][0]
            if bid < ask:
                out[sym] = dict(bidPrice=bid, bidQty=bq, askPrice=ask, askQty=aq,
                                book_ms=stamp, levels=sides)
        except (KeyError, ValueError, TypeError):
            continue
    return out


_CODE = re.compile(rb'"code"\s*:\s*"KRW-([^"]+)"')
_STAMP = re.compile(rb'"timestamp"\s*:\s*(\d+)')


def upbit_header(message):
    # Upbit sends complete snapshots, not deltas. Parse the 15 levels only
    # for the single message per symbol that survives to the shared cutoff.
    if isinstance(message, str):
        message = message.encode()
    sym, stamp = _CODE.search(message), _STAMP.search(message)
    if not sym or not stamp:
        raise ValueError("invalid Upbit event")
    return sym[1].decode(), int(stamp[1]), b'"SNAPSHOT"' in message, message


def binance_streams(venue, names):
    # Keep BTC as a frequent progress check on each connection. Bulk depth
    # uses Binance's 1 s spot and 500 ms futures streams. Both spot channels
    # must have identical cadence for a given symbol to match update IDs.
    streams = []
    for sym in names:
        if venue == "spot":
            speed = "@100ms" if sym in ("BTC", "USDC") else ""
            suffixes = ("20", "")
        else:
            speed = "@100ms" if sym == "BTC" else "@500ms"
            suffixes = ("20",)
        streams.extend(sym.lower()+"usdt@depth"+suffix+speed for suffix in suffixes)
    return streams


def upbit_books(versions):
    out = {}
    for sym, (stamp, units) in versions.items():
        try:
            if isinstance(units, bytes):
                units = json.loads(units)["orderbook_units"]
            if not units:
                continue
            bids, asks = [], []
            for level in units[:15]:
                if not all(0 < float(level[k]) < math.inf for k in
                           ("bid_price", "ask_price", "bid_size", "ask_size")):
                    raise ValueError("invalid depth")
                bids.append(float(level["bid_price"]))
                asks.append(float(level["ask_price"]))
            if bids[0] < asks[0] and bids == sorted(set(bids), reverse=True) and asks == sorted(set(asks)):
                out[sym] = units[:15]
        except (KeyError, ValueError, TypeError):
            continue
    return out


class PaperFeeds:
    """Read-only depth snapshots. Disconnects and resubscriptions invalidate the whole feed."""

    def __init__(self, stop):
        self.window = QuoteWindow()
        self.stop = stop
        self.symbols = {}
        self.thread = None

    def subscribe(self, symbols):
        wanted = dict(upbit=set(symbols) | {"USDT"}, spot=set(symbols) | {"USDC"},
                      futures=set(symbols))
        for venue, names in wanted.items():
            if not names:
                raise SyncUnavailable("Empty paper subscription for " + venue)
            if names != self.symbols.get(venue):
                self.symbols[venue] = names
                self.window.reset(venue)
        if not self.thread or not self.thread.is_alive():
            self.thread = threading.Thread(target=lambda: asyncio.run(self._run()),
                                           name="kimchi-depth", daemon=True)
            self.thread.start()

    async def _run(self):
        import aiohttp
        async with aiohttp.ClientSession() as client:
            await asyncio.gather(*(self._channel(client, venue) for venue in URLS))

    async def _channel(self, client, venue):
        retry = 1
        while not self.stop.is_set():
            names = self.symbols[venue]
            start = time.monotonic()
            try:
                async with client.ws_connect(URLS[venue]) as ws:
                    if venue == "upbit":
                        await ws.send_json([{"ticket": "kimchi-paper"},
                                            {"type": "orderbook", "codes": ["KRW-"+s+".15" for s in names]}])
                    else:
                        streams = binance_streams(venue, names)
                        await ws.send_json(dict(method="SUBSCRIBE", params=streams, id=1))
                    pairs = SpotPairs()
                    while names is self.symbols[venue] and not self.stop.is_set():
                        msg = await ws.receive(timeout=4)
                        received = clock_ms()
                        if names is not self.symbols[venue]:
                            break
                        if venue == "upbit":
                            sym, stamp, initial, raw = upbit_header(msg.data)
                            self.window.put(venue, sym, stamp, raw, received, initial=initial)
                        else:
                            sym, row = binance_header(msg.data)
                            if not sym:
                                continue
                            if venue == "spot":
                                pair = pairs.match(sym, row)
                                if not pair:
                                    seq = int(row.get("lastUpdateId", row.get("u")))
                                    self.window.pending(sym, seq, int(row.get("E", received)))
                                    continue
                                stamp, row = pair
                            else:
                                stamp = int(row["E"])
                            self.window.put(venue, sym, stamp, row, received)
            except Exception as exc:
                LOG.warning("Kimchi %s depth reconnecting (%s)", venue, type(exc).__name__)
            finally:
                self.window.reset(venue)
            retry = 1 if time.monotonic()-start > 30 else min(30, 2*retry)
            if names is self.symbols[venue]:
                await asyncio.sleep(retry)


def capture_ready(window, symbols, markets, attempts=4):
    """Try new cuts on the existing connections. Never merge partial attempts."""
    for attempt in range(attempts):
        try:
            cutoff, versions = window.capture(tuple(QUIET_MS))
            if "USDT" not in versions["upbit"] or "USDC" not in versions["spot"]:
                raise SyncUnavailable("Waiting for both FX books")
            if any(len(versions[v]) < .85 * len(expected) for v, expected in
                   (("upbit", symbols), ("spot", symbols), ("lighter", markets))):
                raise SyncUnavailable("Waiting for paper book coverage")
            return cutoff, versions, dict(cutoff_ms=cutoff, wait_ms=clock_ms()-cutoff,
                                         confirmed_ms=window.confirmed_ms, attempts=attempt+1)
        except SyncUnavailable:
            if attempt+1 == attempts:
                raise


def serve_books(channel):
    """Private parent/child pipe. Only public book subscriptions run in this process."""
    from .upbit_lighter_market import LighterBooks
    stop = threading.Event()
    feeds = PaperFeeds(stop)
    native = LighterBooks(stop, feeds.window)
    try:
        while True:
            symbols, markets = channel.recv()
            feeds.subscribe(symbols)
            native.subscribe(markets)
            try:
                channel.send(capture_ready(feeds.window, symbols, markets))
            except SyncUnavailable as exc:
                channel.send(str(exc))
    except (EOFError, BrokenPipeError):
        pass
    finally:
        stop.set()
        channel.close()


class BookWorker:
    """Isolate continuous message processing from the daemon's GIL and GC pauses."""

    def __init__(self):
        self.process = None
        self.channel = None

    def _start(self):
        import multiprocessing
        import os
        import subprocess
        import sys
        from pathlib import Path

        # Both ends belong to this scanner. No public listener or exchange credentials.
        self.channel, child = multiprocessing.Pipe()
        try:
            self.process = subprocess.Popen(
                [sys.executable, "-B", "-m", "backend.upbit_quote_sync", str(child.fileno())],
                pass_fds=(child.fileno(),), cwd=Path(__file__).resolve().parents[1],
                stdin=subprocess.DEVNULL, env={k: os.environ[k] for k in
                    ("HOME", "PATH", "LANG", "TZ", "SSL_CERT_FILE", "SSL_CERT_DIR") if k in os.environ})
        finally:
            child.close()

    def capture(self, symbols, markets):
        try:
            if self.process is None:
                self._start()
            self.channel.send((symbols, markets))
            if not self.channel.poll(10):
                raise TimeoutError("Paper book worker timed out")
            result = self.channel.recv()
        except Exception:
            self.close()
            raise
        if isinstance(result, str):
            raise SyncUnavailable(result)
        return result

    def close(self):
        import subprocess
        if self.channel:
            self.channel.close()
            self.channel = None
        if self.process:
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                self.process.wait(timeout=3)
            self.process = None


if __name__ == "__main__":
    import sys
    from multiprocessing.connection import Connection
    serve_books(Connection(int(sys.argv[1])))
