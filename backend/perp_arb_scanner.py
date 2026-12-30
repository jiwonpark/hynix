"""Read-only, on-demand Cross-Exchange Perpetual Basis & Funding Arbitrage Scanner.

Monitors live perpetual futures markets across:
- **Lighter** (USDC-settled DEX; equity/RWA perps such as ``SKHY``, ``SKHYNIXUSD`` + crypto perps)
- **Binance Futures** (USDT-settled CEX; equity/RWA + crypto perps)
- **Bybit Linear** (USDT-settled CEX; optional comparison)
- **Hyperliquid** (USDC-settled DEX; optional comparison)

Key quantitative safeguards
---------------------------
1. **USDC/USDT FX Normalization**: Reads live Binance Spot ``USDCUSDT`` and checks whether
   a USDC-settled venue's oracle tracks pure USD (equity/RWA perps) or a 1:1 USD/USDT spot
   composite (crypto majors), reporting both raw nominal and FX-adjusted basis.
2. **Hard Oracle-Match Audit (``ORACLE_MATCH``)**: Pairs whose normalized index prices
   diverge by more than ``max_oracle_diff_bps`` (e.g., pre-IPO perps with separate oracles
   like ``OPENAI``, or ticker collisions like ``BB`` equity vs BounceBit) are deterministically
   quarantined in ``blocked_audit`` instead of appearing as fake arbitrages.
3. **Simultaneous L2 VWAP Depth Enrichment**: Top-ranked candidates fetch concurrent L2
   order books on both legs so spreads reflect executable VWAP fills at ``trade_size_usd``
   (plus ``$1k / $5k / $25k`` depth tiers). Non-enriched rows explicitly disclose ``TOP_BOOK``
   or ``MARK_EST`` quote precision.
4. **Strict Read-Only / On-Demand**: Zero order-submission paths and no background 24/7 loop,
   preserving EC2 RAM and keeping live trading bots isolated.
"""

from __future__ import annotations

import concurrent.futures
import gc
import gzip
import json
import logging
import math
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger("skhynix-daemon")

KST = timezone(timedelta(hours=9))
PASS = "PASS"
WAITING = "WAITING"
OFF = "OFF"
BLOCKED = "BLOCKED"
UNAVAILABLE = "UNAVAILABLE"

CONNECTED_VENUES = frozenset({"Lighter", "Binance"})
ALL_VENUES = ("Lighter", "Binance", "Bybit", "Hyperliquid")
USDC_VENUES = frozenset({"Lighter", "Hyperliquid"})
USDT_VENUES = frozenset({"Binance", "Bybit"})

CACHE_TTL_SECONDS = 15.0
L2_ENRICH_MAX_MARKETS = 12

# Default per-side fees (bps) for taker / maker presets
TAKER_FEE_PRESET = {
    "lighter_fee_bps": 0.0,
    "binance_fee_bps": 5.0,
    "bybit_fee_bps": 5.5,
    "hyperliquid_fee_bps": 4.5,
}
MAKER_FEE_PRESET = {
    "lighter_fee_bps": 0.0,
    "binance_fee_bps": 2.0,
    "bybit_fee_bps": 2.0,
    "hyperliquid_fee_bps": 1.5,
}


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


def _http_json(
    url: str,
    *,
    body: Optional[Dict[str, Any]] = None,
    timeout: float = 10.0,
) -> Any:
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; HyperionPerpArbScanner/1.0)",
        "Accept": "application/json",
        "Accept-Encoding": "gzip",
    }
    data_bytes = None
    if body is not None:
        data_bytes = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data_bytes, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        encoding = (resp.headers.get("Content-Encoding") or "").lower()
        if "gzip" in encoding or (len(raw) >= 2 and raw[:2] == b"\x1f\x8b"):
            raw = gzip.decompress(raw)
        return json.loads(raw.decode("utf-8"))


def canonicalize_symbol(venue: str, raw_symbol: str, known_1000: Optional[set[str]] = None) -> str:
    sym = str(raw_symbol or "").strip().upper()
    if venue in ("Binance", "Bybit"):
        if sym.endswith("USDT"):
            sym = sym[:-4]
        if sym == "SKHYNIX":
            return "SKHYNIXUSD"
        if sym == "SAMSUNG":
            return "SAMSUNGUSD"
        return sym
    if venue == "Hyperliquid":
        if sym.startswith("K") and len(sym) > 1:
            candidate = "1000" + sym[1:]
            if known_1000 is None or candidate in known_1000:
                return candidate
        return sym
    return sym


def vwap_for_usd(
    levels: Sequence[Tuple[float, float]],
    target_usd: float,
) -> Dict[str, Any]:
    """Compute executable VWAP fill for ``target_usd`` across ordered ``(price, base_qty)`` levels."""
    size = max(1.0, float(target_usd))
    if not levels:
        return {
            "vwap": None,
            "top_price": None,
            "filled_usd": 0.0,
            "top10_depth_usd": 0.0,
            "book_depth_usd": 0.0,
            "slippage_bps": None,
            "fully_filled": False,
        }
    top_price = float(levels[0][0])
    top10_depth = sum(float(p) * float(q) for p, q in levels[:10] if p > 0 and q > 0)
    book_depth = sum(float(p) * float(q) for p, q in levels if p > 0 and q > 0)

    rem = size
    cost = 0.0
    qty = 0.0
    for px, sz in levels:
        p = float(px)
        q = float(sz)
        if p <= 0 or q <= 0:
            continue
        lvl_usd = p * q
        take_usd = min(rem, lvl_usd)
        cost += take_usd
        qty += take_usd / p
        rem -= take_usd
        if rem <= 1e-6:
            break

    filled_usd = size - max(0.0, rem)
    fully_filled = rem <= size * 0.005 and qty > 0
    vwap = (cost / qty) if qty > 0 else None
    slip_bps = (abs(vwap / top_price - 1.0) * 10000.0) if (vwap and top_price > 0) else None
    return {
        "vwap": vwap,
        "top_price": top_price,
        "filled_usd": round(filled_usd, 2),
        "top10_depth_usd": round(top10_depth, 2),
        "book_depth_usd": round(book_depth, 2),
        "slippage_bps": round(slip_bps, 2) if slip_bps is not None else None,
        "fully_filled": bool(fully_filled),
    }


@dataclass(frozen=True)
class PerpArbConfig:
    venue_scope: str = "connected"  # "connected" (Lighter <-> Binance) or "all"
    trade_size_usd: float = 1000.0
    fee_mode: str = "taker"  # "taker", "maker", or "custom"
    lighter_fee_bps: float = 0.0
    binance_fee_bps: float = 5.0
    bybit_fee_bps: float = 5.5
    hyperliquid_fee_bps: float = 4.5
    use_min_net_basis: bool = True
    min_net_basis_bps: float = 5.0
    use_min_funding_apr: bool = False
    min_funding_apr: float = 25.0
    use_min_vol_usd: bool = True
    min_vol_usd: float = 100_000.0
    max_oracle_diff_bps: float = 50.0
    require_l2_verified: bool = False

    def __post_init__(self) -> None:
        scope = str(self.venue_scope or "connected").lower().strip()
        if scope not in ("connected", "all"):
            scope = "connected"
        object.__setattr__(self, "venue_scope", scope)

        mode = str(self.fee_mode or "taker").lower().strip()
        if mode not in ("taker", "maker", "custom"):
            mode = "taker"
        object.__setattr__(self, "fee_mode", mode)

        object.__setattr__(self, "trade_size_usd", _clamp(self.trade_size_usd, 50.0, 250_000.0))
        object.__setattr__(self, "lighter_fee_bps", _clamp(self.lighter_fee_bps, 0.0, 30.0))
        object.__setattr__(self, "binance_fee_bps", _clamp(self.binance_fee_bps, 0.0, 30.0))
        object.__setattr__(self, "bybit_fee_bps", _clamp(self.bybit_fee_bps, 0.0, 30.0))
        object.__setattr__(self, "hyperliquid_fee_bps", _clamp(self.hyperliquid_fee_bps, 0.0, 30.0))
        object.__setattr__(self, "min_net_basis_bps", _clamp(self.min_net_basis_bps, -500.0, 5000.0))
        object.__setattr__(self, "min_funding_apr", _clamp(self.min_funding_apr, 0.0, 5000.0))
        object.__setattr__(self, "min_vol_usd", _clamp(self.min_vol_usd, 0.0, 1_000_000_000.0))
        object.__setattr__(self, "max_oracle_diff_bps", _clamp(self.max_oracle_diff_bps, 1.0, 500.0))

    def fee_bps_for(self, venue: str) -> float:
        if venue == "Lighter":
            return float(self.lighter_fee_bps)
        if venue == "Binance":
            return float(self.binance_fee_bps)
        if venue == "Bybit":
            return float(self.bybit_fee_bps)
        if venue == "Hyperliquid":
            return float(self.hyperliquid_fee_bps)
        return 5.0


def _parse_lighter_book(raw: Mapping[str, Any]) -> Tuple[List[Tuple[float, float]], List[Tuple[float, float]]]:
    bids_raw = raw.get("bids") or []
    asks_raw = raw.get("asks") or []
    bids = sorted(
        [(float(x["price"]), float(x["remaining_base_amount"])) for x in bids_raw
         if _finite(x.get("price"), 0) and _finite(x.get("remaining_base_amount"), 0)],
        key=lambda t: t[0],
        reverse=True,
    )
    asks = sorted(
        [(float(x["price"]), float(x["remaining_base_amount"])) for x in asks_raw
         if _finite(x.get("price"), 0) and _finite(x.get("remaining_base_amount"), 0)],
        key=lambda t: t[0],
    )
    return bids, asks


def _parse_binance_depth(raw: Mapping[str, Any]) -> Tuple[List[Tuple[float, float]], List[Tuple[float, float]]]:
    bids = [(float(p), float(q)) for p, q in (raw.get("bids") or []) if _finite(p, 0) and _finite(q, 0)]
    asks = [(float(p), float(q)) for p, q in (raw.get("asks") or []) if _finite(p, 0) and _finite(q, 0)]
    bids.sort(key=lambda t: t[0], reverse=True)
    asks.sort(key=lambda t: t[0])
    return bids, asks


def _parse_bybit_depth(raw: Mapping[str, Any]) -> Tuple[List[Tuple[float, float]], List[Tuple[float, float]]]:
    res = raw.get("result") or {}
    bids = [(float(p), float(q)) for p, q in (res.get("b") or []) if _finite(p, 0) and _finite(q, 0)]
    asks = [(float(p), float(q)) for p, q in (res.get("a") or []) if _finite(p, 0) and _finite(q, 0)]
    bids.sort(key=lambda t: t[0], reverse=True)
    asks.sort(key=lambda t: t[0])
    return bids, asks


def _parse_hl_depth(raw: Mapping[str, Any]) -> Tuple[List[Tuple[float, float]], List[Tuple[float, float]]]:
    levels = raw.get("levels") or []
    if len(levels) < 2:
        return [], []
    bids = [(float(x["px"]), float(x["sz"])) for x in (levels[0] or []) if _finite(x.get("px"), 0) and _finite(x.get("sz"), 0)]
    asks = [(float(x["px"]), float(x["sz"])) for x in (levels[1] or []) if _finite(x.get("px"), 0) and _finite(x.get("sz"), 0)]
    bids.sort(key=lambda t: t[0], reverse=True)
    asks.sort(key=lambda t: t[0])
    return bids, asks


def _fetch_single_l2(venue: str, leg: Mapping[str, Any], timeout: float = 5.0) -> Optional[Dict[str, Any]]:
    try:
        if venue == "Lighter":
            mid = leg.get("market_id")
            if mid is None:
                return None
            raw = _http_json(
                f"https://mainnet.zklighter.elliot.ai/api/v1/orderBookOrders?market_id={int(mid)}&limit=25",
                timeout=timeout,
            )
            bids, asks = _parse_lighter_book(raw)
        elif venue == "Binance":
            sym = urllib.parse.quote(str(leg["symbol"]))
            raw = _http_json(
                f"https://fapi.binance.com/fapi/v1/depth?symbol={sym}&limit=20",
                timeout=timeout,
            )
            bids, asks = _parse_binance_depth(raw)
        elif venue == "Bybit":
            sym = urllib.parse.quote(str(leg["symbol"]))
            raw = _http_json(
                f"https://api.bybit.com/v5/market/orderbook?category=linear&symbol={sym}&limit=25",
                timeout=timeout,
            )
            bids, asks = _parse_bybit_depth(raw)
        elif venue == "Hyperliquid":
            raw = _http_json(
                "https://api.hyperliquid.xyz/info",
                body={"type": "l2Book", "coin": str(leg["symbol"])},
                timeout=timeout,
            )
            bids, asks = _parse_hl_depth(raw)
        else:
            return None
        if not bids or not asks:
            return None
        return {
            "bids": bids[:25],
            "asks": asks[:25],
            "fetched_ms": int(time.time() * 1000),
        }
    except Exception:
        return None


def _align_oracle_and_fx(
    venue_a: str,
    idx_a: float,
    venue_b: str,
    idx_b: float,
    usdc_usdt_mid: float,
) -> Dict[str, Any]:
    """Compare index prices across venues with automatic USD-vs-USDT vs 1:1 composite detection.

    Returns ``mult_a`` and ``mult_b`` (multipliers that put venue A and B prices on a common
    quote scale), ``oracle_diff_bps``, ``fx_mode``, and ``fx_offset_bps``.
    """
    a_usdc = venue_a in USDC_VENUES
    b_usdc = venue_b in USDC_VENUES
    if a_usdc == b_usdc:
        diff_bps = abs(idx_a / idx_b - 1.0) * 10000.0
        return {
            "mult_a": 1.0,
            "mult_b": 1.0,
            "oracle_diff_bps": diff_bps,
            "fx_mode": "SAME_CCY",
            "fx_offset_bps": 0.0,
        }

    # Mixed USDC vs USDT
    idx_usdc = idx_a if a_usdc else idx_b
    idx_usdt = idx_b if a_usdc else idx_a
    raw_diff_bps = abs(idx_usdt / idx_usdc - 1.0) * 10000.0
    fx_diff_bps = abs(idx_usdt / (idx_usdc * usdc_usdt_mid) - 1.0) * 10000.0

    # If applying USDCUSDT brings the two index oracles closer (e.g. USD equity/RWA perp
    # vs USDT perp), normalize the USDC leg into USDT by multiplying by usdc_usdt_mid.
    if fx_diff_bps + 0.25 < raw_diff_bps and abs(usdc_usdt_mid - 1.0) >= 0.00005:
        return {
            "mult_a": usdc_usdt_mid if a_usdc else 1.0,
            "mult_b": usdc_usdt_mid if b_usdc else 1.0,
            "oracle_diff_bps": fx_diff_bps,
            "fx_mode": "USD_VS_USDT",
            "fx_offset_bps": (usdc_usdt_mid - 1.0) * 10000.0,
        }

    return {
        "mult_a": 1.0,
        "mult_b": 1.0,
        "oracle_diff_bps": raw_diff_bps,
        "fx_mode": "USD_COMPOSITE_1TO1",
        "fx_offset_bps": 0.0,
    }


def _evaluate_pair(
    asset: str,
    venue_a: str,
    leg_a: Mapping[str, Any],
    venue_b: str,
    leg_b: Mapping[str, Any],
    books: Mapping[Tuple[str, str], Mapping[str, Any]],
    usdc_usdt_mid: float,
    cfg: PerpArbConfig,
) -> Optional[Dict[str, Any]]:
    idx_a = _finite(leg_a.get("index_price"), 0.0) or 0.0
    idx_b = _finite(leg_b.get("index_price"), 0.0) or 0.0
    mark_a = _finite(leg_a.get("mark_price"), 0.0) or 0.0
    mark_b = _finite(leg_b.get("mark_price"), 0.0) or 0.0
    if idx_a <= 0 or idx_b <= 0 or mark_a <= 0 or mark_b <= 0:
        return None

    align = _align_oracle_and_fx(venue_a, idx_a, venue_b, idx_b, usdc_usdt_mid)
    oracle_diff_bps = align["oracle_diff_bps"]
    mult_a = align["mult_a"]
    mult_b = align["mult_b"]

    book_a = books.get((venue_a, asset))
    book_b = books.get((venue_b, asset))

    def _side_exec(
        leg: Mapping[str, Any],
        book: Optional[Mapping[str, Any]],
        side: str,  # "buy" (asks) or "sell" (bids)
        size_usd: float,
    ) -> Dict[str, Any]:
        if book is not None:
            levels = book["asks"] if side == "buy" else book["bids"]
            vw = vwap_for_usd(levels, size_usd)
            if vw["vwap"] is not None:
                return {
                    "price": vw["vwap"],
                    "top_price": vw["top_price"],
                    "precision": "L2_VWAP",
                    "top10_depth_usd": vw["top10_depth_usd"],
                    "book_depth_usd": vw["book_depth_usd"],
                    "slippage_bps": vw["slippage_bps"],
                    "fully_filled": vw["fully_filled"],
                }
        top_bid = _finite(leg.get("bid_price"), 0.0) or 0.0
        top_ask = _finite(leg.get("ask_price"), 0.0) or 0.0
        if top_bid > 0 and top_ask > 0:
            px = top_ask if side == "buy" else top_bid
            return {
                "price": px,
                "top_price": px,
                "precision": "TOP_BOOK",
                "top10_depth_usd": None,
                "book_depth_usd": None,
                "slippage_bps": None,
                "fully_filled": None,
            }
        px = float(leg["mark_price"])
        return {
            "price": px,
            "top_price": px,
            "precision": "MARK_EST",
            "top10_depth_usd": None,
            "book_depth_usd": None,
            "slippage_bps": None,
            "fully_filled": None,
        }

    rt_fee_bps = 2.0 * (cfg.fee_bps_for(venue_a) + cfg.fee_bps_for(venue_b))

    candidates: List[Tuple[float, Dict[str, Any]]] = []
    for lv, lleg, lbook, lmult, sv, sleg, sbook, smult in (
        (venue_a, leg_a, book_a, mult_a, venue_b, leg_b, book_b, mult_b),
        (venue_b, leg_b, book_b, mult_b, venue_a, leg_a, book_a, mult_a),
    ):
        buy_ex = _side_exec(lleg, lbook, "buy", cfg.trade_size_usd)
        sell_ex = _side_exec(sleg, sbook, "sell", cfg.trade_size_usd)
        long_px_raw = float(buy_ex["price"])
        short_px_raw = float(sell_ex["price"])
        long_px_adj = long_px_raw * lmult
        short_px_adj = short_px_raw * smult

        raw_basis_bps = (short_px_raw / long_px_raw - 1.0) * 10000.0
        exec_basis_bps = (short_px_adj / long_px_adj - 1.0) * 10000.0
        idx_conv_basis_bps = (
            (short_px_raw / float(sleg["index_price"]))
            / (long_px_raw / float(lleg["index_price"]))
            - 1.0
        ) * 10000.0

        # Top-of-book spread (before size slippage)
        top_basis_bps = (
            (float(sell_ex["top_price"]) * smult) / (float(buy_ex["top_price"]) * lmult) - 1.0
        ) * 10000.0

        long_fr_8h = float(lleg.get("fr_8h_pct") or 0.0)
        short_fr_8h = float(sleg.get("fr_8h_pct") or 0.0)
        net_fr_8h_pct = short_fr_8h - long_fr_8h
        net_funding_apr = net_fr_8h_pct * 3.0 * 365.0
        daily_funding_bps = net_fr_8h_pct * 3.0 * 100.0
        daily_funding_usd = cfg.trade_size_usd * (daily_funding_bps / 10000.0)

        net_basis_bps = exec_basis_bps - rt_fee_bps
        net_basis_usd = cfg.trade_size_usd * (net_basis_bps / 10000.0)

        # Break-even hours from funding if net_basis_bps < 0
        if net_basis_bps >= 0:
            breakeven_hours: Optional[float] = 0.0
        elif daily_funding_bps > 0.01:
            breakeven_hours = round((-net_basis_bps / daily_funding_bps) * 24.0, 1)
        else:
            breakeven_hours = None

        # Combined 24h score used to pick direction between (Long A/Short B) vs (Long B/Short A)
        dir_score = net_basis_bps + daily_funding_bps

        # Quote precision is the weaker of the two legs
        precs = {buy_ex["precision"], sell_ex["precision"]}
        if precs == {"L2_VWAP"}:
            quote_precision = "L2_VWAP"
        elif "MARK_EST" in precs:
            quote_precision = "MARK_EST"
        else:
            quote_precision = "TOP_BOOK"

        # Depth tiers if both L2 books exist
        depth_tiers: Dict[str, Optional[float]] = {"1k": None, "5k": None, "25k": None}
        if lbook is not None and sbook is not None:
            for tag, amt in (("1k", 1000.0), ("5k", 5000.0), ("25k", 25000.0)):
                la = vwap_for_usd(lbook["asks"], amt)
                sb = vwap_for_usd(sbook["bids"], amt)
                if la["fully_filled"] and sb["fully_filled"] and la["vwap"] and sb["vwap"]:
                    depth_tiers[tag] = round(((sb["vwap"] * smult) / (la["vwap"] * lmult) - 1.0) * 10000.0, 2)

        l_vol = _finite(lleg.get("vol_24h_usd"))
        s_vol = _finite(sleg.get("vol_24h_usd"))
        vols = [v for v in (l_vol, s_vol) if v is not None]
        min_vol_usd = min(vols) if vols else 0.0

        min_top10_depth = None
        if buy_ex["top10_depth_usd"] is not None and sell_ex["top10_depth_usd"] is not None:
            min_top10_depth = round(min(buy_ex["top10_depth_usd"], sell_ex["top10_depth_usd"]), 2)
        l2_filled = (
            bool(buy_ex["fully_filled"]) and bool(sell_ex["fully_filled"])
            if quote_precision == "L2_VWAP"
            else False
        )

        # Hard safeguards
        oracle_ok = oracle_diff_bps <= cfg.max_oracle_diff_bps
        safeguards = {
            "ORACLE_MATCH": {
                "status": PASS if oracle_ok else BLOCKED,
                "value": round(oracle_diff_bps, 2),
                "threshold": round(cfg.max_oracle_diff_bps, 2),
                "detail": (
                    f"Oracle diff {oracle_diff_bps:.1f}bp <= {cfg.max_oracle_diff_bps:.0f}bp ({align['fx_mode']})"
                    if oracle_ok
                    else (
                        f"Likely ticker collision ({oracle_diff_bps:.0f}bp index gap)"
                        if oracle_diff_bps >= 1500.0
                        else f"Divergent oracles ({oracle_diff_bps:.1f}bp > {cfg.max_oracle_diff_bps:.0f}bp limit)"
                    )
                ),
            },
            "ACTIVE_QUOTES": {
                "status": PASS,
                "detail": f"{lv} & {sv} active & unfrozen",
            },
            "L2_DEPTH": {
                "status": (
                    PASS if (quote_precision == "L2_VWAP" and l2_filled)
                    else (WAITING if quote_precision == "L2_VWAP" else UNAVAILABLE)
                ),
                "detail": (
                    f"L2 VWAP filled ${cfg.trade_size_usd:,.0f} (min top-10 depth ${min_top10_depth:,.0f})"
                    if quote_precision == "L2_VWAP" and l2_filled and min_top10_depth is not None
                    else (
                        f"Book thinner than ${cfg.trade_size_usd:,.0f}"
                        if quote_precision == "L2_VWAP"
                        else f"Not L2 enriched ({quote_precision})"
                    )
                ),
            },
        }
        blocking_safeguards = [k for k, v in safeguards.items() if v["status"] == BLOCKED]
        all_safeguards_pass = len(blocking_safeguards) == 0

        # Editable strategy conditions
        cond_basis_status = (
            OFF if not cfg.use_min_net_basis
            else (PASS if net_basis_bps >= cfg.min_net_basis_bps else WAITING)
        )
        cond_apr_status = (
            OFF if not cfg.use_min_funding_apr
            else (PASS if net_funding_apr >= cfg.min_funding_apr else WAITING)
        )
        cond_vol_status = (
            OFF if not cfg.use_min_vol_usd
            else (PASS if min_vol_usd >= cfg.min_vol_usd else WAITING)
        )
        cond_l2_status = (
            OFF if not cfg.require_l2_verified
            else (PASS if (quote_precision == "L2_VWAP" and l2_filled) else WAITING)
        )

        conditions = {
            "min_net_basis_bps": {
                "status": cond_basis_status,
                "value": round(net_basis_bps, 2),
                "threshold": round(cfg.min_net_basis_bps, 2),
            },
            "min_funding_apr": {
                "status": cond_apr_status,
                "value": round(net_funding_apr, 1),
                "threshold": round(cfg.min_funding_apr, 1),
            },
            "min_vol_usd": {
                "status": cond_vol_status,
                "value": round(min_vol_usd, 0),
                "threshold": round(cfg.min_vol_usd, 0),
            },
            "require_l2_verified": {
                "status": cond_l2_status,
                "value": quote_precision,
                "threshold": "L2_VWAP",
            },
        }
        enabled_statuses = [c["status"] for c in conditions.values() if c["status"] != OFF]
        qualified = all_safeguards_pass and bool(enabled_statuses) and all(s == PASS for s in enabled_statuses)
        double_convergence = all_safeguards_pass and (net_basis_bps > 0.0) and (net_funding_apr > 5.0)

        row = {
            "id": f"{asset}:{lv}->{sv}",
            "asset": asset,
            "long_venue": lv,
            "short_venue": sv,
            "long_symbol": str(lleg["symbol"]),
            "short_symbol": str(sleg["symbol"]),
            "long_market_id": lleg.get("market_id"),
            "short_market_id": sleg.get("market_id"),
            "is_connected_pair": (lv in CONNECTED_VENUES and sv in CONNECTED_VENUES),
            "quote_precision": quote_precision,
            "fx_mode": align["fx_mode"],
            "fx_offset_bps": round(align["fx_offset_bps"], 2),
            "oracle_diff_bps": round(oracle_diff_bps, 2),
            "long_index": round(float(lleg["index_price"]), 6),
            "short_index": round(float(sleg["index_price"]), 6),
            "long_price": round(long_px_raw, 6),
            "short_price": round(short_px_raw, 6),
            "raw_basis_bps": round(raw_basis_bps, 2),
            "top_basis_bps": round(top_basis_bps, 2),
            "exec_basis_bps": round(exec_basis_bps, 2),
            "index_conv_basis_bps": round(idx_conv_basis_bps, 2),
            "round_trip_fee_bps": round(rt_fee_bps, 2),
            "net_basis_bps": round(net_basis_bps, 2),
            "net_basis_usd": round(net_basis_usd, 2),
            "long_fr_8h_pct": round(long_fr_8h, 5),
            "short_fr_8h_pct": round(short_fr_8h, 5),
            "long_interval_h": int(lleg.get("interval_h") or 8),
            "short_interval_h": int(sleg.get("interval_h") or 8),
            "net_fr_8h_pct": round(net_fr_8h_pct, 5),
            "net_funding_apr": round(net_funding_apr, 1),
            "daily_funding_bps": round(daily_funding_bps, 2),
            "daily_funding_usd": round(daily_funding_usd, 2),
            "breakeven_hours": breakeven_hours,
            "combined_24h_edge_bps": round(dir_score, 2),
            "long_vol_24h_usd": round(l_vol, 0) if l_vol is not None else None,
            "short_vol_24h_usd": round(s_vol, 0) if s_vol is not None else None,
            "min_vol_24h_usd": round(min_vol_usd, 0),
            "long_top10_depth_usd": buy_ex["top10_depth_usd"],
            "short_top10_depth_usd": sell_ex["top10_depth_usd"],
            "min_top10_depth_usd": min_top10_depth,
            "depth_tiers_bps": depth_tiers,
            "l2_filled": l2_filled,
            "safeguards": safeguards,
            "blocking_safeguards": blocking_safeguards,
            "all_safeguards_pass": all_safeguards_pass,
            "conditions": conditions,
            "qualified": qualified,
            "double_convergence": double_convergence,
            "alert_qualified": bool(qualified and (double_convergence or net_basis_bps >= max(15.0, cfg.min_net_basis_bps))),
        }
        candidates.append((dir_score, row))

    candidates.sort(key=lambda item: (item[0], item[1]["net_basis_bps"], item[1]["net_funding_apr"]), reverse=True)
    return candidates[0][1]


def _percentile(sorted_vals: Sequence[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(sorted_vals[lo])
    frac = pos - lo
    return float(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac)


def _fetch_venue_hourly_candles(
    venue: str,
    symbol: str,
    market_id: Optional[int],
    lookback_days: int,
    timeout: float = 10.0,
) -> Dict[int, float]:
    """Return ``{open_time_ms: close_price}`` for 1h candles on ``venue``."""
    hours = max(24, min(int(lookback_days) * 24, 336))
    now_ms = int(time.time() * 1000)
    start_ms = now_ms - hours * 3_600_000

    if venue == "Lighter":
        if market_id is None:
            return {}
        url = (
            "https://mainnet.zklighter.elliot.ai/api/v1/candles"
            f"?market_id={int(market_id)}&resolution=1h"
            f"&start_timestamp={start_ms}&end_timestamp={now_ms}&count_back={hours}"
        )
        raw = _http_json(url, timeout=timeout)
        out: Dict[int, float] = {}
        for row in (raw.get("c") or []):
            t = int(row.get("t") or 0)
            c = _finite(row.get("c"))
            if t > 0 and c and c > 0:
                out[t] = c
        return out

    if venue == "Binance":
        sym = urllib.parse.quote(symbol)
        url = f"https://fapi.binance.com/fapi/v1/klines?symbol={sym}&interval=1h&limit={hours}"
        raw = _http_json(url, timeout=timeout)
        out = {}
        if isinstance(raw, list):
            for row in raw:
                if len(row) >= 5:
                    t = int(row[0])
                    c = _finite(row[4])
                    if t > 0 and c and c > 0:
                        out[t] = c
        return out

    if venue == "Bybit":
        sym = urllib.parse.quote(symbol)
        url = f"https://api.bybit.com/v5/market/kline?category=linear&symbol={sym}&interval=60&limit={hours}"
        raw = _http_json(url, timeout=timeout)
        out = {}
        for row in ((raw.get("result") or {}).get("list") or []):
            if len(row) >= 5:
                t = int(row[0])
                c = _finite(row[4])
                if t > 0 and c and c > 0:
                    out[t] = c
        return out

    if venue == "Hyperliquid":
        raw = _http_json(
            "https://api.hyperliquid.xyz/info",
            body={
                "type": "candleSnapshot",
                "req": {"coin": symbol, "interval": "1h", "startTime": start_ms, "endTime": now_ms},
            },
            timeout=timeout,
        )
        out = {}
        if isinstance(raw, list):
            for row in raw:
                t = int(row.get("t") or 0)
                c = _finite(row.get("c"))
                if t > 0 and c and c > 0:
                    out[t] = c
        return out

    return {}


def _fetch_realized_funding_history(venue: str, symbol: str, timeout: float = 8.0) -> Dict[str, Any]:
    """Fetch last 12 realized funding settlements for Binance or Bybit."""
    if venue == "Binance":
        sym = urllib.parse.quote(symbol)
        raw = _http_json(f"https://fapi.binance.com/fapi/v1/fundingRate?symbol={sym}&limit=12", timeout=timeout)
        rows = []
        if isinstance(raw, list):
            for x in raw:
                ts = int(x.get("fundingTime") or 0)
                rate_pct = (_finite(x.get("fundingRate"), 0.0) or 0.0) * 100.0
                if ts > 0:
                    rows.append({
                        "time_ms": ts,
                        "time_kst": format_kst_iso(ts),
                        "rate_pct": round(rate_pct, 5),
                    })
        return _summarize_funding_rows(venue, symbol, rows)

    if venue == "Bybit":
        sym = urllib.parse.quote(symbol)
        raw = _http_json(
            f"https://api.bybit.com/v5/market/funding/history?category=linear&symbol={sym}&limit=12",
            timeout=timeout,
        )
        lst = list(reversed(((raw.get("result") or {}).get("list") or [])))
        rows = []
        for x in lst:
            ts = int(x.get("fundingRateTimestamp") or 0)
            rate_pct = (_finite(x.get("fundingRate"), 0.0) or 0.0) * 100.0
            if ts > 0:
                rows.append({
                    "time_ms": ts,
                    "time_kst": format_kst_iso(ts),
                    "rate_pct": round(rate_pct, 5),
                })
        return _summarize_funding_rows(venue, symbol, rows)

    return {
        "venue": venue,
        "symbol": symbol,
        "available": False,
        "note": f"{venue} public REST does not expose historical funding prints; live 8h-normalized rate shown in table.",
        "rows": [],
    }


def _summarize_funding_rows(venue: str, symbol: str, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not rows:
        return {"venue": venue, "symbol": symbol, "available": False, "rows": []}
    dts = [rows[i]["time_ms"] - rows[i - 1]["time_ms"] for i in range(1, len(rows)) if rows[i]["time_ms"] > rows[i - 1]["time_ms"]]
    interval_h = round(dts[-1] / 3_600_000.0, 1) if dts else 8.0
    interval_h = max(1.0, interval_h)
    rates = [float(r["rate_pct"]) for r in rows]
    avg_rate = sum(rates) / len(rates)
    avg_apr = avg_rate * (24.0 / interval_h) * 365.0
    zero_count = sum(1 for r in rates if abs(r) < 1e-6)
    zero_ratio = zero_count / len(rates)
    return {
        "venue": venue,
        "symbol": symbol,
        "available": True,
        "interval_h": interval_h,
        "samples": len(rows),
        "avg_rate_pct": round(avg_rate, 5),
        "avg_apr_pct": round(avg_apr, 1),
        "zero_print_count": zero_count,
        "holiday_or_flat_warning": bool(zero_ratio >= 0.5),
        "rows": list(reversed(rows[-12:])),  # newest first
    }


class PerpArbScanner:
    """Thread-safe, read-only, on-demand cross-exchange perpetual arbitrage scanner."""

    def __init__(self, *, cache_ttl_seconds: float = CACHE_TTL_SECONDS) -> None:
        self.cache_ttl_seconds = float(cache_ttl_seconds)
        self._lock = threading.Lock()
        self._last_markets: Optional[Dict[str, Dict[str, Dict[str, Any]]]] = None
        self._last_books: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self._last_usdc_usdt: Dict[str, float] = {"bid": 1.0, "ask": 1.0, "mid": 1.0}
        self._last_venue_status: Dict[str, Dict[str, Any]] = {}
        self._last_scan_ms: int = 0
        self._last_scan_duration_ms: int = 0
        self._scan_count: int = 0
        self._last_error: str = ""
        self._connected: bool = False
        self._loaded_all_venues: bool = False

    def is_stale(self, now_ms: Optional[int] = None) -> bool:
        ts_now = int(now_ms if now_ms is not None else time.time() * 1000)
        with self._lock:
            if self._last_markets is None or self._last_scan_ms <= 0:
                return True
            return (ts_now - self._last_scan_ms) > int(self.cache_ttl_seconds * 1000)

    def _build_markets_from_raw(self, raw: Mapping[str, Any]) -> Tuple[
        Dict[str, Dict[str, Dict[str, Any]]],
        Dict[str, float],
        Dict[str, Dict[str, Any]],
    ]:
        venue_status: Dict[str, Dict[str, Any]] = {}

        # 1. USDC/USDT spot basis
        usdc_raw = raw.get("binance_usdc_spot")
        if isinstance(usdc_raw, dict) and _finite(usdc_raw.get("bidPrice"), 0) and _finite(usdc_raw.get("askPrice"), 0):
            ub = float(usdc_raw["bidPrice"])
            ua = float(usdc_raw["askPrice"])
            usdc_usdt = {"bid": ub, "ask": ua, "mid": 0.5 * (ub + ua)}
        else:
            usdc_usdt = {"bid": 1.0, "ask": 1.0, "mid": 1.0}

        markets: Dict[str, Dict[str, Dict[str, Any]]] = {}

        def _put(canon: str, venue: str, leg: Dict[str, Any]) -> None:
            markets.setdefault(canon, {})[venue] = leg

        # 2. Binance Futures
        bf_book_raw = raw.get("binance_f_book")
        bf_prem_raw = raw.get("binance_f_prem")
        bf_finfo_raw = raw.get("binance_f_finfo")
        bf_24h_raw = raw.get("binance_f_24h")
        if isinstance(bf_book_raw, list) and isinstance(bf_prem_raw, list):
            bf_book = {
                str(x["symbol"]): (float(x["bidPrice"]), float(x["askPrice"]))
                for x in bf_book_raw
                if _finite(x.get("bidPrice"), 0) and _finite(x.get("askPrice"), 0)
            }
            bf_finfo = {
                str(x["symbol"]): int(x.get("fundingIntervalHours") or 8)
                for x in (bf_finfo_raw if isinstance(bf_finfo_raw, list) else [])
                if x.get("symbol")
            }
            bf_vol = {
                str(x["symbol"]): float(x["quoteVolume"])
                for x in (bf_24h_raw if isinstance(bf_24h_raw, list) else [])
                if x.get("symbol") and _finite(x.get("quoteVolume")) is not None
            }
            b_count = 0
            for p in bf_prem_raw:
                sym = str(p.get("symbol") or "")
                if not sym.endswith("USDT") or sym not in bf_book:
                    continue
                idx = _finite(p.get("indexPrice"), 0.0) or 0.0
                mark = _finite(p.get("markPrice"), 0.0) or 0.0
                if idx <= 0 or mark <= 0:
                    continue
                fr = _finite(p.get("lastFundingRate"), 0.0) or 0.0
                ih = max(1, bf_finfo.get(sym, 8))
                bbid, bask = bf_book[sym]
                canon = canonicalize_symbol("Binance", sym)
                _put(canon, "Binance", {
                    "symbol": sym,
                    "market_id": None,
                    "index_price": idx,
                    "mark_price": mark,
                    "bid_price": bbid,
                    "ask_price": bask,
                    "fr_8h_pct": fr * (8.0 / ih) * 100.0,
                    "interval_h": ih,
                    "next_funding_ms": int(p.get("nextFundingTime") or 0),
                    "vol_24h_usd": bf_vol.get(sym),
                })
                b_count += 1
            venue_status["Binance"] = {"ok": True, "markets": b_count, "error": ""}
        else:
            venue_status["Binance"] = {
                "ok": False,
                "markets": 0,
                "error": str(raw.get("binance_f_prem_err") or raw.get("binance_f_book_err") or "Unavailable"),
            }

        # 3. Lighter
        l_det_raw = raw.get("lighter_details")
        l_fr_raw = raw.get("lighter_funding")
        if isinstance(l_det_raw, dict) and isinstance(l_det_raw.get("order_book_details"), list):
            l_fr_map: Dict[str, float] = {}
            if isinstance(l_fr_raw, dict):
                for r in (l_fr_raw.get("funding_rates") or []):
                    if str(r.get("exchange") or "").lower() == "lighter":
                        rate = _finite(r.get("rate"))
                        if rate is not None:
                            l_fr_map[str(r.get("symbol") or "").upper()] = rate
            l_count = 0
            for m in l_det_raw["order_book_details"]:
                if m.get("status") != "active" or m.get("is_frozen"):
                    continue
                if str(m.get("market_type") or "perp").lower() != "perp":
                    continue
                sym = str(m.get("symbol") or "").upper()
                idx = _finite(m.get("index_price"), 0.0) or 0.0
                mark = _finite(m.get("mark_price"), 0.0) or 0.0
                if not sym or idx <= 0 or mark <= 0:
                    continue
                fr_8h = l_fr_map.get(sym, 0.0)
                canon = canonicalize_symbol("Lighter", sym)
                _put(canon, "Lighter", {
                    "symbol": sym,
                    "market_id": int(m["market_id"]),
                    "index_price": idx,
                    "mark_price": mark,
                    "bid_price": None,
                    "ask_price": None,
                    "fr_8h_pct": fr_8h * 100.0,  # Lighter API reports 8h-equivalent rate
                    "interval_h": 1,
                    "vol_24h_usd": _finite(m.get("daily_quote_token_volume"), 0.0) or 0.0,
                })
                l_count += 1
            venue_status["Lighter"] = {"ok": True, "markets": l_count, "error": ""}
        else:
            venue_status["Lighter"] = {
                "ok": False,
                "markets": 0,
                "error": str(raw.get("lighter_details_err") or "Unavailable"),
            }

        # 4. Bybit Linear (optional)
        y_raw = raw.get("bybit_lin")
        if isinstance(y_raw, dict) and isinstance((y_raw.get("result") or {}).get("list"), list):
            y_count = 0
            for row in y_raw["result"]["list"]:
                sym = str(row.get("symbol") or "").upper()
                if not sym.endswith("USDT"):
                    continue
                idx = _finite(row.get("indexPrice"), 0.0) or 0.0
                mark = _finite(row.get("markPrice"), 0.0) or 0.0
                ybid = _finite(row.get("bid1Price"), 0.0) or 0.0
                yask = _finite(row.get("ask1Price"), 0.0) or 0.0
                if idx <= 0 or mark <= 0 or ybid <= 0 or yask <= 0:
                    continue
                fr = _finite(row.get("fundingRate"), 0.0) or 0.0
                ih = max(1, int(_finite(row.get("fundingIntervalHour"), 8.0) or 8))
                canon = canonicalize_symbol("Bybit", sym)
                _put(canon, "Bybit", {
                    "symbol": sym,
                    "market_id": None,
                    "index_price": idx,
                    "mark_price": mark,
                    "bid_price": ybid,
                    "ask_price": yask,
                    "fr_8h_pct": fr * (8.0 / ih) * 100.0,
                    "interval_h": ih,
                    "vol_24h_usd": _finite(row.get("turnover24h"), 0.0) or 0.0,
                })
                y_count += 1
            venue_status["Bybit"] = {"ok": True, "markets": y_count, "error": ""}
        else:
            if "bybit_lin" not in raw and "bybit_lin_err" not in raw:
                venue_status["Bybit"] = {"ok": False, "deferred": True, "markets": 0, "error": "On-demand (click All 4 Perp Venues)"}
            else:
                venue_status["Bybit"] = {
                    "ok": False,
                    "deferred": False,
                    "markets": 0,
                    "error": str(raw.get("bybit_lin_err") or "Unavailable"),
                }

        # 5. Hyperliquid (optional)
        hl_raw = raw.get("hl_meta")
        if isinstance(hl_raw, list) and len(hl_raw) >= 2 and isinstance(hl_raw[0], dict) and isinstance(hl_raw[1], list):
            known_1000 = {k for k in markets.keys() if k.startswith("1000")}
            h_count = 0
            for meta, ctx in zip(hl_raw[0].get("universe") or [], hl_raw[1]):
                sym = str(meta.get("name") or "").upper()
                idx = _finite(ctx.get("oraclePx"), 0.0) or 0.0
                mark = _finite(ctx.get("markPx"), 0.0) or 0.0
                mid = _finite(ctx.get("midPx"), mark) or mark
                if not sym or idx <= 0 or mark <= 0:
                    continue
                fr_1h = _finite(ctx.get("funding"), 0.0) or 0.0
                canon = canonicalize_symbol("Hyperliquid", sym, known_1000=known_1000)
                _put(canon, "Hyperliquid", {
                    "symbol": sym,
                    "market_id": None,
                    "index_price": idx,
                    "mark_price": mid if mid > 0 else mark,
                    "bid_price": None,
                    "ask_price": None,
                    "fr_8h_pct": fr_1h * 8.0 * 100.0,
                    "interval_h": 1,
                    "vol_24h_usd": _finite(ctx.get("dayNtlVlm"), 0.0) or 0.0,
                })
                h_count += 1
            venue_status["Hyperliquid"] = {"ok": True, "markets": h_count, "error": ""}
        else:
            if "hl_meta" not in raw and "hl_meta_err" not in raw:
                venue_status["Hyperliquid"] = {"ok": False, "deferred": True, "markets": 0, "error": "On-demand (click All 4 Perp Venues)"}
            else:
                venue_status["Hyperliquid"] = {
                    "ok": False,
                    "deferred": False,
                    "markets": 0,
                    "error": str(raw.get("hl_meta_err") or "Unavailable"),
                }

        return markets, usdc_usdt, venue_status

    def _select_l2_targets(
        self,
        markets: Mapping[str, Mapping[str, Mapping[str, Any]]],
        usdc_usdt_mid: float,
    ) -> List[Tuple[str, str, Mapping[str, Any]]]:
        """Select top Lighter & Binance/Bybit/HL legs for concurrent L2 VWAP enrichment."""
        default_cfg = PerpArbConfig(venue_scope="all", min_vol_usd=50_000.0)
        connected_scored: List[Tuple[int, float, str, str, str]] = []
        other_scored: List[Tuple[int, float, str, str, str]] = []

        for asset, vmap in markets.items():
            vlist = [v for v in ALL_VENUES if v in vmap]
            if len(vlist) < 2:
                continue
            for i in range(len(vlist)):
                for j in range(i + 1, len(vlist)):
                    va, vb = vlist[i], vlist[j]
                    row = _evaluate_pair(asset, va, vmap[va], vb, vmap[vb], {}, usdc_usdt_mid, default_cfg)
                    if not row or not row["all_safeguards_pass"]:
                        continue
                    if row["min_vol_24h_usd"] < 50_000.0:
                        continue
                    liquid_tier = 1 if row["min_vol_24h_usd"] >= 100_000.0 else 0
                    score = max(row["net_basis_bps"], row["combined_24h_edge_bps"])
                    if row["is_connected_pair"]:
                        connected_scored.append((liquid_tier, score, asset, va, vb))
                    elif "Lighter" in (va, vb) or "Hyperliquid" in (va, vb):
                        other_scored.append((liquid_tier, score, asset, va, vb))

        connected_scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        other_scored.sort(key=lambda x: (x[0], x[1]), reverse=True)

        targets: List[Tuple[str, str, Mapping[str, Any]]] = []
        seen: set[Tuple[str, str]] = set()

        def _add_pair(asset: str, va: str, vb: str) -> None:
            for v in (va, vb):
                key = (v, asset)
                if key not in seen and asset in markets and v in markets[asset]:
                    seen.add(key)
                    targets.append((v, asset, markets[asset][v]))

        # Always prioritize flagship Hynix/Samsung & top connected opportunities (max 6 pairs = 12 L2 fetches)
        for priority_asset in ("SKHY", "SKHYNIXUSD", "SAMSUNGUSD"):
            vmap = markets.get(priority_asset) or {}
            if "Lighter" in vmap and "Binance" in vmap:
                _add_pair(priority_asset, "Lighter", "Binance")

        for _, _, asset, va, vb in connected_scored[:5]:
            if len(targets) >= 12:
                break
            _add_pair(asset, va, vb)

        for _, _, asset, va, vb in other_scored[:2]:
            if len(targets) >= 14:
                break
            _add_pair(asset, va, vb)

        return targets[:14]

    def poll_once(self, *, enrich_l2: bool = True, include_all_venues: bool = False) -> Dict[str, Any]:
        """Fetch live public market data across venues + top-candidate L2 books.

        When ``include_all_venues`` is False (the default ``Lighter <-> Binance`` scope),
        skips Bybit & Hyperliquid payloads so initial load stays small and fast on tight EC2 RAM.
        """
        t0 = time.monotonic()
        endpoints: Dict[str, Tuple[str, Optional[Dict[str, Any]]]] = {
            "binance_usdc_spot": ("https://api.binance.com/api/v3/ticker/bookTicker?symbol=USDCUSDT", None),
            "binance_f_book": ("https://fapi.binance.com/fapi/v1/ticker/bookTicker", None),
            "binance_f_prem": ("https://fapi.binance.com/fapi/v1/premiumIndex", None),
            "binance_f_finfo": ("https://fapi.binance.com/fapi/v1/fundingInfo", None),
            "lighter_details": ("https://mainnet.zklighter.elliot.ai/api/v1/orderBookDetails", None),
            "lighter_funding": ("https://mainnet.zklighter.elliot.ai/api/v1/funding-rates", None),
        }
        if include_all_venues:
            endpoints["bybit_lin"] = ("https://api.bybit.com/v5/market/tickers?category=linear", None)
            endpoints["hl_meta"] = ("https://api.hyperliquid.xyz/info", {"type": "metaAndAssetCtxs"})

        raw: Dict[str, Any] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            futs = {
                pool.submit(_http_json, url, body=body, timeout=8.0): key
                for key, (url, body) in endpoints.items()
            }
            for fut in concurrent.futures.as_completed(futs):
                key = futs[fut]
                try:
                    raw[key] = fut.result()
                except Exception as exc:
                    raw[f"{key}_err"] = str(exc)

        markets, usdc_usdt, venue_status = self._build_markets_from_raw(raw)
        raw.clear()
        del raw
        gc.collect()

        ok_venues = [v for v, st in venue_status.items() if st.get("ok")]
        if len(ok_venues) < 2:
            errs = "; ".join(f"{v}: {st.get('error')}" for v, st in venue_status.items() if not st.get("ok") and not st.get("deferred"))
            raise RuntimeError(f"Insufficient live venues ({len(ok_venues)} online): {errs}")

        books: Dict[Tuple[str, str], Dict[str, Any]] = {}
        if enrich_l2:
            targets = self._select_l2_targets(markets, usdc_usdt["mid"])
            if targets:
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(targets))) as pool:
                    futs = {
                        pool.submit(_fetch_single_l2, venue, leg, 3.5): (venue, asset)
                        for venue, asset, leg in targets
                    }
                    try:
                        for fut in concurrent.futures.as_completed(futs, timeout=4.5):
                            key = futs[fut]
                            try:
                                res = fut.result()
                                if res is not None:
                                    books[key] = res
                            except Exception:
                                pass
                    except concurrent.futures.TimeoutError:
                        pass

        now_ms = int(time.time() * 1000)
        elapsed_ms = int(round((time.monotonic() - t0) * 1000))
        with self._lock:
            self._last_markets = markets
            self._last_books = books
            self._last_usdc_usdt = usdc_usdt
            self._last_venue_status = venue_status
            self._last_scan_ms = now_ms
            self._last_scan_duration_ms = elapsed_ms
            self._scan_count += 1
            self._last_error = ""
            self._connected = True
            self._loaded_all_venues = bool(include_all_venues)

        gc.collect()
        return self.snapshot(PerpArbConfig(venue_scope="all" if include_all_venues else "connected"), now_ms=now_ms)

    def seed_state_for_test(
        self,
        *,
        markets: Dict[str, Dict[str, Dict[str, Any]]],
        books: Optional[Dict[Tuple[str, str], Dict[str, Any]]] = None,
        usdc_usdt: Optional[Dict[str, float]] = None,
        venue_status: Optional[Dict[str, Dict[str, Any]]] = None,
        now_ms: Optional[int] = None,
    ) -> None:
        """Deterministic in-memory seeding helper for unit tests."""
        ts = int(now_ms if now_ms is not None else time.time() * 1000)
        with self._lock:
            self._last_markets = markets
            self._last_books = dict(books or {})
            self._last_usdc_usdt = dict(usdc_usdt or {"bid": 1.0, "ask": 1.0, "mid": 1.0})
            self._last_venue_status = dict(
                venue_status
                or {v: {"ok": True, "markets": sum(1 for m in markets.values() if v in m), "error": ""} for v in ALL_VENUES}
            )
            self._last_scan_ms = ts
            self._last_scan_duration_ms = 12
            self._scan_count += 1
            self._last_error = ""
            self._connected = True
            self._loaded_all_venues = True

    def snapshot(
        self,
        config: Optional[PerpArbConfig] = None,
        *,
        show_blocked: bool = True,
        limit: int = 40,
        now_ms: Optional[int] = None,
    ) -> Dict[str, Any]:
        cfg = config or PerpArbConfig()
        ts_now = int(now_ms if now_ms is not None else time.time() * 1000)

        with self._lock:
            markets = self._last_markets
            books = self._last_books
            usdc_usdt = dict(self._last_usdc_usdt)
            venue_status = dict(self._last_venue_status)
            last_scan_ms = self._last_scan_ms
            scan_duration_ms = self._last_scan_duration_ms
            scan_count = self._scan_count
            last_error = self._last_error
            connected = self._connected

        usdc_bps = round((usdc_usdt["mid"] - 1.0) * 10000.0, 2)

        if markets is None:
            return {
                "ok": not bool(last_error),
                "read_only": True,
                "mode": "on_demand",
                "connected": connected,
                "error": last_error or "Warming up cross-exchange perp scan...",
                "server_time_ms": ts_now,
                "server_time_kst": format_kst_iso(ts_now),
                "last_scan_ms": last_scan_ms,
                "last_scan_kst": format_kst_iso(last_scan_ms) if last_scan_ms else None,
                "data_age_ms": None,
                "scan_duration_ms": scan_duration_ms,
                "scan_count": scan_count,
                "usdc_usdt": {**usdc_usdt, "basis_bps": usdc_bps},
                "venue_status": venue_status,
                "config": asdict(cfg),
                "summary": {
                    "pairs_scanned": 0,
                    "l2_enriched_count": 0,
                    "qualified_count": 0,
                    "double_convergence_count": 0,
                    "blocked_oracle_count": 0,
                    "best_net_basis_bps": None,
                    "best_net_funding_apr": None,
                },
                "opportunities": [],
                "blocked_audit": [],
            }

        allowed = CONNECTED_VENUES if cfg.venue_scope == "connected" else frozenset(ALL_VENUES)
        open_rows: List[Dict[str, Any]] = []
        blocked_rows: List[Dict[str, Any]] = []

        for asset, vmap in markets.items():
            vlist = [v for v in ALL_VENUES if v in allowed and v in vmap]
            if len(vlist) < 2:
                continue
            for i in range(len(vlist)):
                for j in range(i + 1, len(vlist)):
                    va, vb = vlist[i], vlist[j]
                    row = _evaluate_pair(asset, va, vmap[va], vb, vmap[vb], books, usdc_usdt["mid"], cfg)
                    if row is None:
                        continue
                    if row["all_safeguards_pass"]:
                        open_rows.append(row)
                    else:
                        blocked_rows.append(row)

        # Rank: Qualified + Double Convergence first, then combined 24h edge, then net basis
        open_rows.sort(
            key=lambda r: (
                1 if r["qualified"] else 0,
                1 if r["double_convergence"] else 0,
                1 if r["quote_precision"] == "L2_VWAP" else 0,
                float(r["combined_24h_edge_bps"]),
                float(r["net_basis_bps"]),
            ),
            reverse=True,
        )
        blocked_rows.sort(
            key=lambda r: (float(r["min_vol_24h_usd"]), float(r["oracle_diff_bps"])),
            reverse=True,
        )

        lim = max(1, min(int(limit), 100))
        l2_count = sum(1 for r in open_rows if r["quote_precision"] == "L2_VWAP")
        qual_count = sum(1 for r in open_rows if r["qualified"])
        dbl_count = sum(1 for r in open_rows if r["double_convergence"])
        best_basis = max((r["net_basis_bps"] for r in open_rows), default=None)
        best_apr = max((r["net_funding_apr"] for r in open_rows), default=None)

        return {
            "ok": True,
            "read_only": True,
            "mode": "on_demand",
            "connected": connected,
            "error": last_error,
            "server_time_ms": ts_now,
            "server_time_kst": format_kst_iso(ts_now),
            "last_scan_ms": last_scan_ms,
            "last_scan_kst": format_kst_iso(last_scan_ms),
            "data_age_ms": max(0, ts_now - last_scan_ms),
            "scan_duration_ms": scan_duration_ms,
            "scan_count": scan_count,
            "usdc_usdt": {**usdc_usdt, "basis_bps": usdc_bps},
            "venue_status": venue_status,
            "config": asdict(cfg),
            "summary": {
                "pairs_scanned": len(open_rows),
                "l2_enriched_count": l2_count,
                "qualified_count": qual_count,
                "double_convergence_count": dbl_count,
                "blocked_oracle_count": len(blocked_rows),
                "best_net_basis_bps": round(best_basis, 2) if best_basis is not None else None,
                "best_net_funding_apr": round(best_apr, 1) if best_apr is not None else None,
            },
            "opportunities": open_rows[:lim],
            "blocked_audit": blocked_rows[:30] if show_blocked else [],
            "sources": {
                "lighter": "mainnet.zklighter.elliot.ai/api/v1/orderBookDetails + funding-rates + orderBookOrders",
                "binance": "fapi.binance.com bookTicker + premiumIndex + fundingInfo + depth; Spot USDCUSDT",
                "bybit": "api.bybit.com/v5/market/tickers + orderbook (linear)",
                "hyperliquid": "api.hyperliquid.xyz/info metaAndAssetCtxs + l2Book",
            },
        }

    def fetch_pair_history(
        self,
        asset: str,
        long_venue: str,
        short_venue: str,
        *,
        lookback_days: int = 7,
        trade_size_usd: float = 1000.0,
    ) -> Dict[str, Any]:
        """Fetch aligned 1h spread history, recent realized funding prints, and fresh L2 depth."""
        canon = str(asset or "").strip().upper()
        lv = str(long_venue or "").strip()
        sv = str(short_venue or "").strip()
        days = max(1, min(int(lookback_days), 14))
        size = _clamp(trade_size_usd, 50.0, 250_000.0)

        with self._lock:
            vmap = (self._last_markets or {}).get(canon) or {}
            lleg = dict(vmap[lv]) if lv in vmap else None
            sleg = dict(vmap[sv]) if sv in vmap else None
            usdc_mid = float(self._last_usdc_usdt.get("mid", 1.0))

        if lleg is None or sleg is None:
            # Ensure cache is populated once
            self.poll_once(enrich_l2=False)
            with self._lock:
                vmap = (self._last_markets or {}).get(canon) or {}
                lleg = dict(vmap[lv]) if lv in vmap else None
                sleg = dict(vmap[sv]) if sv in vmap else None
                usdc_mid = float(self._last_usdc_usdt.get("mid", 1.0))

        if lleg is None or sleg is None:
            return {
                "ok": False,
                "error": f"Pair {canon} ({lv} / {sv}) not found in active perpetual markets.",
            }

        align = _align_oracle_and_fx(lv, float(lleg["index_price"]), sv, float(sleg["index_price"]), usdc_mid)
        lmult, smult = align["mult_a"], align["mult_b"]

        t0 = time.monotonic()
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            f_lc = pool.submit(_fetch_venue_hourly_candles, lv, str(lleg["symbol"]), lleg.get("market_id"), days)
            f_sc = pool.submit(_fetch_venue_hourly_candles, sv, str(sleg["symbol"]), sleg.get("market_id"), days)
            f_lf = pool.submit(_fetch_realized_funding_history, lv, str(lleg["symbol"]))
            f_sf = pool.submit(_fetch_realized_funding_history, sv, str(sleg["symbol"]))
            f_lb = pool.submit(_fetch_single_l2, lv, lleg, 6.0)
            f_sb = pool.submit(_fetch_single_l2, sv, sleg, 6.0)

            l_candles = f_lc.result()
            s_candles = f_sc.result()
            l_fhist = f_lf.result()
            s_fhist = f_sf.result()
            l_book = f_lb.result()
            s_book = f_sb.result()
        elapsed_ms = int(round((time.monotonic() - t0) * 1000))

        common_ts = sorted(set(l_candles.keys()) & set(s_candles.keys()))
        bars: List[Dict[str, Any]] = []
        adj_vals: List[float] = []
        raw_vals: List[float] = []
        for ts in common_ts:
            lp = l_candles[ts]
            sp = s_candles[ts]
            if lp <= 0 or sp <= 0:
                continue
            raw_bp = (sp / lp - 1.0) * 10000.0
            adj_bp = ((sp * smult) / (lp * lmult) - 1.0) * 10000.0
            raw_vals.append(raw_bp)
            adj_vals.append(adj_bp)
            bars.append({
                "time": int(ts // 1000),
                "time_kst": format_kst_iso(ts),
                "long_close": round(lp, 6),
                "short_close": round(sp, 6),
                "raw_spread_bps": round(raw_bp, 2),
                "fx_adj_spread_bps": round(adj_bp, 2),
            })

        stats: Dict[str, Any] = {}
        if adj_vals:
            srt_adj = sorted(adj_vals)
            srt_raw = sorted(raw_vals)
            med_adj = _percentile(srt_adj, 50.0)
            stats = {
                "samples": len(adj_vals),
                "min_bps": round(srt_adj[0], 2),
                "p10_bps": round(_percentile(srt_adj, 10.0), 2),
                "median_bps": round(med_adj, 2),
                "p90_bps": round(_percentile(srt_adj, 90.0), 2),
                "max_bps": round(srt_adj[-1], 2),
                "latest_bps": round(adj_vals[-1], 2),
                "vs_median_bps": round(adj_vals[-1] - med_adj, 2),
                "raw_median_bps": round(_percentile(srt_raw, 50.0), 2),
                "raw_latest_bps": round(raw_vals[-1], 2),
            }

        l2_snapshot: Dict[str, Any] = {"available": False, "fetched_ms": int(time.time() * 1000)}
        if l_book is not None and s_book is not None:
            tiers: List[Dict[str, Any]] = []
            seen_sizes: set[float] = set()
            for sz in (1000.0, 5000.0, 25000.0, size):
                if sz in seen_sizes:
                    continue
                seen_sizes.add(sz)
                la = vwap_for_usd(l_book["asks"], sz)
                sb = vwap_for_usd(s_book["bids"], sz)
                cross_bp = (
                    round(((sb["vwap"] * smult) / (la["vwap"] * lmult) - 1.0) * 10000.0, 2)
                    if (la["fully_filled"] and sb["fully_filled"] and la["vwap"] and sb["vwap"])
                    else None
                )
                tiers.append({
                    "size_usd": sz,
                    "long_vwap": round(la["vwap"], 6) if la["vwap"] else None,
                    "short_vwap": round(sb["vwap"], 6) if sb["vwap"] else None,
                    "long_slippage_bps": la["slippage_bps"],
                    "short_slippage_bps": sb["slippage_bps"],
                    "fx_adj_cross_bps": cross_bp,
                    "fully_filled": bool(la["fully_filled"] and sb["fully_filled"]),
                })
            tiers.sort(key=lambda t: t["size_usd"])
            l_bid0, l_ask0 = l_book["bids"][0][0], l_book["asks"][0][0]
            s_bid0, s_ask0 = s_book["bids"][0][0], s_book["asks"][0][0]
            l2_snapshot = {
                "available": True,
                "fetch_duration_ms": elapsed_ms,
                "fetched_kst": format_kst_iso(int(time.time() * 1000)),
                "long_top_bid": round(l_bid0, 6),
                "long_top_ask": round(l_ask0, 6),
                "long_spread_bps": round((l_ask0 / l_bid0 - 1.0) * 10000.0, 2),
                "long_top10_ask_usd": round(sum(p * q for p, q in l_book["asks"][:10]), 2),
                "short_top_bid": round(s_bid0, 6),
                "short_top_ask": round(s_ask0, 6),
                "short_spread_bps": round((s_ask0 / s_bid0 - 1.0) * 10000.0, 2),
                "short_top10_bid_usd": round(sum(p * q for p, q in s_book["bids"][:10]), 2),
                "tiers": tiers,
            }

        now_ms = int(time.time() * 1000)
        return {
            "ok": True,
            "read_only": True,
            "asset": canon,
            "long_venue": lv,
            "short_venue": sv,
            "long_symbol": str(lleg["symbol"]),
            "short_symbol": str(sleg["symbol"]),
            "lookback_days": days,
            "fx_mode": align["fx_mode"],
            "fx_offset_bps": round(align["fx_offset_bps"], 2),
            "oracle_diff_bps": round(align["oracle_diff_bps"], 2),
            "server_time_ms": now_ms,
            "server_time_kst": format_kst_iso(now_ms),
            "fetch_duration_ms": elapsed_ms,
            "stats": stats,
            "bars": bars,
            "l2": l2_snapshot,
            "funding_history": {
                "long": l_fhist,
                "short": s_fhist,
            },
        }
