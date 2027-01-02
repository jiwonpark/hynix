"""Dual-account Inventory Carry (Long Upbit Spot + Short Perp) ranker & forward paper tracker.

Strictly read-only / paper-only:
- Evaluates executable two-way quotes from UpbitArbScanner's 20s scan loop.
- Models two distinct paper accounts with user-configurable balances:
    1. Upbit Spot Account (KRW spot long, unlevered 1x, Upbit spot taker fee).
    2. Hedge Perp Account (Lighter 0bp or Binance Futures short perp, venue-specific
       funding accrual, margin-ratio liquidation safeguard).
- Preserves the paper/backtest entry-signal invariant: every candidate's entry
  conditions are evaluated on every scan WITHOUT consulting open positions or
  account capacity and exposed as a distinct ``entry_signals`` stream.
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .upbit_lighter_market import HOUR, LEGACY, SOURCE

KST = timezone(timedelta(hours=9))
EIGHT_HOURS_MS = 8 * 3600 * 1000
DEFAULT_CARRY_STATE_PATH = Path(__file__).resolve().parent / "upbit_inventory_carry_state.json"

PASS = "PASS"
WAITING = "WAITING"
OFF = "OFF"
BLOCKED = "BLOCKED"
UNAVAILABLE = "UNAVAILABLE"


def _finite(val: Any, default: Optional[float] = None) -> Optional[float]:
    try:
        out = float(val)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def _clamp(val: Any, lo: float, hi: float, fallback: float) -> float:
    parsed = _finite(val)
    if parsed is None:
        return fallback
    return max(lo, min(hi, parsed))


def _format_kst(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000.0, tz=KST).strftime("%Y-%m-%d %H:%M:%S KST")


def _funding_bucket(ts_ms: int) -> int:
    """UTC 8-hour funding settlement bucket (00:00, 08:00, 16:00 UTC = 09:00, 17:00, 01:00 KST)."""
    return int(ts_ms) // EIGHT_HOURS_MS


def _ms_to_next_funding(ts_ms: int, explicit_next_ms: Optional[int] = None) -> int:
    if explicit_next_ms is not None and explicit_next_ms > ts_ms:
        return int(explicit_next_ms - ts_ms)
    next_bucket_ms = (_funding_bucket(ts_ms) + 1) * EIGHT_HOURS_MS
    return max(0, int(next_bucket_ms - ts_ms))


@dataclass
class InventoryCarryConfig:
    """User-configurable dual-account Inventory Carry paper rules."""

    paper_enabled: bool = True
    upbit_capital_usd: float = 500.0
    hedge_capital_usd: float = 500.0
    max_positions: int = 4
    hedge_leverage: float = 1.0
    use_min_funding_8h: bool = True
    # Strict carry rule: only enter when the short hedge is not paying funding.
    min_funding_8h_pct: float = 0.0
    use_max_entry_premium: bool = True
    # Do not spend the harvest edge on an already-positive Upbit premium.
    max_entry_premium_pct: float = 0.0
    use_take_profit: bool = True
    take_profit_spread_pct: float = 0.80
    use_funding_bleed_exit: bool = True
    funding_bleed_exit_8h_pct: float = -0.15
    funding_exit_lead_min: int = 45
    funding_exit_immediate_pct: float = -0.5
    prefer_lighter_0bp: bool = True
    require_empirical_history: bool = False
    upbit_spot_fee_bps: float = 5.0
    binance_fut_fee_bps: float = 5.0
    reentry_cooldown_sec: int = 120
    # Execution safeguard (non-optional safety floor)
    margin_safety_floor_pct: float = 35.0

    @classmethod
    def from_dict(cls, raw: Optional[Mapping[str, Any]]) -> "InventoryCarryConfig":
        src = raw if isinstance(raw, Mapping) else {}
        base = cls()
        return cls(
            paper_enabled=bool(src.get("paper_enabled", base.paper_enabled)),
            upbit_capital_usd=round(_clamp(src.get("upbit_capital_usd"), 50.0, 50000.0, base.upbit_capital_usd), 2),
            hedge_capital_usd=round(_clamp(src.get("hedge_capital_usd"), 50.0, 50000.0, base.hedge_capital_usd), 2),
            max_positions=int(round(_clamp(src.get("max_positions"), 1, 10, base.max_positions))),
            hedge_leverage=round(_clamp(src.get("hedge_leverage"), 1.0, 2.0, base.hedge_leverage), 2),
            use_min_funding_8h=bool(src.get("use_min_funding_8h", base.use_min_funding_8h)),
            min_funding_8h_pct=round(_clamp(src.get("min_funding_8h_pct"), -2.0, 1.0, base.min_funding_8h_pct), 4),
            use_max_entry_premium=bool(src.get("use_max_entry_premium", base.use_max_entry_premium)),
            max_entry_premium_pct=round(_clamp(src.get("max_entry_premium_pct"), -5.0, 2.0, base.max_entry_premium_pct), 3),
            use_take_profit=bool(src.get("use_take_profit", base.use_take_profit)),
            take_profit_spread_pct=round(_clamp(src.get("take_profit_spread_pct"), 0.25, 25.0, base.take_profit_spread_pct), 3),
            use_funding_bleed_exit=bool(src.get("use_funding_bleed_exit", base.use_funding_bleed_exit)),
            funding_bleed_exit_8h_pct=round(_clamp(src.get("funding_bleed_exit_8h_pct"), -5.0, 0.0, base.funding_bleed_exit_8h_pct), 4),
            funding_exit_lead_min=int(_clamp(src.get("funding_exit_lead_min"), 0, 480, base.funding_exit_lead_min)),
            funding_exit_immediate_pct=round(_clamp(src.get("funding_exit_immediate_pct"), -5, 0, base.funding_exit_immediate_pct), 4),
            prefer_lighter_0bp=bool(src.get("prefer_lighter_0bp", base.prefer_lighter_0bp)),
            require_empirical_history=bool(src.get("require_empirical_history", base.require_empirical_history)),
            upbit_spot_fee_bps=round(_clamp(src.get("upbit_spot_fee_bps"), 0.0, 25.0, base.upbit_spot_fee_bps), 2),
            binance_fut_fee_bps=round(_clamp(src.get("binance_fut_fee_bps"), 0.0, 25.0, base.binance_fut_fee_bps), 2),
            reentry_cooldown_sec=int(round(_clamp(src.get("reentry_cooldown_sec"), 0, 3600, base.reentry_cooldown_sec))),
            margin_safety_floor_pct=base.margin_safety_floor_pct,
        )


def _extract_two_way_quotes(row: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Extract executable Upbit ask/bid (USD) and Perp bid/ask (USD) for a scanned market row."""
    venue = str(row.get("hedge_venue") or "NONE")
    if venue not in ("LIGHTER_0BP", "BINANCE_FUT"):
        return None

    usdt_mid = _finite(row.get("usdt_mid_krw"))
    up_sell_krw = _finite(row.get("upbit_vwap_krw"))
    up_buy_krw = _finite(row.get("upbit_buy_vwap_krw"))
    if not usdt_mid or usdt_mid <= 0 or not up_sell_krw or up_sell_krw <= 0 or not up_buy_krw or up_buy_krw <= 0:
        return None

    native = venue == "LIGHTER_0BP"
    if native:
        book = row.get("lighter") or {}
        perp_bid = _finite(book.get("bid_usd"))
        perp_ask = _finite(book.get("ask_usd"))
        fr = _finite(book.get("funding_1h_pct"))
        if (fr is None or not book.get("book_ms") or not book.get("funding_ms")
                or book.get("market_id") is None or not (_finite(book.get("usdc_usdt")) or 0) > 0):
            return None
        rate = round(8 * fr, 8)
        next_ms = (book["funding_ms"] // HOUR + 1) * HOUR
        perp_source = SOURCE
    else:
        perp_bid = _finite(row.get("bn_fut_bid_usd"))
        perp_ask = _finite(row.get("bn_fut_ask_usd"))
        rate = _finite(row.get("bn_funding_8h_pct"))
        next_ms = _finite(row.get("bn_next_funding_ms"))
        perp_source = "BINANCE_FUT_BOOK"
    if not perp_bid or perp_bid <= 0 or not perp_ask or perp_ask < perp_bid:
        return None

    up_buy_usd = up_buy_krw / usdt_mid
    up_sell_usd = up_sell_krw / usdt_mid
    entry_premium_pct = (up_buy_usd / perp_bid - 1.0) * 100.0
    exit_premium_pct = (up_sell_usd / perp_ask - 1.0) * 100.0

    return {
        "hedge_venue": venue,
        "perp_source": perp_source,
        "quote_times": row.get("quote_times"),
        "usdt_mid_krw": usdt_mid,
        "up_buy_krw": up_buy_krw,
        "up_sell_krw": up_sell_krw,
        "up_buy_usd": up_buy_usd,
        "up_sell_usd": up_sell_usd,
        "perp_bid_usd": perp_bid,
        "perp_ask_usd": perp_ask,
        "entry_premium_pct": entry_premium_pct,
        "exit_premium_pct": exit_premium_pct,
        "funding_8h_pct": rate,
        "funding_source": "LIGHTER" if native else "BINANCE_FUT",
        "funding_1h_pct": fr if native else None,
        "book_ms": book["book_ms"] if native else None,
        "funding_ms": book["funding_ms"] if native else None,
        "usdc_usdt": book["usdc_usdt"] if native else None,
        "market_id": book["market_id"] if native else None,
        "bn_fut_basis_pct": None if native else _finite(row.get("bn_fut_basis_pct")),
        "next_funding_ms": int(next_ms) if next_ms else None,
        "upbit_l15_depth_usd": _finite(row.get("upbit_l15_depth_usd"), 0.0) or 0.0,
        "used_orderbook": bool(row.get("used_orderbook")),
    }


def evaluate_carry_candidates(
    rows: Sequence[Mapping[str, Any]],
    insights: Optional[Mapping[str, Any]],
    config: InventoryCarryConfig,
) -> List[Dict[str, Any]]:
    """Position-independently evaluate and rank all Inventory Carry candidates.

    Never consults open positions, slot count, or paper account balances.
    """
    profile_map: Dict[str, Mapping[str, Any]] = {}
    if isinstance(insights, Mapping):
        for prof in insights.get("symbol_profiles") or ():
            if isinstance(prof, Mapping) and prof.get("symbol"):
                profile_map[str(prof["symbol"]).upper()] = prof

    target_slot_usd = min(
        config.upbit_capital_usd,
        config.hedge_capital_usd * config.hedge_leverage,
    ) / max(1, config.max_positions)
    min_depth_usd = max(500.0, target_slot_usd * 3.0)

    candidates: List[Dict[str, Any]] = []
    for row in rows:
        sym = str(row.get("symbol") or "").upper()
        if not sym:
            continue
        quotes = _extract_two_way_quotes(row)
        if quotes is None:
            continue

        sg = row.get("safeguards") if isinstance(row.get("safeguards"), Mapping) else {}
        bn_trading_ok = (sg.get("binance_trading") or {}).get("status") == PASS
        id_ok = (sg.get("identity_match") or {}).get("status") == PASS
        no_warn_ok = (sg.get("upbit_no_warning") or {}).get("status") == PASS
        book_depth_ok = quotes["used_orderbook"] and quotes["upbit_l15_depth_usd"] >= min_depth_usd

        safeguards = {
            "binance_trading": PASS if bn_trading_ok else BLOCKED,
            "identity_match": PASS if id_ok else BLOCKED,
            "upbit_no_warning": PASS if no_warn_ok else BLOCKED,
            "upbit_book_depth": PASS if book_depth_ok else (BLOCKED if quotes["used_orderbook"] else UNAVAILABLE),
            "perp_quote": PASS,
        }
        hard_ok = all(st == PASS for st in safeguards.values())

        fr_8h = quotes["funding_8h_pct"]
        entry_prem = quotes["entry_premium_pct"]
        exit_prem = quotes["exit_premium_pct"]
        venue = quotes["hedge_venue"]
        perp_fee_bps = 0.0 if venue == "LIGHTER_0BP" else config.binance_fut_fee_bps
        rt_fee_pct = (2.0 * config.upbit_spot_fee_bps + 2.0 * perp_fee_bps) / 100.0

        prof = profile_map.get(sym) or {}
        hist_spikes = int(prof.get("count") or 0)
        hist_max_pk = _finite(prof.get("peak_net_pct"), 0.0) or 0.0
        hist_avg_pk = _finite(prof.get("avg_peak_net_pct"), 0.0) or 0.0

        # Strategy conditions (independently toggleable)
        if not config.use_min_funding_8h:
            cond_fr = OFF
        elif fr_8h is None:
            cond_fr = UNAVAILABLE
        else:
            cond_fr = PASS if fr_8h >= config.min_funding_8h_pct else WAITING

        if not config.use_max_entry_premium:
            cond_entry = OFF
        else:
            cond_entry = PASS if entry_prem <= config.max_entry_premium_pct else WAITING

        if not config.require_empirical_history:
            cond_hist = OFF
        else:
            cond_hist = PASS if hist_spikes >= 1 else WAITING

        conditions = {
            "min_funding_8h": {
                "status": cond_fr,
                "value": None if fr_8h is None else round(fr_8h, 4),
                "threshold": config.min_funding_8h_pct,
            },
            "max_entry_premium": {
                "status": cond_entry,
                "value": round(entry_prem, 3),
                "threshold": config.max_entry_premium_pct,
            },
            "empirical_history": {
                "status": cond_hist,
                "value": hist_spikes,
                "threshold": 1,
            },
        }
        conds_pass = all(c["status"] in (PASS, OFF) for c in conditions.values())
        entry_signal = hard_ok and conds_pass

        # Transparent deterministic candidate score (prioritizes repeatable positive-FR + 0bp hedge + cheap entry)
        score = 0.0
        score += min(45.0, hist_spikes * 6.0)
        score += min(25.0, hist_max_pk * 3.5)
        if config.prefer_lighter_0bp and venue == "LIGHTER_0BP":
            score += 22.0
        if fr_8h is not None:
            score += max(-30.0, min(18.0, fr_8h * 400.0))
        score += max(-15.0, min(15.0, -entry_prem * 12.0))
        if not hard_ok:
            score -= 50.0

        candidates.append({
            "symbol": sym,
            "market": f"KRW-{sym}",
            "hedge_venue": venue,
            "perp_source": quotes["perp_source"],
            "quote_times": quotes["quote_times"],
            "funding_source": quotes["funding_source"],
            "funding_1h_pct": quotes["funding_1h_pct"],
            "book_ms": quotes["book_ms"],
            "funding_ms": quotes["funding_ms"],
            "rt_fee_pct": round(rt_fee_pct, 3),
            "funding_8h_pct": None if fr_8h is None else round(fr_8h, 4),
            "daily_funding_carry_pct": None if fr_8h is None else round(fr_8h * 3.0, 3),
            "bn_fut_basis_pct": quotes["bn_fut_basis_pct"],
            "entry_premium_pct": round(entry_prem, 3),
            "exit_premium_pct": round(exit_prem, 3),
            "up_buy_krw": round(quotes["up_buy_krw"], 6),
            "up_sell_krw": round(quotes["up_sell_krw"], 6),
            "up_buy_usd": round(quotes["up_buy_usd"], 6),
            "up_sell_usd": round(quotes["up_sell_usd"], 6),
            "perp_bid_usd": round(quotes["perp_bid_usd"], 6),
            "perp_ask_usd": round(quotes["perp_ask_usd"], 6),
            "usdt_mid_krw": round(quotes["usdt_mid_krw"], 2),
            "next_funding_ms": quotes["next_funding_ms"],
            "upbit_l15_depth_usd": round(quotes["upbit_l15_depth_usd"], 1),
            "vol_24h_krw_b": _finite(row.get("vol_24h_krw_b"), 0.0) or 0.0,
            "hist_spikes": hist_spikes,
            "hist_max_peak_pct": round(hist_max_pk, 2),
            "hist_avg_peak_pct": round(hist_avg_pk, 2),
            "safeguards": safeguards,
            "all_safeguards_pass": hard_ok,
            "conditions": conditions,
            "entry_signal": entry_signal,
            "signal_ticket_usd": row.get("signal_ticket_usd", target_slot_usd),
            "rank_score": round(score, 2),
            # The paired trial must preserve full precision for fractional-dollar assets.
            **(quotes if "signal_ticket_usd" in row or quotes["perp_source"] == SOURCE else {}),
        })

    candidates.sort(
        key=lambda c: (
            0 if c["entry_signal"] else 1,
            0 if c["all_safeguards_pass"] else 1,
            -c["rank_score"],
            c["symbol"],
        )
    )
    return candidates


class InventoryCarryTracker:
    """Persistent dual-account forward paper tracker for Long Upbit Spot + Short Perp."""

    def __init__(self, storage_path: Optional[Path] = DEFAULT_CARRY_STATE_PATH) -> None:
        self.storage_path = storage_path
        self._lock = threading.RLock()
        self.config = InventoryCarryConfig()
        self.started_at_ms: int = int(time.time() * 1000)
        self.last_eval_ms: int = 0
        self.eval_count: int = 0

        # Account A — Upbit KRW Spot Account
        self.upbit_cash_usd: float = self.config.upbit_capital_usd
        self.upbit_realized_pnl_usd: float = 0.0
        self.upbit_fees_usd: float = 0.0

        # Account B — Perp Hedge Account (Lighter 0bp / Binance Futures)
        self.hedge_cash_usd: float = self.config.hedge_capital_usd
        self.hedge_realized_pnl_usd: float = 0.0
        self.hedge_funding_usd: float = 0.0
        self.hedge_fees_usd: float = 0.0

        # Positions, trade ledger, position-independent entry signal stream, equity curve
        self.open_positions: Dict[str, Dict[str, Any]] = {}
        self.closed_trades: List[Dict[str, Any]] = []
        self.entry_signals: List[Dict[str, Any]] = []
        self.equity_curve: List[Dict[str, Any]] = []
        self._cooldown_until_ms: Dict[str, int] = {}
        self._signal_dedup: Dict[str, int] = {}
        self._last_candidates: List[Dict[str, Any]] = []
        self.quote_sync = None
        self.last_marks: Dict[str, Mapping[str, Any]] = {}
        self._last_curve_ms: int = 0
        self._load()

    def _reset_accounts_locked(self, now_ms: int) -> None:
        self.started_at_ms = now_ms
        self.upbit_cash_usd = float(self.config.upbit_capital_usd)
        self.upbit_realized_pnl_usd = 0.0
        self.upbit_fees_usd = 0.0
        self.hedge_cash_usd = float(self.config.hedge_capital_usd)
        self.hedge_realized_pnl_usd = 0.0
        self.hedge_funding_usd = 0.0
        self.hedge_fees_usd = 0.0
        self.open_positions = {}
        self.closed_trades = []
        self.entry_signals = []
        self.equity_curve = [{
            "ts_ms": now_ms,
            "kst": _format_kst(now_ms),
            "upbit_equity_usd": round(self.upbit_cash_usd, 2),
            "hedge_equity_usd": round(self.hedge_cash_usd, 2),
            "total_equity_usd": round(self.upbit_cash_usd + self.hedge_cash_usd, 2),
            "open_count": 0,
        }]
        self._cooldown_until_ms = {}
        self._signal_dedup = {}
        self._last_curve_ms = now_ms

    def _load(self) -> None:
        if not self.storage_path or not self.storage_path.exists():
            self._reset_accounts_locked(int(time.time() * 1000))
            return
        try:
            raw = json.loads(self.storage_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("Invalid carry state")
            self.restore_state(raw)
        except Exception:
            self._reset_accounts_locked(int(time.time() * 1000))

    def restore_state(self, raw: Mapping[str, Any]) -> None:
        """Restore a standalone ledger or one arm of an atomic paired checkpoint."""
        with self._lock:
            self.config = InventoryCarryConfig.from_dict(raw.get("config"))
            self.started_at_ms = int(raw.get("started_at_ms") or int(time.time() * 1000))
            self.last_eval_ms = int(raw.get("last_eval_ms") or 0)
            self.eval_count = int(raw.get("eval_count") or 0)
            self.upbit_cash_usd = float(raw.get("upbit_cash_usd", self.config.upbit_capital_usd))
            self.upbit_realized_pnl_usd = float(raw.get("upbit_realized_pnl_usd", 0.0))
            self.upbit_fees_usd = float(raw.get("upbit_fees_usd", 0.0))
            self.hedge_cash_usd = float(raw.get("hedge_cash_usd", self.config.hedge_capital_usd))
            self.hedge_realized_pnl_usd = float(raw.get("hedge_realized_pnl_usd", 0.0))
            self.hedge_funding_usd = float(raw.get("hedge_funding_usd", 0.0))
            self.hedge_fees_usd = float(raw.get("hedge_fees_usd", 0.0))
            self.open_positions = dict(raw.get("open_positions") or {})
            self.closed_trades = list(raw.get("closed_trades") or [])[-200:]
            self.entry_signals = list(raw.get("entry_signals") or [])[-80:]
            self.equity_curve = list(raw.get("equity_curve") or [])[-288:]
            self._cooldown_until_ms = {
                str(k): int(v) for k, v in (raw.get("cooldown_until_ms") or {}).items()
            }
            self._last_curve_ms = int(self.equity_curve[-1]["ts_ms"]) if self.equity_curve else 0
            self._signal_dedup = {
                sig["symbol"]: int(sig["ts_ms"]) // 900_000 for sig in self.entry_signals
                if sig.get("symbol") and sig.get("ts_ms")
            }

    def _persist_locked(self) -> None:
        if not self.storage_path:
            return
        payload = self.export_state()
        try:
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.storage_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.storage_path)
        except Exception:
            pass

    def export_state(self) -> Dict[str, Any]:
        """Call with exclusive access to this ledger."""
        return {
            "config": asdict(self.config),
            "started_at_ms": self.started_at_ms,
            "last_eval_ms": self.last_eval_ms,
            "eval_count": self.eval_count,
            "upbit_cash_usd": round(self.upbit_cash_usd, 6),
            "upbit_realized_pnl_usd": round(self.upbit_realized_pnl_usd, 6),
            "upbit_fees_usd": round(self.upbit_fees_usd, 6),
            "hedge_cash_usd": round(self.hedge_cash_usd, 6),
            "hedge_realized_pnl_usd": round(self.hedge_realized_pnl_usd, 6),
            "hedge_funding_usd": round(self.hedge_funding_usd, 6),
            "hedge_fees_usd": round(self.hedge_fees_usd, 6),
            "open_positions": self.open_positions,
            "closed_trades": self.closed_trades[-200:],
            "entry_signals": self.entry_signals[-80:],
            "equity_curve": self.equity_curve[-288:],
            "cooldown_until_ms": self._cooldown_until_ms,
        }

    def configure(self, updates: Mapping[str, Any], *, reset_accounts: bool = False, now_ms: Optional[int] = None) -> Dict[str, Any]:
        ts_now = int(now_ms if now_ms is not None else time.time() * 1000)
        with self._lock:
            merged = asdict(self.config)
            for key, val in updates.items():
                if key in merged:
                    merged[key] = val
            old_upbit = self.config.upbit_capital_usd
            old_hedge = self.config.hedge_capital_usd
            self.config = InventoryCarryConfig.from_dict(merged)
            # If no positions/trades exist yet and user changed starting capital, sync free cash automatically
            if reset_accounts or (
                not self.open_positions
                and not self.closed_trades
                and (self.config.upbit_capital_usd != old_upbit or self.config.hedge_capital_usd != old_hedge)
            ):
                self._reset_accounts_locked(ts_now)
            self._persist_locked()
            return self._snapshot_locked(ts_now)

    def reset(self, *, upbit_capital_usd: Optional[float] = None, hedge_capital_usd: Optional[float] = None, now_ms: Optional[int] = None) -> Dict[str, Any]:
        ts_now = int(now_ms if now_ms is not None else time.time() * 1000)
        with self._lock:
            merged = asdict(self.config)
            if upbit_capital_usd is not None:
                merged["upbit_capital_usd"] = upbit_capital_usd
            if hedge_capital_usd is not None:
                merged["hedge_capital_usd"] = hedge_capital_usd
            self.config = InventoryCarryConfig.from_dict(merged)
            self._reset_accounts_locked(ts_now)
            self._persist_locked()
            return self._snapshot_locked(ts_now)

    def _compute_position_mtm(self, pos: Mapping[str, Any], cand: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
        qty = float(pos["qty"])
        up_entry_usd = float(pos["entry_upbit_usd"])
        perp_entry_usd = float(pos["entry_perp_bid_usd"])
        entry_notional = float(pos["notional_usd"])
        margin_locked = float(pos["margin_locked_usd"])
        perp_fee_bps = float(pos["perp_fee_bps"])
        upbit_fee_bps = float(pos["upbit_fee_bps"])
        funding_usd = float(pos.get("funding_usd") or 0.0)
        entry_fees_usd = float(pos["entry_fees_usd"])

        cur_up_sell = float(cand["up_sell_usd"]) if cand else float(pos.get("last_upbit_sell_usd") or up_entry_usd)
        cur_perp_ask = float(cand["perp_ask_usd"]) if cand else float(pos.get("last_perp_ask_usd") or perp_entry_usd)
        cur_usdt_mid = float(cand["usdt_mid_krw"]) if cand else float(pos.get("last_usdt_mid_krw") or pos["entry_usdt_mid_krw"])
        cur_fr = cand.get("funding_8h_pct") if cand else pos.get("last_funding_8h_pct")

        spot_val = qty * cur_up_sell
        spot_upnl = spot_val - entry_notional
        if pos.get("perp_source") == SOURCE:
            # The contract settles its price difference in USDC. Convert the
            # difference once, so a changing USDC/USDT basis cannot invent P&L.
            fx = cand["usdc_usdt"] if cand else pos["last_usdc_usdt"]
            hedge_upnl = (pos.get("legacy_hedge_usd", 0.0)
                          + qty * (pos["entry_perp_usdc"] * fx - cur_perp_ask))
        else:
            hedge_upnl = qty * (perp_entry_usd - cur_perp_ask)
        cover_notional = qty * cur_perp_ask
        est_exit_fees = spot_val * (upbit_fee_bps / 10_000.0) + cover_notional * (perp_fee_bps / 10_000.0)
        est_net_pnl_usd = spot_upnl + hedge_upnl + funding_usd - entry_fees_usd - est_exit_fees
        est_net_pnl_pct = (est_net_pnl_usd / entry_notional * 100.0) if entry_notional > 0 else 0.0
        slot_hedge_equity = margin_locked + hedge_upnl + funding_usd
        margin_ratio_pct = (slot_hedge_equity / cover_notional * 100.0) if cover_notional > 0 else 100.0
        exit_prem_pct = (cur_up_sell / cur_perp_ask - 1.0) * 100.0 if cur_perp_ask > 0 else 0.0
        fx_drift_pct = (cur_usdt_mid / float(pos["entry_usdt_mid_krw"]) - 1.0) * 100.0 if pos.get("entry_usdt_mid_krw") else 0.0

        return {
            "cur_upbit_sell_usd": cur_up_sell,
            "cur_perp_ask_usd": cur_perp_ask,
            "cur_usdt_mid_krw": cur_usdt_mid,
            "cur_funding_8h_pct": cur_fr,
            "spot_value_usd": spot_val,
            "spot_upnl_usd": spot_upnl,
            "hedge_upnl_usd": hedge_upnl,
            "cover_notional_usd": cover_notional,
            "est_exit_fees_usd": est_exit_fees,
            "est_net_pnl_usd": est_net_pnl_usd,
            "est_net_pnl_pct": est_net_pnl_pct,
            "slot_hedge_equity_usd": slot_hedge_equity,
            "margin_ratio_pct": margin_ratio_pct,
            "exit_premium_pct": exit_prem_pct,
            "fx_drift_pct": fx_drift_pct,
        }

    def _close_position_locked(self, sym: str, mtm: Mapping[str, Any], reason: str, now_ms: int) -> None:
        pos = self.open_positions.pop(sym)
        qty = float(pos["qty"])
        entry_notional = float(pos["notional_usd"])
        margin_locked = float(pos["margin_locked_usd"])
        upbit_fee_bps = float(pos["upbit_fee_bps"])
        perp_fee_bps = float(pos["perp_fee_bps"])
        funding_usd = float(pos.get("funding_usd") or 0.0)
        upbit_entry_fee = float(pos["upbit_entry_fee_usd"])
        hedge_entry_fee = float(pos["hedge_entry_fee_usd"])

        spot_val = float(mtm["spot_value_usd"])
        spot_upnl = float(mtm["spot_upnl_usd"])
        hedge_upnl = float(mtm["hedge_upnl_usd"])
        cover_notional = float(mtm["cover_notional_usd"])

        upbit_exit_fee = spot_val * (upbit_fee_bps / 10_000.0)
        hedge_exit_fee = cover_notional * (perp_fee_bps / 10_000.0)

        self.upbit_cash_usd += (spot_val - upbit_exit_fee)
        self.upbit_fees_usd += upbit_exit_fee
        upbit_net = spot_upnl - upbit_entry_fee - upbit_exit_fee
        self.upbit_realized_pnl_usd += upbit_net

        self.hedge_cash_usd += (margin_locked + hedge_upnl + funding_usd - hedge_exit_fee)
        self.hedge_fees_usd += hedge_exit_fee
        hedge_net = hedge_upnl + funding_usd - hedge_entry_fee - hedge_exit_fee
        self.hedge_realized_pnl_usd += hedge_net

        total_net = upbit_net + hedge_net
        total_fees = upbit_entry_fee + upbit_exit_fee + hedge_entry_fee + hedge_exit_fee
        hold_sec = max(1, int((now_ms - int(pos["entry_ms"])) / 1000))

        self.closed_trades.append({
            "id": f"{sym}:{pos['entry_ms']}",
            "symbol": sym,
            "hedge_venue": pos["hedge_venue"],
            "perp_source": pos.get("perp_source"),
            "migrated_ms": pos.get("migrated_ms"),
            "legacy_hedge_usd": pos.get("legacy_hedge_usd"),
            "legacy_funding_usd": pos.get("legacy_funding_usd"),
            "entry_quotes": pos.get("entry_quotes"),
            "exit_quotes": self.last_marks[sym].get("quote_times"),
            "entry_ms": int(pos["entry_ms"]),
            "entry_kst": pos["entry_kst"],
            "exit_ms": now_ms,
            "exit_kst": _format_kst(now_ms),
            "hold_sec": hold_sec,
            "notional_usd": round(entry_notional, 2),
            "qty": round(qty, 6),
            "entry_premium_pct": round(float(pos["entry_premium_pct"]), 3),
            "exit_premium_pct": round(float(mtm["exit_premium_pct"]), 3),
            "spot_pnl_usd": round(spot_upnl, 4),
            "hedge_pnl_usd": round(hedge_upnl, 4),
            "funding_usd": round(funding_usd, 4),
            "funding_events": int(pos.get("funding_events") or 0),
            "fees_usd": round(total_fees, 4),
            "net_pnl_usd": round(total_net, 4),
            "net_pnl_pct": round((total_net / entry_notional * 100.0) if entry_notional > 0 else 0.0, 3),
            "upbit_net_usd": round(upbit_net, 4),
            "hedge_net_usd": round(hedge_net, 4),
            "fx_drift_pct": round(float(mtm["fx_drift_pct"]), 3),
            "exit_reason": reason,
        })
        if len(self.closed_trades) > 200:
            self.closed_trades = self.closed_trades[-200:]
        self._cooldown_until_ms[sym] = now_ms + int(self.config.reentry_cooldown_sec) * 1000

    def exit_conditions(self, pos, cand, mtm, now_ms, funding_budget_pct=None):
        """Expose the very same exit verdicts to the trial dashboard and paper ledger."""
        cfg = self.config
        fr = cand.get("funding_8h_pct")
        ms_left = (HOUR - now_ms % HOUR if cand.get("perp_source") == SOURCE
                   else _ms_to_next_funding(now_ms, cand.get("next_funding_ms")))
        paid_pct = -100 * float(pos["funding_usd"]) / float(pos["notional_usd"])
        return {
            "TAKE_PROFIT": OFF if not cfg.use_take_profit else (
                PASS if mtm["est_net_pnl_pct"] >= cfg.take_profit_spread_pct else WAITING
            ),
            "FUNDING_BLEED_GUARD": OFF if not cfg.use_funding_bleed_exit else (
                UNAVAILABLE if fr is None else
                PASS if fr <= cfg.funding_bleed_exit_8h_pct and (ms_left <= cfg.funding_exit_lead_min * 60_000 or fr <= cfg.funding_exit_immediate_pct)
                else WAITING
            ),
            "FUNDING_BUDGET": OFF if funding_budget_pct is None else (
                PASS if paid_pct >= funding_budget_pct else WAITING
            ),
        }

    def update(
        self,
        rows: Sequence[Mapping[str, Any]],
        insights: Optional[Mapping[str, Any]],
        now_ms: int,
        *, depth=None,
    ) -> None:
        """Retain standalone $1,000 Upbit reference quotes and size the Lighter hedge."""
        candidates = evaluate_carry_candidates(rows, insights, self.config)
        self.process_candidates(candidates, now_ms, standalone_depth=depth)

    def lighter_due(self):
        with self._lock:
            return {s: pos["next_lighter_ms"] for s, pos in self.open_positions.items()
                    if pos.get("perp_source") == SOURCE}

    @staticmethod
    def _start_lighter(pos, quote, bid, now):
        pos.update(perp_source=SOURCE, market_id=quote["market_id"],
                   entry_perp_bid_usd=bid, entry_perp_usdc=bid / quote["usdc_usdt"],
                   last_usdc_usdt=quote["usdc_usdt"], book_ms=quote["book_ms"],
                   funding_ms=quote["funding_ms"], next_lighter_ms=(now // HOUR + 1) * HOUR)

    def _mark_lighter(self, pos, quote, depth, now):
        """Return (settlements complete, checkpoint changed). Never skip a missing hour."""
        sym, qty = pos["symbol"], pos["qty"]
        if pos["perp_source"] in LEGACY:
            prices = depth.lighter_prices(sym, qty)
            if not prices or not pos.get("last_perp_ask_usd"):
                return False, False
            # Freeze the proxy leg at its last saved cover, then sell the
            # same coins at executable Lighter bids. Retain spot basis and margin.
            pos.update(migrated_ms=now, legacy_source=pos["perp_source"],
                       legacy_entry_bid_usd=pos["entry_perp_bid_usd"],
                       legacy_cover_usd=pos["last_perp_ask_usd"],
                       legacy_hedge_usd=qty*(pos["entry_perp_bid_usd"]-pos["last_perp_ask_usd"]),
                       legacy_funding_usd=pos["funding_usd"])
            self._start_lighter(pos, quote, prices["bid_usd"], now)
            return True, True
        if pos["market_id"] != quote["market_id"]:
            return False, False
        changed = False
        while pos["next_lighter_ms"] <= now:
            hour = pos["next_lighter_ms"]
            amount = depth.payments.get(sym, {}).get(hour)
            if amount is None:
                return False, changed
            delta = qty * amount * quote["usdc_usdt"]
            pos["funding_usd"] += delta
            pos["funding_events"] += 1
            pos["last_settlement_ms"] = hour
            pos["next_lighter_ms"] += HOUR
            self.hedge_funding_usd += delta
            changed = True
        return True, changed

    def _plan_entry(self, cand, now_ms, depth, target, minimum, spot_cash, hedge_cash, standalone_depth=None):
        """Price both legs before changing either wallet, including a possible replacement."""
        cur_bucket = _funding_bucket(now_ms)
        sym = cand["symbol"]
        venue = cand["hedge_venue"]
        perp_fee_bps = 0.0 if venue == "LIGHTER_0BP" else self.config.binance_fut_fee_bps
        up_fee_rate = self.config.upbit_spot_fee_bps / 10_000.0
        perp_fee_rate = perp_fee_bps / 10_000.0
        lev = self.config.hedge_leverage

        avail_upbit = spot_cash / (1.0 + up_fee_rate)
        if depth is not None:
            budget = min(target, avail_upbit)
            if budget < minimum:
                return None
            limit = hedge_cash / (1 / lev + perp_fee_rate)
            fill = depth.fill_quote(cand, budget, limit)
            if not fill or fill["fill_usd"] < minimum:
                return None
            # A deeper hedge bid may invalidate an otherwise valid signal.
            if self.config.use_max_entry_premium and fill["entry_premium_pct"] > self.config.max_entry_premium_pct + 1e-10:
                return None
            if cand.get("max_funded_premium_pct") is not None and fill["entry_premium_pct"] > cand["max_funded_premium_pct"]:
                return None
            cand = fill
            slot_notional = fill["fill_usd"]
            qty = fill["fill_qty"]
        else:
            ratio = float(cand["perp_bid_usd"]) / float(cand["up_buy_usd"])
            avail_hedge = hedge_cash / (ratio * (1 / lev + perp_fee_rate))
            slot_notional = min(target, avail_upbit, avail_hedge)
            if slot_notional < minimum:
                return None
            qty = slot_notional / float(cand["up_buy_usd"])
            if venue == "LIGHTER_0BP":
                prices = standalone_depth.lighter_prices(sym, qty) if standalone_depth else None
                if not prices:
                    return None
                premium = (cand["up_buy_usd"] / prices["bid_usd"] - 1) * 100
                if self.config.use_max_entry_premium and premium > self.config.max_entry_premium_pct:
                    return None
                cand = dict(cand, perp_bid_usd=prices["bid_usd"], perp_ask_usd=prices["ask_usd"],
                            entry_premium_pct=premium)
        short_entry_notional = qty * float(cand["perp_bid_usd"])
        margin_locked = short_entry_notional / lev
        upbit_entry_fee = slot_notional * up_fee_rate
        hedge_entry_fee = short_entry_notional * perp_fee_rate

        if cand.get("discount_ceiling") is not None and cand["entry_premium_pct"] > cand["discount_ceiling"] + 1e-10:
            return None
        position = {
            "symbol": sym,
            "hedge_venue": venue,
            "perp_source": cand["perp_source"],
            "entry_ms": now_ms,
            "entry_quotes": cand.get("quote_times"),
            "entry_kst": _format_kst(now_ms),
            "notional_usd": round(slot_notional, 6),
            "qty": qty,
            "margin_locked_usd": round(margin_locked, 6),
            "hedge_leverage": lev,
            "entry_upbit_krw": float(cand["up_buy_krw"]),
            "entry_upbit_usd": float(cand["up_buy_usd"]),
            "entry_perp_bid_usd": float(cand["perp_bid_usd"]),
            "entry_usdt_mid_krw": float(cand["usdt_mid_krw"]),
            "entry_premium_pct": float(cand["entry_premium_pct"]),
            "entry_funding_8h_pct": cand["funding_8h_pct"],
            "upbit_fee_bps": self.config.upbit_spot_fee_bps,
            "perp_fee_bps": perp_fee_bps,
            "upbit_entry_fee_usd": upbit_entry_fee,
            "hedge_entry_fee_usd": hedge_entry_fee,
            "entry_fees_usd": upbit_entry_fee + hedge_entry_fee,
            "funding_usd": 0.0,
            "funding_events": 0,
            "last_funding_bucket": cur_bucket,
            "last_upbit_sell_usd": float(cand["up_sell_usd"]),
            "last_perp_ask_usd": float(cand["perp_ask_usd"]),
            "last_usdt_mid_krw": float(cand["usdt_mid_krw"]),
            "last_funding_8h_pct": cand["funding_8h_pct"],
            "last_seen_ms": now_ms,
        }
        if cand["perp_source"] == SOURCE:
            self._start_lighter(position, cand, cand["perp_bid_usd"], now_ms)
        # Wallet debits retain full precision even though the saved position rounds notionals.
        return cand, position, slot_notional, margin_locked

    def _open_planned(self, plan):
        cand, pos, slot_notional, margin_locked = plan
        sym = pos["symbol"]
        upbit_entry_fee = pos["upbit_entry_fee_usd"]
        hedge_entry_fee = pos["hedge_entry_fee_usd"]
        self.upbit_cash_usd -= (slot_notional + upbit_entry_fee)
        self.upbit_fees_usd += upbit_entry_fee
        self.hedge_cash_usd -= (margin_locked + hedge_entry_fee)
        self.hedge_fees_usd += hedge_entry_fee

        self.last_marks[sym] = cand
        self.open_positions[sym] = pos

    def process_candidates(
        self,
        candidates: List[Dict[str, Any]],
        now_ms: int,
        *,
        exit_marks: Optional[Mapping[str, Mapping[str, Any]]] = None,
        basket_ticket_usd: Optional[float] = None,
        funding_budget_pct: Optional[float] = None,
        depth=None,
        standalone_depth=None,
        rotation=None,
    ) -> None:
        """Apply execution limits only after evaluating every entry signal.

        Extra held-only quotes can mark positions but cannot create signals.
        """
        cand_by_sym = dict(exit_marks or {})
        cand_by_sym.update((c["symbol"], c) for c in candidates)
        dirty = False

        with self._lock:
            self.quote_sync = getattr(depth or standalone_depth, "sync", None)
            self._last_candidates = candidates
            self.last_marks = cand_by_sym
            self.last_eval_ms = int(now_ms)
            self.eval_count += 1

            # 1. Position-independent entry signal stream (deduplicated per symbol per 15 min)
            sig_bucket = int(now_ms) // (15 * 60 * 1000)
            for cand in candidates:
                if not cand["entry_signal"]:
                    continue
                sym = cand["symbol"]
                if self._signal_dedup.get(sym) != sig_bucket:
                    self._signal_dedup[sym] = sig_bucket
                    self.entry_signals.append({
                        "ts_ms": now_ms,
                        "kst": _format_kst(now_ms),
                        "symbol": sym,
                        "hedge_venue": cand["hedge_venue"],
                        "perp_source": cand["perp_source"],
                        "entry_premium_pct": cand["entry_premium_pct"],
                        "funding_8h_pct": cand["funding_8h_pct"],
                        "rank_score": cand["rank_score"],
                        "hist_spikes": cand["hist_spikes"],
                    })
                    if len(self.entry_signals) > 80:
                        self.entry_signals = self.entry_signals[-80:]
                    dirty = True

            if not self.config.paper_enabled:
                # Unprocessed positions retain their last saved marks until resumed.
                self.last_marks = {}
                if dirty:
                    self._persist_locked()
                return

            # 2. Update open positions: accrue venue funding & check exit rules / safety guard
            cur_bucket = _funding_bucket(now_ms)
            to_close: List[tuple[str, Dict[str, Any], str]] = []
            for sym, pos in list(self.open_positions.items()):
                cand = cand_by_sym.get(sym)
                native = pos["hedge_venue"] == "LIGHTER_0BP"
                source = SOURCE if native else pos["perp_source"]
                if not cand or cand["perp_source"] != source or (native and not cand.get("used_orderbook", True)):
                    cand_by_sym.pop(sym, None)
                    continue
                if depth is not None:
                    cand = depth.exit_quote(sym, cand, float(pos["qty"]))
                    if cand is None:
                        cand_by_sym.pop(sym, None)
                        continue
                    cand_by_sym[sym] = cand
                if native:
                    if depth is None:
                        prices = standalone_depth.lighter_prices(sym, pos["qty"]) if standalone_depth else None
                        if not prices:
                            cand_by_sym.pop(sym, None)
                            continue
                        cand = dict(cand, perp_ask_usd=prices["ask_usd"])
                        cand_by_sym[sym] = cand
                    complete, changed = self._mark_lighter(pos, cand, depth or standalone_depth, now_ms)
                    dirty |= changed
                    if not complete:
                        cand_by_sym.pop(sym, None)
                        continue
                    pos.update(last_usdc_usdt=cand["usdc_usdt"], book_ms=cand["book_ms"],
                               funding_ms=cand["funding_ms"])
                pos["last_upbit_sell_usd"] = cand["up_sell_usd"]
                pos["last_perp_ask_usd"] = cand["perp_ask_usd"]
                pos["last_usdt_mid_krw"] = cand["usdt_mid_krw"]
                pos["last_funding_8h_pct"] = cand["funding_8h_pct"]
                pos["last_seen_ms"] = now_ms
                if not native:
                    # Existing Binance eight-hour paper model.
                    last_b = int(pos.get("last_funding_bucket") or cur_bucket)
                    if cur_bucket > last_b and cand["funding_8h_pct"] is not None:
                        buckets_crossed = min(3, cur_bucket - last_b)
                        mark_notional = float(pos["qty"]) * float(cand.get("top_ask_usd", cand["perp_ask_usd"]))
                        fr_delta = mark_notional * (float(cand["funding_8h_pct"]) / 100.0) * buckets_crossed
                        pos["funding_usd"] = float(pos.get("funding_usd") or 0.0) + fr_delta
                        pos["funding_events"] = int(pos.get("funding_events") or 0) + buckets_crossed
                        pos["last_funding_bucket"] = cur_bucket
                        self.hedge_funding_usd += fr_delta
                        dirty = True

                mtm = self._compute_position_mtm(pos, cand)

                # Hard Execution Safeguard: Margin safety auto-flatten before short perp liquidation
                if mtm["margin_ratio_pct"] < self.config.margin_safety_floor_pct:
                    to_close.append((sym, mtm, "MARGIN_SAFETY_GUARD"))
                    continue

                rules = self.exit_conditions(pos, cand, mtm, now_ms, funding_budget_pct)
                for reason, status in rules.items():
                    if status == PASS:
                        to_close.append((sym, mtm, reason))
                        break

            for sym, mtm, reason in to_close:
                self._close_position_locked(sym, mtm, reason, now_ms)
                dirty = True

            # A broad basket is constrained by wallet balances rather than a slot count.
            if rotation is not None and self.open_positions and (
                    basket_ticket_usd is not None or len(self.open_positions) == self.config.max_positions):
                if rotation.switch(self, candidates, now_ms, depth):
                    dirty = True
                    if basket_ticket_usd is not None:
                        # A smaller replacement can leave change. Do not buy back
                        # the sale on this scan, even with a zero cooldown.
                        sold = self.closed_trades[-1]["symbol"]
                        candidates = [c for c in candidates if c["symbol"] != sold]

            # 3. Open new hedged carry positions up to max_positions from ranked entry signals
            slots_free = self.config.max_positions - len(self.open_positions)
            allocations = None
            if basket_ticket_usd is not None:
                allocations = self._basket_allocations(candidates, now_ms, basket_ticket_usd)
                slots_free = len(allocations)
            if slots_free > 0:
                target_slot_usd = min(
                    self.config.upbit_capital_usd,
                    self.config.hedge_capital_usd * self.config.hedge_leverage,
                ) / max(1, self.config.max_positions)

                for cand in candidates:
                    if slots_free <= 0:
                        break
                    if not cand["entry_signal"]:
                        continue
                    sym = cand["symbol"]
                    if sym in self.open_positions:
                        continue
                    if now_ms < int(self._cooldown_until_ms.get(sym) or 0):
                        continue

                    target = target_slot_usd if allocations is None else allocations.get(sym, 0.0)
                    plan = self._plan_entry(cand, now_ms, depth, target, 25.0 if allocations is None else 0.01,
                                            self.upbit_cash_usd, self.hedge_cash_usd, standalone_depth)
                    if plan is None:
                        continue
                    self._open_planned(plan)
                    slots_free -= 1
                    dirty = True

            # 4. Record equity curve point every 5 minutes (or on trade change)
            if dirty or (now_ms - self._last_curve_ms) >= 300_000:
                acct = self._account_summary_locked(cand_by_sym, now_ms)
                self.equity_curve.append({
                    "ts_ms": now_ms,
                    "kst": _format_kst(now_ms),
                    "upbit_equity_usd": acct["upbit"]["equity_usd"],
                    "hedge_equity_usd": acct["hedge"]["equity_usd"],
                    "total_equity_usd": acct["combined"]["equity_usd"],
                    "open_count": len(self.open_positions),
                })
                if len(self.equity_curve) > 288:
                    self.equity_curve = self.equity_curve[-288:]
                self._last_curve_ms = now_ms
                dirty = True

            if dirty:
                self._persist_locked()

    def _basket_allocations(
        self, candidates: List[Dict[str, Any]], now_ms: int, ticket: float,
    ) -> Dict[str, float]:
        """Scale all *new* pairs together to fit both cash balances, including fees."""
        targets = {}
        hedge = 0.0
        cfg = self.config
        for cand in candidates:
            sym = cand["symbol"]
            if not cand["entry_signal"] or sym in self.open_positions or now_ms < self._cooldown_until_ms.get(sym, 0):
                continue
            target = ticket * cand.get("size_weight", 1.0)
            targets[sym] = target
            fee = 0.0 if cand["hedge_venue"] == "LIGHTER_0BP" else cfg.binance_fut_fee_bps / 10000
            hedge += target * cand["perp_bid_usd"] / cand["up_buy_usd"] * (1 / cfg.hedge_leverage + fee)
        if not targets:
            return {}
        spot = sum(targets.values()) * (1 + cfg.upbit_spot_fee_bps / 10000)
        scale = min(1.0, self.upbit_cash_usd / spot, self.hedge_cash_usd / hedge)
        return {sym: target * scale for sym, target in targets.items()}

    def _account_summary_locked(self, cand_by_sym: Mapping[str, Mapping[str, Any]], now_ms: int) -> Dict[str, Any]:
        upbit_pos_val = 0.0
        upbit_upnl = 0.0
        hedge_margin_used = 0.0
        hedge_slot_eq_sum = 0.0
        hedge_upnl = 0.0
        open_funding = 0.0
        open_entry_fees = 0.0
        open_est_exit_fees = 0.0
        min_margin_ratio: Optional[float] = None

        for sym, pos in self.open_positions.items():
            mtm = self._compute_position_mtm(pos, cand_by_sym.get(sym))
            upbit_pos_val += mtm["spot_value_usd"]
            upbit_upnl += mtm["spot_upnl_usd"]
            hedge_margin_used += float(pos["margin_locked_usd"])
            hedge_slot_eq_sum += mtm["slot_hedge_equity_usd"]
            hedge_upnl += mtm["hedge_upnl_usd"]
            open_funding += float(pos.get("funding_usd") or 0.0)
            open_entry_fees += float(pos["entry_fees_usd"])
            open_est_exit_fees += mtm["est_exit_fees_usd"]
            mr = mtm["margin_ratio_pct"]
            min_margin_ratio = mr if min_margin_ratio is None else min(min_margin_ratio, mr)

        upbit_eq = self.upbit_cash_usd + upbit_pos_val
        hedge_eq = self.hedge_cash_usd + hedge_slot_eq_sum
        total_start = self.config.upbit_capital_usd + self.config.hedge_capital_usd
        total_eq = upbit_eq + hedge_eq
        total_pnl = total_eq - total_start
        total_pnl_pct = (total_pnl / total_start * 100.0) if total_start > 0 else 0.0
        realized_pnl = self.upbit_realized_pnl_usd + self.hedge_realized_pnl_usd
        unrealized_pnl = total_pnl - realized_pnl
        imbalance_usd = upbit_eq - hedge_eq
        imbalance_pct = (imbalance_usd / total_eq * 100.0) if total_eq > 0 else 0.0

        elapsed_h = max(0.0, (now_ms - self.started_at_ms) / 3_600_000.0)
        wins = sum(1 for t in self.closed_trades if float(t.get("net_pnl_usd") or 0.0) > 0)
        closed_n = len(self.closed_trades)

        return {
            "upbit": {
                "start_usd": round(self.config.upbit_capital_usd, 2),
                "cash_usd": round(self.upbit_cash_usd, 2),
                "spot_value_usd": round(upbit_pos_val, 2),
                "equity_usd": round(upbit_eq, 2),
                "pnl_usd": round(upbit_eq - self.config.upbit_capital_usd, 2),
                "realized_pnl_usd": round(self.upbit_realized_pnl_usd, 2),
                "unrealized_pnl_usd": round(upbit_upnl, 2),
                "fees_usd": round(self.upbit_fees_usd, 4),
            },
            "hedge": {
                "start_usd": round(self.config.hedge_capital_usd, 2),
                "free_collateral_usd": round(self.hedge_cash_usd, 2),
                "margin_used_usd": round(hedge_margin_used, 2),
                "equity_usd": round(hedge_eq, 2),
                "pnl_usd": round(hedge_eq - self.config.hedge_capital_usd, 2),
                "realized_pnl_usd": round(self.hedge_realized_pnl_usd, 2),
                "unrealized_pnl_usd": round(hedge_upnl, 2),
                "funding_usd": round(self.hedge_funding_usd, 4),
                "fees_usd": round(self.hedge_fees_usd, 4),
                "min_margin_ratio_pct": None if min_margin_ratio is None else round(min_margin_ratio, 1),
            },
            "combined": {
                "start_usd": round(total_start, 2),
                "equity_usd": round(total_eq, 2),
                "pnl_usd": round(total_pnl, 2),
                "pnl_pct": round(total_pnl_pct, 3),
                "realized_pnl_usd": round(realized_pnl, 2),
                "unrealized_pnl_usd": round(unrealized_pnl, 2),
                "total_funding_usd": round(self.hedge_funding_usd, 4),
                "total_fees_usd": round(self.upbit_fees_usd + self.hedge_fees_usd, 4),
                "est_close_fees_usd": round(open_est_exit_fees, 4),
                "net_if_closed_usd": round(total_pnl - open_est_exit_fees, 6),
                "imbalance_usd": round(imbalance_usd, 2),
                "imbalance_pct": round(imbalance_pct, 2),
                "open_positions_count": len(self.open_positions),
                "closed_trades_count": closed_n,
                "win_rate_pct": round((wins / closed_n * 100.0), 1) if closed_n > 0 else None,
                "entry_signals_count": len(self.entry_signals),
                "elapsed_hours": round(elapsed_h, 2),
                "daily_yield_pct": round((total_pnl_pct / (elapsed_h / 24.0)), 3) if elapsed_h >= 1.0 else None,
            },
        }

    def _snapshot_locked(self, now_ms: int) -> Dict[str, Any]:
        cand_by_sym = self.last_marks
        acct = self._account_summary_locked(cand_by_sym, now_ms)

        open_list: List[Dict[str, Any]] = []
        for sym, pos in self.open_positions.items():
            mtm = self._compute_position_mtm(pos, cand_by_sym.get(sym))
            open_list.append({
                "symbol": sym,
                "hedge_venue": pos["hedge_venue"],
                "perp_source": pos.get("perp_source"),
                "migrated_ms": pos.get("migrated_ms"),
                "legacy_hedge_usd": pos.get("legacy_hedge_usd"),
                "legacy_funding_usd": pos.get("legacy_funding_usd"),
                "book_ms": pos.get("book_ms"),
                "funding_ms": pos.get("funding_ms"),
                "last_settlement_ms": pos.get("last_settlement_ms"),
                "next_lighter_ms": pos.get("next_lighter_ms"),
                "usdc_usdt": pos.get("last_usdc_usdt"),
                "entry_quotes": pos.get("entry_quotes"),
                "quote_times": cand_by_sym.get(sym, {}).get("quote_times"),
                "stale": sym not in cand_by_sym,
                "funding_source": (None if sym not in cand_by_sym else cand_by_sym[sym].get("funding_source")),
                "exit_perp_usd": mtm["cur_perp_ask_usd"] if sym in cand_by_sym else None,
                "entry_ms": int(pos["entry_ms"]),
                "entry_kst": pos["entry_kst"],
                "last_seen_ms": pos.get("last_seen_ms"),
                "hold_sec": max(0, int((now_ms - int(pos["entry_ms"])) / 1000)),
                "notional_usd": round(float(pos["notional_usd"]), 2),
                "margin_locked_usd": round(float(pos["margin_locked_usd"]), 2),
                "qty": round(float(pos["qty"]), 6),
                "entry_upbit_krw": round(float(pos["entry_upbit_krw"]), 4),
                "entry_perp_bid_usd": round(float(pos["entry_perp_bid_usd"]), 6),
                "entry_premium_pct": round(float(pos["entry_premium_pct"]), 3),
                "exit_premium_pct": round(float(mtm["exit_premium_pct"]), 3),
                "cur_funding_8h_pct": mtm["cur_funding_8h_pct"],
                "spot_upnl_usd": round(float(mtm["spot_upnl_usd"]), 3),
                "hedge_upnl_usd": round(float(mtm["hedge_upnl_usd"]), 3),
                "funding_usd": round(float(pos.get("funding_usd") or 0.0), 4),
                "funding_events": int(pos.get("funding_events") or 0),
                "est_net_pnl_usd": round(float(mtm["est_net_pnl_usd"]), 3),
                "est_net_pnl_pct": round(float(mtm["est_net_pnl_pct"]), 3),
                "margin_ratio_pct": round(float(mtm["margin_ratio_pct"]), 1),
                "fx_drift_pct": round(float(mtm["fx_drift_pct"]), 3),
            })
        open_list.sort(key=lambda x: -float(x["est_net_pnl_pct"]))

        return {
            "ok": True,
            "paper_only": True,
            "started_at_ms": self.started_at_ms,
            "started_at_kst": _format_kst(self.started_at_ms),
            "last_eval_ms": self.last_eval_ms,
            "quote_sync": self.quote_sync,
            "last_eval_kst": _format_kst(self.last_eval_ms) if self.last_eval_ms else None,
            "eval_count": self.eval_count,
            "config": asdict(self.config),
            "safeguards": [
                f"Margin Safety Auto-Flatten < {self.config.margin_safety_floor_pct:.0f}%",
                "Executable Upbit L15 Ask + Perp Bid Entry / Upbit L15 Bid + Perp Ask Exit",
                "Lighter hourly settlements · Binance 8h paper accrual",
                "Paper Only · Zero Live Exchange Orders",
            ],
            "accounts": acct,
            "open_positions": open_list,
            "stale_symbols": [p["symbol"] for p in open_list if p["stale"]],
            "candidates": self._last_candidates[:15],
            "closed_trades": list(reversed(self.closed_trades[-40:])),
            "entry_signals": list(reversed(self.entry_signals[-30:])),
            "equity_curve": self.equity_curve[-96:],
        }

    def snapshot(self, *, now_ms: Optional[int] = None) -> Dict[str, Any]:
        ts_now = int(now_ms if now_ms is not None else time.time() * 1000)
        with self._lock:
            return self._snapshot_locked(ts_now)

    def compact_summary(self) -> Dict[str, Any]:
        """O(1) cached summary for /api/strategy-desk/status."""
        with self._lock:
            cand_by_sym = self.last_marks
            ts_now = self.last_eval_ms or int(time.time() * 1000)
            acct = self._account_summary_locked(cand_by_sym, ts_now)
            comb = acct["combined"]
            return {
                "paper_enabled": self.config.paper_enabled,
                "start_usd": comb["start_usd"],
                "equity_usd": comb["equity_usd"],
                "pnl_usd": comb["pnl_usd"],
                "pnl_pct": comb["pnl_pct"],
                "open_positions": comb["open_positions_count"],
                "closed_trades": comb["closed_trades_count"],
            }
