"""Live Upbit KRW book pressure.

The reading is the public order book, all day. Around 09:00 KST is the
exchange day open, so the day-change list is shown beside the live flow
and marked while the clock is in the first two hours.

Flow is level-1 order-flow imbalance in KRW, from successive best-bid and
best-ask snapshots (Cont, Kukanov, Stoikov). Tilt is the current top of
book. Neither reading places an order.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import threading
import time
from datetime import datetime, timezone, timedelta
from http.client import HTTPSConnection, HTTPException
from typing import Any, Optional
from urllib.parse import urlencode

logger = logging.getLogger(__name__)

KST = timezone(timedelta(hours=9))
BOOK_LEVELS = 5
KEEP_SECONDS = 20 * 60
SPARK_SECONDS = 15 * 60
PRICE_TOL = 1e-6
READING = (
    "Flow is the KRW change at the best bid and ask since the previous book. "
    "An offer that steps up, or a bid that grows, counts as buy flow. "
    "An offer that grows, or a bid that steps down, counts as sell flow. "
    "Tilt is the top of the book right now: green is more bid KRW, red is more ask KRW. "
    "Since 09:00 is Upbit's own day change, which resets at 09:00 KST. "
    "The book is sampled every 5 seconds, so a change between samples is not counted. "
    "Read only. No orders."
)
SAMPLE_SECONDS = 5.0
SOURCE = "Upbit public order book, sampled every 5 seconds"


def _finite(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number < 0:
        return None
    return number


def _signed(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def accepted_market(value: Optional[str]) -> Optional[str]:
    text = str(value or "").strip()
    if not text.startswith("KRW-"):
        return None
    symbol = text[4:]
    if symbol and all(character.isascii() and (character.isdigit() or "A" <= character <= "Z") for character in symbol):
        return text
    return None


def _bare_market(value: str) -> str:
    market = str(value or "")
    head, dot, tail = market.partition(".")
    if dot and tail in {"1", "5", "15", "30"}:
        return head
    return market


def _same_price(left: float, right: float) -> bool:
    return abs(left - right) <= PRICE_TOL


def level1_ofi_krw(
    prev_bid_px: float, prev_bid_sz: float, bid_px: float, bid_sz: float,
    prev_ask_px: float, prev_ask_sz: float, ask_px: float, ask_sz: float,
) -> float:
    """Level-1 order-flow imbalance, quoted in KRW notional."""
    prev_bid = prev_bid_px * prev_bid_sz
    bid = bid_px * bid_sz
    prev_ask = prev_ask_px * prev_ask_sz
    ask = ask_px * ask_sz
    if bid_px > prev_bid_px + PRICE_TOL:
        bid_event = bid
    elif _same_price(bid_px, prev_bid_px):
        bid_event = bid - prev_bid
    else:
        bid_event = -prev_bid
    if ask_px < prev_ask_px - PRICE_TOL:
        ask_event = ask
    elif _same_price(ask_px, prev_ask_px):
        ask_event = ask - prev_ask
    else:
        ask_event = -prev_ask
    return bid_event - ask_event


def touch_events(prev_bid_px: float, bid_px: float, prev_ask_px: float, ask_px: float) -> tuple[int, int]:
    """Ask stepping up is an offer lift. Bid stepping down is a bid hit."""
    lifts = 1 if ask_px > prev_ask_px + PRICE_TOL else 0
    hits = 1 if bid_px < prev_bid_px - PRICE_TOL else 0
    return lifts, hits


def in_morning_window(moment: datetime) -> bool:
    local = moment.astimezone(KST)
    return local.hour == 9 or local.hour == 10


def _units(message: dict) -> list[dict]:
    units = message.get("orderbook_units")
    if units is None:
        units = message.get("obu")
    return units if isinstance(units, list) else []


def _unit_value(unit: dict, *keys: str) -> Optional[float]:
    for key in keys:
        if key in unit:
            return _finite(unit.get(key))
    return None


class _Market:
    __slots__ = (
        "bid_px", "bid_sz", "ask_px", "ask_sz", "bids", "asks",
        "tilt", "mid", "spread_bps", "updated_ms", "buckets", "seen",
    )

    def __init__(self) -> None:
        self.bid_px = 0.0
        self.bid_sz = 0.0
        self.ask_px = 0.0
        self.ask_sz = 0.0
        self.bids: list[tuple[float, float]] = []
        self.asks: list[tuple[float, float]] = []
        self.tilt = 0.0
        self.mid = 0.0
        self.spread_bps: Optional[float] = None
        self.updated_ms = 0
        self.buckets: dict[int, list[float]] = {}
        self.seen = False


class UpbitBookMonitor:
    def __init__(self) -> None:
        self.books: dict[str, _Market] = {}
        self.names: dict[str, dict[str, str]] = {}
        self.day_change: dict[str, float] = {}
        self.connected = False
        self.error = ""
        self.last_message_ms = 0
        self.watched = 0
        self._frames = 0
        self._task: Optional[asyncio.Task] = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def apply_book(self, market: str, message: dict, now_ms: int) -> None:
        with self._lock:
            self._apply_book(market, message, now_ms)

    def _apply_book(self, market: str, message: dict, now_ms: int) -> None:
        if not market.startswith("KRW-"):
            return
        parsed_bids: list[tuple[float, float]] = []
        parsed_asks: list[tuple[float, float]] = []
        for unit in _units(message):
            if not isinstance(unit, dict):
                continue
            bid_px = _unit_value(unit, "bid_price", "bp")
            bid_sz = _unit_value(unit, "bid_size", "bs")
            ask_px = _unit_value(unit, "ask_price", "ap")
            ask_sz = _unit_value(unit, "ask_size", "as")
            if None in (bid_px, bid_sz, ask_px, ask_sz):
                continue
            if bid_px <= 0 or ask_px <= 0:
                continue
            parsed_bids.append((bid_px, bid_sz))
            parsed_asks.append((ask_px, ask_sz))
        if not parsed_bids or not parsed_asks:
            return
        state = self.books.setdefault(market, _Market())
        bid_px, bid_sz = parsed_bids[0]
        ask_px, ask_sz = parsed_asks[0]
        ofi = 0.0
        lifts = 0
        hits = 0
        if state.seen and state.bid_px > 0 and state.ask_px > 0:
            ofi = level1_ofi_krw(
                state.bid_px, state.bid_sz, bid_px, bid_sz,
                state.ask_px, state.ask_sz, ask_px, ask_sz,
            )
            lifts, hits = touch_events(state.bid_px, bid_px, state.ask_px, ask_px)
        bid_krw = sum(price * size for price, size in parsed_bids)
        ask_krw = sum(price * size for price, size in parsed_asks)
        depth = bid_krw + ask_krw
        state.tilt = (bid_krw - ask_krw) / depth if depth > 0 else 0.0
        state.mid = (bid_px + ask_px) / 2
        state.spread_bps = (ask_px - bid_px) / state.mid * 10_000 if state.mid > 0 else None
        state.bids = parsed_bids
        state.asks = parsed_asks
        state.bid_px = bid_px
        state.bid_sz = bid_sz
        state.ask_px = ask_px
        state.ask_sz = ask_sz
        state.updated_ms = now_ms
        state.seen = True
        self.last_message_ms = now_ms
        second = now_ms // 1000
        bucket = state.buckets.get(second)
        if bucket is None:
            bucket = [0.0, 0.0, 0.0, state.mid, state.tilt]
            state.buckets[second] = bucket
            cutoff = second - KEEP_SECONDS
            for old in [key for key in state.buckets if key < cutoff]:
                del state.buckets[old]
        bucket[0] += ofi
        bucket[1] += lifts
        bucket[2] += hits
        bucket[3] = state.mid
        bucket[4] = state.tilt

    def apply_tickers(self, rows: list[dict]) -> None:
        with self._lock:
            self._apply_tickers(rows)

    def _apply_tickers(self, rows: list[dict]) -> None:
        for row in rows:
            if not isinstance(row, dict):
                continue
            market = str(row.get("market") or "")
            rate = _signed(row.get("signed_change_rate"))
            if market.startswith("KRW-") and rate is not None:
                self.day_change[market] = rate

    def set_names(self, rows: list[dict]) -> None:
        with self._lock:
            self._set_names(rows)

    def _set_names(self, rows: list[dict]) -> None:
        names = {}
        for row in rows:
            market = str(row.get("market") or "")
            if not market.startswith("KRW-"):
                continue
            event = row.get("market_event") if isinstance(row.get("market_event"), dict) else {}
            names[market] = {
                "ko": str(row.get("korean_name") or ""),
                "en": str(row.get("english_name") or ""),
                "warning": bool(event.get("warning")),
            }
        if names:
            self.names = names
            self.watched = len(names)

    def snapshot(self, window_seconds: int, market: Optional[str], now_ms: int, now: datetime) -> dict:
        with self._lock:
            return self._snapshot(window_seconds, market, now_ms, now)

    def _snapshot(self, window_seconds: int, market: Optional[str], now_ms: int, now: datetime) -> dict:
        window = 300 if int(window_seconds) >= 180 else 60
        now_s = now_ms // 1000
        start = now_s - window
        rows = []
        for code, state in self.books.items():
            if not state.seen:
                continue
            flow = 0.0
            lifts = 0.0
            hits = 0.0
            base_mid = None
            base_second = None
            for second in range(start, now_s + 1):
                bucket = state.buckets.get(second)
                if bucket is None:
                    continue
                flow += bucket[0]
                lifts += bucket[1]
                hits += bucket[2]
                if base_second is None or second < base_second:
                    base_second = second
                    base_mid = bucket[3]
            move = None
            if base_mid and state.mid > 0 and base_second is not None and base_second < now_s:
                move = state.mid / base_mid - 1
            rows.append({
                "market": code,
                "symbol": code.removeprefix("KRW-"),
                "ko": self.names.get(code, {}).get("ko", ""),
                "en": self.names.get(code, {}).get("en", ""),
                "flow_krw": flow,
                "tilt": state.tilt,
                "move": move,
                "since_open": self.day_change.get(code),
                "spread_bps": state.spread_bps,
                "lifts": int(lifts),
                "hits": int(hits),
                "mid": state.mid,
                "warning": bool(self.names.get(code, {}).get("warning")),
                "updated_ms": state.updated_ms,
            })
        by_flow = sorted(rows, key=lambda row: row["flow_krw"], reverse=True)
        by_day = sorted(
            (row for row in rows if row["since_open"] is not None),
            key=lambda row: row["since_open"],
            reverse=True,
        )
        chosen = market if market in self.books else (by_flow[0]["market"] if by_flow else None)
        chosen_row = next((row for row in rows if row["market"] == chosen), None)
        detail = self._detail(chosen, now_s, chosen_row) if chosen else None
        age = now_ms - self.last_message_ms if self.last_message_ms else None
        local = now.astimezone(KST)
        return {
            "ok": True,
            "reading": READING,
            "source": SOURCE,
            "connected": self.connected,
            "error": self.error,
            "server_time_ms": now_ms,
            "server_time_kst": local.strftime("%Y-%m-%d %H:%M:%S KST"),
            "morning": in_morning_window(now),
            "session_open_kst": "09:00",
            "window_seconds": window,
            "markets_watched": self.watched,
            "markets_with_books": len(rows),
            "last_message_age_ms": age,
            "flow_nonpositive": bool(by_flow) and by_flow[0]["flow_krw"] <= 0,
            "flow": [_public_row(row) for row in by_flow[:15]],
            "since_open": [_public_row(row) for row in by_day[:8]],
            "detail": detail,
        }

    def _detail(self, market: str, now_s: int, row: Optional[dict]) -> Optional[dict]:
        state = self.books.get(market)
        if state is None or not state.seen:
            return None
        points = []
        for second in range(now_s - SPARK_SECONDS, now_s + 1, 5):
            tilt = None
            for back in range(0, 6):
                bucket = state.buckets.get(second - back)
                if bucket is not None:
                    tilt = bucket[4]
                    break
            if tilt is not None:
                points.append({"t": second, "tilt": tilt})
        return {
            "market": market,
            "symbol": market.removeprefix("KRW-"),
            "ko": self.names.get(market, {}).get("ko", ""),
            "en": self.names.get(market, {}).get("en", ""),
            "warning": bool(self.names.get(market, {}).get("warning")),
            "mid": state.mid,
            "spread_bps": state.spread_bps,
            "tilt": state.tilt,
            "since_open": self.day_change.get(market),
            "flow_krw": 0.0 if row is None else row["flow_krw"],
            "move": None if row is None else row["move"],
            "lifts": 0 if row is None else row["lifts"],
            "hits": 0 if row is None else row["hits"],
            "updated_ms": state.updated_ms,
            "bids": [{"price": price, "krw": price * size} for price, size in state.bids],
            "asks": [{"price": price, "krw": price * size} for price, size in state.asks],
            "spark": points,
        }

    async def run(self) -> None:
        """Keep the sampler off the trading loop.

        A blocking read releases the GIL while the socket waits, so a long
        save on the server cannot stall the next book. The route still reads
        the in-process snapshot.
        """
        self._stop.clear()
        thread = threading.Thread(target=self._thread_main, name="upbit-book", daemon=True)
        self._thread = thread
        thread.start()
        try:
            while thread.is_alive():
                await asyncio.sleep(0.5)
            logger.warning("Upbit book thread exited")
        except asyncio.CancelledError:
            self._stop.set()
            self.connected = False
            thread.join(timeout=2)
            raise

    def _thread_main(self) -> None:
        while not self._stop.is_set():
            try:
                self._blocking_poll()
            except Exception as exc:
                self.connected = False
                self.error = str(exc)
                logger.warning("Upbit book monitor reconnecting: %s", exc)
                if self._stop.wait(3):
                    return

    def _blocking_poll(self) -> None:
        client = _UpbitHTTP()
        try:
            markets = client.get("/v1/market/all", {"is_details": "true"}, 20)
            if not isinstance(markets, list):
                raise RuntimeError("Upbit market list was not a list")
            self.set_names(markets)
            with self._lock:
                codes = list(self.names)
            if not codes:
                raise RuntimeError("Upbit returned no KRW markets")
            ticker_stop = threading.Event()
            ticker = threading.Thread(
                target=self._ticker_loop, args=(ticker_stop,), name="upbit-book-day", daemon=True,
            )
            ticker.start()
            try:
                self._poll_books(client, codes)
            finally:
                self.connected = False
                ticker_stop.set()
                ticker.join(timeout=2)
        finally:
            client.close()

    def _poll_books(self, client: "_UpbitHTTP", codes: list[str]) -> None:
        self.connected = True
        self.error = ""
        logger.info("Upbit book monitor polling %s KRW books every 5 seconds", len(codes))
        query = ",".join(codes)
        while not self._stop.is_set():
            started = time.monotonic()
            rows = client.get("/v1/orderbook", {"markets": query}, 12)
            if not isinstance(rows, list):
                raise RuntimeError("Upbit order book response was not a list")
            prepared = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                units = row.get("orderbook_units")
                if isinstance(units, list) and len(units) > BOOK_LEVELS:
                    row = {**row, "orderbook_units": units[:BOOK_LEVELS]}
                market = str(row.get("market") or "")
                stamp = int(row.get("timestamp") or 0)
                if stamp <= 0:
                    stamp = int(time.time() * 1000)
                prepared.append((market, row, stamp))
            for index, (market, row, stamp) in enumerate(prepared):
                with self._lock:
                    self._apply_book(market, row, stamp)
                if index % 25 == 24:
                    time.sleep(0)
            delay = SAMPLE_SECONDS - (time.monotonic() - started)
            if delay > 0 and self._stop.wait(delay):
                return

    def _ticker_loop(self, ticker_stop: threading.Event) -> None:
        client = _UpbitHTTP()
        try:
            while not ticker_stop.is_set() and not self._stop.is_set():
                try:
                    with self._lock:
                        codes = list(self.names)
                    for start in range(0, len(codes), 50):
                        if ticker_stop.is_set() or self._stop.is_set():
                            return
                        chunk = codes[start:start + 50]
                        rows = client.get("/v1/ticker", {"markets": ",".join(chunk)}, 12)
                        if isinstance(rows, list):
                            self.apply_tickers(rows)
                        if ticker_stop.wait(0.12):
                            return
                except Exception as exc:
                    logger.warning("Upbit day-change refresh failed: %s", exc)
                if ticker_stop.wait(15):
                    return
        finally:
            client.close()

    def _on_message(self, payload: Any) -> None:
        if isinstance(payload, (bytes, bytearray)):
            payload = payload.decode("utf-8", "replace")
        try:
            message = json.loads(payload)
        except (TypeError, json.JSONDecodeError):
            return
        if not isinstance(message, dict):
            return
        market = _bare_market(str(message.get("code") or message.get("cd") or ""))
        if not market:
            return
        now_ms = int(message.get("timestamp") or message.get("tms") or 0)
        if now_ms <= 0:
            now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        self.apply_book(market, message, now_ms)


class _UpbitHTTP:
    """One keep-alive connection. A new TLS handshake every sample was the slow part."""

    def __init__(self) -> None:
        self._conn: Optional[HTTPSConnection] = None

    def close(self) -> None:
        conn = self._conn
        self._conn = None
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    def get(self, path: str, params: dict, timeout: float) -> Any:
        query = urlencode(params)
        target = f"{path}?{query}" if query else path
        failure: Optional[BaseException] = None
        for _ in range(2):
            try:
                conn = self._conn
                if conn is None:
                    conn = HTTPSConnection("api.upbit.com", timeout=timeout)
                    self._conn = conn
                conn.timeout = timeout
                conn.request(
                    "GET",
                    target,
                    headers={
                        "Accept": "application/json",
                        "User-Agent": "SKHynix-BookMonitor/1.0",
                    },
                )
                response = conn.getresponse()
                payload = response.read()
                if response.status != 200:
                    self.close()
                    raise RuntimeError(f"Upbit HTTP {response.status}")
                return json.loads(payload)
            except RuntimeError:
                raise
            except (HTTPException, OSError, TimeoutError, json.JSONDecodeError) as exc:
                self.close()
                failure = exc
        raise RuntimeError(f"Upbit request failed: {failure}") from None


def _public_row(row: dict) -> dict:
    return {
        "market": row["market"],
        "symbol": row["symbol"],
        "ko": row["ko"],
        "en": row["en"],
        "flow_krw": row["flow_krw"],
        "tilt": row["tilt"],
        "move": row["move"],
        "since_open": row["since_open"],
        "spread_bps": None if row["spread_bps"] is None else round(row["spread_bps"], 2),
        "lifts": row["lifts"],
        "hits": row["hits"],
        "mid": row["mid"],
        "warning": bool(row.get("warning")),
    }
