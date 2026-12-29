"""Read-only 24/7 Polymarket Structural Mispricing & Maker-Rebate Scanner (1B).

Monitors active Polymarket events via Gamma API (live top-of-book ``bestBid``,
``bestAsk``, ``liquidityClob``, ``volume24hrClob``, ``rewardsMaxSpread``, and
exact 2026 dynamic ``feeSchedule``) across three structural classes:

1. Exhaustive ``negRisk`` Multi-Outcome Dutch Books:
   - Buy-All (``sum(bestAsk_i) < $1.00``) and Split-Sell (``sum(bestBid_i) > $1.00``)
     net of exact dynamic taker fees.
   - Hard safeguard ``EXHAUSTIVE_OUTCOMES`` blocks ``negRiskAugmented=True`` events
     lacking an explicit ``Other`` slot (preventing false +8% arbs on open-field
     elections where unlisted candidates can still win).
2. Exact-``endDate`` Calendar & Numeric Strike Monotonicity Ladders:
   - Uses strict ISO ``endDate`` comparison + normalized question-stem matching
     (zero year-wrap regex bugs) to detect ``Buy Easier/Later YES + Buy Harder/Earlier NO < $1.00``.
3. 0%-Maker-Fee + Fee-Rebate + Liquidity-Reward Wide-Spread Books:
   - Surfaces liquid active books where ``takerOnly=True`` gives makers 0% fees,
     15%-25% taker-fee rebates, and Polymarket daily USDC liquidity rewards inside
     wide 3c-12c spreads suited to $100-$1,000 personal capital.

Jurisdiction / Data-Source Note
-------------------------------
``gamma-api.polymarket.com`` top-of-book quotes and fee schedules are accessible
from AWS Seoul (ap-northeast-2), whereas ``clob.polymarket.com`` L2 depth and
order placement return HTTP 451 from South Korea. All figures are strictly
read-only top-of-book research estimates; this module contains no order path.
"""

from __future__ import annotations

import asyncio
import gc
import gzip
import json
import logging
import math
import os
import re
import ssl
import threading
import time
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger("skhynix-daemon")

KST = timezone(timedelta(hours=9))
PASS = "PASS"
WAITING = "WAITING"
OFF = "OFF"
BLOCKED = "BLOCKED"

POLL_INTERVAL_SECONDS = 45.0
STARTUP_DELAY_SECONDS = 8.0
EVENT_PAGES = 4
EVENTS_PER_PAGE = 25
MAX_LOGGED_SPIKES = 500
MAX_JSONL_LINES = 2000
RECORDER_MIN_NET_PCT = 0.30

DEFAULT_SPIKES_PATH = Path(__file__).with_name("polymarket_arb_spikes.jsonl")


def _finite(value: Any, default: Optional[float] = None) -> Optional[float]:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(value)))


def format_kst_iso(ts_ms: int) -> str:
    dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).astimezone(KST)
    return dt.strftime("%Y-%m-%d %H:%M:%S KST")


def compute_taker_fee_per_share(price: float, market: Mapping[str, Any]) -> float:
    """Exact Polymarket 2026 dynamic taker fee per share from live ``feeSchedule``.

    ``fee_per_share = rate * (p * (1 - p)) ** exponent`` when ``feesEnabled`` is True.
    """
    if not market.get("feesEnabled"):
        return 0.0
    fs = market.get("feeSchedule") or {}
    rate = _finite(fs.get("rate"), 0.0) or 0.0
    exponent = _finite(fs.get("exponent"), 1.0) or 1.0
    if rate <= 0:
        return 0.0
    p = _clamp(price, 0.0, 1.0)
    return rate * ((p * (1.0 - p)) ** exponent)


def is_maker_zero_fee(market: Mapping[str, Any]) -> bool:
    if not market.get("feesEnabled"):
        return True
    fs = market.get("feeSchedule") or {}
    if fs.get("takerOnly") is True:
        return True
    rate = _finite(fs.get("rate"), 0.0) or 0.0
    return rate <= 0.0


def maker_rebate_pct(market: Mapping[str, Any]) -> float:
    if not market.get("feesEnabled"):
        return 0.0
    fs = market.get("feeSchedule") or {}
    return round((_finite(fs.get("rebateRate"), 0.0) or 0.0) * 100.0, 1)


def _normalize_deadline_stem(question: str) -> str:
    """Strip trailing 'by/before <date>' clause so only identical propositions pair."""
    q = str(question or "").strip().lower()
    cleaned = re.sub(r"\b(?:by|before|on or before)\s+[a-z0-9, ]+\??$", "", q).strip()
    return re.sub(r"\s+", " ", cleaned)


def _extract_up_strike(question: str) -> Optional[Tuple[str, float]]:
    """Extract normalized stem + numeric threshold for upward strike ladders."""
    q_raw = str(question or "").strip()
    q_low = q_raw.lower()
    if any(w in q_low for w in ("below", "under", "dip", "between", "less than", "not ", "never")):
        return None
    m = re.search(
        r"\b(above|over|reach|hit|exceed)\s+\$?(\d[\d,]*(?:\.\d+)?)\s*([kmb])?\b",
        q_low,
    )
    if not m:
        return None
    num = _finite(m.group(2).replace(",", ""))
    if num is None or num <= 0:
        return None
    mult = {"k": 1e3, "m": 1e6, "b": 1e9}.get(m.group(3) or "", 1.0)
    stem = (q_low[: m.start()] + " __STRIKE__ " + q_low[m.end() :]).strip()
    stem = re.sub(r"\s+", " ", stem)
    return stem, num * mult


@dataclass(frozen=True)
class PolyStrategyConfig:
    """User-controllable strategy conditions for Polymarket mispricing scans."""

    trade_size_usd: float = 1000.0
    min_dutch_net_pct: float = 0.50
    min_ladder_net_pct: float = 0.50
    min_maker_spread_cents: float = 3.0
    use_min_vol_usd: bool = True
    min_vol_usd: float = 5000.0
    use_min_liq_usd: bool = True
    min_liq_usd: float = 2000.0
    maker_zero_fee_only: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "trade_size_usd", _clamp(self.trade_size_usd, 25.0, 50000.0))
        object.__setattr__(self, "min_dutch_net_pct", _clamp(self.min_dutch_net_pct, 0.0, 50.0))
        object.__setattr__(self, "min_ladder_net_pct", _clamp(self.min_ladder_net_pct, 0.0, 50.0))
        object.__setattr__(self, "min_maker_spread_cents", _clamp(self.min_maker_spread_cents, 0.5, 50.0))
        object.__setattr__(self, "use_min_vol_usd", bool(self.use_min_vol_usd))
        object.__setattr__(self, "min_vol_usd", _clamp(self.min_vol_usd, 0.0, 10_000_000.0))
        object.__setattr__(self, "use_min_liq_usd", bool(self.use_min_liq_usd))
        object.__setattr__(self, "min_liq_usd", _clamp(self.min_liq_usd, 0.0, 10_000_000.0))
        object.__setattr__(self, "maker_zero_fee_only", bool(self.maker_zero_fee_only))


def compact_event(event: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Keep only fields needed by the scanner so 100 events use < 0.4 MB RAM."""
    mkts_out: List[Dict[str, Any]] = []
    for m in event.get("markets") or []:
        if not m.get("active") or m.get("closed") or not m.get("acceptingOrders"):
            continue
        fs = m.get("feeSchedule")
        mkts_out.append(
            {
                "id": str(m.get("id") or ""),
                "slug": str(m.get("slug") or ""),
                "question": str(m.get("question") or ""),
                "groupItemTitle": str(m.get("groupItemTitle") or ""),
                "endDate": str(m.get("endDate") or ""),
                "bestBid": _finite(m.get("bestBid"), 0.0) or 0.0,
                "bestAsk": _finite(m.get("bestAsk"), 0.0) or 0.0,
                "lastTradePrice": _finite(m.get("lastTradePrice"), 0.0) or 0.0,
                "volume24hrClob": _finite(m.get("volume24hrClob") or m.get("volume24hr"), 0.0) or 0.0,
                "liquidityClob": _finite(m.get("liquidityClob") or m.get("liquidityNum") or m.get("liquidity"), 0.0) or 0.0,
                "rewardsMaxSpread": _finite(m.get("rewardsMaxSpread"), 0.0) or 0.0,
                "negRiskOther": bool(m.get("negRiskOther")),
                "pendingDeployment": bool(m.get("pendingDeployment")),
                "feesEnabled": bool(m.get("feesEnabled")),
                "feeType": str(m.get("feeType") or "NONE"),
                "feeSchedule": (
                    {
                        "rate": _finite(fs.get("rate"), 0.0) or 0.0,
                        "exponent": _finite(fs.get("exponent"), 1.0) or 1.0,
                        "takerOnly": bool(fs.get("takerOnly")),
                        "rebateRate": _finite(fs.get("rebateRate"), 0.0) or 0.0,
                    }
                    if isinstance(fs, dict)
                    else None
                ),
            }
        )
    if not mkts_out:
        return None
    return {
        "id": str(event.get("id") or ""),
        "slug": str(event.get("slug") or ""),
        "title": str(event.get("title") or ""),
        "endDate": str(event.get("endDate") or ""),
        "volume24hr": _finite(event.get("volume24hr"), 0.0) or 0.0,
        "enableNegRisk": bool(event.get("enableNegRisk") or event.get("negRisk")),
        "negRiskAugmented": bool(event.get("negRiskAugmented")),
        "markets": mkts_out,
    }


def evaluate_negrisk_event(
    event: Mapping[str, Any],
    config: PolyStrategyConfig,
) -> Optional[Dict[str, Any]]:
    """Evaluate a multi-outcome ``negRisk`` event for Dutch-book Buy-All / Split-Sell arb."""
    if not event.get("enableNegRisk"):
        return None
    mkts = event.get("markets") or []
    if len(mkts) < 2:
        return None

    aug = bool(event.get("negRiskAugmented"))
    has_other = any(
        bool(m.get("negRiskOther"))
        or "other" in str(m.get("groupItemTitle") or m.get("question") or "").lower()
        for m in mkts
    )
    any_pending = any(bool(m.get("pendingDeployment")) for m in mkts)

    asks = [float(m.get("bestAsk") or 0.0) for m in mkts]
    bids = [float(m.get("bestBid") or 0.0) for m in mkts]
    all_asks_quoted = all(0.0 < a <= 1.0 for a in asks)
    all_bids_quoted = all(0.0 <= b < 1.0 for b in bids) and sum(bids) > 0.0

    ask_sum = sum(asks) if all_asks_quoted else None
    ask_fees = sum(compute_taker_fee_per_share(a, m) for a, m in zip(asks, mkts)) if all_asks_quoted else 0.0
    bid_sum = sum(bids) if all_bids_quoted else None
    bid_fees = sum(compute_taker_fee_per_share(b, m) for b, m in zip(bids, mkts) if b > 0) if all_bids_quoted else 0.0

    buy_gross_pct = ((1.0 - ask_sum) * 100.0) if ask_sum is not None else -999.0
    buy_net_pct = ((1.0 - ask_sum - ask_fees) * 100.0) if ask_sum is not None else -999.0
    sell_gross_pct = ((bid_sum - 1.0) * 100.0) if bid_sum is not None else -999.0
    sell_net_pct = ((bid_sum - 1.0 - bid_fees) * 100.0) if bid_sum is not None else -999.0

    if buy_net_pct >= sell_net_pct:
        best_dir = "BUY_ALL_YES"
        best_gross_pct = buy_gross_pct
        best_net_pct = buy_net_pct
        best_fee_pct = ask_fees * 100.0
        sum_price = ask_sum
    else:
        best_dir = "SPLIT_SELL_YES"
        best_gross_pct = sell_gross_pct
        best_net_pct = sell_net_pct
        best_fee_pct = bid_fees * 100.0
        sum_price = bid_sum

    est_net_usd = config.trade_size_usd * (best_net_pct / 100.0)
    min_leg_liq = min(float(m.get("liquidityClob") or 0.0) for m in mkts)
    vol_24h = float(event.get("volume24hr") or 0.0)
    fee_types = sorted({str(m.get("feeType") or "NONE") for m in mkts})

    # Hard execution safeguards (never fake toggles)
    exhaustive_ok = (not aug) or has_other
    quotes_ok = all_asks_quoted if best_dir == "BUY_ALL_YES" else all_bids_quoted
    safeguards = {
        "exhaustive_outcomes": {
            "status": PASS if exhaustive_ok else BLOCKED,
            "detail": (
                "Exhaustive set" + (" (includes Other)" if has_other else "")
                if exhaustive_ok
                else f"negRiskAugmented=True without Other bucket ({len(mkts)} named outcomes only)"
            ),
        },
        "all_legs_quoted": {
            "status": PASS if quotes_ok else BLOCKED,
            "detail": f"{len(mkts)}/{len(mkts)} legs quoted" if quotes_ok else "Missing active quote on one or more legs",
        },
        "no_pending_deployment": {
            "status": PASS if not any_pending else BLOCKED,
            "detail": "Deployed" if not any_pending else "One or more legs pending deployment",
        },
    }
    blocking = [k for k, v in safeguards.items() if v["status"] != PASS]
    all_safeguards_pass = len(blocking) == 0

    # User-controllable strategy conditions
    cond_net = PASS if best_net_pct >= config.min_dutch_net_pct else WAITING
    cond_vol = OFF if not config.use_min_vol_usd else (PASS if vol_24h >= config.min_vol_usd else WAITING)
    cond_liq = OFF if not config.use_min_liq_usd else (PASS if min_leg_liq >= config.min_liq_usd else WAITING)
    conditions = {
        "min_dutch_net_pct": {"status": cond_net, "value": round(best_net_pct, 3), "threshold": config.min_dutch_net_pct},
        "min_vol_usd": {"status": cond_vol, "value": round(vol_24h, 0), "threshold": config.min_vol_usd},
        "min_liq_usd": {"status": cond_liq, "value": round(min_leg_liq, 0), "threshold": config.min_liq_usd},
    }
    strategy_pass = all(c["status"] in {PASS, OFF} for c in conditions.values())

    return {
        "kind": "DUTCH_BOOK",
        "id": f"dutch:{event.get('slug') or event.get('id')}",
        "slug": str(event.get("slug") or ""),
        "url": f"https://polymarket.com/event/{event.get('slug') or ''}",
        "title": str(event.get("title") or ""),
        "legs": len(mkts),
        "augmented": aug,
        "has_other": has_other,
        "direction": best_dir,
        "sum_price": None if sum_price is None else round(sum_price, 4),
        "gross_pct": round(best_gross_pct, 3),
        "fee_pct": round(best_fee_pct, 3),
        "net_pct": round(best_net_pct, 3),
        "net_usd": round(est_net_usd, 2),
        "buy_net_pct": round(buy_net_pct, 3),
        "sell_net_pct": round(sell_net_pct, 3),
        "vol_24h_usd": round(vol_24h, 0),
        "min_leg_liq_usd": round(min_leg_liq, 0),
        "fee_types": fee_types,
        "end_date": str(event.get("endDate") or "")[:10],
        "safeguards": safeguards,
        "blocking_safeguards": blocking,
        "all_safeguards_pass": all_safeguards_pass,
        "conditions": conditions,
        "alert_qualified": all_safeguards_pass and strategy_pass,
    }


def evaluate_monotonicity_ladders(
    event: Mapping[str, Any],
    config: PolyStrategyConfig,
) -> List[Dict[str, Any]]:
    """Detect exact-ISO-endDate deadline ladders and same-expiry numeric strike ladders."""
    if event.get("enableNegRisk"):
        return []
    mkts = event.get("markets") or []
    if len(mkts) < 2:
        return []

    out: List[Dict[str, Any]] = []
    vol_24h = float(event.get("volume24hr") or 0.0)

    # 1. Exact ISO endDate ladders (earlier deadline implies later deadline)
    by_stem: Dict[str, List[Tuple[str, Mapping[str, Any]]]] = {}
    for m in mkts:
        q = str(m.get("question") or "")
        end_iso = str(m.get("endDate") or "")
        if not end_iso or not re.search(r"\b(?:by|before|on or before)\b", q.lower()):
            continue
        if re.search(r"\bno\s+release\b|\bnot\b|\bnever\b", q.lower()):
            continue
        stem = _normalize_deadline_stem(q)
        if len(stem) >= 6:
            by_stem.setdefault(stem, []).append((end_iso, m))

    for stem, grp in by_stem.items():
        if len(grp) < 2:
            continue
        grp.sort(key=lambda x: x[0])
        for i in range(len(grp)):
            for j in range(i + 1, len(grp)):
                if grp[i][0] >= grp[j][0]:
                    continue
                hard_m, easy_m = grp[i][1], grp[j][1]
                out.append(
                    _score_ladder_pair(
                        ladder_type="DATE_LADDER",
                        event=event,
                        hard_label=str(hard_m.get("groupItemTitle") or grp[i][0][:10]),
                        easy_label=str(easy_m.get("groupItemTitle") or grp[j][0][:10]),
                        hard_m=hard_m,
                        easy_m=easy_m,
                        vol_24h=vol_24h,
                        config=config,
                    )
                )

    # 2. Same-expiry upward strike ladders (higher strike implies lower strike)
    by_strike_stem: Dict[Tuple[str, str], List[Tuple[float, Mapping[str, Any]]]] = {}
    for m in mkts:
        end_day = str(m.get("endDate") or "")[:10]
        parsed = _extract_up_strike(str(m.get("question") or ""))
        if parsed and end_day:
            stem, threshold = parsed
            by_strike_stem.setdefault((end_day, stem), []).append((threshold, m))

    for (end_day, _), grp in by_strike_stem.items():
        if len(grp) < 2:
            continue
        grp.sort(key=lambda x: x[0])  # ascending: lower threshold = easier, higher = harder
        for i in range(len(grp)):
            for j in range(i + 1, len(grp)):
                if grp[i][0] >= grp[j][0]:
                    continue
                easy_m, hard_m = grp[i][1], grp[j][1]
                out.append(
                    _score_ladder_pair(
                        ladder_type="STRIKE_LADDER",
                        event=event,
                        hard_label=str(hard_m.get("groupItemTitle") or f"{grp[j][0]:g}"),
                        easy_label=str(easy_m.get("groupItemTitle") or f"{grp[i][0]:g}"),
                        hard_m=hard_m,
                        easy_m=easy_m,
                        vol_24h=vol_24h,
                        config=config,
                    )
                )

    return [row for row in out if row is not None]


def _score_ladder_pair(
    *,
    ladder_type: str,
    event: Mapping[str, Any],
    hard_label: str,
    easy_label: str,
    hard_m: Mapping[str, Any],
    easy_m: Mapping[str, Any],
    vol_24h: float,
    config: PolyStrategyConfig,
) -> Optional[Dict[str, Any]]:
    hard_bid = float(hard_m.get("bestBid") or 0.0)
    easy_ask = float(easy_m.get("bestAsk") or 0.0)
    if hard_bid <= 0.0 or easy_ask <= 0.0 or easy_ask >= 1.0:
        return None
    hard_no_ask = 1.0 - hard_bid
    cost = easy_ask + hard_no_ask
    gross_pct = (1.0 - cost) * 100.0
    fees = compute_taker_fee_per_share(easy_ask, easy_m) + compute_taker_fee_per_share(hard_no_ask, hard_m)
    fee_pct = fees * 100.0
    net_pct = gross_pct - fee_pct
    if gross_pct < -2.0:
        return None

    min_liq = min(float(hard_m.get("liquidityClob") or 0.0), float(easy_m.get("liquidityClob") or 0.0))
    net_usd = config.trade_size_usd * (net_pct / 100.0)
    cond_net = PASS if net_pct >= config.min_ladder_net_pct else WAITING
    cond_vol = OFF if not config.use_min_vol_usd else (PASS if vol_24h >= config.min_vol_usd else WAITING)
    cond_liq = OFF if not config.use_min_liq_usd else (PASS if min_liq >= config.min_liq_usd else WAITING)
    conditions = {
        "min_ladder_net_pct": {"status": cond_net, "value": round(net_pct, 3), "threshold": config.min_ladder_net_pct},
        "min_vol_usd": {"status": cond_vol, "value": round(vol_24h, 0), "threshold": config.min_vol_usd},
        "min_liq_usd": {"status": cond_liq, "value": round(min_liq, 0), "threshold": config.min_liq_usd},
    }
    strategy_pass = all(c["status"] in {PASS, OFF} for c in conditions.values())

    return {
        "kind": ladder_type,
        "id": f"ladder:{event.get('slug')}:{hard_m.get('id')}:{easy_m.get('id')}",
        "slug": str(event.get("slug") or ""),
        "url": f"https://polymarket.com/event/{event.get('slug') or ''}",
        "title": str(event.get("title") or ""),
        "pair_label": f"{hard_label} ({str(hard_m.get('endDate') or '')[:10]}) ⇒ {easy_label} ({str(easy_m.get('endDate') or '')[:10]})",
        "hard_yes_bid": round(hard_bid, 4),
        "easy_yes_ask": round(easy_ask, 4),
        "cost": round(cost, 4),
        "gross_pct": round(gross_pct, 3),
        "fee_pct": round(fee_pct, 3),
        "net_pct": round(net_pct, 3),
        "net_usd": round(net_usd, 2),
        "vol_24h_usd": round(vol_24h, 0),
        "min_leg_liq_usd": round(min_liq, 0),
        "all_safeguards_pass": True,
        "conditions": conditions,
        "alert_qualified": strategy_pass,
    }


def evaluate_maker_spread_market(
    event: Mapping[str, Any],
    market: Mapping[str, Any],
    config: PolyStrategyConfig,
) -> Optional[Dict[str, Any]]:
    """Evaluate a single active market for 0%-maker-fee wide-spread + rebate capture."""
    bid = float(market.get("bestBid") or 0.0)
    ask = float(market.get("bestAsk") or 0.0)
    if bid < 0.04 or ask > 0.96 or ask <= bid:
        return None

    spread_cents = (ask - bid) * 100.0
    vol_24h = float(market.get("volume24hrClob") or 0.0)
    liq = float(market.get("liquidityClob") or 0.0)
    rew_max_spread = float(market.get("rewardsMaxSpread") or 0.0)
    zero_maker = is_maker_zero_fee(market)
    rebate = maker_rebate_pct(market)
    mid = (bid + ask) / 2.0

    # Estimated gross capture per full round-trip (quoting 1c inside spread) on trade_size_usd
    inside_spread_cents = max(0.0, spread_cents - 0.2)
    est_rt_pct = (inside_spread_cents / 100.0) / max(mid, 0.05) * 100.0
    est_rt_usd = config.trade_size_usd * (inside_spread_cents / 100.0)

    cond_spr = PASS if spread_cents >= config.min_maker_spread_cents else WAITING
    cond_vol = OFF if not config.use_min_vol_usd else (PASS if vol_24h >= config.min_vol_usd else WAITING)
    cond_liq = OFF if not config.use_min_liq_usd else (PASS if liq >= config.min_liq_usd else WAITING)
    cond_fee = OFF if not config.maker_zero_fee_only else (PASS if zero_maker else WAITING)
    conditions = {
        "min_maker_spread_cents": {"status": cond_spr, "value": round(spread_cents, 2), "threshold": config.min_maker_spread_cents},
        "min_vol_usd": {"status": cond_vol, "value": round(vol_24h, 0), "threshold": config.min_vol_usd},
        "min_liq_usd": {"status": cond_liq, "value": round(liq, 0), "threshold": config.min_liq_usd},
        "maker_zero_fee_only": {"status": cond_fee, "value": zero_maker, "threshold": True},
    }
    qualified = all(c["status"] in {PASS, OFF} for c in conditions.values())

    # Rank score favors wide spread with active 24h flow and reward incentives
    rank_score = spread_cents * (max(vol_24h, 1.0) ** 0.30) * (1.2 if rew_max_spread > 0 else 1.0)

    return {
        "id": str(market.get("id") or market.get("slug") or ""),
        "slug": str(event.get("slug") or ""),
        "url": f"https://polymarket.com/event/{event.get('slug') or ''}",
        "event_title": str(event.get("title") or ""),
        "outcome_label": str(market.get("groupItemTitle") or market.get("question") or ""),
        "bid": round(bid, 3),
        "ask": round(ask, 3),
        "spread_cents": round(spread_cents, 2),
        "vol_24h_usd": round(vol_24h, 0),
        "liq_usd": round(liq, 0),
        "rewards_max_spread_cents": round(rew_max_spread, 1),
        "fee_type": str(market.get("feeType") or "NONE"),
        "maker_zero_fee": zero_maker,
        "maker_rebate_pct": rebate,
        "end_date": str(market.get("endDate") or "")[:10],
        "est_capture_usd": round(est_rt_usd, 2),
        "est_capture_pct": round(est_rt_pct, 2),
        "rank_score": round(rank_score, 3),
        "conditions": conditions,
        "qualified": qualified,
    }


class PolySpikeRecorder:
    """Position-independent 24/7 recorder for verified Polymarket structural arbs."""

    def __init__(
        self,
        storage_path: Optional[Path] = DEFAULT_SPIKES_PATH,
        min_net_pct: float = RECORDER_MIN_NET_PCT,
    ) -> None:
        self.storage_path = storage_path
        self.min_net_pct = float(min_net_pct)
        self.active: Dict[str, Dict[str, Any]] = {}
        self.history: List[Dict[str, Any]] = []
        self._load_history()

    def _load_history(self) -> None:
        if not self.storage_path or not self.storage_path.exists():
            return
        rows: List[Dict[str, Any]] = []
        try:
            with self.storage_path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        parsed = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(parsed, dict) and parsed.get("id"):
                        rows.append(parsed)
        except OSError as exc:
            logger.warning("Failed loading Polymarket spike log: %s", exc)
            return
        self.history = rows[-MAX_LOGGED_SPIKES:]

    def _persist_closed(self, event: Dict[str, Any]) -> None:
        if not self.storage_path:
            return
        try:
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            with self.storage_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(event, ensure_ascii=False) + "\n")
            lines = self.storage_path.read_text(encoding="utf-8").splitlines()
            if len(lines) > MAX_JSONL_LINES:
                tmp = self.storage_path.with_suffix(".jsonl.tmp")
                tmp.write_text("\n".join(lines[-MAX_LOGGED_SPIKES:]) + "\n", encoding="utf-8")
                os.replace(tmp, self.storage_path)
        except OSError as exc:
            logger.warning("Failed persisting Polymarket spike event: %s", exc)

    def update(self, structural_rows: Sequence[Mapping[str, Any]], now_ms: int) -> List[Dict[str, Any]]:
        newly_opened: List[Dict[str, Any]] = []
        qualifying: Dict[str, Mapping[str, Any]] = {}
        for row in structural_rows:
            if row.get("all_safeguards_pass") and float(row.get("net_pct") or -999.0) >= self.min_net_pct:
                qualifying[str(row["id"])] = row

        for key in [k for k in list(self.active.keys()) if k not in qualifying]:
            ev = self.active.pop(key)
            ev["ended_at_ms"] = now_ms
            ev["ended_at_kst"] = format_kst_iso(now_ms)
            ev["duration_sec"] = max(0, int(round((now_ms - int(ev["started_at_ms"])) / 1000.0)))
            ev["status"] = "CLOSED"
            self.history.append(ev)
            if len(self.history) > MAX_LOGGED_SPIKES:
                self.history = self.history[-MAX_LOGGED_SPIKES:]
            self._persist_closed(ev)

        for key, row in qualifying.items():
            net_pct = float(row["net_pct"])
            net_usd = float(row["net_usd"])
            if key not in self.active:
                ev = {
                    "id": f"{key}:{now_ms}",
                    "item_id": key,
                    "kind": row.get("kind"),
                    "title": row.get("title"),
                    "detail": row.get("pair_label") or f"{row.get('direction')} ({row.get('legs')} legs)",
                    "url": row.get("url"),
                    "status": "ACTIVE",
                    "started_at_ms": now_ms,
                    "started_at_kst": format_kst_iso(now_ms),
                    "last_seen_at_ms": now_ms,
                    "ended_at_ms": None,
                    "ended_at_kst": None,
                    "duration_sec": 0,
                    "samples": 1,
                    "entry_net_pct": round(net_pct, 3),
                    "peak_net_pct": round(net_pct, 3),
                    "peak_net_usd": round(net_usd, 2),
                    "last_net_pct": round(net_pct, 3),
                    "vol_24h_usd": row.get("vol_24h_usd"),
                    "min_leg_liq_usd": row.get("min_leg_liq_usd"),
                }
                self.active[key] = ev
                newly_opened.append(ev)
            else:
                ev = self.active[key]
                ev["last_seen_at_ms"] = now_ms
                ev["duration_sec"] = max(0, int(round((now_ms - int(ev["started_at_ms"])) / 1000.0)))
                ev["samples"] = int(ev.get("samples", 0)) + 1
                ev["last_net_pct"] = round(net_pct, 3)
                if net_pct > float(ev["peak_net_pct"]):
                    ev["peak_net_pct"] = round(net_pct, 3)
                    ev["peak_net_usd"] = round(net_usd, 2)

        return newly_opened


def _http_get_gzip_json(url: str, timeout: float = 15.0) -> Any:
    ctx = ssl.create_default_context()
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "User-Agent": "Mozilla/5.0",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        raw = resp.read()
        if str(resp.headers.get("Content-Encoding") or "").lower() == "gzip":
            raw = gzip.decompress(raw)
        return json.loads(raw.decode("utf-8"))


class PolymarketArbScanner:
    """24/7 read-only background scanner for Polymarket structural mispricings."""

    def __init__(
        self,
        storage_path: Optional[Path] = DEFAULT_SPIKES_PATH,
        poll_interval_seconds: float = POLL_INTERVAL_SECONDS,
        event_pages: int = EVENT_PAGES,
    ) -> None:
        self.poll_interval_seconds = float(poll_interval_seconds)
        self.event_pages = max(1, int(event_pages))
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self.recorder = PolySpikeRecorder(storage_path=storage_path)

        self._last_events: Optional[List[Dict[str, Any]]] = None
        self._last_scan_ms: int = 0
        self._last_scan_duration_ms: int = 0
        self._scan_count: int = 0
        self._last_error: str = ""
        self._connected: bool = False

    def poll_once(self) -> Dict[str, Any]:
        """Fetch top active Gamma events compactly and update spike recorder."""
        t0 = time.monotonic()
        compact_events: List[Dict[str, Any]] = []
        seen_ids: set[str] = set()
        for page in range(self.event_pages):
            offset = page * EVENTS_PER_PAGE
            url = (
                "https://gamma-api.polymarket.com/events"
                f"?active=true&closed=false&limit={EVENTS_PER_PAGE}&offset={offset}"
                "&order=volume24hr&ascending=false"
            )
            batch = _http_get_gzip_json(url, timeout=15.0)
            for ev in batch or []:
                eid = str(ev.get("id") or ev.get("slug") or "")
                if eid and eid in seen_ids:
                    continue
                if eid:
                    seen_ids.add(eid)
                slim = compact_event(ev)
                if slim is not None:
                    compact_events.append(slim)
            del batch

        if not compact_events:
            raise RuntimeError("Polymarket Gamma API returned no active events")

        now_ms = int(time.time() * 1000)
        elapsed_ms = int(round((time.monotonic() - t0) * 1000))

        # Evaluate canonical config to record 24/7 structural arbs
        canonical_cfg = PolyStrategyConfig()
        structural_all: List[Dict[str, Any]] = []
        for ev in compact_events:
            nr = evaluate_negrisk_event(ev, canonical_cfg)
            if nr is not None:
                structural_all.append(nr)
            structural_all.extend(evaluate_monotonicity_ladders(ev, canonical_cfg))

        with self._lock:
            self._last_events = compact_events
            self._last_scan_ms = now_ms
            self._last_scan_duration_ms = elapsed_ms
            self._scan_count += 1
            self._last_error = ""
            self._connected = True
            self.recorder.update(structural_all, now_ms)

        gc.collect()
        return self.snapshot(canonical_cfg, now_ms=now_ms)

    def snapshot(
        self,
        config: Optional[PolyStrategyConfig] = None,
        *,
        show_blocked: bool = True,
        limit: int = 30,
        now_ms: Optional[int] = None,
    ) -> Dict[str, Any]:
        cfg = config or PolyStrategyConfig()
        ts_now = int(now_ms if now_ms is not None else time.time() * 1000)

        with self._lock:
            events = self._last_events
            last_scan_ms = self._last_scan_ms
            scan_duration_ms = self._last_scan_duration_ms
            scan_count = self._scan_count
            last_error = self._last_error
            connected = self._connected
            active_spikes = [dict(v) for v in self.recorder.active.values()]
            history_spikes = [dict(v) for v in reversed(self.recorder.history[-100:])]

        if events is None:
            return {
                "ok": not bool(last_error),
                "read_only": True,
                "connected": connected,
                "error": last_error or "Warming up initial Polymarket Gamma scan...",
                "server_time_ms": ts_now,
                "server_time_kst": format_kst_iso(ts_now),
                "last_scan_ms": last_scan_ms,
                "last_scan_kst": format_kst_iso(last_scan_ms) if last_scan_ms else None,
                "data_age_ms": None,
                "scan_duration_ms": scan_duration_ms,
                "scan_count": scan_count,
                "config": asdict(cfg),
                "summary": {
                    "events_scanned": 0,
                    "markets_scanned": 0,
                    "exhaustive_dutch_count": 0,
                    "ladder_pairs_count": 0,
                    "maker_qualified_count": 0,
                    "structural_qualified_count": 0,
                    "blocked_augmented_count": 0,
                    "active_spikes_count": len(active_spikes),
                    "logged_spikes_count": len(history_spikes),
                    "recorder_min_net_pct": self.recorder.min_net_pct,
                },
                "dutch_books": [],
                "ladders": [],
                "maker_spreads": [],
                "blocked_audit": [],
                "active_spikes": active_spikes,
                "spike_history": history_spikes,
            }

        total_mkts = 0
        dutch_open: List[Dict[str, Any]] = []
        dutch_blocked: List[Dict[str, Any]] = []
        ladders: List[Dict[str, Any]] = []
        makers: List[Dict[str, Any]] = []

        for ev in events:
            mkts = ev.get("markets") or []
            total_mkts += len(mkts)

            nr = evaluate_negrisk_event(ev, cfg)
            if nr is not None:
                if nr["all_safeguards_pass"]:
                    dutch_open.append(nr)
                else:
                    dutch_blocked.append(nr)

            ladders.extend(evaluate_monotonicity_ladders(ev, cfg))

            for m in mkts:
                mk = evaluate_maker_spread_market(ev, m, cfg)
                if mk is not None and (mk["qualified"] or mk["spread_cents"] >= max(2.0, cfg.min_maker_spread_cents - 1.0)):
                    makers.append(mk)

        dutch_open.sort(key=lambda r: (-float(r["net_pct"]), -float(r["vol_24h_usd"])))
        dutch_blocked.sort(key=lambda r: (-float(r["gross_pct"]), -float(r["vol_24h_usd"])))
        ladders.sort(key=lambda r: (-float(r["net_pct"]), -float(r["vol_24h_usd"])))
        makers.sort(key=lambda r: (0 if r["qualified"] else 1, -float(r["rank_score"])))

        structural_qualified = sum(1 for r in dutch_open if r["alert_qualified"]) + sum(
            1 for r in ladders if r["alert_qualified"]
        )
        maker_qualified = sum(1 for r in makers if r["qualified"])
        lim = max(1, min(int(limit), 80))

        return {
            "ok": True,
            "read_only": True,
            "connected": connected,
            "error": last_error,
            "server_time_ms": ts_now,
            "server_time_kst": format_kst_iso(ts_now),
            "last_scan_ms": last_scan_ms,
            "last_scan_kst": format_kst_iso(last_scan_ms),
            "data_age_ms": max(0, ts_now - last_scan_ms),
            "scan_duration_ms": scan_duration_ms,
            "scan_count": scan_count,
            "config": asdict(cfg),
            "summary": {
                "events_scanned": len(events),
                "markets_scanned": total_mkts,
                "exhaustive_dutch_count": len(dutch_open),
                "ladder_pairs_count": len(ladders),
                "maker_qualified_count": maker_qualified,
                "structural_qualified_count": structural_qualified,
                "blocked_augmented_count": len(dutch_blocked),
                "active_spikes_count": len(active_spikes),
                "logged_spikes_count": len(history_spikes),
                "recorder_min_net_pct": self.recorder.min_net_pct,
            },
            "dutch_books": dutch_open[:lim],
            "ladders": ladders[:lim],
            "maker_spreads": makers[:lim],
            "blocked_audit": dutch_blocked[:25] if show_blocked else [],
            "active_spikes": active_spikes,
            "spike_history": history_spikes,
            "sources": {
                "gamma_events": "gamma-api.polymarket.com/events (top 100 active by 24h vol, top-of-book bestBid/bestAsk + live feeSchedule)",
                "clob_geo_note": "clob.polymarket.com L2 depth & trading return HTTP 451 from AWS Seoul (KR). Top-of-book estimates only; read-only.",
            },
        }

    def _run_loop_blocking(self) -> None:
        logger.info(
            "PolymarketArbScanner started (read-only, polling %d events every %.0fs)",
            self.event_pages * EVENTS_PER_PAGE,
            self.poll_interval_seconds,
        )
        if STARTUP_DELAY_SECONDS > 0 and self._stop.wait(STARTUP_DELAY_SECONDS):
            return
        backoff = 10.0
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                self.poll_once()
                backoff = 10.0
            except Exception as exc:
                logger.warning("PolymarketArbScanner poll error: %s", exc)
                with self._lock:
                    self._last_error = str(exc)
                    self._connected = False
                if self._stop.wait(backoff):
                    return
                backoff = min(120.0, backoff * 2.0)
                continue
            delay = self.poll_interval_seconds - (time.monotonic() - started)
            if delay > 0 and self._stop.wait(delay):
                return

    async def run(self) -> None:
        self._stop.clear()
        thread = threading.Thread(
            target=self._run_loop_blocking,
            name="polymarket-arb-scanner",
            daemon=True,
        )
        thread.start()
        try:
            while thread.is_alive():
                await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            self._stop.set()
            thread.join(timeout=3.0)
            raise
        finally:
            self._stop.set()
            thread.join(timeout=3.0)
