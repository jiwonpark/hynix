"""Paper-only Lighter BTC lead/lag scalping research engine.

The module is intentionally split into three layers:

* normalized quote frames retain host availability time and source timestamps;
* the pure evaluator creates an entry-signal stream without position state;
* the delayed IOC simulator consumes those signals for paper fills and risk.

There is no exchange order client in this module.  The collector only reads
public market data and writes a bounded raw-event journal.
"""

from __future__ import annotations

import asyncio
import copy
import heapq
import json
import logging
import math
import os
import queue
import struct
import threading
import time
from bisect import bisect_right
from collections import deque
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from itertools import islice
from pathlib import Path
from statistics import median
from typing import Any, Deque, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import aiohttp

from .lighter_btc_journal import BACKUPS, MAX_BYTES, RESERVE_BYTES, BtcEventJournal


logger = logging.getLogger(__name__)

VENUES = ("lighter", "binance", "bybit")
GRID_MS = 50
LOOKBACK_MS = 500
RATIO_LOOKBACK_MS = 60_000
MAX_FRAME_HISTORY = 120_000
RAW_QUEUE_LIMIT = 10_000
LIVE_EVALUATION_MIN_INTERVAL_MS = 1_000
LIVE_EVALUATION_FRAME_LIMIT = 1_500
PASS = "PASS"
WAITING = "WAITING"
OFF = "OFF"
UNAVAILABLE = "UNAVAILABLE"
_RATIO_MOVE_UNSET = object()


def _number(value: Any, *, positive: bool = False, nonnegative: bool = False) -> float:
    if isinstance(value, bool) or value in (None, ""):
        raise ValueError("number is required")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("number must be finite")
    if positive and result <= 0:
        raise ValueError("number must be positive")
    if nonnegative and result < 0:
        raise ValueError("number must be non-negative")
    return result


def _optional_number(value: Any) -> Optional[float]:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _condition(
    *,
    enabled: bool,
    measured: Optional[float],
    threshold: Optional[float],
    operator: str,
    unit: str,
    source: str,
    timestamp_ms: Optional[int],
    passed: Optional[bool],
    detail: Optional[str] = None,
) -> Dict[str, Any]:
    if not enabled:
        state = OFF
        verdict = None
    elif measured is None or passed is None:
        state = UNAVAILABLE
        verdict = None
    else:
        verdict = bool(passed)
        state = PASS if verdict else WAITING
    row: Dict[str, Any] = {
        "enabled": bool(enabled),
        "editable": True,
        "measured": measured,
        "threshold": threshold,
        "operator": operator,
        "unit": unit,
        "pass": verdict,
        "state": state,
        "status": state,
        "source": source,
        "source_timestamp_ms": timestamp_ms,
    }
    if detail:
        row["detail"] = detail
    return row


@dataclass(frozen=True)
class BookLevel:
    price: float
    size: float

    def __post_init__(self) -> None:
        _number(self.price, positive=True)
        _number(self.size, positive=True)


class _PackedLevels(Sequence[BookLevel]):
    """Retain the exact Lighter ladder without millions of tracked objects.

    Every price and quantity stays a binary64. Most observations only need
    the BBO and a nonempty depth check. Expand levels on simulated fills.
    """

    __slots__ = ("_data",)
    _pair = struct.Struct("<dd")

    def __init__(self, levels: Sequence[BookLevel]):
        self._data = b"".join(self._pair.pack(v.price, v.size) for v in levels)

    def __len__(self):
        return len(self._data) // self._pair.size

    def __iter__(self):
        return (BookLevel(*pair) for pair in self._pair.iter_unpack(self._data))

    def __getitem__(self, index):
        if isinstance(index, slice):
            return tuple(self)[index]
        offset = range(len(self))[index] * self._pair.size
        return BookLevel(*self._pair.unpack_from(self._data, offset))


@dataclass(frozen=True)
class VenueQuote:
    """A quote as observed by this host, never an interpolated price."""

    venue: str
    received_at_ms: int
    bid: float
    ask: float
    source_timestamp_ms: Optional[int] = None
    sequence: Optional[str] = None
    bids: Sequence[BookLevel] = field(default_factory=tuple)
    asks: Sequence[BookLevel] = field(default_factory=tuple)
    ticker_mid: Optional[float] = None
    book_valid: bool = True
    depth_valid: bool = True

    def __post_init__(self) -> None:
        if self.venue not in VENUES:
            raise ValueError(f"unsupported venue: {self.venue}")
        if int(self.received_at_ms) < 0:
            raise ValueError("received_at_ms must be non-negative")
        _number(self.bid, positive=True)
        _number(self.ask, positive=True)
        if self.bid >= self.ask:
            raise ValueError("quote must not be crossed")
        if self.source_timestamp_ms is not None and int(self.source_timestamp_ms) < 0:
            raise ValueError("source_timestamp_ms must be non-negative")

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2.0

    def json(self) -> Dict[str, Any]:
        return {
            "venue": self.venue,
            "received_at_ms": self.received_at_ms,
            "source_timestamp_ms": self.source_timestamp_ms,
            "bid": self.bid,
            "ask": self.ask,
            "sequence": self.sequence,
            "bids": [[level.price, level.size] for level in self.bids],
            "asks": [[level.price, level.size] for level in self.asks],
            "ticker_mid": self.ticker_mid,
            "book_valid": self.book_valid,
            "depth_valid": self.depth_valid,
        }


@dataclass(frozen=True)
class QuoteFrame:
    """One availability-ordered observation assembled from the three feeds."""

    timestamp_ms: int
    quotes: Mapping[str, VenueQuote]
    funding_rate: Optional[float] = None

    def __post_init__(self) -> None:
        if int(self.timestamp_ms) < 0:
            raise ValueError("frame timestamp must be non-negative")
        if any(venue not in VENUES for venue in self.quotes):
            raise ValueError("frame contains an unsupported venue")

    def json(self) -> Dict[str, Any]:
        return {
            "timestamp_ms": self.timestamp_ms,
            "quotes": {venue: quote.json() for venue, quote in self.quotes.items()},
            "funding_rate": self.funding_rate,
        }


@dataclass(frozen=True)
class BtcScalpConfig:
    """Editable strategy conditions plus fixed paper/execution assumptions."""

    use_reference_direction: bool = True
    reference_move_bps: float = 2.0
    use_lag_gap: bool = True
    min_lag_gap_bps: float = 1.5
    use_reference_agreement: bool = True
    max_reference_disagreement_bps: float = 2.0
    use_ratio_shock_guard: bool = True
    max_ratio_move_bps: float = 20.0
    ratio_lookback_ms: int = RATIO_LOOKBACK_MS
    use_funding_blackout: bool = True
    funding_blackout_before_sec: int = 15
    funding_blackout_after_sec: int = 5
    rearm_after_sec: int = 5
    target_notional_usd: float = 1_000.0
    min_quantity_btc: float = 0.000001
    quantity_step_btc: float = 0.000001
    price_tick_usd: float = 0.1
    entry_limit_offset_bps: float = 1.0
    exit_limit_offset_bps: float = 2.0
    retry_exit_limit_offset_bps: float = 5.0
    taker_fee_bps_per_side: float = 0.0
    paper_slippage_bps_per_side: float = 0.0
    entry_delay_ms: int = 350
    report_delay_ms: int = 50
    exit_delay_ms: int = 350
    exit_after_report_ms: int = 3_000
    adverse_move_exit_bps: float = 10.0
    max_quote_age_ms: int = 250
    max_lighter_spread_bps: float = 1.0
    max_attempts_per_minute: int = 6
    reserve_exit_requests: int = 12
    reserve_recovery_transactions: int = 10
    daily_loss_limit_usd: float = 5.0
    max_drawdown_usd: float = 15.0
    operating_cost_per_day_usd: float = 2.0

    def __post_init__(self) -> None:
        for name in (
            "reference_move_bps",
            "min_lag_gap_bps",
            "max_reference_disagreement_bps",
            "max_ratio_move_bps",
            "entry_limit_offset_bps",
            "exit_limit_offset_bps",
            "retry_exit_limit_offset_bps",
            "taker_fee_bps_per_side",
            "paper_slippage_bps_per_side",
            "adverse_move_exit_bps",
            "max_lighter_spread_bps",
            "daily_loss_limit_usd",
            "max_drawdown_usd",
            "operating_cost_per_day_usd",
        ):
            _number(getattr(self, name), nonnegative=True)
        for name in (
            "ratio_lookback_ms",
            "funding_blackout_before_sec",
            "funding_blackout_after_sec",
            "rearm_after_sec",
            "entry_delay_ms",
            "report_delay_ms",
            "exit_delay_ms",
            "exit_after_report_ms",
            "max_quote_age_ms",
            "max_attempts_per_minute",
            "reserve_exit_requests",
            "reserve_recovery_transactions",
        ):
            if int(getattr(self, name)) < 0:
                raise ValueError(f"{name} must be non-negative")
        for name in ("target_notional_usd", "min_quantity_btc", "quantity_step_btc", "price_tick_usd"):
            _number(getattr(self, name), positive=True)


def quote_from_mapping(venue: str, row: Mapping[str, Any]) -> VenueQuote:
    """Normalize a JSON quote while preserving the source/arrival distinction."""

    def levels(key: str) -> Tuple[BookLevel, ...]:
        result = []
        for item in row.get(key) or ():
            if isinstance(item, Mapping):
                result.append(BookLevel(float(item.get("price", item.get("px"))), float(item.get("size", item.get("qty", item.get("quantity"))))))
            else:
                result.append(BookLevel(float(item[0]), float(item[1])))
        return tuple(result)

    return VenueQuote(
        venue=venue,
        received_at_ms=int(row.get("received_at_ms", row.get("timestamp_ms"))),
        source_timestamp_ms=(
            int(row["source_timestamp_ms"])
            if row.get("source_timestamp_ms") is not None
            else None
        ),
        bid=float(row.get("bid", row.get("best_bid"))),
        ask=float(row.get("ask", row.get("best_ask"))),
        sequence=None if row.get("sequence") is None else str(row.get("sequence")),
        bids=levels("bids"),
        asks=levels("asks"),
        ticker_mid=_optional_number(row.get("ticker_mid")),
        book_valid=bool(row.get("book_valid", True)),
        depth_valid=bool(row.get("depth_valid", True)),
    )


def frame_from_mapping(row: Mapping[str, Any]) -> QuoteFrame:
    quotes = {
        venue: quote_from_mapping(venue, value)
        for venue, value in (row.get("quotes") or {}).items()
        if venue in VENUES
    }
    return QuoteFrame(
        timestamp_ms=int(row["timestamp_ms"]),
        quotes=quotes,
        funding_rate=_optional_number(row.get("funding_rate")),
    )


def _validate_frames(frames: Sequence[QuoteFrame]) -> None:
    # Collector frames are append-only and already checked at ingestion. Avoid
    # rescanning a long live/replay prefix on every evaluator call while still
    # keeping strict validation for small public/test inputs.
    if len(frames) > 256:
        if frames[-1].timestamp_ms <= frames[-2].timestamp_ms:
            raise ValueError("quote frames must be strictly increasing in availability time")
        return
    previous = -1
    for frame in frames:
        if frame.timestamp_ms <= previous:
            raise ValueError("quote frames must be strictly increasing in availability time")
        previous = frame.timestamp_ms


def _first_after(frames: Sequence[QuoteFrame], timestamp_ms: int) -> int:
    """Right insertion point in the validated availability timeline."""
    lo, hi = 0, len(frames)
    while lo < hi:
        mid = (lo + hi) // 2
        if frames[mid].timestamp_ms <= timestamp_ms:
            lo = mid + 1
        else:
            hi = mid
    return lo


def _quote_asof(frames: Sequence[QuoteFrame], venue: str, timestamp_ms: int) -> Optional[VenueQuote]:
    for i in range(_first_after(frames, timestamp_ms) - 1, -1, -1):
        frame = frames[i]
        if venue in frame.quotes:
            return frame.quotes[venue]
    return None


def _age(quote: Optional[VenueQuote], endpoint_ms: int) -> Optional[int]:
    if quote is None:
        return None
    return max(0, int(endpoint_ms) - int(quote.received_at_ms))


def _return_bps(current: Optional[VenueQuote], previous: Optional[VenueQuote]) -> Optional[float]:
    if current is None or previous is None:
        return None
    return (current.mid / previous.mid - 1.0) * 10_000.0


def _source_for(quote: Optional[VenueQuote], fallback: str) -> str:
    return f"{quote.venue.upper()}_PUBLIC_FEED" if quote else fallback


def _ratio_move(frames: Sequence[QuoteFrame], current_ms: int, lookback_ms: int) -> Optional[float]:
    current_quotes = (
        {venue: frames[-1].quotes.get(venue) for venue in VENUES}
        if frames and frames[-1].timestamp_ms == current_ms
        else {venue: _quote_asof(frames, venue, current_ms) for venue in VENUES}
    )
    if any(value is None for value in current_quotes.values()):
        return None
    current_ratio = ((current_quotes["binance"].mid + current_quotes["bybit"].mid) / 2.0) / current_quotes["lighter"].mid
    values: List[float] = []
    start = current_ms - int(lookback_ms)
    for frame in frames:
        if frame.timestamp_ms < start or frame.timestamp_ms > current_ms:
            continue
        quotes = {venue: frame.quotes.get(venue) for venue in VENUES}
        if any(value is None for value in quotes.values()):
            continue
        values.append(((quotes["binance"].mid + quotes["bybit"].mid) / 2.0) / quotes["lighter"].mid)
    if len(values) < 2:
        return None
    return abs(current_ratio / median(values) - 1.0) * 10_000.0


class _RollingMedian:
    """Exact sliding-window median for the replay ratio guard."""

    def __init__(self) -> None:
        self._lower: List[float] = []
        self._upper: List[float] = []
        self._delayed: Dict[float, int] = {}
        self._lower_size = 0
        self._upper_size = 0

    @staticmethod
    def _prune(heap: List[float], delayed: Dict[float, int], *, lower: bool) -> None:
        while heap:
            value = -heap[0] if lower else heap[0]
            count = delayed.get(value, 0)
            if not count:
                return
            heapq.heappop(heap)
            if count == 1:
                delayed.pop(value, None)
            else:
                delayed[value] = count - 1

    def _rebalance(self) -> None:
        self._prune(self._lower, self._delayed, lower=True)
        self._prune(self._upper, self._delayed, lower=False)
        while self._lower_size > self._upper_size + 1:
            value = -heapq.heappop(self._lower)
            heapq.heappush(self._upper, value)
            self._lower_size -= 1
            self._upper_size += 1
            self._prune(self._lower, self._delayed, lower=True)
        while self._lower_size < self._upper_size:
            value = heapq.heappop(self._upper)
            heapq.heappush(self._lower, -value)
            self._upper_size -= 1
            self._lower_size += 1
            self._prune(self._upper, self._delayed, lower=False)

    def add(self, value: float) -> None:
        if not self._lower or value <= -self._lower[0]:
            heapq.heappush(self._lower, -value)
            self._lower_size += 1
        else:
            heapq.heappush(self._upper, value)
            self._upper_size += 1
        self._rebalance()

    def remove(self, value: float) -> None:
        self._delayed[value] = self._delayed.get(value, 0) + 1
        if self._lower and value <= -self._lower[0]:
            self._lower_size -= 1
        else:
            self._upper_size -= 1
        self._rebalance()

    def median(self) -> Optional[float]:
        total = self._lower_size + self._upper_size
        if total <= 0:
            return None
        self._prune(self._lower, self._delayed, lower=True)
        self._prune(self._upper, self._delayed, lower=False)
        if total % 2:
            return -self._lower[0]
        return (-self._lower[0] + self._upper[0]) / 2.0


def _ratio_value(frame: QuoteFrame) -> Optional[float]:
    quotes = {venue: frame.quotes.get(venue) for venue in VENUES}
    if any(value is None for value in quotes.values()):
        return None
    return ((quotes["binance"].mid + quotes["bybit"].mid) / 2.0) / quotes["lighter"].mid


def _funding_blackout(timestamp_ms: int, config: BtcScalpConfig) -> bool:
    if not config.use_funding_blackout:
        return False
    second = datetime.fromtimestamp(timestamp_ms / 1_000.0, tz=timezone.utc).minute * 60 + datetime.fromtimestamp(timestamp_ms / 1_000.0, tz=timezone.utc).second
    return second >= 3_600 - int(config.funding_blackout_before_sec) or second < int(config.funding_blackout_after_sec)


def _quality_conditions(
    frames: Sequence[QuoteFrame],
    endpoint_ms: int,
    config: BtcScalpConfig,
    current_quotes: Optional[Mapping[str, Optional[VenueQuote]]] = None,
) -> Tuple[bool, Dict[str, Any], Dict[str, Any]]:
    quotes = dict(current_quotes) if current_quotes is not None else (
        {venue: frames[-1].quotes.get(venue) for venue in VENUES}
        if frames and frames[-1].timestamp_ms == endpoint_ms
        else {venue: _quote_asof(frames, venue, endpoint_ms) for venue in VENUES}
    )
    ages = {venue: _age(quotes[venue], endpoint_ms) for venue in VENUES}
    missing = [venue for venue, quote in quotes.items() if quote is None]
    fresh = not missing and all(age is not None and age <= config.max_quote_age_ms for age in ages.values())
    valid = not missing and all(quote.book_valid for quote in quotes.values())
    lighter = quotes["lighter"]
    spread_bps = ((lighter.ask - lighter.bid) / lighter.mid * 10_000.0) if lighter else None
    depth_match = bool(lighter and lighter.depth_valid and lighter.bids and lighter.asks)
    ticker_match = bool(lighter and lighter.ticker_mid is not None)
    if lighter and lighter.ticker_mid is not None:
        ticker_match = abs(lighter.ticker_mid / lighter.mid - 1.0) * 10_000.0 <= 0.1
    reasons = []
    if missing:
        reasons.append(f"missing quotes: {', '.join(missing)}")
    if not fresh:
        reasons.append(f"quote age exceeds {config.max_quote_age_ms} ms")
    if not valid:
        reasons.append("one or more books are invalid")
    if lighter and (spread_bps is None or spread_bps > config.max_lighter_spread_bps):
        reasons.append(f"Lighter spread exceeds {config.max_lighter_spread_bps:g} bp")
    if not depth_match:
        reasons.append("Lighter depth is unavailable")
    if not ticker_match:
        reasons.append("Lighter ticker unavailable or mismatched")
    checks = {
        "fresh_quotes": {
            "state": PASS if fresh else WAITING,
            "pass": fresh,
            "source": "THREE_VENUE_RECEIPT_CLOCK",
            "timestamp_ms": endpoint_ms,
            "ages_ms": ages,
            "threshold_ms": config.max_quote_age_ms,
        },
        "valid_books": {
            "state": PASS if valid else WAITING,
            "pass": valid,
            "source": "THREE_VENUE_BOOK_BUILDERS",
            "timestamp_ms": endpoint_ms,
        },
        "lighter_spread": {
            "state": PASS if spread_bps is not None and spread_bps <= config.max_lighter_spread_bps else WAITING,
            "pass": spread_bps is not None and spread_bps <= config.max_lighter_spread_bps,
            "source": _source_for(lighter, "LIGHTER_PUBLIC_FEED"),
            "timestamp_ms": lighter.received_at_ms if lighter else endpoint_ms,
            "measured_bps": spread_bps,
            "threshold_bps": config.max_lighter_spread_bps,
        },
        "ticker_depth_agreement": {
            "state": PASS if ticker_match and depth_match else WAITING,
            "pass": ticker_match and depth_match,
            "source": _source_for(lighter, "LIGHTER_PUBLIC_FEED"),
            "timestamp_ms": lighter.received_at_ms if lighter else endpoint_ms,
        },
    }
    return not reasons, checks, {"ages_ms": ages, "reasons": reasons, "quotes": quotes}


def evaluate_entry(
    frames: Sequence[QuoteFrame],
    config: BtcScalpConfig,
    *,
    current_quotes: Optional[Mapping[str, Optional[VenueQuote]]] = None,
    previous_quotes: Optional[Mapping[str, Optional[VenueQuote]]] = None,
    ratio_move_override: Any = _RATIO_MOVE_UNSET,
) -> Dict[str, Any]:
    """Evaluate the latest frame without position, capacity, or balance state."""

    if not frames:
        raise ValueError("at least one quote frame is required")
    _validate_frames(frames)
    current_ms = frames[-1].timestamp_ms
    start_ms = current_ms - LOOKBACK_MS
    current = dict(current_quotes) if current_quotes is not None else (
        {venue: frames[-1].quotes.get(venue) for venue in VENUES}
        if frames[-1].timestamp_ms == current_ms
        else {venue: _quote_asof(frames, venue, current_ms) for venue in VENUES}
    )
    previous = dict(previous_quotes) if previous_quotes is not None else {venue: _quote_asof(frames, venue, start_ms) for venue in VENUES}
    returns = {venue: _return_bps(current[venue], previous[venue]) for venue in VENUES}
    ref_returns = [returns["binance"], returns["bybit"]]
    lead = sum(ref_returns) / 2.0 if all(value is not None for value in ref_returns) else None
    gap = lead - returns["lighter"] if lead is not None and returns["lighter"] is not None else None
    disagreement = abs(ref_returns[0] - ref_returns[1]) if all(value is not None for value in ref_returns) else None
    if lead is not None and lead >= 0:
        side = 1
    elif lead is not None and lead < 0:
        side = -1
    else:
        side = 0
    directional_ref = min((side * value for value in ref_returns), default=None) if side and all(value is not None for value in ref_returns) else None
    directional_gap = side * gap if side and gap is not None else None
    ratio_move = _ratio_move(frames, current_ms, config.ratio_lookback_ms) if ratio_move_override is _RATIO_MOVE_UNSET else ratio_move_override
    quality_ok, safeguards, quality_meta = _quality_conditions(frames, current_ms, config, current_quotes=current)

    direction = _condition(
        enabled=config.use_reference_direction,
        measured=directional_ref,
        threshold=config.reference_move_bps,
        operator=">=",
        unit="bps",
        source="BINANCE_BYBIT_PUBLIC_FEEDS",
        timestamp_ms=current_ms,
        passed=directional_ref is not None and directional_ref >= config.reference_move_bps,
    )
    gap_condition = _condition(
        enabled=config.use_lag_gap,
        measured=directional_gap,
        threshold=config.min_lag_gap_bps,
        operator=">=",
        unit="bps",
        source="BINANCE_BYBIT_MINUS_LIGHTER",
        timestamp_ms=current_ms,
        passed=directional_gap is not None and directional_gap >= config.min_lag_gap_bps,
    )
    agreement = _condition(
        enabled=config.use_reference_agreement,
        measured=disagreement,
        threshold=config.max_reference_disagreement_bps,
        operator="<=",
        unit="bps",
        source="BINANCE_BYBIT_PUBLIC_FEEDS",
        timestamp_ms=current_ms,
        passed=disagreement is not None and disagreement <= config.max_reference_disagreement_bps,
    )
    ratio_guard = _condition(
        enabled=config.use_ratio_shock_guard,
        measured=ratio_move,
        threshold=config.max_ratio_move_bps,
        operator="<=",
        unit="bps",
        source="THREE_VENUE_TRAILING_RATIO",
        timestamp_ms=current_ms,
        passed=ratio_move is not None and ratio_move <= config.max_ratio_move_bps,
        detail="Requires a 60 s trailing ratio median before it can PASS",
    )
    conditions = {
        "entry_reference_direction": direction,
        "entry_lag_gap": gap_condition,
        "entry_reference_agreement": agreement,
        "entry_ratio_shock_guard": ratio_guard,
    }
    strategy_ok = bool(side) and all(
        not detail["enabled"] or detail["pass"] is True for detail in conditions.values()
    )
    signal = bool(strategy_ok and quality_ok and not _funding_blackout(current_ms, config))
    return {
        "strategy": "lighter_btc_lead_lag_scalp",
        "entry_signal": signal,
        "strategy_signal": bool(strategy_ok),
        "candidate_side": side,
        "signal_price": current["lighter"].mid if current["lighter"] else None,
        "condition_pass": {key: row["pass"] for key, row in conditions.items()},
        "conditions": conditions,
        "safeguards": safeguards,
        "metrics": {
            "returns_bps": returns,
            "lead_bps": lead,
            "gap_bps": gap,
            "directional_reference_bps": directional_ref,
            "directional_gap_bps": directional_gap,
            "reference_disagreement_bps": disagreement,
            "ratio_move_bps": ratio_move,
            "quote_ages_ms": quality_meta["ages_ms"],
        },
        "quality": {
            "pass": quality_ok,
            "reasons": quality_meta["reasons"],
        },
        "funding_blackout": _funding_blackout(current_ms, config),
        "source": {
            "name": "THREE_VENUE_AVAILABILITY_ORDER",
            "instrument": "BTC-PERPETUAL",
            "timestamp_ms": current_ms,
            "quotes": {
                venue: (
                    {"received_at_ms": quote.received_at_ms, "source_timestamp_ms": quote.source_timestamp_ms, "sequence": quote.sequence}
                    if quote else None
                )
                for venue, quote in current.items()
            },
        },
        "source_timestamp_ms": current_ms,
    }


def build_grid_frames(frames: Sequence[QuoteFrame], grid_ms: int = GRID_MS) -> List[QuoteFrame]:
    """Build a 50 ms availability grid using only quotes already received."""

    if not frames:
        return []
    _validate_frames(frames)
    step = max(1, int(grid_ms))
    start = ((frames[0].timestamp_ms + step - 1) // step) * step
    end = (frames[-1].timestamp_ms // step) * step
    latest: Dict[str, VenueQuote] = {}
    cursor = 0
    result: List[QuoteFrame] = []
    for timestamp_ms in range(start, end + 1, step):
        while cursor < len(frames) and frames[cursor].timestamp_ms <= timestamp_ms:
            latest.update(frames[cursor].quotes)
            cursor += 1
        result.append(QuoteFrame(timestamp_ms, dict(latest)))
    return result


@dataclass
class _SignalOverlap:
    """One completed paper window on the runtime's append-only feed."""
    start_ms: int
    end_ms: int
    hits: Dict[int, Tuple[Dict[str, Any], Dict[str, Any]]] = field(default_factory=dict)


def build_entry_signal_stream(
    frames: Sequence[QuoteFrame],
    config: BtcScalpConfig,
    *,
    include_evaluations: bool = True,
    compact_signals: bool = False,
    _overlap: Optional[_SignalOverlap] = None,
    _record: Optional[_SignalOverlap] = None,
) -> Dict[str, Any]:
    """Evaluate every available frame; positions never suppress markers."""

    grid = build_grid_frames(frames)
    evaluations: List[Dict[str, Any]] = []
    simulation_evaluations: List[Dict[str, Any]] = []
    entry_signals: List[Dict[str, Any]] = []
    rolling_ratio = _RollingMedian()
    lookback_frames = max(1, int(LOOKBACK_MS / GRID_MS))
    ratio_window: Deque[Tuple[int, float]] = deque()
    # A sliding window loses its initial quote history. Recompute the head
    # until *all* venues and both lookbacks are entirely inside the new window.
    # Always evaluate the last frame for full condition diagnostics.
    warm_at = None
    no_signal = {"entry_signal": False}
    for frame_index, frame in enumerate(grid):
        ratio = _ratio_value(frame)
        if ratio is not None:
            rolling_ratio.add(ratio)
            ratio_window.append((frame.timestamp_ms, ratio))
        ratio_start_ms = frame.timestamp_ms - config.ratio_lookback_ms
        while ratio_window and ratio_window[0][0] < ratio_start_ms:
            _, old_ratio = ratio_window.popleft()
            rolling_ratio.remove(old_ratio)
        if _record is not None and not include_evaluations and compact_signals:
            if warm_at is None and all(frame.quotes.get(v) is not None for v in VENUES):
                warm_at = frame.timestamp_ms + max(LOOKBACK_MS, config.ratio_lookback_ms)
            if (warm_at is not None and frame.timestamp_ms >= warm_at
                    and _overlap is not None and _overlap.start_ms <= _record.start_ms
                    and frame.timestamp_ms <= _overlap.end_ms and frame_index < len(grid) - 1):
                hit = _overlap.hits.get(frame.timestamp_ms)
                if hit:
                    _record.hits[frame.timestamp_ms] = hit
                    entry_signals.append(hit[1])
                simulation_evaluations.append(hit[0] if hit else no_signal)
                continue
        current_quotes = {venue: frame.quotes.get(venue) for venue in VENUES}
        previous_index = frame_index - lookback_frames
        previous_quotes = (
            {venue: grid[previous_index].quotes.get(venue) for venue in VENUES}
            if previous_index >= 0
            else {venue: None for venue in VENUES}
        )
        evaluation = evaluate_entry(
            [frame],
            config,
            current_quotes=current_quotes,
            previous_quotes=previous_quotes,
            ratio_move_override=(
                None
                if len(ratio_window) < 2
                else abs(ratio / rolling_ratio.median() - 1.0) * 10_000.0
                if ratio is not None and rolling_ratio.median() is not None
                else None
            ),
        )
        simulation_evaluations.append({
            "entry_signal": evaluation["entry_signal"],
            "candidate_side": evaluation["candidate_side"],
            "signal_price": evaluation["signal_price"],
            "metrics": {"quote_ages_ms": evaluation["metrics"].get("quote_ages_ms")},
        })
        if include_evaluations:
            evaluations.append(evaluation)
        if evaluation["entry_signal"]:
            signal = {
                "time": frame.timestamp_ms / 1_000.0,
                "timestamp_ms": frame.timestamp_ms,
                "price": evaluation["signal_price"],
                "side": evaluation["candidate_side"],
                "conditions": dict(evaluation["condition_pass"]),
                "gap_bps": evaluation["metrics"]["gap_bps"],
            }
            if not compact_signals:
                signal["condition_details"] = copy.deepcopy(evaluation["conditions"])
                signal["source"] = copy.deepcopy(evaluation["source"])
            entry_signals.append(signal)
            if _record is not None:
                _record.hits[frame.timestamp_ms] = simulation_evaluations[-1], signal
    return {
        "frames": grid,
        "evaluations": evaluations,
        "latest_evaluation": evaluation if grid else None,
        "simulation_evaluations": simulation_evaluations,
        "entry_signals": entry_signals,
    }


def walk_book(
    quote: VenueQuote,
    *,
    side: int,
    quantity: float,
    limit_price: float,
) -> Dict[str, Any]:
    """Walk executable levels and return cumulative fills plus any remainder."""

    if side not in {-1, 1}:
        raise ValueError("side must be 1 or -1")
    levels = sorted(
        quote.asks if side > 0 else quote.bids,
        key=lambda level: level.price,
        reverse=side < 0,
    )
    remaining = max(0.0, float(quantity))
    filled = 0.0
    notional = 0.0
    fills: List[Dict[str, float]] = []
    for level in levels:
        eligible = level.price <= limit_price if side > 0 else level.price >= limit_price
        if not eligible:
            break
        amount = min(remaining, level.size)
        if amount <= 0:
            continue
        filled += amount
        notional += amount * level.price
        fills.append({"price": level.price, "quantity": amount})
        remaining -= amount
        if remaining <= 1e-12:
            break
    return {
        "filled_quantity": filled,
        "residual_quantity": max(0.0, remaining),
        "notional_usd": notional,
        "average_price": notional / filled if filled else None,
        "levels": fills,
        "complete": remaining <= 1e-12,
        "limit_price": limit_price,
    }


def _round_down(value: float, step: float) -> float:
    return math.floor(value / step + 1e-12) * step


def _round_up(value: float, step: float) -> float:
    return math.ceil(value / step - 1e-12) * step


def _quote_for_execution(frames: Sequence[QuoteFrame], timestamp_ms: int, *, side: int, conservative: bool) -> Tuple[Optional[VenueQuote], bool]:
    after = _first_after(frames, timestamp_ms)
    base_frame = frames[after - 1] if after else None
    if not base_frame or "lighter" not in base_frame.quotes:
        return None, False
    base = base_frame.quotes["lighter"]
    if not conservative:
        return base, False
    next_quote = None
    for i in range(after, len(frames)):
        frame = frames[i]
        if frame.timestamp_ms > timestamp_ms + 100:
            break
        if "lighter" in frame.quotes:
            next_quote = frame.quotes["lighter"]
            break
    if next_quote is None:
        return base, True
    # The conservative replay takes the worse executable quote, not a future
    # quote for signal generation.
    worse = next_quote if (next_quote.ask > base.ask if side > 0 else next_quote.bid < base.bid) else base
    return worse, False


def _utc_seconds_into_hour(timestamp_ms: int) -> int:
    value = datetime.fromtimestamp(timestamp_ms / 1_000.0, tz=timezone.utc)
    return value.minute * 60 + value.second


def _scenario_config(name: str, config: BtcScalpConfig) -> Dict[str, Any]:
    if name == "base":
        return {"delay_ms": config.entry_delay_ms, "depth_fraction": 1.0, "extra_cost_bps": 0.0, "report_delay_ms": config.report_delay_ms}
    if name == "moderate":
        return {"delay_ms": 500, "depth_fraction": 0.5, "extra_cost_bps": 0.25, "report_delay_ms": config.report_delay_ms}
    if name == "severe":
        return {"delay_ms": 750, "depth_fraction": 0.25, "extra_cost_bps": 0.50, "report_delay_ms": config.report_delay_ms * 2}
    if name in {"size_250", "size_5000"}:
        return {"delay_ms": config.entry_delay_ms, "depth_fraction": 1.0, "extra_cost_bps": 0.0, "report_delay_ms": config.report_delay_ms, "notional_usd": 250.0 if name == "size_250" else 5_000.0}
    raise ValueError(f"unsupported replay scenario: {name}")


def simulate_scenario(
    frames: Sequence[QuoteFrame],
    config: BtcScalpConfig,
    scenario: str = "base",
    entry_stream: Optional[Dict[str, Any]] = None,
    *,
    include_entry_signals: bool = True,
) -> Dict[str, Any]:
    """Replay a fixed strategy with delayed entry and exit IOC fills."""

    stream = entry_stream or build_entry_signal_stream(frames, config)
    grid = stream["frames"]
    if not grid:
        return {"scenario": scenario, "entry_signals": [], "attempts": [], "fills": [], "trades": [], "unresolved": False, "halted": False, "net_pnl_usd": 0.0}
    evaluations = stream.get("simulation_evaluations") or stream["evaluations"]
    signals = stream["entry_signals"]
    scenario_values = _scenario_config(scenario, config)
    notional_target = float(scenario_values.get("notional_usd", config.target_notional_usd))
    attempts: List[Dict[str, Any]] = []
    fills: List[Dict[str, Any]] = []
    trades: List[Dict[str, Any]] = []
    previous_signal = False
    last_attempt_end_ms = -10**18
    recent_attempts: Deque[int] = deque()
    cumulative_pnl = 0.0
    peak_pnl = 0.0
    unresolved = False
    halted = False
    halted_reason = None
    index = 0
    while index < len(grid):
        frame = grid[index]
        evaluation = evaluations[index]
        is_signal = bool(evaluation["entry_signal"])
        fresh = is_signal and not previous_signal
        previous_signal = is_signal
        if not fresh or halted:
            index += 1
            continue
        timestamp_ms = frame.timestamp_ms
        while recent_attempts and recent_attempts[0] < timestamp_ms - 60_000:
            recent_attempts.popleft()
        skip_reason = None
        if timestamp_ms < last_attempt_end_ms + config.rearm_after_sec * 1_000:
            skip_reason = "rearm_cooldown"
        elif _funding_blackout(timestamp_ms, config):
            skip_reason = "funding_blackout"
        elif len(recent_attempts) >= config.max_attempts_per_minute:
            skip_reason = "request_budget"
        else:
            latest_quote = frame.quotes.get("lighter") or _quote_asof(grid, "lighter", timestamp_ms)
            side = int(evaluation["candidate_side"])
            if latest_quote is None:
                skip_reason = "lighter_quote_unavailable"
            else:
                price = latest_quote.ask if side > 0 else latest_quote.bid
                quantity = _round_down(notional_target / price, config.quantity_step_btc)
                if quantity < config.min_quantity_btc:
                    skip_reason = "below_minimum_quantity"
                else:
                    limit = price * (1.0 + config.entry_limit_offset_bps / 10_000.0) if side > 0 else price * (1.0 - config.entry_limit_offset_bps / 10_000.0)
                    limit = _round_down(limit, config.price_tick_usd) if side > 0 else _round_up(limit, config.price_tick_usd)
                    visible = sum(level.size for level in (latest_quote.asks if side > 0 else latest_quote.bids) if (level.price <= limit if side > 0 else level.price >= limit))
                    if visible < quantity * 2.0:
                        skip_reason = "insufficient_displayed_depth"
        attempt: Dict[str, Any] = {
            "decision_id": f"{scenario}-{timestamp_ms}-{len(attempts)+1}",
            "decision_timestamp_ms": timestamp_ms,
            "side": int(evaluation["candidate_side"]),
            "signal_price": evaluation.get("signal_price"),
            "quote_ages_ms": evaluation["metrics"].get("quote_ages_ms"),
            "entry_arrival_ms": timestamp_ms + int(scenario_values["delay_ms"]),
            "entry_report_ms": timestamp_ms + int(scenario_values["delay_ms"]) + int(scenario_values["report_delay_ms"]),
            "requested_notional_usd": notional_target,
            "skip_reason": skip_reason,
            "fills": [],
        }
        if skip_reason:
            attempts.append(attempt)
            index += 1
            continue
        recent_attempts.append(timestamp_ms)
        side = int(evaluation["candidate_side"])
        entry_quote, uncertain = _quote_for_execution(grid, attempt["entry_arrival_ms"], side=side, conservative=scenario != "base")
        if entry_quote is None:
            attempt["skip_reason"] = "entry_book_missing_at_arrival"
            attempt["uncertain"] = True
            attempts.append(attempt)
            last_attempt_end_ms = attempt["entry_report_ms"]
            index += 1
            continue
        decision_quote = _quote_asof(grid, "lighter", timestamp_ms) or entry_quote
        entry_price_at_decision = decision_quote.ask if side > 0 else decision_quote.bid
        entry_touch = decision_quote.ask if side > 0 else decision_quote.bid
        quantity = _round_down(notional_target / entry_touch, config.quantity_step_btc)
        entry_limit = entry_price_at_decision * (1.0 + config.entry_limit_offset_bps / 10_000.0) if side > 0 else entry_price_at_decision * (1.0 - config.entry_limit_offset_bps / 10_000.0)
        entry_limit = _round_down(entry_limit, config.price_tick_usd) if side > 0 else _round_up(entry_limit, config.price_tick_usd)
        walked = walk_book(entry_quote, side=side, quantity=quantity, limit_price=entry_limit)
        if not walked["filled_quantity"]:
            attempt["skip_reason"] = "entry_no_fill"
            attempt["uncertain"] = uncertain
            attempts.append(attempt)
            last_attempt_end_ms = attempt["entry_report_ms"]
            index += 1
            continue
        fee_bps = config.taker_fee_bps_per_side + config.paper_slippage_bps_per_side + float(scenario_values["extra_cost_bps"])
        entry_fee = walked["notional_usd"] * fee_bps / 10_000.0
        entry = {
            "fill_id": f"{attempt['decision_id']}-entry",
            "decision_id": attempt["decision_id"],
            "action": "ENTRY",
            "timestamp_ms": attempt["entry_arrival_ms"],
            "report_timestamp_ms": attempt["entry_report_ms"],
            "side": side,
            "quantity": walked["filled_quantity"],
            "average_price": walked["average_price"],
            "notional_usd": walked["notional_usd"],
            "fee_usd": entry_fee,
            "residual_quantity": walked["residual_quantity"],
            "levels": walked["levels"],
            "uncertain": uncertain,
        }
        fills.append(entry)
        attempt["fills"].append(entry)
        # Find the first adverse executable move or use the fixed 3 s exit.
        exit_decision_ms = attempt["entry_report_ms"] + config.exit_after_report_ms
        risk_trigger_ms = None
        for j in range(index, len(grid)):
            future = grid[j]
            if future.timestamp_ms >= exit_decision_ms:
                break
            if future.timestamp_ms < attempt["entry_report_ms"] or "lighter" not in future.quotes:
                continue
            executable = future.quotes["lighter"].bid if side > 0 else future.quotes["lighter"].ask
            adverse_bps = side * (executable / walked["average_price"] - 1.0) * 10_000.0
            if adverse_bps <= -config.adverse_move_exit_bps:
                risk_trigger_ms = future.timestamp_ms
                break
        if risk_trigger_ms is not None and risk_trigger_ms < exit_decision_ms:
            exit_decision_ms = risk_trigger_ms
            attempt["exit_reason"] = "adverse_executable_move"
        else:
            attempt["exit_reason"] = "fixed_three_second_timer"
        exit_arrival_ms = exit_decision_ms + config.exit_delay_ms
        exit_quote, exit_uncertain = _quote_for_execution(grid, exit_arrival_ms, side=-side, conservative=scenario != "base")
        remaining = walked["filled_quantity"]
        exit_parts: List[Dict[str, Any]] = []
        if exit_quote is not None:
            touch = exit_quote.bid if side > 0 else exit_quote.ask
            exit_limit = touch * (1.0 - config.exit_limit_offset_bps / 10_000.0) if side > 0 else touch * (1.0 + config.exit_limit_offset_bps / 10_000.0)
            exit_limit = _round_down(exit_limit, config.price_tick_usd) if side > 0 else _round_up(exit_limit, config.price_tick_usd)
            exit_walk = walk_book(exit_quote, side=-side, quantity=remaining, limit_price=exit_limit)
            if exit_walk["filled_quantity"]:
                exit_parts.append({"walked": exit_walk, "timestamp_ms": exit_arrival_ms, "uncertain": exit_uncertain})
                remaining = exit_walk["residual_quantity"]
        if remaining > config.min_quantity_btc / 2.0:
            retry_arrival_ms = exit_arrival_ms + config.report_delay_ms + config.exit_delay_ms
            retry_quote, retry_uncertain = _quote_for_execution(grid, retry_arrival_ms, side=-side, conservative=True)
            if retry_quote is not None:
                touch = retry_quote.bid if side > 0 else retry_quote.ask
                retry_limit = touch * (1.0 - config.retry_exit_limit_offset_bps / 10_000.0) if side > 0 else touch * (1.0 + config.retry_exit_limit_offset_bps / 10_000.0)
                retry_limit = _round_down(retry_limit, config.price_tick_usd) if side > 0 else _round_up(retry_limit, config.price_tick_usd)
                retry_walk = walk_book(retry_quote, side=-side, quantity=remaining, limit_price=retry_limit)
                if retry_walk["filled_quantity"]:
                    exit_parts.append({"walked": retry_walk, "timestamp_ms": retry_arrival_ms, "uncertain": retry_uncertain, "retry": True})
                    remaining = retry_walk["residual_quantity"]
        exit_notional = sum(part["walked"]["notional_usd"] for part in exit_parts)
        exit_quantity = sum(part["walked"]["filled_quantity"] for part in exit_parts)
        exit_fee = exit_notional * fee_bps / 10_000.0
        penalty = 0.0
        if remaining > config.min_quantity_btc / 2.0:
            unresolved = True
            halted = True
            halted_reason = "partial_exit_after_retry"
            defensible_quote = exit_quote or entry_quote
            mark = defensible_quote.bid if side > 0 else defensible_quote.ask
            penalty = remaining * mark * 10.0 / 10_000.0
            exit_notional += remaining * mark
            exit_quantity += remaining
            attempt["unresolved_residual_quantity"] = remaining
        exit_average = exit_notional / exit_quantity if exit_quantity else None
        gross = side * ((exit_notional if side > 0 else walked["notional_usd"]) - (walked["notional_usd"] if side > 0 else exit_notional))
        # The expression above is intentionally symmetric in notional terms;
        # for a short, entry proceeds and exit cost reverse the sign.
        if side > 0:
            gross = exit_notional - walked["notional_usd"]
        else:
            gross = walked["notional_usd"] - exit_notional
        exit_timestamp_ms = exit_parts[-1]["timestamp_ms"] if exit_parts else exit_arrival_ms
        funding_usd = 0.0
        funding_hours: set[int] = set()
        for j in range(index, len(grid)):
            future = grid[j]
            if future.timestamp_ms > exit_timestamp_ms:
                break
            if future.timestamp_ms <= attempt["entry_arrival_ms"]:
                continue
            if _utc_seconds_into_hour(future.timestamp_ms) != 0 or future.funding_rate is None:
                continue
            hour = future.timestamp_ms // 3_600_000
            if hour in funding_hours:
                continue
            funding_hours.add(hour)
            funding_usd += -side * walked["notional_usd"] * float(future.funding_rate)
        net = gross - entry_fee - exit_fee + funding_usd - penalty
        trade = {
            "trade_id": f"{attempt['decision_id']}-trade",
            "decision_id": attempt["decision_id"],
            "side": side,
            "entry_timestamp_ms": attempt["entry_arrival_ms"],
            "exit_timestamp_ms": exit_timestamp_ms,
            "quantity": exit_quantity,
            "entry_average_price": walked["average_price"],
            "exit_average_price": exit_average,
            "gross_pnl_usd": gross,
            "entry_fee_usd": entry_fee,
            "exit_fee_usd": exit_fee,
            "penalty_usd": penalty,
            "net_pnl_usd": net,
            "unresolved": remaining > config.min_quantity_btc / 2.0,
            "funding_usd": funding_usd,
        }
        fills.extend({
            "fill_id": f"{attempt['decision_id']}-exit-{idx}",
            "decision_id": attempt["decision_id"],
            "action": "EXIT_RETRY" if part.get("retry") else "EXIT",
            "timestamp_ms": part["timestamp_ms"],
            "side": -side,
            "quantity": part["walked"]["filled_quantity"],
            "average_price": part["walked"]["average_price"],
            "notional_usd": part["walked"]["notional_usd"],
            "fee_usd": exit_fee if idx == 0 else 0.0,
            "residual_quantity": part["walked"]["residual_quantity"],
            "levels": part["walked"]["levels"],
            "uncertain": part["uncertain"],
        } for idx, part in enumerate(exit_parts))
        trades.append(trade)
        attempts.append(attempt)
        cumulative_pnl += net
        peak_pnl = max(peak_pnl, cumulative_pnl)
        last_attempt_end_ms = trade["exit_timestamp_ms"]
        if cumulative_pnl <= -config.daily_loss_limit_usd:
            halted = True
            halted_reason = "daily_loss_limit"
        if peak_pnl - cumulative_pnl >= config.max_drawdown_usd:
            halted = True
            halted_reason = "peak_to_trough_drawdown_limit"
        index = bisect_right(grid, last_attempt_end_ms, key=lambda frame: frame.timestamp_ms)
    operating_cost = config.operating_cost_per_day_usd if grid else 0.0
    return {
        "scenario": scenario,
        "entry_signals": copy.deepcopy(signals) if include_entry_signals else [],
        "evaluations": evaluations[-1:] if evaluations else [],
        "attempts": attempts,
        "fills": fills,
        "trades": trades,
        "trading_pnl_usd": cumulative_pnl,
        "operating_cost_usd": operating_cost,
        "net_pnl_usd": cumulative_pnl - operating_cost,
        "unresolved": unresolved,
        "halted": halted,
        "halted_reason": halted_reason,
        "assumptions": {**scenario_values, "grid_ms": GRID_MS, "primary_exit_seconds": config.exit_after_report_ms / 1000.0},
    }


class BtcScalpRuntime:
    """Bounded live capture state and deterministic replay facade."""

    def __init__(self, state_path: Optional[Path] = None, event_path: Optional[Path] = None):
        self.state_path = state_path or Path(__file__).with_name("lighter_btc_scalp_state.json")
        self.event_path = event_path or self.state_path.with_name("lighter_btc_scalp_events.jsonl")
        self.config = BtcScalpConfig()
        self.frames: Deque[QuoteFrame] = deque(maxlen=MAX_FRAME_HISTORY)
        self._latest_evaluation: Optional[Dict[str, Any]] = None
        self._last_evaluation_at_ms = -1
        self._last_timestamp_ms = -1
        self._queue: queue.Queue[Optional[Dict[str, Any]]] = queue.Queue(maxsize=RAW_QUEUE_LIMIT)
        self._writer: Optional[threading.Thread] = None
        self._journal = BtcEventJournal(self.event_path)
        self._writer_stop = threading.Event()
        self._evaluation_inflight = False
        self._lock = threading.RLock()
        self._replay_lock = threading.Lock()
        self._replay_cache_key: Optional[Tuple[Any, ...]] = None
        self._replay_cache_result: Optional[Dict[str, Any]] = None
        self._signal_overlap: Optional[_SignalOverlap] = None
        self._load()
        self._state: Dict[str, Any] = {
            "total_frames": 0,
            "invalid_frames": 0,
            "dropped_raw_events": 0,
            "queue_overflow": False,
            "journal_error": None,
            "journal_last_write_ms": None,
            "first_timestamp_ms": None,
            "latest_timestamp_ms": None,
            "latest_error": None,
            "latest_error_timestamp_ms": None,
            "venues": {venue: {"connected": False, "book_valid": False, "last_received_at_ms": None, "last_error": None, "reconnects": 0} for venue in VENUES},
        }

    def _load(self) -> None:
        if not self.state_path.exists():
            return
        try:
            document = json.loads(self.state_path.read_text(encoding="utf-8"))
            config = document.get("config") or {}
            allowed = {key: value for key, value in config.items() if key in BtcScalpConfig.__dataclass_fields__}
            self.config = BtcScalpConfig(**allowed)
        except Exception as error:
            logger.warning("Unable to load Lighter BTC scalp config: %s", error)

    def _save(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.state_path.with_name(f"{self.state_path.name}.tmp")
        document = {"version": 1, "config": asdict(self.config), "paper_only": True, "order_submission_implemented": False}
        temporary.write_text(json.dumps(document, sort_keys=True, allow_nan=False), encoding="utf-8")
        temporary.replace(self.state_path)

    def start_writer(self) -> None:
        if self._writer and self._writer.is_alive():
            return
        self._writer_stop.clear()

        def run() -> None:
            retry_at = 0.0
            try:
                while not self._writer_stop.is_set() or not self._queue.empty():
                    try:
                        item = self._queue.get(timeout=0.25)
                    except queue.Empty:
                        continue
                    try:
                        if item is None:
                            continue
                        if time.monotonic() < retry_at:
                            with self._lock:
                                self._state["dropped_raw_events"] += 1
                            continue
                        self._journal.write(item)
                        with self._lock:
                            self._state["journal_last_write_ms"] = item["received_at_ms"]
                            self._state["journal_error"] = None
                    except (OSError, ValueError, TypeError, OverflowError) as error:
                        # Keep draining the bounded queue during a disk outage.
                        # A malformed event alone must not stop the next valid one.
                        if isinstance(error, OSError):
                            retry_at = time.monotonic() + 5
                        with self._lock:
                            if self._state["journal_error"] is None:
                                logger.warning("BTC raw journal write failed: %s", error)
                            self._state["journal_error"] = str(error)[:180]
                            self._state["dropped_raw_events"] += 1
                        self._journal.close()
                    finally:
                        self._queue.task_done()
            finally:
                self._journal.close()

        self._writer = threading.Thread(target=run, name="lighter-btc-scalp-journal", daemon=True)
        self._writer.start()

    def stop_writer(self) -> None:
        self._writer_stop.set()
        if self._writer:
            self._writer.join(timeout=5)
            if self._writer.is_alive():
                return
        self._writer = None

    def _recent_frames_locked(self, limit: int) -> List[QuoteFrame]:
        # Start at the right end of the deque. The old list(deque)[-n:]
        # touched all 120k frames every second, even on a short live read.
        frames = list(islice(reversed(self.frames), limit))
        frames.reverse()
        return frames

    def _schedule_live_evaluation_locked(self, timestamp_ms: int, *, force: bool = False) -> None:
        if self._evaluation_inflight:
            return
        if (
            not force
            and self._latest_evaluation is not None
            and timestamp_ms - self._last_evaluation_at_ms < LIVE_EVALUATION_MIN_INTERVAL_MS
        ):
            return
        frames = self._recent_frames_locked(LIVE_EVALUATION_FRAME_LIMIT)
        config = BtcScalpConfig(**asdict(self.config))
        self._evaluation_inflight = True

        def run() -> None:
            try:
                evaluation = evaluate_entry(frames, config)
                with self._lock:
                    self._latest_evaluation = evaluation
                    self._last_evaluation_at_ms = timestamp_ms
            except Exception as error:
                with self._lock:
                    self._state["latest_error"] = str(error)
                    self._state["latest_error_timestamp_ms"] = timestamp_ms
            finally:
                with self._lock:
                    self._evaluation_inflight = False

        threading.Thread(target=run, name="lighter-btc-scalp-evaluator", daemon=True).start()

    def record_raw_event(self, venue: str, received_at_ms: int, payload: Mapping[str, Any]) -> None:
        try:
            self._queue.put_nowait({"venue": venue, "received_at_ms": int(received_at_ms), "payload": payload})
        except queue.Full:
            with self._lock:
                self._state["dropped_raw_events"] += 1
                self._state["queue_overflow"] = True

    def record_frame(self, frame: QuoteFrame) -> Dict[str, Any]:
        with self._lock:
            if frame.timestamp_ms <= self._last_timestamp_ms:
                self._state["invalid_frames"] += 1
                self._state["latest_error"] = "out-of-order availability timestamp"
                self._state["latest_error_timestamp_ms"] = int(time.time() * 1000)
                return {"accepted": False, "reason": "out_of_order"}
            self._last_timestamp_ms = frame.timestamp_ms
            self.frames.append(frame)
            self._state["total_frames"] += 1
            self._state["first_timestamp_ms"] = self._state["first_timestamp_ms"] or frame.timestamp_ms
            self._state["latest_timestamp_ms"] = frame.timestamp_ms
            for venue, quote in frame.quotes.items():
                row = self._state["venues"][venue]
                row.update({"connected": True, "book_valid": bool(quote.book_valid), "last_received_at_ms": quote.received_at_ms, "last_error": None, "last_sequence": quote.sequence})
            self._schedule_live_evaluation_locked(frame.timestamp_ms)
            return {"accepted": True, "evaluation": copy.deepcopy(self._latest_evaluation)}

    def set_venue_status(self, venue: str, **updates: Any) -> None:
        if venue not in VENUES:
            return
        with self._lock:
            self._state["venues"][venue].update(updates)

    def update_config(self, updates: Mapping[str, Any]) -> Dict[str, Any]:
        allowed = set(BtcScalpConfig.__dataclass_fields__)
        unknown = sorted(set(updates) - allowed)
        if unknown:
            raise ValueError(f"Unsupported Lighter BTC scalp setting: {unknown[0]}")
        with self._lock:
            self.config = BtcScalpConfig(**{**asdict(self.config), **dict(updates)})
            self._save()
            if self.frames:
                self._schedule_live_evaluation_locked(self.frames[-1].timestamp_ms, force=True)
            return self.config_schema()

    def config_schema(self) -> Dict[str, Any]:
        c = self.config
        rows = [
            ("entry_reference_direction", "Both Binance and Bybit move in the same direction", c.use_reference_direction, "use_reference_direction", "reference_move_bps", c.reference_move_bps, 0.0, 100.0, 0.1, "bps"),
            ("entry_lag_gap", "Reference lead minus Lighter move", c.use_lag_gap, "use_lag_gap", "min_lag_gap_bps", c.min_lag_gap_bps, 0.0, 100.0, 0.1, "bps"),
            ("entry_reference_agreement", "Reference venues agree within threshold", c.use_reference_agreement, "use_reference_agreement", "max_reference_disagreement_bps", c.max_reference_disagreement_bps, 0.0, 100.0, 0.1, "bps"),
            ("entry_ratio_shock_guard", "Reference/Lighter ratio remains stable", c.use_ratio_shock_guard, "use_ratio_shock_guard", "max_ratio_move_bps", c.max_ratio_move_bps, 0.0, 500.0, 0.5, "bps"),
        ]
        conditions = []
        for key, label, enabled, enabled_field, threshold_field, value, minimum, maximum, step, unit in rows:
            conditions.append({"key": key, "label": label, "enabled": enabled, "editable_threshold": True, "threshold": {"field": threshold_field, "value": value, "min": minimum, "max": maximum, "step": step, "unit": unit}, "source": "LIGHTER_BTC_SCALP_CONFIG"})
        return {
            "strategy": "lighter_btc_lead_lag_scalp",
            "strategy_enabled": False,
            "strategy_enabled_editable": False,
            "paper_only": True,
            "live_execution_available": False,
            "order_submission_implemented": False,
            "conditions": conditions,
            "fixed_assumptions": {
                "entry_grid_ms": GRID_MS,
                "lookback_ms": LOOKBACK_MS,
                "target_notional_usd": c.target_notional_usd,
                "entry_delay_ms": c.entry_delay_ms,
                "report_delay_ms": c.report_delay_ms,
                "exit_delay_ms": c.exit_delay_ms,
                "fixed_exit_seconds": c.exit_after_report_ms / 1_000.0,
                "standard_fee_bps_per_side": c.taker_fee_bps_per_side,
                "raw_event_journal": str(self.event_path),
                "funding_blackout": f"{c.funding_blackout_before_sec}s before through {c.funding_blackout_after_sec}s after each UTC hour",
            },
        }

    def replay(self, limit: int = 10_000) -> Dict[str, Any]:
        requested_limit = max(1, min(int(limit), MAX_FRAME_HISTORY))
        with self._replay_lock:
            with self._lock:
                frames = self._recent_frames_locked(requested_limit)
                config = BtcScalpConfig(**asdict(self.config))
            cache_key = (
                requested_limit,
                len(frames),
                frames[-1].timestamp_ms if frames else None,
                json.dumps(asdict(config), sort_keys=True, separators=(",", ":")),
            )
            if self._replay_cache_key == cache_key and self._replay_cache_result is not None:
                return copy.deepcopy(self._replay_cache_result)

            # Keep only matching signals, never quote ladders or simulated
            # positions. Re-run every fill scenario on each updated window.
            record = (_SignalOverlap(frames[0].timestamp_ms, frames[-1].timestamp_ms)
                      if frames and requested_limit <= 10_000 else None)
            unchanged = self._replay_cache_key and cache_key[-1] == self._replay_cache_key[-1]
            stream = build_entry_signal_stream(
                frames,
                config,
                include_evaluations=False,
                compact_signals=True,
                _overlap=self._signal_overlap if unchanged else None,
                _record=record,
            )
            scenarios = {
                name: simulate_scenario(
                    frames,
                    config,
                    name,
                    entry_stream=stream,
                    include_entry_signals=False,
                )
                for name in ("base", "moderate", "severe", "size_250", "size_5000")
            }
            base = scenarios["base"]
            result = {
                "success": True,
                "strategy": "lighter_btc_lead_lag_scalp",
                "paper_only": True,
                "source": {"type": "THREE_VENUE_RAW_AVAILABILITY_FRAMES", "persisted": False, "frame_count": len(frames), "first_timestamp_ms": frames[0].timestamp_ms if frames else None, "latest_timestamp_ms": frames[-1].timestamp_ms if frames else None, "grid_ms": GRID_MS},
                "config": asdict(config),
                "entry_signals": stream["entry_signals"],
                "evaluations": [stream["latest_evaluation"]] if stream.get("latest_evaluation") else [],
                "fills": base["fills"],
                "trades": base["trades"],
                "scenarios": {name: {key: value for key, value in result.items() if key not in {"evaluations", "entry_signals"}} for name, result in scenarios.items()},
                "audit": {"replay_limit": requested_limit, "decision_stream_independent_of_positions": True, "live_orders_submitted": False},
            }
            self._replay_cache_key = cache_key
            self._signal_overlap = record
            self._replay_cache_result = result
            return copy.deepcopy(result)

    def status(self) -> Dict[str, Any]:
        with self._lock:
            latest = copy.deepcopy(self._latest_evaluation)
            state = copy.deepcopy(self._state)
            config = self.config
        now_ms = int(time.time() * 1000)
        latest_age = None if not latest else max(0, now_ms - int(latest.get("source_timestamp_ms") or now_ms))
        return {
            "success": True,
            "strategy": "lighter_btc_lead_lag_scalp",
            "paper_only": True,
            "order_submission_implemented": False,
            "timestamp_ms": latest.get("source_timestamp_ms") if latest else None,
            "server_time_ms": now_ms,
            "stale": latest is None or latest_age is None or latest_age > config.max_quote_age_ms * 3,
            "latest_evaluation": latest,
            "config": self.config_schema(),
            "recorder": {
                **state, "frames_in_memory": len(self.frames), "frame_capacity": MAX_FRAME_HISTORY,
                "raw_event_queue_capacity": RAW_QUEUE_LIMIT, "raw_event_queue_size": self._queue.qsize(),
                "raw_event_journal": str(self.event_path),
                "journal_writer_alive": bool(self._writer and self._writer.is_alive()),
                "journal_segment_bytes": self._journal.size, "journal_max_segment_bytes": MAX_BYTES,
                "journal_backup_count": BACKUPS, "journal_reserve_bytes": RESERVE_BYTES,
                "journal_rotations": self._journal.rotations,
            },
            "safeguards": {"live_orders": {"state": "BLOCKED", "detail": "Paper-only research build; no signing key or order submitter"}, "queue_overflow": {"state": "WAITING" if state["queue_overflow"] else "PASS", "detail": "Entries disabled after raw-event queue overflow"}, "three_venue_capture": {"state": "PASS" if all(row["connected"] and row["book_valid"] for row in state["venues"].values()) and state["venues"]["lighter"].get("ticker_connected") is True else "WAITING", "detail": "All three books and the Lighter ticker must be valid before an entry can be executable"}},
        }


def _reference_quote(venue, received_at_ms, source_timestamp_ms, sequence, bids, asks):
    # The two reference venues contribute only mid/age/sequence to the
    # strategy. Their complete updates are still journaled and applied by
    # the builders. Only Lighter is walked for simulated execution.
    bid, ask = max(bids), min(asks)
    return VenueQuote(venue, received_at_ms, bid, ask, source_timestamp_ms, sequence,
                      ticker_mid=(bid + ask) / 2.0, depth_valid=False)


class BinanceBookBuilder:
    """Sequenced Binance USD-M depth builder for the public research feed."""

    def __init__(self) -> None:
        self.bids: Dict[float, float] = {}
        self.asks: Dict[float, float] = {}
        self.last_update_id: Optional[int] = None
        self.synced = False
        self.awaiting_first_event = False
        self.gap = False

    def apply_snapshot(self, last_update_id: int, bids: Iterable[Sequence[Any]], asks: Iterable[Sequence[Any]]) -> None:
        self.bids = {float(price): float(size) for price, size in bids if float(size) > 0}
        self.asks = {float(price): float(size) for price, size in asks if float(size) > 0}
        self.last_update_id = int(last_update_id)
        self.synced = True
        self.awaiting_first_event = True
        self.gap = False

    def apply_event(self, event: Mapping[str, Any]) -> bool:
        first = int(event.get("U", 0))
        last = int(event.get("u", 0))
        previous = int(event.get("pu", self.last_update_id or 0))
        if not self.synced or self.last_update_id is None:
            self.gap = True
            return False
        if last <= self.last_update_id:
            return True
        first_event = self.awaiting_first_event
        if not (first <= self.last_update_id + 1 <= last):
            self.synced = False
            self.gap = True
            return False
        if not first_event and previous not in {self.last_update_id, 0}:
            self.synced = False
            self.gap = True
            return False
        for price, size in event.get("b", ()):
            self._apply(self.bids, price, size)
        for price, size in event.get("a", ()):
            self._apply(self.asks, price, size)
        self.last_update_id = last
        self.awaiting_first_event = False
        return self._valid()

    @staticmethod
    def _apply(book: Dict[float, float], price: Any, size: Any) -> None:
        px, qty = float(price), float(size)
        if qty == 0:
            book.pop(px, None)
        else:
            book[px] = qty

    def _valid(self) -> bool:
        return bool(self.bids and self.asks and max(self.bids) < min(self.asks))

    def quote(self, received_at_ms: int, source_timestamp_ms: Optional[int], depth: int = 20) -> Optional[VenueQuote]:
        if not self.synced or not self._valid():
            return None
        if depth == 0:
            return _reference_quote("binance", received_at_ms, source_timestamp_ms,
                                    str(self.last_update_id), self.bids, self.asks)
        bids = tuple(BookLevel(price, size) for price, size in sorted(self.bids.items(), reverse=True)[:depth])
        asks = tuple(BookLevel(price, size) for price, size in sorted(self.asks.items())[:depth])
        return VenueQuote("binance", received_at_ms, bids[0].price, asks[0].price, source_timestamp_ms, str(self.last_update_id), bids, asks, (bids[0].price + asks[0].price) / 2.0)


class BybitBookBuilder:
    """Snapshot/delta builder for Bybit V5 linear BTCUSDT order books."""

    def __init__(self) -> None:
        self.bids: Dict[float, float] = {}
        self.asks: Dict[float, float] = {}
        self.sequence: Optional[str] = None
        self.synced = False
        self.gap = False

    def apply(self, message: Mapping[str, Any]) -> bool:
        data = message.get("data") or {}
        message_type = str(message.get("type") or "").lower()
        if message_type == "snapshot":
            self.bids.clear()
            self.asks.clear()
            self.synced = True
        elif not self.synced:
            self.gap = True
            return False
        for price, size in data.get("b", ()):
            self._apply(self.bids, price, size)
        for price, size in data.get("a", ()):
            self._apply(self.asks, price, size)
        sequence = data.get("u") or data.get("seq")
        if sequence is not None:
            self.sequence = str(sequence)
        if not self._valid():
            self.gap = True
            return False
        return True

    @staticmethod
    def _apply(book: Dict[float, float], price: Any, size: Any) -> None:
        px, qty = float(price), float(size)
        if qty == 0:
            book.pop(px, None)
        else:
            book[px] = qty

    def _valid(self) -> bool:
        return bool(self.bids and self.asks and max(self.bids) < min(self.asks))

    def quote(self, received_at_ms: int, source_timestamp_ms: Optional[int], depth: int = 20) -> Optional[VenueQuote]:
        if not self.synced or not self._valid():
            return None
        if depth == 0:
            return _reference_quote("bybit", received_at_ms, source_timestamp_ms,
                                    self.sequence, self.bids, self.asks)
        bids = tuple(BookLevel(price, size) for price, size in sorted(self.bids.items(), reverse=True)[:depth])
        asks = tuple(BookLevel(price, size) for price, size in sorted(self.asks.items())[:depth])
        return VenueQuote("bybit", received_at_ms, bids[0].price, asks[0].price, source_timestamp_ms, self.sequence, bids, asks, (bids[0].price + asks[0].price) / 2.0)


class BtcScalpCollector:
    """Public three-venue collector.  It never receives an order client."""

    BINANCE_WS = "wss://fstream.binance.com/stream?streams=btcusdt@depth@100ms/btcusdt@aggTrade"
    BINANCE_DEPTH = "https://fapi.binance.com/fapi/v1/depth?symbol=BTCUSDT&limit=1000"
    BYBIT_WS = "wss://stream.bybit.com/v5/public/linear"

    def __init__(self, runtime: BtcScalpRuntime, lighter_client: Any, *, enabled: bool = True):
        self.runtime = runtime
        self.lighter_client = lighter_client
        self.enabled = enabled
        self._stop = asyncio.Event()
        self._tasks: List[asyncio.Task[Any]] = []
        self._latest: Dict[str, VenueQuote] = {}
        self._lighter_ticker_mid: Optional[float] = None
        self._last_grid_timestamp_ms = -1

    async def start(self) -> None:
        if not self.enabled or self._tasks:
            return
        self.runtime.start_writer()
        self._stop.clear()
        self._tasks = [asyncio.create_task(self._run_venue(name)) for name in VENUES]
        self._tasks.append(asyncio.create_task(self._run_lighter_ticker()))

    async def stop(self) -> None:
        if not self._tasks:
            self.runtime.stop_writer()
            return
        self._stop.set()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        self.runtime.stop_writer()

    async def _run_venue(self, venue: str) -> None:
        delay = 1.0
        while not self._stop.is_set():
            try:
                if venue == "lighter":
                    await self._lighter_loop()
                elif venue == "binance":
                    await self._binance_loop()
                else:
                    await self._bybit_loop()
                delay = 1.0
            except asyncio.CancelledError:
                raise
            except Exception as error:
                self.runtime.set_venue_status(venue, connected=False, book_valid=False, last_error=str(error)[:240], reconnects=self.runtime.status()["recorder"]["venues"][venue]["reconnects"] + 1)
                await asyncio.sleep(delay)
                delay = min(30.0, delay * 2.0)

    async def _publish(self, venue: str, quote: VenueQuote, raw: Mapping[str, Any]) -> None:
        if venue == "lighter":
            quote = replace(quote, bids=_PackedLevels(quote.bids), asks=_PackedLevels(quote.asks))
        self._latest[venue] = quote
        now_ms = quote.received_at_ms
        self.runtime.record_raw_event(venue, now_ms, raw)
        grid_timestamp_ms = (now_ms // GRID_MS) * GRID_MS
        if grid_timestamp_ms <= self._last_grid_timestamp_ms:
            return
        self._last_grid_timestamp_ms = grid_timestamp_ms
        frame = QuoteFrame(grid_timestamp_ms, dict(self._latest))
        self.runtime.record_frame(frame)

    async def _lighter_loop(self) -> None:
        while not self._stop.is_set():
            received_at_ms = int(time.time() * 1000)
            payload = await self.lighter_client.micro_market_snapshot(1, 20, 5_000, max_quote_age_ms=250)
            bids = tuple(BookLevel(float(row["price"]), float(row["size"])) for row in payload.get("bids", ())[:20])
            asks = tuple(BookLevel(float(row["price"]), float(row["size"])) for row in payload.get("asks", ())[:20])
            quote = VenueQuote("lighter", received_at_ms, bids[0].price, asks[0].price, payload.get("exchange_timestamp_ms"), str(payload.get("sequence")), bids, asks, self._lighter_ticker_mid, True, True)
            await self._publish("lighter", quote, payload)
            await asyncio.sleep(0.05)

    async def _run_lighter_ticker(self) -> None:
        delay = 1.0
        base = str(getattr(self.lighter_client, "base_url", "")).replace("https://", "wss://").replace("http://", "ws://").rstrip("/")
        if not base:
            return
        while not self._stop.is_set():
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.ws_connect(base + "/stream?readonly=true", heartbeat=20, receive_timeout=None) as ws:
                        connected = False
                        async for message in ws:
                            if self._stop.is_set():
                                return
                            if message.type != aiohttp.WSMsgType.TEXT:
                                continue
                            raw = json.loads(message.data)
                            if raw.get("type") == "connected" and not connected:
                                await ws.send_json({"type": "subscribe", "channel": "ticker/1"})
                                await ws.send_json({"type": "subscribe", "channel": "market_stats/1"})
                                connected = True
                                continue
                            channel = str(raw.get("channel") or "")
                            if not (
                                channel.startswith("ticker/")
                                or channel.startswith("ticker:")
                                or channel.startswith("market_stats/")
                                or channel.startswith("market_stats:")
                            ):
                                continue
                            payload = raw.get("ticker") or raw.get("market_stats") or raw.get("data") or raw
                            bid = _optional_number(payload.get("bid", payload.get("best_bid", payload.get("bid_price")))) if isinstance(payload, Mapping) else None
                            ask = _optional_number(payload.get("ask", payload.get("best_ask", payload.get("ask_price")))) if isinstance(payload, Mapping) else None
                            price = (
                                _optional_number(
                                    payload.get(
                                        "mid_price",
                                        payload.get(
                                            "mark_price",
                                            payload.get(
                                                "last_trade_price",
                                                payload.get("last_price", payload.get("price")),
                                            ),
                                        ),
                                    )
                                )
                                if isinstance(payload, Mapping)
                                else None
                            )
                            if bid is not None and ask is not None and bid < ask:
                                price = (bid + ask) / 2.0
                            if price is None or price <= 0:
                                continue
                            received_at_ms = int(time.time() * 1000)
                            self._lighter_ticker_mid = price
                            self.runtime.record_raw_event("lighter_ticker", received_at_ms, raw)
                            self.runtime.set_venue_status("lighter", ticker_connected=True, ticker_error=None)
                            current = self._latest.get("lighter")
                            if current is not None:
                                self._latest["lighter"] = replace(current, ticker_mid=price)
                            delay = 1.0
            except asyncio.CancelledError:
                raise
            except Exception as error:
                self.runtime.set_venue_status("lighter", ticker_connected=False, ticker_error=str(error)[:240])
                await asyncio.sleep(delay)
                delay = min(30.0, delay * 2.0)

    async def _binance_loop(self) -> None:
        builder = BinanceBookBuilder()
        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(self.BINANCE_WS, heartbeat=20) as ws:
                self.runtime.set_venue_status("binance", connected=True, book_valid=True, last_error=None)
                snapshot_task = asyncio.create_task(self._binance_snapshot(session))
                pending: List[Tuple[Mapping[str, Any], Mapping[str, Any], int]] = []
                snapshot_loaded = False
                async for message in ws:
                    if self._stop.is_set():
                        return
                    if message.type != aiohttp.WSMsgType.TEXT:
                        continue
                    raw = json.loads(message.data)
                    data = raw.get("data") or raw
                    received_at_ms = int(time.time() * 1000)
                    if data.get("e") != "depthUpdate":
                        if data.get("e") == "aggTrade":
                            self.runtime.record_raw_event("binance_trade", received_at_ms, raw)
                        continue
                    if not snapshot_loaded:
                        pending.append((data, raw, received_at_ms))
                        if not snapshot_task.done():
                            continue
                        snapshot = snapshot_task.result()
                        builder.apply_snapshot(snapshot["lastUpdateId"], snapshot.get("bids", ()), snapshot.get("asks", ()))
                        snapshot_loaded = True
                        for buffered_data, buffered_raw, buffered_received_at_ms in pending:
                            valid = builder.apply_event(buffered_data)
                            if not valid:
                                self.runtime.set_venue_status("binance", connected=True, book_valid=False, last_error="depth sequence gap; waiting for snapshot")
                                raise RuntimeError("Binance depth sequence gap")
                            quote = builder.quote(buffered_received_at_ms, buffered_data.get("E"), depth=0)
                            if quote:
                                await self._publish("binance", quote, buffered_raw)
                        pending.clear()
                        continue
                    valid = builder.apply_event(data)
                    if not valid:
                        self.runtime.set_venue_status("binance", connected=True, book_valid=False, last_error="depth sequence gap; waiting for snapshot")
                        raise RuntimeError("Binance depth sequence gap")
                    quote = builder.quote(received_at_ms, data.get("E"), depth=0)
                    if quote:
                        await self._publish("binance", quote, raw)

    async def _binance_snapshot(self, session: aiohttp.ClientSession) -> Mapping[str, Any]:
        async with session.get(self.BINANCE_DEPTH, timeout=aiohttp.ClientTimeout(total=10)) as response:
            response.raise_for_status()
            return await response.json()

    async def _bybit_loop(self) -> None:
        builder = BybitBookBuilder()
        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(self.BYBIT_WS, heartbeat=20) as ws:
                await ws.send_json({"op": "subscribe", "args": ["orderbook.50.BTCUSDT", "publicTrade.BTCUSDT"]})
                self.runtime.set_venue_status("bybit", connected=True, book_valid=False, last_error=None)
                async for message in ws:
                    if self._stop.is_set():
                        return
                    if message.type != aiohttp.WSMsgType.TEXT:
                        continue
                    raw = json.loads(message.data)
                    topic = str(raw.get("topic", ""))
                    if topic.startswith("publicTrade."):
                        self.runtime.record_raw_event("bybit_trade", int(time.time() * 1000), raw)
                        continue
                    if not topic.startswith("orderbook."):
                        continue
                    data = raw.get("data") or {}
                    event = {"type": raw.get("type"), "data": data}
                    if not builder.apply(event):
                        self.runtime.set_venue_status("bybit", connected=True, book_valid=False, last_error="order book invalid; waiting for snapshot")
                        continue
                    received_at_ms = int(time.time() * 1000)
                    quote = builder.quote(received_at_ms, raw.get("ts"), depth=0)
                    if quote:
                        await self._publish("bybit", quote, raw)


def capture_enabled_from_environment() -> bool:
    return str(os.getenv("LIGHTER_BTC_SCALP_CAPTURE_ENABLED", "1")).strip().lower() not in {"0", "false", "off", "no"}
