"""Read-only 24/7 Upbit KRW <-> Binance Spot Open-Wallet Spike Scanner.

Monitors every active Upbit KRW market that overlaps with an active Binance Spot
USDT market, sweeps live L1-L15 Upbit order books for exact trade-size VWAP, and
enforces hard execution safeguards separately from optional strategy conditions:

Execution safeguards (always evaluated, never fake toggles)
-----------------------------------------------------------
- BINANCE_TRADING: Binance Spot symbol status is ``TRADING`` (excludes ``BREAK`` / delisted).
- IDENTITY_MATCH: Verified token identity between Upbit ``english_name`` and Binance ``name``
  (catches symbol collisions such as Upbit ``KRW-AI = Gensyn`` vs Binance ``AI = Sleepless AI``).
- UPBIT_WALLET_WORKING: Upbit wallet is ``working`` and ``block_state == normal``
  (blocks suspended / withdraw-only *가두리* traps).
- UPBIT_NO_WARNING: Upbit ``market_event.warning`` is False (blocks *유의종목* / delisting).
- BINANCE_WITHDRAW_OPEN: Binance has at least one enabled withdrawal network.
- DEPTH_SUFFICIENT: Upbit L1-L15 bids cover 100% of ``trade_size_usd``.

This module is strictly read-only and contains no order-execution path.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .upbit_arb_insights import (
    DEFAULT_INSIGHTS_LOG_PATH,
    DEFAULT_MAX_FUNDING_8H_PCT,
    DEFAULT_MAX_FUT_BASIS_PCT,
    InsightJournal,
    classify_opportunity_empirically,
    extract_spike_insights,
)
from .upbit_carry_comparison import CarryComparison
from .upbit_carry_depth import CarryDepth, MAX_EXTRA_BOOKS
from .upbit_premium_history import PremiumHistory
from .upbit_lighter_market import LighterBooks, fetch_market
from .upbit_inventory_carry import (
    DEFAULT_CARRY_STATE_PATH,
    InventoryCarryTracker,
)

logger = logging.getLogger("skhynix-daemon")

KST = timezone(timedelta(hours=9))
PASS = "PASS"
WAITING = "WAITING"
OFF = "OFF"
BLOCKED = "BLOCKED"
UNAVAILABLE = "UNAVAILABLE"

VALID_PLAYBOOK_FILTERS = ("ALL", "TRANSFER_SQUEEZE", "INVENTORY_BURST")

POLL_INTERVAL_SECONDS = 20.0
UPBIT_META_TTL_SECONDS = 60.0
BINANCE_NETWORK_TTL_SECONDS = 300.0
BINANCE_EXCHANGE_INFO_TTL_SECONDS = 900.0
LIGHTER_META_TTL_SECONDS = 300.0
TOP_BOOK_CANDIDATES = 28
MAX_LOGGED_SPIKES = 500
MAX_JSONL_LINES = 2000
RECORDER_MIN_NET_PCT = 0.50

DEFAULT_SPIKES_PATH = Path(__file__).with_name("upbit_arb_spikes.jsonl")

# Verified legitimate naming differences across Upbit vs Binance (audited 2026-12-29).
KNOWN_IDENTITY_ALIASES: Dict[str, Tuple[str, str]] = {
    "ADA": ("ada", "cardano"),
    "AUCTION": ("bounce", "auction"),
    "CKB": ("nervos", "ckb"),
    "GMT": ("stepn", "green metaverse"),
    "ONG": ("ong", "ontology gas"),
}

# Explicit hard-blocked symbol collisions observed in live exchange metadata.
KNOWN_IDENTITY_COLLISIONS: Dict[str, str] = {
    "AI": "Upbit KRW-AI is Gensyn while Binance AIUSDT is Sleepless AI",
}

_IDENTITY_STOPWORDS = frozenset(
    {
        "token",
        "coin",
        "network",
        "protocol",
        "finance",
        "chain",
        "dao",
        "foundation",
        "ecosystem",
        "project",
        "official",
        "global",
        "labs",
        "world",
        "money",
        "cash",
        "the",
    }
)


def _finite(value: Any, default: Optional[float] = None) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(value)))


def format_kst_iso(ts_ms: int) -> str:
    dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).astimezone(KST)
    return dt.strftime("%Y-%m-%d %H:%M:%S KST")


def _normalize_name_tokens(name: str) -> List[str]:
    cleaned = re.sub(r"[^a-z0-9 ]", " ", str(name or "").lower())
    return [tok for tok in cleaned.split() if tok and tok not in _IDENTITY_STOPWORDS]


def verify_token_identity(
    symbol: str,
    upbit_english_name: str,
    binance_coin_name: str,
) -> Tuple[bool, str]:
    """Verify Upbit and Binance refer to the same underlying token.

    Returns ``(is_match, reason)``. Fails closed when either side's name is
    missing or disagrees without an audited alias.
    """
    sym = str(symbol or "").upper().strip()
    up_raw = str(upbit_english_name or "").strip()
    bn_raw = str(binance_coin_name or "").strip()

    if sym in KNOWN_IDENTITY_COLLISIONS:
        return False, KNOWN_IDENTITY_COLLISIONS[sym]

    if not up_raw or not bn_raw:
        return False, f"Missing token metadata (Upbit='{up_raw}', Binance='{bn_raw}')"

    up_low = up_raw.lower()
    bn_low = bn_raw.lower()
    if sym in KNOWN_IDENTITY_ALIASES:
        exp_up, exp_bn = KNOWN_IDENTITY_ALIASES[sym]
        if exp_up in up_low and exp_bn in bn_low:
            return True, f"Verified alias ({up_raw} = {bn_raw})"

    tu = _normalize_name_tokens(up_raw)
    tb = _normalize_name_tokens(bn_raw)
    su = "".join(tu)
    sb = "".join(tb)

    if su and sb and (su == sb or su in sb or sb in su):
        return True, f"Name match ({up_raw} / {bn_raw})"
    if set(tu) & set(tb):
        return True, f"Token match ({up_raw} / {bn_raw})"

    return False, f"Name mismatch: Upbit '{up_raw}' != Binance '{bn_raw}'"


@dataclass(frozen=True)
class ArbStrategyConfig:
    """User-controllable strategy conditions and fee assumptions."""

    trade_size_usd: float = 1000.0
    min_net_pct: float = 0.80
    include_krw_to_usdt: bool = True
    binance_spot_fee_bps: float = 10.0
    upbit_spot_fee_bps: float = 5.0
    use_max_withdraw_fee: bool = True
    max_withdraw_fee_usd: float = 3.0
    use_min_vol_krw_b: bool = False
    min_vol_krw_b: float = 0.5
    require_hedge_venue: bool = False
    playbook_filter: str = "ALL"
    max_fut_basis_pct: float = DEFAULT_MAX_FUT_BASIS_PCT
    max_funding_8h_pct: float = DEFAULT_MAX_FUNDING_8H_PCT

    def __post_init__(self) -> None:
        object.__setattr__(self, "trade_size_usd", _clamp(self.trade_size_usd, 50.0, 50000.0))
        object.__setattr__(self, "min_net_pct", _clamp(self.min_net_pct, 0.0, 50.0))
        object.__setattr__(self, "include_krw_to_usdt", bool(self.include_krw_to_usdt))
        object.__setattr__(self, "binance_spot_fee_bps", _clamp(self.binance_spot_fee_bps, 0.0, 50.0))
        object.__setattr__(self, "upbit_spot_fee_bps", _clamp(self.upbit_spot_fee_bps, 0.0, 25.0))
        object.__setattr__(self, "use_max_withdraw_fee", bool(self.use_max_withdraw_fee))
        object.__setattr__(self, "max_withdraw_fee_usd", _clamp(self.max_withdraw_fee_usd, 0.0, 100.0))
        object.__setattr__(self, "use_min_vol_krw_b", bool(self.use_min_vol_krw_b))
        object.__setattr__(self, "min_vol_krw_b", _clamp(self.min_vol_krw_b, 0.0, 1000.0))
        object.__setattr__(self, "require_hedge_venue", bool(self.require_hedge_venue))
        pf = str(self.playbook_filter or "ALL").upper().strip()
        if pf not in VALID_PLAYBOOK_FILTERS:
            pf = "ALL"
        object.__setattr__(self, "playbook_filter", pf)
        object.__setattr__(self, "max_fut_basis_pct", _clamp(self.max_fut_basis_pct, -20.0, 5.0))
        object.__setattr__(self, "max_funding_8h_pct", _clamp(self.max_funding_8h_pct, -5.0, 1.0))


def sweep_orderbook_vwap(
    units: Sequence[Mapping[str, Any]],
    side: str,
    target_krw: float,
) -> Dict[str, Any]:
    """Compute exact L1-L15 Upbit VWAP for sweeping ``target_krw``.

    ``side='sell'`` hits Upbit bids (selling coins into KRW).
    ``side='buy'`` lifts Upbit asks (buying coins with KRW).
    """
    if not units or target_krw <= 0:
        return {
            "sufficient": False,
            "vwap_krw": None,
            "filled_krw": 0.0,
            "available_krw": 0.0,
            "levels_used": 0,
            "best_bid": None,
            "best_ask": None,
            "spread_bps": None,
        }

    price_key = "bid_price" if side == "sell" else "ask_price"
    size_key = "bid_size" if side == "sell" else "ask_size"

    best_bid = _finite(units[0].get("bid_price"))
    best_ask = _finite(units[0].get("ask_price"))
    spread_bps: Optional[float] = None
    if best_bid and best_ask and best_bid > 0 and best_ask >= best_bid:
        mid = (best_bid + best_ask) / 2.0
        spread_bps = (best_ask - best_bid) / mid * 10000.0

    rem = float(target_krw)
    tot_krw = 0.0
    tot_qty = 0.0
    avail_krw = 0.0
    levels_used = 0

    for unit in units:
        px = _finite(unit.get(price_key))
        sz = _finite(unit.get(size_key))
        if not px or not sz or px <= 0 or sz <= 0:
            continue
        lvl_krw = px * sz
        avail_krw += lvl_krw
        if rem > 1e-6:
            take = min(rem, lvl_krw)
            tot_krw += take
            tot_qty += take / px
            rem -= take
            levels_used += 1

    sufficient = rem <= max(1.0, target_krw * 1e-6) and tot_qty > 0
    vwap = (tot_krw / tot_qty) if tot_qty > 0 else None
    return {
        "sufficient": sufficient,
        "vwap_krw": vwap,
        "filled_krw": tot_krw,
        "available_krw": avail_krw,
        "levels_used": levels_used,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "spread_bps": spread_bps,
    }


_UPBIT_NET_ALIASES: Dict[str, str] = {
    "ERC20": "ETH",
    "ETH": "ETH",
    "ARB": "ARBITRUM",
    "ARBITRUM": "ARBITRUM",
    "OP": "OPTIMISM",
    "OPTIMISM": "OPTIMISM",
    "BASE": "BASE",
    "BASENET": "BASE",
    "SOL": "SOL",
    "SOLANA": "SOL",
    "XRP": "XRP",
    "TRX": "TRX",
    "TRC20": "TRX",
    "MATIC": "MATIC",
    "POL": "MATIC",
    "POLYGON": "MATIC",
    "BTC": "BTC",
    "AVAXC": "AVAXC",
    "AVAX": "AVAXC",
    "STARKNET": "STARKNET",
    "STRK": "STARKNET",
    "SUI": "SUI",
    "APT": "APT",
    "APTOS": "APT",
    "TON": "TON",
    "GRAM": "TON",
    "NEAR": "NEAR",
    "ADA": "ADA",
    "DOGE": "DOGE",
    "DOT": "DOT",
    "ATOM": "ATOM",
    "XLM": "XLM",
    "HBAR": "HBAR",
    "ALGO": "ALGO",
    "FIL": "FIL",
    "FLOW": "FLOW",
    "KAIA": "KAIA",
    "KLAY": "KAIA",
    "KAVA": "KAVA",
    "BSC": "BSC",
    "BEP20": "BSC",
    "BNB": "BSC",
    "NEO": "NEO",
    "NEO3": "NEO",
    "CHZ": "CHZ",
    "CHZ2": "CHZ",
    "WAX": "WAX",
    "WAXP": "WAX",
    "XPL": "PLASMA",
    "PLASMA": "PLASMA",
    "A": "EOS",
    "EOS": "EOS",
    "ZK": "ZKSYNCERA",
    "ZKSYNC": "ZKSYNCERA",
    "ZKSYNCERA": "ZKSYNCERA",
    "SEI": "SEI",
    "SEIEVM": "SEI",
}

# Upbit famously does not support Binance-proprietary/wrapped rails (BSC, OPBNB,
# LIGHTNING, SEGWITBTC) for standard L1/ERC-20 tokens. Exclude them when public
# Upbit wallet metadata omits explicit net_type unless no other rail exists.
_UPBIT_UNLIKELY_RAILS = frozenset(
    {"BSC", "OPBNB", "LIGHTNING", "SEGWITBTC", "MANTLE", "ZKSYNCERA", "MANTA", "SCROLL", "LINEA", "BLAST", "MODE"}
)


def _canonical_net(name: Any) -> str:
    raw = re.sub(r"[^A-Z0-9]", "", str(name or "").upper())
    return _UPBIT_NET_ALIASES.get(raw, raw)


def select_cheapest_open_network(
    networks: Sequence[Mapping[str, Any]],
    coin_price_usd: float,
    direction: str = "withdraw",
    upbit_net_types: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """Pick the cheapest open Binance network compatible with Upbit deposits."""
    flag_key = "withdrawEnable" if direction == "withdraw" else "depositEnable"
    upbit_canon = {_canonical_net(n) for n in (upbit_net_types or []) if n}

    open_nets: List[Dict[str, Any]] = []
    for net in networks or []:
        if not bool(net.get(flag_key)):
            continue
        net_name = str(net.get("network") or "").strip() or "UNKNOWN"
        canon = _canonical_net(net_name)
        fee_coin = _finite(net.get("withdrawFee"), 0.0) or 0.0
        fee_usd = fee_coin * coin_price_usd if coin_price_usd > 0 else 0.0
        open_nets.append(
            {
                "network": net_name,
                "canon": canon,
                "withdraw_fee_coin": fee_coin,
                "withdraw_fee_usd": fee_usd,
                "withdraw_min": _finite(net.get("withdrawMin"), 0.0) or 0.0,
                "estimated_arrival_min": _finite(net.get("estimatedArrivalTime")),
            }
        )

    if not open_nets:
        return {
            "open": False,
            "network": None,
            "network_verified": False,
            "withdraw_fee_coin": None,
            "withdraw_fee_usd": None,
            "estimated_arrival_min": None,
            "open_network_count": 0,
            "open_networks": [],
        }

    verified = False
    candidates = open_nets
    if upbit_canon:
        matched = [n for n in open_nets if n["canon"] in upbit_canon]
        if matched:
            candidates = matched
            verified = True
        else:
            return {
                "open": False,
                "network": None,
                "network_verified": True,
                "withdraw_fee_coin": None,
                "withdraw_fee_usd": None,
                "estimated_arrival_min": None,
                "open_network_count": 0,
                "open_networks": [],
            }
    else:
        non_unlikely = [n for n in open_nets if n["canon"] not in _UPBIT_UNLIKELY_RAILS]
        if non_unlikely:
            candidates = non_unlikely

    candidates.sort(key=lambda item: (item["withdraw_fee_usd"], item["network"]))
    best = candidates[0]
    return {
        "open": True,
        "network": best["network"],
        "network_verified": verified,
        "withdraw_fee_coin": round(best["withdraw_fee_coin"], 8),
        "withdraw_fee_usd": round(best["withdraw_fee_usd"], 4),
        "estimated_arrival_min": best["estimated_arrival_min"],
        "open_network_count": len(candidates),
        "open_networks": [item["network"] for item in candidates[:5]],
    }


def evaluate_market_opportunity(
    *,
    symbol: str,
    market_meta: Mapping[str, Any],
    upbit_ticker: Mapping[str, Any],
    upbit_book_units: Optional[Sequence[Mapping[str, Any]]],
    upbit_wallet_entries: Sequence[Mapping[str, Any]],
    binance_spot_book: Mapping[str, Any],
    binance_trading: bool,
    binance_coin_meta: Optional[Mapping[str, Any]],
    binance_futures_book: Optional[Mapping[str, Any]],
    binance_premium: Optional[Mapping[str, Any]],
    lighter_active: bool,
    usdt_bid_krw: float,
    usdt_ask_krw: float,
    config: ArbStrategyConfig,
) -> Optional[Dict[str, Any]]:
    """Pure, deterministic evaluation of one Upbit KRW <-> Binance Spot market."""
    bn_ask = _finite(binance_spot_book.get("askPrice"))
    bn_bid = _finite(binance_spot_book.get("bidPrice"))
    if not bn_ask or not bn_bid or bn_ask <= 0 or bn_bid <= 0:
        return None
    if usdt_bid_krw <= 0 or usdt_ask_krw <= 0:
        return None

    usdt_mid_krw = (usdt_bid_krw + usdt_ask_krw) / 2.0
    ref_usdt_krw = usdt_ask_krw if config.include_krw_to_usdt else usdt_mid_krw
    target_krw = config.trade_size_usd * ref_usdt_krw

    up_en = str(market_meta.get("english_name") or "").strip()
    up_ko = str(market_meta.get("korean_name") or "").strip()
    market_event = market_meta.get("market_event") or {}
    up_warning = bool(market_event.get("warning"))
    caution_map = market_event.get("caution") or {}
    active_cautions = [k for k, v in caution_map.items() if v]

    bn_name = str((binance_coin_meta or {}).get("name") or "").strip()
    id_ok, id_reason = verify_token_identity(symbol, up_en, bn_name)

    # Upbit wallet safeguard (working + normal block state)
    upbit_working_nets: List[str] = []
    if upbit_wallet_entries:
        working_entries = [
            e
            for e in upbit_wallet_entries
            if str(e.get("wallet_state") or "").lower() == "working"
            and str(e.get("block_state") or "normal").lower() in {"normal", "active", ""}
        ]
        wallet_ok = bool(working_entries)
        upbit_working_nets = [
            str(e.get("net_type") or "").strip()
            for e in working_entries
            if str(e.get("net_type") or "").strip()
        ]
        states_seen = sorted(
            {
                str(e.get("wallet_state") or "unknown")
                for e in upbit_wallet_entries
            }
        )
        wallet_msgs = [str(e.get("message") or "").strip() for e in upbit_wallet_entries if str(e.get("message") or "").strip()]
        wallet_state_label = ",".join(states_seen)
        wallet_reason = wallet_msgs[0] if wallet_msgs else wallet_state_label
    else:
        wallet_ok = False
        wallet_state_label = "unavailable"
        wallet_reason = "No Upbit wallet status entry"

    # Binance withdrawal safeguard & cheapest Upbit-compatible network fee
    bn_networks = (binance_coin_meta or {}).get("networkList") or []
    net_info = select_cheapest_open_network(
        bn_networks,
        bn_ask,
        direction="withdraw",
        upbit_net_types=upbit_working_nets or None,
    )
    bn_dep_info = select_cheapest_open_network(
        bn_networks,
        bn_bid,
        direction="deposit",
        upbit_net_types=upbit_working_nets or None,
    )

    # Upbit price / L1-L15 sweep (or ticker fallback if book was not in top-N)
    used_book = bool(upbit_book_units)
    if used_book and upbit_book_units is not None:
        sell_sweep = sweep_orderbook_vwap(upbit_book_units, "sell", target_krw)
        buy_sweep = sweep_orderbook_vwap(upbit_book_units, "buy", target_krw)
        up_sell_vwap = sell_sweep["vwap_krw"]
        up_buy_vwap = buy_sweep["vwap_krw"]
        depth_ok = bool(sell_sweep["sufficient"])
        up_avail_usd = sell_sweep["available_krw"] / usdt_mid_krw
        up_spread_bps = sell_sweep["spread_bps"]
        levels_used = sell_sweep["levels_used"]
    else:
        last_px = _finite(upbit_ticker.get("trade_price"))
        up_sell_vwap = last_px
        up_buy_vwap = last_px
        depth_ok = False
        up_avail_usd = 0.0
        up_spread_bps = None
        levels_used = 0

    if not up_sell_vwap or up_sell_vwap <= 0:
        return None

    vol_24h_krw = _finite(upbit_ticker.get("acc_trade_price_24h"), 0.0) or 0.0
    vol_24h_krw_b = vol_24h_krw / 1e9

    # Forward arb economics: Buy Binance Spot -> Transfer -> Sell Upbit KRW [-> Buy Upbit USDT]
    gross_pct = ((up_sell_vwap / ref_usdt_krw) / bn_ask - 1.0) * 100.0
    repat_fee_bps = config.upbit_spot_fee_bps if config.include_krw_to_usdt else 0.0
    trade_fee_bps = config.binance_spot_fee_bps + config.upbit_spot_fee_bps + repat_fee_bps
    trade_fee_pct = trade_fee_bps / 100.0
    withdraw_fee_usd = net_info["withdraw_fee_usd"] if net_info["open"] else None
    withdraw_fee_pct = (withdraw_fee_usd / config.trade_size_usd * 100.0) if withdraw_fee_usd is not None else 0.0
    net_pct = gross_pct - trade_fee_pct - withdraw_fee_pct
    net_usd = config.trade_size_usd * (net_pct / 100.0)

    # Reverse arb reference: Buy Upbit KRW -> Transfer -> Sell Binance Spot
    rev_gross_pct: Optional[float] = None
    rev_net_pct: Optional[float] = None
    if up_buy_vwap and up_buy_vwap > 0:
        rev_ref_krw = usdt_bid_krw if config.include_krw_to_usdt else usdt_mid_krw
        rev_gross_pct = (bn_bid / (up_buy_vwap / rev_ref_krw) - 1.0) * 100.0
        rev_net_pct = rev_gross_pct - trade_fee_pct

    # Short-hedge venue & futures funding telemetry (separates backwardation from spot premium)
    has_bn_fut = bool(binance_futures_book and _finite(binance_futures_book.get("bidPrice"), 0.0))
    if lighter_active:
        hedge_venue = "LIGHTER_0BP"
    elif has_bn_fut:
        hedge_venue = "BINANCE_FUT"
    else:
        hedge_venue = "NONE"

    bn_funding_8h_pct: Optional[float] = None
    bn_fut_basis_pct: Optional[float] = None
    bn_fut_bid_usd: Optional[float] = None
    bn_fut_ask_usd: Optional[float] = None
    bn_next_funding_ms: Optional[int] = None
    if binance_premium:
        fr = _finite(binance_premium.get("lastFundingRate"))
        if fr is not None:
            bn_funding_8h_pct = fr * 100.0
        nft = _finite(binance_premium.get("nextFundingTime"))
        if nft and nft > 0:
            bn_next_funding_ms = int(nft)
    if binance_futures_book:
        fb = _finite(binance_futures_book.get("bidPrice"))
        fa = _finite(binance_futures_book.get("askPrice"))
        if fb and fb > 0:
            bn_fut_bid_usd = fb
            bn_fut_basis_pct = (fb / bn_ask - 1.0) * 100.0
        if fa and fa > 0:
            bn_fut_ask_usd = fa

    # 1. Execution Safeguards (hard gates, never optional strategy toggles)
    safeguards = {
        "binance_trading": {
            "status": PASS if binance_trading else BLOCKED,
            "detail": "TRADING" if binance_trading else "Not active TRADING on Binance Spot",
        },
        "identity_match": {
            "status": PASS if id_ok else BLOCKED,
            "detail": id_reason,
        },
        "upbit_wallet_working": {
            "status": PASS if wallet_ok else BLOCKED,
            "detail": f"{wallet_state_label}" + (f" ({wallet_reason})" if wallet_reason and wallet_reason != wallet_state_label else ""),
        },
        "upbit_no_warning": {
            "status": PASS if not up_warning else BLOCKED,
            "detail": "Clean" if not up_warning else "Upbit 유의종목 warning active",
        },
        "binance_withdraw_open": {
            "status": PASS if net_info["open"] else BLOCKED,
            "detail": (
                f"{net_info['network']} (${net_info['withdraw_fee_usd']:.2f})"
                if net_info["open"]
                else "No enabled Binance withdrawal network"
            ),
        },
        "depth_sufficient": {
            "status": PASS if depth_ok else (BLOCKED if used_book else UNAVAILABLE),
            "detail": (
                f"L15 depth ${up_avail_usd:,.0f} ({levels_used} lvls)"
                if used_book
                else "Not in top-30 book sweep"
            ),
        },
    }
    blocking_safeguards = [
        key for key, item in safeguards.items() if item["status"] != PASS
    ]
    all_safeguards_pass = len(blocking_safeguards) == 0

    # 2. User-Controllable Strategy Conditions
    cond_net = PASS if net_pct >= config.min_net_pct else WAITING
    if not config.use_max_withdraw_fee:
        cond_gas = OFF
    elif withdraw_fee_usd is None:
        cond_gas = WAITING
    else:
        cond_gas = PASS if withdraw_fee_usd <= config.max_withdraw_fee_usd else WAITING

    if not config.use_min_vol_krw_b:
        cond_vol = OFF
    else:
        cond_vol = PASS if vol_24h_krw_b >= config.min_vol_krw_b else WAITING

    if not config.require_hedge_venue:
        cond_hedge = OFF
    else:
        cond_hedge = PASS if hedge_venue != "NONE" else WAITING

    # Empirical Playbook Regime filter (Transfer-Squeeze vs Inventory-Burst)
    basis_squeeze = bn_fut_basis_pct is not None and bn_fut_basis_pct <= config.max_fut_basis_pct
    fr_squeeze = bn_funding_8h_pct is not None and bn_funding_8h_pct <= config.max_funding_8h_pct
    has_deriv_telemetry = (bn_fut_basis_pct is not None) or (bn_funding_8h_pct is not None)
    if config.playbook_filter == "ALL":
        cond_playbook = OFF
        playbook_val = "SQUEEZE" if (basis_squeeze or fr_squeeze) else ("BURST" if has_deriv_telemetry else "NO_PERP")
        playbook_thresh = "All regimes (no filter)"
    elif config.playbook_filter == "TRANSFER_SQUEEZE":
        if not has_deriv_telemetry:
            cond_playbook = UNAVAILABLE
            playbook_val = "NO_PERP"
        elif basis_squeeze or fr_squeeze:
            cond_playbook = PASS
            playbook_val = "SQUEEZE"
        else:
            cond_playbook = WAITING
            playbook_val = "CLEAN_BURST"
        playbook_thresh = f"basis <= {config.max_fut_basis_pct:.1f}% or 8h FR <= {config.max_funding_8h_pct:.2f}%"
    else:  # INVENTORY_BURST
        if not has_deriv_telemetry:
            cond_playbook = UNAVAILABLE
            playbook_val = "NO_PERP"
        elif not (basis_squeeze or fr_squeeze):
            cond_playbook = PASS
            playbook_val = "CLEAN_BURST"
        else:
            cond_playbook = WAITING
            playbook_val = "SQUEEZE"
        playbook_thresh = f"clean basis > {config.max_fut_basis_pct:.1f}% & 8h FR > {config.max_funding_8h_pct:.2f}%"

    conditions = {
        "min_net_pct": {
            "status": cond_net,
            "value": round(net_pct, 3),
            "threshold": config.min_net_pct,
        },
        "max_withdraw_fee_usd": {
            "status": cond_gas,
            "value": None if withdraw_fee_usd is None else round(withdraw_fee_usd, 3),
            "threshold": config.max_withdraw_fee_usd,
        },
        "min_vol_krw_b": {
            "status": cond_vol,
            "value": round(vol_24h_krw_b, 2),
            "threshold": config.min_vol_krw_b,
        },
        "require_hedge_venue": {
            "status": cond_hedge,
            "value": hedge_venue,
            "threshold": "LIGHTER_0BP or BINANCE_FUT",
        },
        "playbook_regime": {
            "status": cond_playbook,
            "value": playbook_val,
            "threshold": playbook_thresh,
        },
    }

    strategy_conditions_pass = all(
        item["status"] in {PASS, OFF} for item in conditions.values()
    )
    alert_qualified = all_safeguards_pass and strategy_conditions_pass

    return {
        "symbol": symbol,
        "market": f"KRW-{symbol}",
        "upbit_en": up_en,
        "upbit_ko": up_ko,
        "binance_name": bn_name,
        "vol_24h_krw_b": round(vol_24h_krw_b, 2),
        "used_orderbook": used_book,
        "upbit_vwap_krw": round(up_sell_vwap, 6),
        "upbit_buy_vwap_krw": None if up_buy_vwap is None else round(up_buy_vwap, 6),
        "upbit_buy_sufficient": bool(used_book and buy_sweep["sufficient"]),
        "usdt_mid_krw": round(usdt_mid_krw, 2),
        "upbit_spread_bps": None if up_spread_bps is None else round(up_spread_bps, 2),
        "upbit_l15_depth_usd": round(up_avail_usd, 1),
        "upbit_levels_used": levels_used,
        "binance_ask_usd": bn_ask,
        "binance_bid_usd": bn_bid,
        "bn_fut_bid_usd": bn_fut_bid_usd,
        "bn_fut_ask_usd": bn_fut_ask_usd,
        "bn_next_funding_ms": bn_next_funding_ms,
        "gross_pct": round(gross_pct, 3),
        "trade_fee_pct": round(trade_fee_pct, 3),
        "withdraw_fee_usd": None if withdraw_fee_usd is None else round(withdraw_fee_usd, 3),
        "withdraw_fee_pct": round(withdraw_fee_pct, 3),
        "net_pct": round(net_pct, 3),
        "net_usd": round(net_usd, 2),
        "rev_gross_pct": None if rev_gross_pct is None else round(rev_gross_pct, 3),
        "rev_net_pct": None if rev_net_pct is None else round(rev_net_pct, 3),
        "cheapest_network": net_info["network"],
        "network_verified": bool(net_info.get("network_verified")),
        "estimated_arrival_min": net_info.get("estimated_arrival_min"),
        "open_networks": net_info["open_networks"],
        "binance_deposit_open": bn_dep_info["open"],
        "wallet_state": wallet_state_label,
        "warning": up_warning,
        "cautions": active_cautions,
        "hedge_venue": hedge_venue,
        "bn_funding_8h_pct": None if bn_funding_8h_pct is None else round(bn_funding_8h_pct, 4),
        "bn_fut_basis_pct": None if bn_fut_basis_pct is None else round(bn_fut_basis_pct, 3),
        "safeguards": safeguards,
        "blocking_safeguards": blocking_safeguards,
        "all_safeguards_pass": all_safeguards_pass,
        "conditions": conditions,
        "strategy_conditions_pass": strategy_conditions_pass,
        "alert_qualified": alert_qualified,
    }


class SpikeRecorder:
    """Tracks position-independent lifecycles of verified open-wallet spikes."""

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
            with self.storage_path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        parsed = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(parsed, dict) and parsed.get("symbol"):
                        rows.append(parsed)
        except OSError as exc:
            logger.warning("Failed to load Upbit arb spike log %s: %s", self.storage_path, exc)
            return
        self.history = rows[-MAX_LOGGED_SPIKES:]

    def _persist_closed(self, event: Dict[str, Any]) -> None:
        if not self.storage_path:
            return
        try:
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            with self.storage_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(event, ensure_ascii=False) + "\n")
            # Compact file when it exceeds MAX_JSONL_LINES
            lines = self.storage_path.read_text(encoding="utf-8").splitlines()
            if len(lines) > MAX_JSONL_LINES:
                trimmed = lines[-MAX_LOGGED_SPIKES:]
                tmp = self.storage_path.with_suffix(".jsonl.tmp")
                tmp.write_text("\n".join(trimmed) + "\n", encoding="utf-8")
                os.replace(tmp, self.storage_path)
        except OSError as exc:
            logger.warning("Failed to persist Upbit arb spike event: %s", exc)

    def update(self, rows: Sequence[Mapping[str, Any]], now_ms: int) -> List[Dict[str, Any]]:
        """Update active/closed spike lifecycles from the latest evaluated scan.

        Returns list of newly opened spike events in this tick.
        """
        newly_opened: List[Dict[str, Any]] = []
        qualifying_by_sym: Dict[str, Mapping[str, Any]] = {}
        for row in rows:
            if row.get("all_safeguards_pass") and float(row.get("net_pct") or -999.0) >= self.min_net_pct:
                qualifying_by_sym[str(row["symbol"])] = row

        # Close spikes that are no longer qualifying
        ended_syms = [sym for sym in list(self.active.keys()) if sym not in qualifying_by_sym]
        for sym in ended_syms:
            ev = self.active.pop(sym)
            ev["ended_at_ms"] = now_ms
            ev["ended_at_kst"] = format_kst_iso(now_ms)
            ev["duration_sec"] = max(0, int(round((now_ms - int(ev["started_at_ms"])) / 1000.0)))
            ev["status"] = "CLOSED"
            self.history.append(ev)
            if len(self.history) > MAX_LOGGED_SPIKES:
                self.history = self.history[-MAX_LOGGED_SPIKES:]
            self._persist_closed(ev)

        # Open or extend active spikes
        for sym, row in qualifying_by_sym.items():
            net_pct = float(row["net_pct"])
            net_usd = float(row["net_usd"])
            if sym not in self.active:
                ev = {
                    "id": f"{sym}:{now_ms}",
                    "symbol": sym,
                    "market": row["market"],
                    "upbit_en": row["upbit_en"],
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
                    "last_net_usd": round(net_usd, 2),
                    "gross_pct": row["gross_pct"],
                    "cheapest_network": row["cheapest_network"],
                    "withdraw_fee_usd": row["withdraw_fee_usd"],
                    "estimated_arrival_min": row.get("estimated_arrival_min"),
                    "hedge_venue": row["hedge_venue"],
                    "bn_funding_8h_pct": row["bn_funding_8h_pct"],
                    "bn_fut_basis_pct": row.get("bn_fut_basis_pct"),
                    "empirical_playbook": (
                        "TRANSFER_SQUEEZE"
                        if (
                            (row.get("bn_fut_basis_pct") is not None and float(row["bn_fut_basis_pct"]) <= DEFAULT_MAX_FUT_BASIS_PCT)
                            or (row.get("bn_funding_8h_pct") is not None and float(row["bn_funding_8h_pct"]) <= DEFAULT_MAX_FUNDING_8H_PCT)
                        )
                        else "INVENTORY_BURST"
                    ),
                    "upbit_vwap_krw": row["upbit_vwap_krw"],
                    "binance_ask_usd": row["binance_ask_usd"],
                    "upbit_l15_depth_usd": row["upbit_l15_depth_usd"],
                }
                self.active[sym] = ev
                newly_opened.append(ev)
            else:
                ev = self.active[sym]
                ev["last_seen_at_ms"] = now_ms
                ev["duration_sec"] = max(0, int(round((now_ms - int(ev["started_at_ms"])) / 1000.0)))
                ev["samples"] = int(ev.get("samples", 0)) + 1
                ev["last_net_pct"] = round(net_pct, 3)
                ev["last_net_usd"] = round(net_usd, 2)
                if net_pct > float(ev["peak_net_pct"]):
                    ev["peak_net_pct"] = round(net_pct, 3)
                    ev["peak_net_usd"] = round(net_usd, 2)
                    ev["upbit_vwap_krw"] = row["upbit_vwap_krw"]
                    ev["binance_ask_usd"] = row["binance_ask_usd"]
                    ev["gross_pct"] = row["gross_pct"]
                ev["cheapest_network"] = row["cheapest_network"]
                ev["withdraw_fee_usd"] = row["withdraw_fee_usd"]
                ev["estimated_arrival_min"] = row.get("estimated_arrival_min")
                ev["hedge_venue"] = row["hedge_venue"]
                ev["bn_funding_8h_pct"] = row["bn_funding_8h_pct"]
                ev["bn_fut_basis_pct"] = row.get("bn_fut_basis_pct")
                ev["empirical_playbook"] = (
                    "TRANSFER_SQUEEZE"
                    if (
                        (row.get("bn_fut_basis_pct") is not None and float(row["bn_fut_basis_pct"]) <= DEFAULT_MAX_FUT_BASIS_PCT)
                        or (row.get("bn_funding_8h_pct") is not None and float(row["bn_funding_8h_pct"]) <= DEFAULT_MAX_FUNDING_8H_PCT)
                    )
                    else "INVENTORY_BURST"
                )

        return newly_opened


@lru_cache(maxsize=1)
def _public_tls_context():
    # Share the immutable trust store across scanner requests and depth workers.
    return ssl.create_default_context()


def _http_get_json(url: str, timeout: float = 12.0) -> Any:
    ctx = _public_tls_context()
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "SKHynix-UpbitArbScanner/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _upbit_withdrawal_terms(sym, network=None):
    """Authenticated GET only. Do not persist balances, addresses or signed headers."""
    import hashlib
    import uuid
    import jwt
    from .config import config

    query = urllib.parse.urlencode({"currency":sym, "net_type":network or sym})
    token = jwt.encode(dict(access_key=config.UPBIT_ACCESS_KEY, nonce=str(uuid.uuid4()),
                            query_hash=hashlib.sha512(query.encode()).hexdigest(), query_hash_alg="SHA512"),
                       config.UPBIT_SECRET_KEY, algorithm="HS512")
    if isinstance(token, bytes):
        token = token.decode("ascii")
    req = urllib.request.Request("https://api.upbit.com/v1/withdraws/chance?"+query,
                                 headers={"Authorization":"Bearer "+token, "Accept":"application/json"})
    with urllib.request.urlopen(req, timeout=2.0) as response:
        info = json.load(response)
    limit = info["withdraw_limit"]
    fee = _finite(info["currency"].get("withdraw_fee"))
    minimum = _finite(limit.get("minimum"))
    if limit.get("can_withdraw") is True and fee is not None and fee >= 0 and minimum is not None and minimum >= 0:
        return dict(fee=fee, minimum=minimum)
    return None


def transfer_market(rows, depth, wallets, coins, terms, premiums):
    """Only explicitly matching networks qualify. Public fallback names are insufficient."""
    result = {}
    for row in rows:
        sym = row["symbol"]
        checks = row["safeguards"]
        safe = all(checks[k]["status"] == PASS for k in
                   ("identity_match", "binance_trading", "upbit_no_warning"))
        fx = row["usdt_mid_krw"]
        if not fx or not row["used_orderbook"] or sym not in depth.spot:
            continue
        quote = dict(safe=safe, bn=depth.proxy.get(sym,{}), up=depth.spot[sym],
                     future=depth.futures.get(sym,{}), fx=fx, funding=row["bn_funding_8h_pct"],
                     next=int(_finite(premiums.get(sym,{}).get("nextFundingTime"),0)))
        quote["receiving"] = {"in": [], "out": []}
        result[sym] = quote
        quote["out_networks"] = {}
        networks = {_canonical_net(w["net_type"]):w["net_type"] for w in wallets.get(sym,[])
                    if w.get("net_type") and w.get("wallet_state")=="working"
                    and w.get("block_state","normal") in ("normal","active","")}
        for net in coins.get(sym, {}).get("networkList",[]):
            name = net.get("network")
            if not name or _canonical_net(name) not in networks:
                continue
            # Existing transfers only require the destination network to
            # receive. Their original fee and ETA stay fixed in the ledger.
            quote["receiving"]["in"].append(name)
            if net.get("depositEnable"):
                quote["receiving"]["out"].append(name)
            eta = max(0., _finite(net.get("estimatedArrivalTime"),0.))
            fee, minimum = _finite(net.get("withdrawFee")), _finite(net.get("withdrawMin"))
            if (net.get("withdrawEnable") and fee is not None and fee >= 0 and minimum is not None
                    and minimum >= 0 and ("in" not in quote or fee < quote["in"]["fee"])):
                quote["in"] = dict(network=name, fee=fee, minimum=minimum, eta=eta)
            if net.get("depositEnable"):
                quote["out_networks"][networks[_canonical_net(name)]] = dict(network=name, eta=eta)
            if (sym in terms and net.get("depositEnable") and _canonical_net(name)==sym):
                quote["out"] = dict(network=name, eta=eta, **terms[sym])
    return result


def _sequential_markets(market, cache, now, shipment):
    """Refresh verified Upbit fees and prioritized depth without changing the fifth arm."""
    from concurrent.futures import ThreadPoolExecutor

    ranked = {"out": [], "in": []}
    for sym, q in market.items():
        if not q["safe"] or not q["future"] or q["funding"] is None:
            continue
        for side, up, bn in (("out","ask","bid"), ("in","bid","ask")):
            if not (q.get("out_networks") if side == "out" else q.get("in")):
                continue
            ref = _finite(q["bn"].get(bn+"Price"))
            levels = q["up"][up]
            if ref and ref > 0 and levels and levels[0][0]:
                ratio = levels[0][0]/q["fx"]/ref
                ranked[side].append((ratio if side == "out" else -ratio, sym))
    for rows in ranked.values():
        rows.sort()

    # Query the lowest prospective buys first, expanding coverage on every scan.
    # Each quote applies exclusively to its verified Upbit currency/network pair.
    for key, (expiry, _) in list(cache.items()):
        if expiry <= now:
            del cache[key]
    pending, extra = [], []
    for _, sym in ranked["out"]:
        q = market[sym]
        seen = bool(q.get("out")) or any((sym,k) in cache and cache[sym,k][1] for k in q["out_networks"])
        for network, rail in q["out_networks"].items():
            if q.get("out") and rail["network"] == q["out"]["network"]:
                continue
            if (sym,network) not in cache:
                (extra if seen else pending).append((sym,network))
                seen = True
    pending.extend(extra)

    def refresh(key):
        try:
            return _upbit_withdrawal_terms(*key)
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="paper-route") as pool:
        for key, value in zip(pending[:4],pool.map(refresh, pending[:4])):
            cache[key] = (now+(900 if value else 120), value)
        for _, sym in ranked["out"]:
            q = market[sym]
            choices = [q["out"]] if q.get("out") else []
            for network, rail in q["out_networks"].items():
                terms = cache.get((sym,network), (0,None))[1]
                if terms:
                    choices.append(dict(rail, **terms))
            if choices:
                q["sequential_out"] = min(choices, key=lambda c: (c["fee"], c["eta"]))

        # Top-of-book is enough for many symbols. Request a complete book for
        # thin leaders on both sides, independent of what this account holds.
        requests = set()
        def plan(sym, size):
            for venue, book in (("Binance",market[sym]["bn"]), ("perp",market[sym]["future"])):
                if any((_finite(book.get(k+"Price"),0) * _finite(book.get(k+"Qty"),0)) < size
                       for k in ("bid","ask")):
                    requests.add((sym,venue))

        for side, rows in ranked.items():
            available = [sym for _,sym in rows if side == "in" or market[sym].get("sequential_out")]
            for sym in available[:3]:
                plan(sym, 520.)

        def fetch(key):
            sym, venue = key
            base = "https://api.binance.com/api/v3" if venue == "Binance" else "https://fapi.binance.com/fapi/v1"
            query = urllib.parse.urlencode({"symbol":sym+"USDT","limit":20})
            try:
                raw = _http_get_json(base+"/depth?"+query, timeout=1.2)
                levels = {k:[(float(x[0]),float(x[1])) for x in raw[k+"s"]]
                          for k in ("bid","ask")}
                if all(levels.values()) and all(math.isfinite(n) and n > 0
                        for book in levels.values() for level in book for n in level):
                    return levels
            except Exception:
                return None

        # Requests specific to an active shipment are for its mark only.
        signal_requests = requests.copy()
        if shipment and shipment["symbol"] in market:
            plan(shipment["symbol"], float("inf"))
        keys = sorted(requests)
        for (sym,venue), levels in zip(keys, pool.map(fetch, keys)):
            if levels:
                target = "books" if (sym,venue) in signal_requests else "mark_books"
                market[sym].setdefault(target,{})[venue] = levels


class UpbitArbScanner:
    """24/7 read-only background scanner for Upbit KRW <-> Binance open-wallet arbs."""

    def __init__(
        self,
        storage_path: Optional[Path] = DEFAULT_SPIKES_PATH,
        poll_interval_seconds: float = POLL_INTERVAL_SECONDS,
        insights_log_path: Optional[Path] = None,
        carry_state_path: Optional[Path] = None,
    ) -> None:
        self.poll_interval_seconds = float(poll_interval_seconds)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self.recorder = SpikeRecorder(storage_path=storage_path)
        self.premium_history = (PremiumHistory(storage_path.parent / "data" / "upbit_premiums.sqlite3")
                                if storage_path else None)
        resolved_journal_path = (
            insights_log_path
            if insights_log_path is not None
            else (DEFAULT_INSIGHTS_LOG_PATH if storage_path == DEFAULT_SPIKES_PATH else None)
        )
        self.insights_journal = InsightJournal(storage_path=resolved_journal_path)
        resolved_carry_path = (
            carry_state_path
            if carry_state_path is not None
            else (DEFAULT_CARRY_STATE_PATH if storage_path == DEFAULT_SPIKES_PATH else None)
        )
        self.inventory_carry = InventoryCarryTracker(storage_path=resolved_carry_path)
        self.carry_comparison = CarryComparison(
            resolved_carry_path.with_name(resolved_carry_path.stem + "_comparison.json")
            if resolved_carry_path else None, with_sequential=True
        )
        self._transfer_terms = {}
        self._transfer_terms_at = 0.0
        self._sequential_terms = {}
        self._cached_insights: Optional[Dict[str, Any]] = None
        self._cached_insights_count: int = -1
        self._cached_insights_at: float = 0.0
        if self.recorder.history:
            self._cached_insights = extract_spike_insights(self.recorder.history)
            self._cached_insights_count = len(self.recorder.history)
            self._cached_insights_at = time.monotonic()

        # Cached metadata
        self._upbit_markets: Dict[str, Dict[str, Any]] = {}
        self._upbit_wallets: Dict[str, List[Dict[str, Any]]] = {}
        self._binance_trading_syms: set[str] = set()
        self._binance_coins: Dict[str, Dict[str, Any]] = {}
        self._lighter_active_syms: set[str] = set()
        self._lighter_ids = {}
        self._lighter_books = LighterBooks(self._stop)

        self._upbit_meta_at = 0.0
        self._binance_net_at = 0.0
        self._binance_exinfo_at = 0.0
        self._lighter_meta_at = 0.0

        # Latest raw poll cache (allows instant client-side threshold/size re-evaluation)
        self._last_raw: Optional[Dict[str, Any]] = None
        self._last_scan_ms: int = 0
        self._last_scan_duration_ms: int = 0
        self._scan_count: int = 0
        self._last_error: str = ""
        self._connected: bool = False
        self._wallet_source: str = "ccx.upbit.com/api/v1/status/wallet"

    def _fetch_upbit_wallets(self) -> Tuple[List[Dict[str, Any]], str]:
        """Fetch read-only Upbit wallet statuses, preferring authenticated /v1/status/wallet for exact net_type."""
        try:
            from .config import config as app_config
            import uuid
            import jwt as pyjwt

            ak = getattr(app_config, "UPBIT_ACCESS_KEY", "") or ""
            sk = getattr(app_config, "UPBIT_SECRET_KEY", "") or ""
            if ak and sk:
                token = pyjwt.encode({"access_key": ak, "nonce": str(uuid.uuid4())}, sk, algorithm="HS256")
                if isinstance(token, bytes):
                    token = token.decode("utf-8")
                ctx = ssl.create_default_context()
                req = urllib.request.Request(
                    "https://api.upbit.com/v1/status/wallet",
                    headers={
                        "Accept": "application/json",
                        "Authorization": f"Bearer {token}",
                        "User-Agent": "SKHynix-UpbitArbScanner/1.0",
                    },
                )
                with urllib.request.urlopen(req, timeout=10.0, context=ctx) as resp:
                    rows = json.loads(resp.read().decode("utf-8"))
                if isinstance(rows, list) and rows:
                    return rows, "api.upbit.com/v1/status/wallet (verified net_type)"
        except Exception as exc:
            logger.debug("UpbitArbScanner auth wallet status unavailable, using public feed: %s", exc)
        rows = _http_get_json("https://ccx.upbit.com/api/v1/status/wallet")
        return (rows if isinstance(rows, list) else []), "ccx.upbit.com/api/v1/status/wallet (public, no-BSC heuristic)"

    def _refresh_upbit_metadata(self, now_mono: float) -> None:
        if now_mono - self._upbit_meta_at >= UPBIT_META_TTL_SECONDS or not self._upbit_markets:
            mkts = _http_get_json("https://api.upbit.com/v1/market/all?is_details=true")
            parsed_mkts: Dict[str, Dict[str, Any]] = {}
            for row in mkts or []:
                m = str(row.get("market") or "")
                if m.startswith("KRW-"):
                    parsed_mkts[m[4:]] = row
            if parsed_mkts:
                self._upbit_markets = parsed_mkts

            wallets, wallet_src = self._fetch_upbit_wallets()
            parsed_wallets: Dict[str, List[Dict[str, Any]]] = {}
            for row in wallets or []:
                cur = str(row.get("currency") or "").upper()
                if cur and cur in self._upbit_markets:
                    parsed_wallets.setdefault(cur, []).append(row)
            if parsed_wallets:
                self._upbit_wallets = parsed_wallets
                self._wallet_source = wallet_src
            self._upbit_meta_at = now_mono

    def _refresh_external_metadata(self, now_mono: float, overlap_syms: Sequence[str]) -> None:
        if (
            overlap_syms
            and (now_mono - self._binance_exinfo_at >= BINANCE_EXCHANGE_INFO_TTL_SECONDS or not self._binance_trading_syms)
        ):
            trading: set[str] = set()
            pair_list = [f"{s}USDT" for s in overlap_syms]
            for idx in range(0, len(pair_list), 100):
                chunk = pair_list[idx : idx + 100]
                qs = urllib.parse.quote(json.dumps(chunk, separators=(",", ":")))
                info = _http_get_json(f"https://api.binance.com/api/v3/exchangeInfo?symbols={qs}", timeout=15.0)
                for s in (info.get("symbols") or []):
                    if str(s.get("status") or "") == "TRADING" and str(s.get("symbol") or "").endswith("USDT"):
                        trading.add(str(s["symbol"])[:-4])
            if trading:
                self._binance_trading_syms = trading
            self._binance_exinfo_at = now_mono

        if now_mono - self._binance_net_at >= BINANCE_NETWORK_TTL_SECONDS or not self._binance_coins:
            bapi = _http_get_json(
                "https://www.binance.com/bapi/capital/v1/public/capital/getNetworkCoinAll",
                timeout=15.0,
            )
            wanted = set(self._upbit_markets.keys())
            coins: Dict[str, Dict[str, Any]] = {}
            for row in (bapi.get("data") or []):
                coin = str(row.get("coin") or "").upper()
                if coin and (not wanted or coin in wanted):
                    coins[coin] = {
                        "name": row.get("name") or "",
                        "networkList": [
                            {
                                "network": n.get("network"),
                                "withdrawEnable": bool(n.get("withdrawEnable")),
                                "depositEnable": bool(n.get("depositEnable")),
                                "withdrawFee": n.get("withdrawFee"),
                                "withdrawMin": n.get("withdrawMin"),
                                "estimatedArrivalTime": n.get("estimatedArrivalTime"),
                            }
                            for n in (row.get("networkList") or [])
                        ],
                    }
            del bapi
            if coins:
                self._binance_coins = coins
            self._binance_net_at = now_mono

        if now_mono - self._lighter_meta_at >= LIGHTER_META_TTL_SECONDS or not self._lighter_active_syms:
            try:
                obd = _http_get_json("https://mainnet.zklighter.elliot.ai/api/v1/orderBookDetails", timeout=12.0)
                active_lt = {
                    str(d["symbol"]).upper(): int(d["market_id"])
                    for d in (obd.get("order_book_details") or [])
                    if d.get("status") == "active" and not d.get("is_frozen")
                    and d.get("market_type", "perp") == "perp"
                }
                del obd
                if active_lt:
                    self._lighter_active_syms = set(active_lt)
                    self._lighter_ids = active_lt
                    self._lighter_meta_at = now_mono
            except Exception as exc:
                logger.warning("UpbitArbScanner Lighter metadata refresh skipped: %s", exc)

        # The plain JSON trees are released by reference counting. Forcing
        # full GC here also sweeps every other bot's history under the GIL.

    def poll_once(self) -> Dict[str, Any]:
        """Run one full two-stage poll synchronously (safe for thread or CLI smoke test)."""
        t0 = time.monotonic()
        self._refresh_upbit_metadata(t0)
        # Only native return rails with authenticated fee/minimum quotes. Expire
        # the old quote even if the refresh fails. Never log signed request data.
        if self._wallet_source.startswith("api.upbit.com") and (
                not self._transfer_terms_at or t0 - self._transfer_terms_at >= 300):
            self._transfer_terms = {}
            for sym in ("XLM", "ALGO", "TRX", "HBAR"):
                try:
                    terms = _upbit_withdrawal_terms(sym)
                    if terms:
                        self._transfer_terms[sym] = terms
                except Exception:
                    logger.warning("Paper transfer withdrawal terms unavailable for %s", sym)
            self._transfer_terms_at = t0

        # Stage 1: Fast global quotes across all overlapping Upbit KRW x Binance Spot markets
        bn_spot_rows = _http_get_json("https://api.binance.com/api/v3/ticker/bookTicker")
        upbit_syms = self._upbit_markets
        bn_spot = {
            str(r["symbol"])[:-4]: {k: r.get(k) for k in ("bidPrice", "askPrice", "bidQty", "askQty")}
            for r in (bn_spot_rows or [])
            if str(r.get("symbol") or "").endswith("USDT") and str(r["symbol"])[:-4] in upbit_syms
        }
        usdc = next((r for r in bn_spot_rows or [] if r.get("symbol") == "USDCUSDT"), {})
        del bn_spot_rows

        overlap_syms = sorted(sym for sym in upbit_syms if sym != "USDT" and sym in bn_spot)
        overlap_set = set(overlap_syms)
        self._refresh_external_metadata(t0, overlap_syms)
        ids = {s: mid for s, mid in self._lighter_ids.items() if s in overlap_set}
        self._lighter_books.subscribe(ids)

        try:
            bn_fut_rows = _http_get_json("https://fapi.binance.com/fapi/v1/ticker/bookTicker")
            bn_fut = {
                str(r["symbol"])[:-4]: {k: r.get(k) for k in ("bidPrice", "askPrice", "bidQty", "askQty")}
                for r in (bn_fut_rows or [])
                if str(r.get("symbol") or "").endswith("USDT") and str(r["symbol"])[:-4] in overlap_set
            }
            del bn_fut_rows
            bn_prem_rows = _http_get_json("https://fapi.binance.com/fapi/v1/premiumIndex")
            bn_prem = {
                str(r["symbol"])[:-4]: {"lastFundingRate": r.get("lastFundingRate")}
                for r in (bn_prem_rows or [])
                if str(r.get("symbol") or "").endswith("USDT") and str(r["symbol"])[:-4] in overlap_set
            }
            next_times = {r["symbol"][:-4]: {"nextFundingTime":r.get("nextFundingTime")}
                          for r in bn_prem_rows or [] if str(r.get("symbol") or "").endswith("USDT")}
            del bn_prem_rows
        except Exception as exc:
            logger.warning("UpbitArbScanner Binance futures enrichment failed: %s", exc)
            bn_fut, bn_prem, next_times = {}, {}, {}

        up_markets_query = ["KRW-USDT"] + [f"KRW-{sym}" for sym in overlap_syms]
        up_tickers: Dict[str, Dict[str, Any]] = {}
        for idx in range(0, len(up_markets_query), 80):
            chunk = up_markets_query[idx : idx + 80]
            rows = _http_get_json("https://api.upbit.com/v1/ticker?markets=" + ",".join(chunk))
            for r in rows or []:
                m = str(r.get("market") or "")
                if m.startswith("KRW-"):
                    up_tickers[m[4:]] = r
            if idx + 80 < len(up_markets_query):
                time.sleep(0.12)

        usdt_tk = up_tickers.get("USDT") or {}
        usdt_ref = _finite(usdt_tk.get("trade_price"), 0.0) or 0.0
        if usdt_ref <= 0:
            raise RuntimeError("KRW-USDT price unavailable from Upbit")

        # Rank candidates for L1-L15 order-book sweep: always include active spikes,
        # top positive open-wallet raw spreads, plus top raw blocked spreads for transparent audit.
        raw_ranked: List[Tuple[float, str]] = []
        raw_blocked_ranked: List[Tuple[float, str]] = []
        for sym in overlap_syms:
            tk = up_tickers.get(sym)
            bs = bn_spot.get(sym)
            if not tk or not bs:
                continue
            up_px = _finite(tk.get("trade_price"), 0.0) or 0.0
            bn_ask = _finite(bs.get("askPrice"), 0.0) or 0.0
            if up_px <= 0 or bn_ask <= 0:
                continue
            raw_pct = ((up_px / usdt_ref) / bn_ask - 1.0) * 100.0
            is_trading = sym in self._binance_trading_syms
            id_ok, _ = verify_token_identity(
                sym,
                str(self._upbit_markets.get(sym, {}).get("english_name") or ""),
                str(self._binance_coins.get(sym, {}).get("name") or ""),
            )
            wallet_ok = any(
                str(w.get("wallet_state") or "").lower() == "working"
                for w in self._upbit_wallets.get(sym, [])
            )
            warn = bool((self._upbit_markets.get(sym, {}).get("market_event") or {}).get("warning"))
            if is_trading and id_ok and wallet_ok and not warn:
                raw_ranked.append((raw_pct, sym))
            elif is_trading:
                raw_blocked_ranked.append((raw_pct, sym))

        raw_ranked.sort(reverse=True)
        raw_blocked_ranked.sort(reverse=True)

        book_syms: List[str] = ["USDT"]
        with self._lock:
            for active_sym in self.recorder.active:
                if active_sym not in book_syms:
                    book_syms.append(active_sym)
            for carry_sym in self.inventory_carry.open_positions:
                if carry_sym in overlap_syms and carry_sym not in book_syms:
                    book_syms.append(carry_sym)
            cached_ins = self._cached_insights
        if isinstance(cached_ins, Mapping):
            for prof in (cached_ins.get("symbol_profiles") or [])[:12]:
                sym = str(prof.get("symbol") or "").upper()
                if sym in overlap_syms and sym not in book_syms and len(book_syms) < 48:
                    book_syms.append(sym)
        for _, sym in raw_ranked[: TOP_BOOK_CANDIDATES - 6]:
            if sym not in book_syms:
                book_syms.append(sym)
        cheap_lighter = [
            (pct, sym) for pct, sym in raw_ranked
            if sym in self._lighter_active_syms and pct <= 0.15
        ]
        cheap_lighter.sort()
        for _, sym in cheap_lighter[:8]:
            if sym not in book_syms and len(book_syms) < 55:
                book_syms.append(sym)
        for _, sym in raw_blocked_ranked[:6]:
            if sym not in book_syms:
                book_syms.append(sym)
        # Always include major benchmarks for quick sanity checks
        for bench in ("BTC", "ETH", "XRP", "SOL"):
            if bench in overlap_syms and bench not in book_syms and len(book_syms) < 60:
                book_syms.append(bench)

        # Trial coverage is independent of wallet availability, premium rank and inventory.
        # Keep supplemental books out of both the transfer scanner and standalone tracker.
        trial_symbols = (set(bn_fut) | self._lighter_active_syms) & overlap_set
        # Keep hedgeable coins first. Use the remaining books only for the spot graph.
        extra = sorted(trial_symbols - set(book_syms))
        extra += sorted(overlap_set - trial_symbols - set(book_syms))
        url = "https://api.upbit.com/v1/orderbook?markets="
        ob_rows = _http_get_json(url + ",".join(f"KRW-{s}" for s in book_syms)) or []
        for i in range(0, len(extra), 80):
            try:
                batch = ",".join(f"KRW-{s}" for s in extra[i:i+80])
                ob_rows.extend(_http_get_json(url + batch, timeout=3.0) or [])
            except Exception as exc:
                logger.warning("Incomplete comparison order books: %s", exc)
                break
        up_books: Dict[str, List[Dict[str, Any]]] = {}
        for ob in ob_rows or []:
            m = str(ob.get("market") or "")
            if m.startswith("KRW-"):
                up_books[m[4:]] = list(ob.get("orderbook_units") or [])

        extra_books = {s: up_books.pop(s) for s in extra if s in up_books}
        usdt_units = up_books.get("USDT") or []
        if not usdt_units:
            raise RuntimeError("KRW-USDT orderbook unavailable from Upbit")
        usdt_bid_krw = _finite(usdt_units[0].get("bid_price"), usdt_ref) or usdt_ref
        usdt_ask_krw = _finite(usdt_units[0].get("ask_price"), usdt_ref) or usdt_ref

        lighter, payments = {}, {}
        if ids and t0 - self._lighter_meta_at < 2 * LIGHTER_META_TTL_SECONDS:
            due = {}
            for ledger in [self.inventory_carry, *self.carry_comparison.books.values()]:
                for sym, first in ledger.lighter_due().items():
                    due[sym] = min(first, due.get(sym, first))
            try:
                self._lighter_books.ready.wait(timeout=1.5)
                lighter, payments = asyncio.run(fetch_market(self._lighter_books, ids, usdc, due))
            except Exception:
                logger.exception("Lighter paper feed unavailable")
        now_ms = int(time.time() * 1000)
        elapsed_ms = int(round((time.monotonic() - t0) * 1000))

        raw_state = {
            "timestamp_ms": now_ms,
            "scan_duration_ms": elapsed_ms,
            "usdt_bid_krw": usdt_bid_krw,
            "usdt_ask_krw": usdt_ask_krw,
            "overlap_syms": overlap_syms,
            "upbit_markets": dict(self._upbit_markets),
            "upbit_wallets": dict(self._upbit_wallets),
            "upbit_tickers": up_tickers,
            "upbit_books": up_books,
            "binance_spot": bn_spot,
            "binance_trading_syms": set(self._binance_trading_syms),
            "binance_coins": dict(self._binance_coins),
            "binance_fut": bn_fut,
            "binance_prem": bn_prem,
            "lighter_active_syms": set(self._lighter_active_syms),
        }

        # Evaluate canonical $1,000 config to update the 24/7 spike lifecycle recorder
        canonical_rows = self._evaluate_raw(raw_state, ArbStrategyConfig())
        with self._lock:
            self._last_raw = raw_state
            self._last_scan_ms = now_ms
            self._last_scan_duration_ms = elapsed_ms
            self._scan_count += 1
            self._last_error = ""
            self._connected = True
            self.recorder.update(canonical_rows, now_ms)
            insights_now = self._refresh_insights_locked(now_ms, maybe_journal=True)
            history = list(self.recorder.history)

        extra_rows = self._evaluate_raw(
            dict(raw_state, overlap_syms=extra, upbit_books=extra_books), ArbStrategyConfig()
        ) if extra_books else []
        # Keep Binance transfer and squeeze inputs intact. Add native hedge data
        # only to the paper rows, without publishing the entire depth snapshot.
        for row in canonical_rows + extra_rows:
            book = lighter.get(row["symbol"])
            if book:
                row["lighter"] = dict(bid_usd=book["bid"][0][0], ask_usd=book["ask"][0][0],
                                      **{k: book[k] for k in ("usdc_usdt", "market_id", "book_ms",
                                                              "funding_ms", "funding_1h_pct")})
            elif not self._lighter_ids:
                # Until listings are known, do not silently route Lighter symbols to Binance.
                row["hedge_venue"] = "NONE"
        trial_rows = [r for r in canonical_rows if r["used_orderbook"]]
        trial_rows.extend(r for r in extra_rows if r["symbol"] in trial_symbols)
        # Most positions fit the displayed hedge quote. Fetch deeper levels once
        # per symbol only when a fill needs them. Bound latency on thin markets.
        depth_deadline = 0.
        depth_calls = 0
        depth_lock = threading.Lock()

        def hedge_depth(sym, spot_proxy):
            nonlocal depth_calls
            with depth_lock:
                remaining = depth_deadline - time.monotonic()
                if remaining < 0.2 or depth_calls >= MAX_EXTRA_BOOKS:
                    return None
                depth_calls += 1
            base = "https://api.binance.com/api/v3" if spot_proxy else "https://fapi.binance.com/fapi/v1"
            query = urllib.parse.urlencode({"symbol": sym + "USDT", "limit": 20})
            try:
                return _http_get_json(f"{base}/depth?{query}", timeout=min(1.5, remaining))
            except Exception as exc:
                logger.warning("Carry hedge depth unavailable for %s: %s", sym, exc)
                return None

        depth = CarryDepth({**up_books, **extra_books}, bn_fut, bn_spot, hedge_depth,
                           lighter=lighter, payments=payments)
        self.inventory_carry.update(canonical_rows, insights_now, now_ms, depth=depth)
        market = {}
        if self._wallet_source.startswith("api.upbit.com"):
            try:
                market = transfer_market(trial_rows, depth, self._upbit_wallets, self._binance_coins,
                                         self._transfer_terms, next_times)
            except Exception:
                logger.exception("Paper transfer market unavailable")
        try:
            if market:
                _sequential_markets(market, self._sequential_terms, t0,
                                    self.carry_comparison.sequential.s["active"])
        except Exception:
            logger.exception("Sequential paper quotes unavailable")
        depth_deadline = time.monotonic() + 3.0
        self.carry_comparison.update(trial_rows, insights_now, now_ms, history=history,
                                     expected_books=len(trial_symbols), depth=depth, transfer_market=market)
        if self.premium_history:
            self.premium_history.record(canonical_rows + extra_rows, self.carry_comparison.snapshot(), now_ms)

        return self.snapshot(ArbStrategyConfig(), now_ms=now_ms)

    def _refresh_insights_locked(self, now_ms: int, *, maybe_journal: bool = False, force: bool = False) -> Dict[str, Any]:
        """Recompute empirical insights when history changes or >=300s elapsed (caller holds self._lock)."""
        now_mono = time.monotonic()
        hist_len = len(self.recorder.history)
        if (
            force
            or self._cached_insights is None
            or hist_len != self._cached_insights_count
            or (now_mono - self._cached_insights_at) >= 300.0
        ):
            insights = extract_spike_insights(self.recorder.history, now_ms=now_ms)
            self._cached_insights = insights
            self._cached_insights_count = hist_len
            self._cached_insights_at = now_mono
        else:
            insights = self._cached_insights
        if maybe_journal:
            self.insights_journal.maybe_record(insights, force=force)
        return insights

    def get_insights(self, *, now_ms: Optional[int] = None, force_journal: bool = False) -> Dict[str, Any]:
        """Return latest extracted empirical insights plus periodic journal history (read-only)."""
        ts_now = int(now_ms if now_ms is not None else time.time() * 1000)
        with self._lock:
            insights = dict(self._refresh_insights_locked(ts_now, maybe_journal=force_journal, force=True))
            journal = self.insights_journal.recent(16)
            active_count = len(self.recorder.active)
        insights["ok"] = True
        insights["read_only"] = True
        insights["active_spikes_count"] = active_count
        insights["journal_history"] = journal
        return insights

    def desk_summary(self) -> Dict[str, Any]:
        """O(1) read-only cached summary for the strategy desk home. Never scans or writes disk."""
        with self._lock:
            cached = self._cached_insights
            active_count = len(self.recorder.active)
            journal = self.insights_journal.recent(1)
            connected = self._connected
            last_scan_ms = self._last_scan_ms

        latest_j = journal[-1] if journal else None
        if not cached:
            if latest_j and isinstance(latest_j.get("assessment_score"), (int, float)):
                return {
                    "score": int(latest_j["assessment_score"]),
                    "grade": latest_j.get("assessment_grade"),
                    "delta_score": latest_j.get("delta_score"),
                    "total_spikes": int(latest_j.get("total_spikes") or 0),
                    "rail_survivable": int(latest_j.get("rail_survivable_count") or 0),
                    "active_spikes": active_count,
                    "insight": None,
                    "max_fut_basis_pct": latest_j.get("derived_max_fut_basis_pct"),
                    "max_funding_8h_pct": latest_j.get("derived_max_funding_8h_pct"),
                    "peak_kst_hours": list(latest_j.get("peak_kst_hours") or []),
                    "top_symbols": list(latest_j.get("top_squeeze_symbols") or [])[:3],
                    "connected": connected,
                    "updated_at_ms": latest_j.get("generated_at_ms") or last_scan_ms or None,
                }
            return {
                "score": None,
                "grade": None,
                "delta_score": None,
                "total_spikes": 0,
                "rail_survivable": 0,
                "active_spikes": active_count,
                "insight": None,
                "max_fut_basis_pct": None,
                "max_funding_8h_pct": None,
                "peak_kst_hours": [],
                "top_symbols": [],
                "connected": connected,
                "updated_at_ms": last_scan_ms or None,
            }

        score_obj = cached.get("assessment_score") or {}
        total_spikes = int(cached.get("total_spikes") or 0)
        score_val = int(score_obj["total"]) if total_spikes > 0 and isinstance(score_obj.get("total"), (int, float)) else None
        grade_val = score_obj.get("grade") if score_val is not None else None
        insights_list = cached.get("insights") or []
        headline = next(
            (item.get("title") for item in insights_list if item.get("severity") == "edge" and item.get("title")),
            insights_list[0].get("title") if insights_list else None,
        )
        derived = cached.get("derived_strategy_rules") or {}
        profiles = cached.get("symbol_profiles") or []
        top_syms = [p["symbol"] for p in profiles if int(p.get("rail_survivable_count") or 0) >= 1][:3]
        return {
            "score": score_val,
            "grade": grade_val,
            "delta_score": latest_j.get("delta_score") if latest_j else None,
            "total_spikes": total_spikes,
            "rail_survivable": int(cached.get("rail_survivable_count") or 0),
            "active_spikes": active_count,
            "insight": headline,
            "max_fut_basis_pct": derived.get("max_fut_basis_pct"),
            "max_funding_8h_pct": derived.get("max_funding_8h_pct"),
            "peak_kst_hours": list(cached.get("peak_kst_hours") or []),
            "top_symbols": top_syms,
            "connected": connected,
            "updated_at_ms": cached.get("generated_at_ms") or last_scan_ms or None,
        }

    def _evaluate_raw(
        self,
        raw: Mapping[str, Any],
        config: ArbStrategyConfig,
    ) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        up_markets = raw["upbit_markets"]
        up_wallets = raw["upbit_wallets"]
        up_tickers = raw["upbit_tickers"]
        up_books = raw["upbit_books"]
        bn_spot = raw["binance_spot"]
        bn_trading = raw["binance_trading_syms"]
        bn_coins = raw["binance_coins"]
        bn_fut = raw["binance_fut"]
        bn_prem = raw["binance_prem"]
        lt_active = raw["lighter_active_syms"]
        usdt_bid = float(raw["usdt_bid_krw"])
        usdt_ask = float(raw["usdt_ask_krw"])

        for sym in raw["overlap_syms"]:
            tk = up_tickers.get(sym)
            bs = bn_spot.get(sym)
            if not tk or not bs:
                continue
            item = evaluate_market_opportunity(
                symbol=sym,
                market_meta=up_markets.get(sym, {}),
                upbit_ticker=tk,
                upbit_book_units=up_books.get(sym),
                upbit_wallet_entries=up_wallets.get(sym, []),
                binance_spot_book=bs,
                binance_trading=(sym in bn_trading),
                binance_coin_meta=bn_coins.get(sym),
                binance_futures_book=bn_fut.get(sym),
                binance_premium=bn_prem.get(sym),
                lighter_active=(sym in lt_active),
                usdt_bid_krw=usdt_bid,
                usdt_ask_krw=usdt_ask,
                config=config,
            )
            if item is not None:
                rows.append(item)
        return rows

    def snapshot(
        self,
        config: Optional[ArbStrategyConfig] = None,
        *,
        show_blocked: bool = True,
        limit: int = 40,
        now_ms: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Return a JSON-safe snapshot evaluated dynamically against ``config``."""
        cfg = config or ArbStrategyConfig()
        ts_now = int(now_ms if now_ms is not None else time.time() * 1000)

        with self._lock:
            raw = self._last_raw
            last_scan_ms = self._last_scan_ms
            scan_duration_ms = self._last_scan_duration_ms
            scan_count = self._scan_count
            last_error = self._last_error
            connected = self._connected
            active_spikes = [dict(v) for v in self.recorder.active.values()]
            history_spikes = [dict(v) for v in reversed(self.recorder.history[-100:])]
            insights = self._refresh_insights_locked(ts_now, maybe_journal=False)
            journal = self.insights_journal.recent(10)

        if raw is None:
            return {
                "ok": not bool(last_error),
                "read_only": True,
                "connected": connected,
                "error": last_error or "Warming up initial Upbit/Binance scan...",
                "server_time_ms": ts_now,
                "server_time_kst": format_kst_iso(ts_now),
                "last_scan_ms": last_scan_ms,
                "last_scan_kst": format_kst_iso(last_scan_ms) if last_scan_ms else None,
                "data_age_ms": None,
                "scan_duration_ms": scan_duration_ms,
                "scan_count": scan_count,
                "config": asdict(cfg),
                "usdt_krw": None,
                "summary": {
                    "overlap_total": 0,
                    "active_binance_trading": 0,
                    "open_wallet_book_swept": 0,
                    "alert_qualified": 0,
                    "blocked_count": 0,
                    "active_spikes_count": len(active_spikes),
                    "logged_spikes_count": len(history_spikes),
                },
                "open_opportunities": [],
                "blocked_audit": [],
                "active_spikes": active_spikes,
                "spike_history": history_spikes,
                "empirical_insights": insights,
                "insights_journal": journal,
                "inventory_carry": self.inventory_carry.snapshot(now_ms=ts_now),
            }

        evaluated = self._evaluate_raw(raw, cfg)
        active_trading_rows = [r for r in evaluated if r["safeguards"]["binance_trading"]["status"] == PASS]

        # Open-wallet rows (all safeguards pass, exact L15 orderbook swept)
        open_rows = [r for r in active_trading_rows if r["all_safeguards_pass"]]
        for r in open_rows:
            r["empirical"] = classify_opportunity_empirically(
                r,
                insights,
                max_fut_basis_pct=cfg.max_fut_basis_pct,
                max_funding_8h_pct=cfg.max_funding_8h_pct,
            )
        open_rows.sort(key=lambda r: (-float(r["net_pct"]), -float(r["vol_24h_krw_b"])))

        # Blocked audit rows: active Binance trading markets that failed a hard safeguard
        # (identity collision like AI, suspended wallet like 0G/KAVA/CVC, warning, or thin depth),
        # prioritizing high gross % so false alarms are explicitly explained!
        blocked_rows = [
            r
            for r in active_trading_rows
            if not r["all_safeguards_pass"]
            and not (r["blocking_safeguards"] == ["depth_sufficient"] and not r["used_orderbook"])
        ]
        blocked_rows.sort(key=lambda r: (-float(r["gross_pct"]), r["symbol"]))

        qualified_count = sum(1 for r in open_rows if r["alert_qualified"])
        active_spikes.sort(key=lambda s: -float(s.get("peak_net_pct") or 0.0))

        usdt_bid = float(raw["usdt_bid_krw"])
        usdt_ask = float(raw["usdt_ask_krw"])
        usdt_mid = (usdt_bid + usdt_ask) / 2.0
        usdt_spr_bps = (usdt_ask - usdt_bid) / usdt_mid * 10000.0 if usdt_mid > 0 else 0.0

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
            "usdt_krw": {
                "bid": usdt_bid,
                "ask": usdt_ask,
                "mid": round(usdt_mid, 2),
                "spread_bps": round(usdt_spr_bps, 2),
            },
            "summary": {
                "overlap_total": len(evaluated),
                "active_binance_trading": len(active_trading_rows),
                "open_wallet_book_swept": len(open_rows),
                "alert_qualified": qualified_count,
                "blocked_count": len(blocked_rows),
                "active_spikes_count": len(active_spikes),
                "logged_spikes_count": len(history_spikes),
                "recorder_min_net_pct": self.recorder.min_net_pct,
            },
            "open_opportunities": open_rows[: max(1, min(int(limit), 100))],
            "blocked_audit": blocked_rows[:30] if show_blocked else [],
            "active_spikes": active_spikes,
            "spike_history": history_spikes,
            "empirical_insights": insights,
            "insights_journal": journal,
            "inventory_carry": self.inventory_carry.snapshot(now_ms=ts_now),
            "carry_comparison": self.carry_comparison.snapshot(),
            "sources": {
                "upbit_books": "api.upbit.com/v1/orderbook (L1-L15)",
                "upbit_wallets": self._wallet_source,
                "binance_spot": "api.binance.com/api/v3/ticker/bookTicker + exchangeInfo",
                "binance_networks": "binance.com/bapi/capital/v1/public/capital/getNetworkCoinAll",
                "hedge_venues": "mainnet.zklighter.elliot.ai (0bp) + fapi.binance.com",
            },
        }

    def _run_loop_blocking(self) -> None:
        logger.info(
            "UpbitArbScanner started (read-only, polling every %.0fs)",
            self.poll_interval_seconds,
        )
        backoff = 5.0
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                self.poll_once()
                backoff = 5.0
            except Exception as exc:
                logger.warning("UpbitArbScanner poll error: %s", exc)
                with self._lock:
                    self._last_error = str(exc)
                    self._connected = False
                if self._stop.wait(backoff):
                    return
                backoff = min(60.0, backoff * 2.0)
                continue
            delay = self.poll_interval_seconds - (time.monotonic() - started)
            if delay > 0 and self._stop.wait(delay):
                return

    async def run(self) -> None:
        """Asyncio background task entry point matching UpbitBookMonitor.run()."""
        self._stop.clear()
        thread = threading.Thread(
            target=self._run_loop_blocking,
            name="upbit-arb-scanner",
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
