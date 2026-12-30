"""Shared Burst executor. Only explicitly confirmed Hold deployments can trade XRP.

Legacy HistGB trades the 5-coin basket (BTCUSDT, ETHUSDT, SOLUSDT, BNBUSDT, DOGEUSDT; XRPUSDT is fetched
strictly for cross-coin features and is NEVER traded).

Starts `enabled: False`. Every mutating action (config, toggle/arm, reconcile, flatten) must be
gated behind `terminal_auth` in `server.py`. Arming requires explicit `confirm_live_trading: True`.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import math
import os
import re
import time
import uuid
from decimal import Decimal, ROUND_DOWN
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .burst_gb_strategy import (
    ALL_SYMBOLS,
    DEFAULT_CONFIG,
    STRATEGY_ID,
    TRADED_SYMBOLS,
    bundle_public_summary,
    evaluate_coin_bar,
    extract_features_from_klines,
    fmt_kst,
    load_model_bundle,
    normalize_config,
    run_paper_replay,
    unavailable_coin_snapshot,
)

from . import burst_hold as hold
from .burst_handover import candidate
from .burst_hold_execution import HoldExecution, differences, signed, verify_account

logger = logging.getLogger(__name__)

STATE_FILE = Path(__file__).resolve().parent / "burst_gb_bot_state.json"
MARGIN_BUFFER_MULT = 1.25
MIN_MARGIN_BUFFER_USD = 10.0
MAX_EVENTS = 120
MAX_HISTORY = 100
EXCHANGE_INFO_TTL_S = 21600.0  # 6h (lot sizes rarely change; avoids repeated ~2MB fetches)
LIVE_SCAN_CACHE_TTL_S = 300.0
REPLAY_CACHE_TTL_S = 3600.0
RECONCILE_GRACE_MS = 120_000  # never clear a position < 2m after entry fill


def _now_s() -> float:
    return time.time()


def _now_ms() -> int:
    return int(time.time() * 1000)


class BurstGbBot(HoldExecution):
    """One Binance Futures executor for either HistGB or Hold."""

    def __init__(
        self,
        binance_client: Any,
        *,
        state_path: Optional[Path] = None,
        conflict_checker: Optional[Callable[[str], Optional[str]]] = None,
        model_path: Optional[str] = None,
        tab4_bot: Optional[Any] = None,
    ):
        self.binance_client = binance_client
        self.state_path = Path(state_path) if state_path else STATE_FILE
        self.conflict_checker = conflict_checker
        self.model_path = model_path
        self.tab4_bot = tab4_bot
        self._lock = asyncio.Lock()
        self._hold_lock = asyncio.Lock()
        self._hold_cache = None
        self._hold_replay_lock = asyncio.Lock()
        self._hold_replay_cache = None
        self._live_fetch_lock = asyncio.Lock()
        self._replay_fetch_lock = asyncio.Lock()
        self._http_sem = asyncio.Semaphore(3)

        self.state: Dict[str, Any] = self._load_state()
        self._exchange_rules: Dict[str, Tuple[Decimal, Decimal, Decimal]] = {}
        self._exchange_rules_ts: float = 0.0
        self._leverage_set: Dict[str, int] = {}

        # Bounded in-memory caches (kept tiny for 952 MiB EC2)
        self._live_feat: Optional[Dict[str, Any]] = None
        self._live_feat_ts: float = 0.0
        self._live_feat_bar_s: Optional[int] = None
        self._last_scan_error: Optional[str] = None
        self._last_scan_ms: Optional[int] = None
        self._last_scanner: Dict[str, Dict[str, Any]] = {}
        self._last_forming: Dict[str, Optional[Dict[str, Any]]] = {}
        self._last_account: Optional[Dict[str, Any]] = None
        self._replay_cache_key: Optional[Tuple[int, int]] = None
        self._replay_cache_ts: float = 0.0
        self._replay_cache_feat: Optional[Dict[str, Any]] = None
        self._prewarm_task: Optional[asyncio.Task] = None

    def _default_state(self) -> Dict[str, Any]:
        return {
            "enabled": False,
            "venue": "binance_futures",
            "strategy_id": STRATEGY_ID,
            "config": copy.deepcopy(DEFAULT_CONFIG),
            "positions": {},  # sym -> {side, qty, entry_price, entry_time_ms, expire_time_ms, ...}
            "last_traded_bar_s": {},  # sym -> int bar_close_s
            "reconcile_warnings": {},  # sym -> str
            "history": [],  # closed live trades
            "events": [],  # recent activity log
            "updated_at_ms": _now_ms(),
        }

    def _load_state(self) -> Dict[str, Any]:
        base = self._default_state()
        if not self.state_path.exists():
            return base
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                base["enabled"] = bool(raw.get("enabled", False))
                strategy = raw.get("strategy_id", STRATEGY_ID)
                if strategy not in (STRATEGY_ID, *hold.IDS):
                    raise ValueError("Unknown stored strategy")
                base["strategy_id"] = strategy
                for name in ("saved_configs","pending_order","hold_step","armed_at_s","reconcile_warnings"):
                    if name in raw:
                        base[name] = raw[name]
                if strategy in hold.IDS and (not raw.get("armed_at_s") or not isinstance(raw.get("config"),dict)):
                    raise ValueError("Missing Hold activation state")
                if strategy in hold.IDS:
                    base["config"] = hold.config(dict(raw["config"], strategy_id=strategy))
                else:
                    base["config"] = normalize_config(raw.get("config"))
                if isinstance(raw.get("positions"), dict):
                    base["positions"] = raw["positions"]
                if isinstance(raw.get("last_traded_bar_s"), dict):
                    base["last_traded_bar_s"] = {
                        str(k): int(v) for k, v in raw["last_traded_bar_s"].items()
                        if str(k) in TRADED_SYMBOLS and isinstance(v, (int, float))
                    }
                if isinstance(raw.get("history"), list):
                    base["history"] = raw["history"][-MAX_HISTORY:]
                if isinstance(raw.get("events"), list):
                    base["events"] = raw["events"][-MAX_EVENTS:]
                base["updated_at_ms"] = int(raw.get("updated_at_ms", _now_ms()))
        except Exception as exc:
            logger.error("Failed to load %s, starting disabled default: %s", self.state_path, exc)
            base["enabled"] = False
        return base

    def _save_state(self) -> None:
        self.state["updated_at_ms"] = _now_ms()
        tmp = self.state_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.state, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.state_path)

    def _log_event(self, level: str, message: str, symbol: Optional[str] = None, extra: Optional[Dict[str, Any]] = None) -> None:
        now_ms = _now_ms()
        ev: Dict[str, Any] = {
            "time_ms": now_ms,
            "time_kst": fmt_kst(now_ms / 1000.0),
            "level": level,
            "message": message,
        }
        if symbol:
            ev["symbol"] = symbol
        if extra:
            ev["extra"] = extra
        self.state["events"].append(ev)
        if len(self.state["events"]) > MAX_EVENTS:
            self.state["events"] = self.state["events"][-MAX_EVENTS:]

    def _bundle(self) -> Dict[str, Any]:
        return load_model_bundle(self.model_path) if self.model_path else load_model_bundle()

    async def verify_startup(self) -> None:
        try:
            bundle = self._bundle()
            logger.info(
                "BurstGbBot loaded model bundle %s (exported %s)",
                bundle.get("strategy_id"),
                bundle.get("exported_at_utc"),
            )
        except Exception as exc:
            logger.error("BurstGbBot model bundle missing/invalid — forcing disabled: %s", exc)
            self.state["enabled"] = False
            self._log_event("error", f"Startup model check failed: {exc}")
            self._save_state()

    # ---- Binance public market data fetching ----

    async def _get_klines_paginated(self, symbol: str, interval: str, total_bars: int) -> List[List[Any]]:
        """Fetch up to `total_bars` most recent Binance Futures klines, oldest -> newest."""
        per_req = 1000
        collected: Dict[int, List[Any]] = {}
        end_time: Optional[int] = None
        remaining = max(1, int(total_bars))
        pages = max(1, min(10, math.ceil(remaining / per_req)))
        for _ in range(pages):
            lim = min(per_req, remaining + 2)
            params: Dict[str, Any] = {"symbol": symbol, "interval": interval, "limit": lim}
            if end_time is not None:
                params["endTime"] = end_time
            rows = None
            last_err: Optional[Exception] = None
            for attempt in range(2):
                try:
                    async with self._http_sem:
                        rows = await self.binance_client.request("GET", "/fapi/v1/klines", params=params)
                    last_err = None
                    break
                except TimeoutError as exc:
                    last_err = exc
                    if attempt == 0:
                        await asyncio.sleep(0.6)
            if last_err is not None:
                raise last_err
            if not isinstance(rows, list) or not rows:
                break
            earliest = None
            for r in rows:
                try:
                    ot = int(r[0])
                except (IndexError, TypeError, ValueError):
                    continue
                collected[ot] = r
                if earliest is None or ot < earliest:
                    earliest = ot
            if earliest is None or len(rows) < lim - 2:
                break
            end_time = earliest - 1
            remaining = total_bars - len(collected)
            if remaining <= 0:
                break
        return [collected[k] for k in sorted(collected.keys())]

    async def _get_funding(self, symbol: str, limit: int = 120) -> List[Dict[str, Any]]:
        try:
            async with self._http_sem:
                rows = await self.binance_client.request(
                    "GET", "/fapi/v1/fundingRate", params={"symbol": symbol, "limit": limit}
                )
            return rows if isinstance(rows, list) else []
        except Exception as exc:
            logger.warning("Funding rate fetch failed for %s: %s", symbol, exc)
            return []

    async def fetch_live_features(self, *, force: bool = False) -> Dict[str, Any]:
        """Fetch 720 completed 1h bars (30d warmup) + 420 5m bars (35h exact sub-hourly) + funding."""
        now_s = _now_s()
        latest_closed_s = (int(now_s) // 3600) * 3600
        if (
            not force
            and self._live_feat is not None
            and self._live_feat_bar_s == latest_closed_s
            and (now_s - self._live_feat_ts) < LIVE_SCAN_CACHE_TTL_S
        ):
            return self._live_feat
        async with self._live_fetch_lock:
            now_s = _now_s()
            latest_closed_s = (int(now_s) // 3600) * 3600
            if (
                not force
                and self._live_feat is not None
                and self._live_feat_bar_s == latest_closed_s
                and (now_s - self._live_feat_ts) < LIVE_SCAN_CACHE_TTL_S
            ):
                return self._live_feat
            k1h_tasks = [self._get_klines_paginated(sym, "1h", 740) for sym in ALL_SYMBOLS]
            k5m_tasks = [self._get_klines_paginated(sym, "5m", 420) for sym in ALL_SYMBOLS]
            fnd_tasks = [self._get_funding(sym, 100) for sym in ALL_SYMBOLS]
            results = await asyncio.wait_for(
                asyncio.gather(*k1h_tasks, *k5m_tasks, *fnd_tasks),
                timeout=45.0,
            )
            k1h_map = {sym: results[i] for i, sym in enumerate(ALL_SYMBOLS)}
            k5m_map = {sym: results[6 + i] for i, sym in enumerate(ALL_SYMBOLS)}
            fnd_map = {sym: results[12 + i] for i, sym in enumerate(ALL_SYMBOLS)}

            feat = await asyncio.to_thread(extract_features_from_klines, k1h_map, k5m_map, fnd_map, now_s)
            self._live_feat = feat
            self._live_feat_ts = now_s
            self._live_feat_bar_s = int(feat["close_s"][-1])
            self._last_scan_error = None
            self._last_scan_ms = _now_ms()
            return feat

    async def fetch_replay_features(self, days: int, *, force: bool = False) -> Dict[str, Any]:
        days_clamped = max(1, min(30, int(days)))
        now_s = _now_s()
        latest_closed_s = (int(now_s) // 3600) * 3600
        key = (days_clamped, latest_closed_s)
        if (
            not force
            and self._replay_cache_feat is not None
            and self._replay_cache_key == key
            and (now_s - self._replay_cache_ts) < REPLAY_CACHE_TTL_S
        ):
            return self._replay_cache_feat
        async with self._replay_fetch_lock:
            now_s = _now_s()
            latest_closed_s = (int(now_s) // 3600) * 3600
            key = (days_clamped, latest_closed_s)
            if (
                not force
                and self._replay_cache_feat is not None
                and self._replay_cache_key == key
                and (now_s - self._replay_cache_ts) < REPLAY_CACHE_TTL_S
            ):
                return self._replay_cache_feat
            need_1h = 720 + days_clamped * 24  # <= 1440
            need_5m = (days_clamped * 24 + 30) * 12
            k1h_tasks = [self._get_klines_paginated(sym, "1h", need_1h) for sym in ALL_SYMBOLS]
            k5m_tasks = [self._get_klines_paginated(sym, "5m", need_5m) for sym in ALL_SYMBOLS]
            fnd_tasks = [self._get_funding(sym, 200) for sym in ALL_SYMBOLS]
            try:
                results = await asyncio.wait_for(
                    asyncio.gather(*k1h_tasks, *k5m_tasks, *fnd_tasks),
                    timeout=90.0,
                )
                k1h_map = {sym: results[i] for i, sym in enumerate(ALL_SYMBOLS)}
                k5m_map = {sym: results[6 + i] for i, sym in enumerate(ALL_SYMBOLS)}
                fnd_map = {sym: results[12 + i] for i, sym in enumerate(ALL_SYMBOLS)}
                feat = await asyncio.to_thread(extract_features_from_klines, k1h_map, k5m_map, fnd_map, now_s)
                self._replay_cache_key = key
                self._replay_cache_ts = now_s
                self._replay_cache_feat = feat
                return feat
            except Exception as exc:
                if (
                    self._replay_cache_feat is not None
                    and self._replay_cache_key is not None
                    and self._replay_cache_key[0] == days_clamped
                ):
                    logger.warning("Replay fetch failed (%s); serving previous cached %dd replay", exc, days_clamped)
                    return self._replay_cache_feat
                raise

    def _schedule_replay_prewarm(self) -> None:
        if self._prewarm_task is not None and not self._prewarm_task.done():
            return
        latest_closed_s = (int(_now_s()) // 3600) * 3600
        if self._replay_cache_feat is not None and self._replay_cache_key == (7, latest_closed_s):
            return

        async def _job():
            try:
                await asyncio.sleep(2.0)
                await self.fetch_replay_features(7)
                logger.info("BurstGbBot pre-warmed 7d replay cache for bar %s", latest_closed_s)
            except Exception as exc:
                logger.warning("BurstGbBot 7d replay pre-warm failed: %s", exc)

        try:
            self._prewarm_task = asyncio.create_task(_job())
        except RuntimeError:
            pass

    # ---- Exchange filters, quotes, and sizing helpers ----

    async def _ensure_exchange_rules(self, force: bool = False) -> Dict[str, Tuple[Decimal, Decimal, Decimal]]:
        now = _now_s()
        if not force and self._exchange_rules and (now - self._exchange_rules_ts) < EXCHANGE_INFO_TTL_S:
            return self._exchange_rules
        data = None
        last_err: Optional[Exception] = None
        for attempt in range(2):
            try:
                data = await asyncio.wait_for(
                    self.binance_client.request("GET", "/fapi/v1/exchangeInfo"),
                    timeout=20.0,
                )
                last_err = None
                break
            except Exception as exc:
                last_err = exc
                if attempt == 0:
                    await asyncio.sleep(0.8)
        if last_err is not None or not isinstance(data, dict):
            if self._exchange_rules and not force:
                logger.warning("exchangeInfo refresh failed (%s); reusing %d cached rules", last_err, len(self._exchange_rules))
                return self._exchange_rules
            raise last_err or RuntimeError("exchangeInfo returned invalid payload")
        rules: Dict[str, Tuple[Decimal, Decimal, Decimal]] = {}
        for row in data.get("symbols", []):
            sym = row.get("symbol")
            if sym not in ALL_SYMBOLS or row.get("status") != "TRADING":
                continue
            filters = {f["filterType"]: f for f in row.get("filters", [])}
            lot = filters.get("MARKET_LOT_SIZE") or {}
            if Decimal(str(lot.get("stepSize", "0"))) <= 0:
                lot = filters.get("LOT_SIZE") or {}
            step = Decimal(str(lot.get("stepSize", "0")))
            min_qty = Decimal(str(lot.get("minQty", "0")))
            min_notional = Decimal(str((filters.get("MIN_NOTIONAL") or {}).get("notional", "5")))
            if step > 0:
                rules[sym] = (step, min_qty, max(min_notional, Decimal("5")))
        self._exchange_rules = rules
        self._exchange_rules_ts = now
        return rules

    async def _book_quote(self, symbol: str, max_spread_bps: float) -> Tuple[float, float, float]:
        q = await asyncio.wait_for(
            self.binance_client.request("GET", "/fapi/v1/ticker/bookTicker", {"symbol": symbol}),
            timeout=5.0,
        )
        bid, ask = float(q["bidPrice"]), float(q["askPrice"])
        if not (0.0 < bid <= ask):
            raise ValueError(f"Invalid book quote for {symbol}: bid={bid}, ask={ask}")
        mid = 0.5 * (bid + ask)
        spread_bps = (ask - bid) / mid * 10000.0
        if spread_bps > max_spread_bps:
            raise ValueError(f"{symbol} spread {spread_bps:.2f}bp > max {max_spread_bps:.2f}bp")
        return bid, ask, spread_bps

    @staticmethod
    def _quantize_qty(target_usd: float, price: float, step: Decimal, min_qty: Decimal, min_notional: Decimal, *, round_down_only: bool = True) -> Decimal:
        if target_usd <= 0 or price <= 0 or step <= 0:
            return Decimal("0")
        qty = (Decimal(str(target_usd)) / Decimal(str(price)) / step).to_integral_value(rounding=ROUND_DOWN) * step
        if not round_down_only and (qty < min_qty or qty * Decimal(str(price)) < min_notional):
            qty = qty + step
        if qty < min_qty or qty * Decimal(str(price)) < min_notional:
            return Decimal("0")
        return qty

    async def _ensure_leverage(self, symbol: str, leverage: int) -> None:
        if self._leverage_set.get(symbol) == leverage:
            return
        try:
            await self.binance_client.set_margin_type(symbol, "CROSSED")
        except Exception:
            pass  # Binance returns -4046 when already CROSSED
        await self.binance_client.set_leverage(symbol, int(leverage))
        self._leverage_set[symbol] = int(leverage)

    # ---- Account extraction & reconciliation ----

    @staticmethod
    def _account_summary(overview: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if not isinstance(overview, dict) or not overview.get("authenticated"):
            return {
                "authenticated": False,
                "stale": True,
                "error": (overview or {}).get("error") or "Binance Futures account unavailable",
                "equity_usd": None,
                "wallet_balance_usd": None,
                "available_margin_usd": None,
                "unrealized_pnl_usd": None,
                "gross_notional_usd": None,
                "gross_leverage": None,
                "positions": [],
                "timestamp_ms": (overview or {}).get("timestamp"),
            }
        s = overview.get("summary") or {}
        positions = overview.get("positions") or []
        equity = float(s.get("total_equity_usd", 0.0))
        gross = sum(abs(float(p.get("notional", 0.0))) for p in positions)
        return {
            "authenticated": True,
            "stale": bool(overview.get("stale", False)),
            "cache_age_seconds": overview.get("cache_age_seconds", 0.0),
            "error": None,
            "equity_usd": round(equity, 2),
            "wallet_balance_usd": round(float(s.get("total_wallet_balance_usd", 0.0)), 2),
            "available_margin_usd": round(float(s.get("available_margin_usd", 0.0)), 2),
            "unrealized_pnl_usd": round(float(s.get("total_unrealized_pnl_usd", 0.0)), 2),
            "gross_notional_usd": round(gross, 2),
            "gross_leverage": round(gross / equity, 4) if equity > 0 else None,
            "positions": positions,
            "timestamp_ms": overview.get("timestamp") or _now_ms(),
        }

    def _try_recover_false_clear(self, sym: str, ex: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Recover a bot-opened position if a prior stale-telemetry read falsely cleared it within 120s of fill."""
        ex_amt = float(ex.get("position_amt", 0.0))
        if abs(ex_amt) <= 1e-8:
            return None
        ex_side = "LONG" if ex_amt > 0 else "SHORT"
        ex_qty = abs(ex_amt)
        events = [e for e in self.state.get("events", []) if e.get("symbol") == sym]
        if len(events) < 2:
            return None
        # Find the most recent trade/clear events for this symbol
        last_clear = None
        last_open = None
        for ev in reversed(events):
            msg = str(ev.get("message") or "")
            if msg.startswith("Closed "):
                return None  # already legitimately closed
            if last_clear is None and "no longer on exchange; cleared." in msg:
                last_clear = ev
                continue
            if last_clear is not None and msg.startswith(f"Opened {ex_side} "):
                last_open = ev
                break
        if not last_clear or not last_open:
            return None
        dt_ms = int(last_clear.get("time_ms", 0)) - int(last_open.get("time_ms", 0))
        if not (0 <= dt_ms <= RECONCILE_GRACE_MS):
            return None
        m = re.match(r"Opened\s+(LONG|SHORT)\s+([0-9.eE+-]+)\s+@\s+([0-9.eE+-]+)", str(last_open.get("message") or ""))
        if not m:
            return None
        logged_qty = float(m.group(2))
        logged_px = float(m.group(3))
        if abs(logged_qty - ex_qty) > max(1e-5, logged_qty * 0.01):
            return None
        entry_ms = int(last_open.get("time_ms", _now_ms()))
        entry_px = float(ex.get("entry_price") or logged_px)
        max_hold_h = int(self.state["config"].get("max_hold_hours", 48))
        return {
            "side": ex_side,
            "qty": ex_qty,
            "entry_price": entry_px,
            "entry_time_ms": entry_ms,
            "expire_time_ms": entry_ms + max_hold_h * 3600 * 1000,
            "recovered_from_false_clear": True,
        }

    def _reconcile_positions(
        self,
        exchange_positions: List[Dict[str, Any]],
        *,
        allow_clear: bool = False,
    ) -> Dict[str, str]:
        ex_map = {p.get("symbol"): p for p in exchange_positions if abs(float(p.get("position_amt", 0.0))) > 1e-8}
        warnings: Dict[str, str] = {}
        changed = False
        now_ms = _now_ms()
        for sym in list(self.state["positions"].keys()):
            tracked = self.state["positions"][sym]
            ex = ex_map.get(sym)
            if ex is None:
                age_ms = now_ms - int(tracked.get("entry_time_ms", 0))
                if allow_clear and age_ms >= RECONCILE_GRACE_MS:
                    self._log_event("warn", f"Tracked {tracked['side']} position no longer on exchange; cleared.", symbol=sym)
                    self.state["positions"].pop(sym, None)
                    changed = True
                continue
            ex_amt = float(ex.get("position_amt", 0.0))
            tr_signed = float(tracked["qty"]) * (1.0 if tracked["side"] == "LONG" else -1.0)
            if abs(ex_amt - tr_signed) > max(1e-5, abs(tr_signed) * 0.02):
                warnings[sym] = f"Exchange {ex_amt:+.6g} differs from tracked {tr_signed:+.6g}"
        for sym in TRADED_SYMBOLS:
            if sym in ex_map and sym not in self.state["positions"]:
                recovered = self._try_recover_false_clear(sym, ex_map[sym]) if allow_clear else None
                if recovered is not None:
                    self.state["positions"][sym] = recovered
                    self._log_event(
                        "info",
                        f"Recovered {recovered['side']} {recovered['qty']:g} @ {recovered['entry_price']:.4g} after prior stale-telemetry clear",
                        symbol=sym,
                    )
                    changed = True
                else:
                    ex_amt = float(ex_map[sym].get("position_amt", 0.0))
                    warnings[sym] = f"Unmanaged Binance position ({ex_amt:+.6g}); bot will skip entries"
        self.state["reconcile_warnings"] = warnings
        if changed:
            self._save_state()
        return warnings

    def _build_safeguards(self, acc: Dict[str, Any], cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Always-active, live-only execution safeguards (never decorative switches)."""
        items: List[Dict[str, Any]] = []
        auth_ok = bool(acc.get("authenticated")) and not bool(acc.get("stale"))
        items.append({
            "key": "account_fresh",
            "label": "Fresh Account Telemetry",
            "status": "PASS" if auth_ok else ("WAITING" if acc.get("authenticated") else "UNAVAILABLE"),
            "measured": f"age {acc.get('cache_age_seconds', 0):.0f}s" if acc.get("authenticated") else (acc.get("error") or "Disconnected"),
            "rule": "Authenticated, non-stale before ordering",
        })
        eq = acc.get("equity_usd")
        avail = acc.get("available_margin_usd")
        glev = acc.get("gross_leverage")
        if auth_ok and eq is not None and glev is not None:
            g_ok = glev < cfg["max_gross_leverage"]
            items.append({
                "key": "gross_cap",
                "label": "Account Gross Leverage Cap",
                "status": "PASS" if g_ok else "WAITING",
                "measured": f"{glev:.2f}× ({acc.get('gross_notional_usd', 0):,.0f} / {eq:,.0f} USDT)",
                "rule": f"≤ {cfg['max_gross_leverage']:.2f}× across ALL positions",
            })
        else:
            stale_g = f"{glev:.2f}× (stale)" if (acc.get("authenticated") and glev is not None) else "—"
            items.append({
                "key": "gross_cap",
                "label": "Account Gross Leverage Cap",
                "status": "UNAVAILABLE",
                "measured": stale_g,
                "rule": f"≤ {cfg['max_gross_leverage']:.2f}× across ALL positions",
            })
        if auth_ok and avail is not None:
            m_ok = avail >= MIN_MARGIN_BUFFER_USD
            items.append({
                "key": "margin_buffer",
                "label": "Initial Margin Buffer",
                "status": "PASS" if m_ok else "WAITING",
                "measured": f"{avail:,.2f} USDT free",
                "rule": f"≥ max({MIN_MARGIN_BUFFER_USD:.0f}, notional/{cfg['exchange_leverage']}×1.25)",
            })
        else:
            stale_m = f"{avail:,.2f} USDT (stale)" if (acc.get("authenticated") and avail is not None) else "—"
            items.append({
                "key": "margin_buffer",
                "label": "Initial Margin Buffer",
                "status": "UNAVAILABLE",
                "measured": stale_m,
                "rule": f"≥ max({MIN_MARGIN_BUFFER_USD:.0f}, notional/{cfg['exchange_leverage']}×1.25)",
            })
        items.append({
            "key": "per_coin_cap",
            "label": "Per-Coin Gross Cap",
            "status": "PASS",
            "measured": f"≤ {cfg['per_coin_cap']:.2f}× (scale {cfg['risk_scale']:.2f}×)",
            "rule": "Single coin cap before rounding",
        })
        warns = self.state.get("reconcile_warnings") or {}
        pending = self.state.get("pending_order")
        items.append({
            "key": "reconciliation",
            "label": "Position Reconciliation",
            "status": "WAITING" if warns or pending else "PASS" if auth_ok else "UNAVAILABLE",
            "measured": "Pending order" if pending else f"{len(warns)} warning(s)" if warns else "Synced" if auth_ok else "—",
            "rule": "Blocks entries on unmanaged/drifted symbols",
        })
        items.append({
            "key": "spread_filter",
            "label": "Order-Book Spread & Lot Filters",
            "status": "PASS" if self._exchange_rules else "UNAVAILABLE",
            "measured": f"{len(self._exchange_rules)}/6 symbol filters loaded · max {cfg['max_book_spread_bps']:.0f}bp",
            "rule": "Live bookTicker & exchangeInfo checked on order",
        })
        items.append({
            "key": "dup_bar_guard",
            "label": "Duplicate-Bar Guard",
            "status": "PASS",
            "measured": f"{len(self.state.get('last_traded_bar_s') or {})} bar(s) logged",
            "rule": "At most 1 entry per coin per completed 1h candle",
        })
        return items

    # ---- Evaluation & Autonomous Execution ----

    def _evaluate_scanner(self, feat: Dict[str, Any], exchange_positions: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        cfg = self.state["config"]
        bundle = self._bundle()
        i_last = int(feat["M"]) - 1
        ex_map = {p.get("symbol"): p for p in exchange_positions}
        scanner: Dict[str, Dict[str, Any]] = {}
        for sym in TRADED_SYMBOLS:
            tracked = self.state["positions"].get(sym)
            op_info = None
            if tracked:
                ex = ex_map.get(sym) or {}
                op_info = {
                    "side": tracked["side"],
                    "entry_price": tracked["entry_price"],
                    "entry_time_ms": tracked["entry_time_ms"],
                    "mark_price": float(ex.get("mark_price") or feat["C1"][i_last, ALL_SYMBOLS.index(sym)]),
                }
            scanner[sym] = evaluate_coin_bar(feat, bundle, cfg, i_last, sym, open_position=op_info, source="LIVE")
            scanner[sym]["reconcile_warning"] = (self.state.get("reconcile_warnings") or {}).get(sym)
            scanner[sym]["tracked_position"] = tracked
        self._last_scanner = scanner
        self._last_forming = {sym: feat["forming_1h"].get(sym) for sym in TRADED_SYMBOLS}
        return scanner

    async def _close_position(self, sym: str, reason: str, mark_price: float) -> bool:
        tracked = self.state["positions"].get(sym)
        if not tracked:
            return False
        close_side = "SELL" if tracked["side"] == "LONG" else "BUY"
        qty = float(tracked["qty"])
        cid = f"bgb_x_{uuid.uuid4().hex[:14]}"
        resp = await self.binance_client.create_order(
            symbol=sym,
            side=close_side,
            quantity=qty,
            order_type="MARKET",
            reduce_only=True,
            client_order_id=cid,
        )
        avg_px = float(resp.get("avgPrice") or mark_price or tracked["entry_price"])
        if avg_px <= 0:
            avg_px = mark_price or tracked["entry_price"]
        d = 1.0 if tracked["side"] == "LONG" else -1.0
        ret_pct = (avg_px / float(tracked["entry_price"]) - 1.0) * d * 100.0 if tracked["entry_price"] > 0 else 0.0
        now_ms = _now_ms()
        rec = {
            "symbol": sym,
            "side": tracked["side"],
            "qty": qty,
            "entry_price": tracked["entry_price"],
            "exit_price": avg_px,
            "entry_time_ms": tracked["entry_time_ms"],
            "exit_time_ms": now_ms,
            "entry_kst": fmt_kst(tracked["entry_time_ms"] / 1000.0),
            "exit_kst": fmt_kst(now_ms / 1000.0),
            "return_pct": round(ret_pct, 4),
            "reason": reason,
            "p_real": tracked.get("p_real"),
            "model_set": tracked.get("model_set"),
            "order_id": resp.get("orderId"),
        }
        self.state["history"].append(rec)
        if len(self.state["history"]) > MAX_HISTORY:
            self.state["history"] = self.state["history"][-MAX_HISTORY:]
        self.state["positions"].pop(sym, None)
        self._log_event("trade", f"Closed {tracked['side']} {qty:g} @ {avg_px:.4g} ({reason}, {ret_pct:+.2f}%)", symbol=sym)
        self._save_state()
        return True

    async def _check_live_exits(self, exchange_positions: List[Dict[str, Any]]) -> None:
        if not self.state["positions"] or not self.state["enabled"]:
            return
        cfg = self.state["config"]
        ex_map = {p.get("symbol"): p for p in exchange_positions}
        now_ms = _now_ms()
        for sym in list(self.state["positions"].keys()):
            tracked = self.state["positions"].get(sym)
            if not tracked:
                continue
            ex = ex_map.get(sym)
            if not ex:
                continue
            mark = float(ex.get("mark_price") or 0.0)
            ep = float(tracked["entry_price"])
            if mark <= 0 or ep <= 0:
                continue
            d = 1.0 if tracked["side"] == "LONG" else -1.0
            pnl_pct = (mark / ep - 1.0) * d * 100.0
            reason = None
            if cfg["use_take_profit"] and pnl_pct >= cfg["tp_pct"]:
                reason = "TP"
            elif cfg["use_max_hold"] and now_ms >= int(tracked.get("expire_time_ms", 0)):
                reason = "MAX_HOLD"
            if reason:
                try:
                    await self._close_position(sym, reason, mark)
                except Exception as exc:
                    self._log_event("error", f"Exit ({reason}) failed: {exc}", symbol=sym)
                    self._save_state()

    async def _maybe_execute_entries(self, scanner: Dict[str, Dict[str, Any]], acc_overview: Dict[str, Any]) -> None:
        if not self.state["enabled"] or self.state["strategy_id"] != STRATEGY_ID:
            return
        warnings = self.state.get("reconcile_warnings") or {}
        candidates = []
        for sym in TRADED_SYMBOLS:
            ev = scanner.get(sym)
            if not ev or ev.get("signal_dir", 0) == 0:
                continue
            if int(ev["bar_close_s"]) <= self.state.get("armed_at_s",0):
                continue
            if self.state["last_traded_bar_s"].get(sym) == int(ev["bar_close_s"]):
                continue
            if sym in self.state["positions"] or sym in warnings:
                continue
            candidates.append((sym, ev))
        if not candidates:
            return  # no actionable signals — skip exchangeInfo & staleness noise
        if not acc_overview.get("authenticated") or acc_overview.get("stale"):
            self._log_event("warn", "Skipped live entries: account telemetry unavailable or stale")
            self._save_state()
            return
        cfg = self.state["config"]
        summary = acc_overview.get("summary") or {}
        equity = float(summary.get("total_equity_usd", 0.0))
        avail = float(summary.get("available_margin_usd", 0.0))
        if equity <= 20.0:
            return
        positions = acc_overview.get("positions") or []
        cur_gross = sum(abs(float(p.get("notional", 0.0))) for p in positions)
        rules = await self._ensure_exchange_rules()

        for sym, ev in candidates:
            bar_close_s = int(ev["bar_close_s"])
            if self.conflict_checker:
                conflict = self.conflict_checker(sym)
                if conflict:
                    self._log_event("warn", f"Skipped entry: {conflict}", symbol=sym)
                    continue
            if sym not in rules:
                self._log_event("warn", "Skipped entry: exchange filters unavailable", symbol=sym)
                continue
            tgt_abs_w = abs(float(ev["target_weight"]))
            if tgt_abs_w <= 1e-6:
                continue
            # Account-wide gross cap check
            avail_gross = max(0.0, equity * cfg["max_gross_leverage"] - cur_gross)
            target_usd = min(equity * tgt_abs_w, equity * cfg["per_coin_cap"], avail_gross)
            if target_usd < 5.0:
                self._log_event("info", f"Skipped entry: gross cap reached ({cur_gross:.0f}/{equity * cfg['max_gross_leverage']:.0f} USDT)", symbol=sym)
                continue
            # Fresh book quote & spread check
            try:
                bid, ask, spread_bps = await self._book_quote(sym, cfg["max_book_spread_bps"])
            except Exception as exc:
                self._log_event("warn", f"Skipped entry: {exc}", symbol=sym)
                continue
            d = int(ev["signal_dir"])
            exec_px = ask if d > 0 else bid
            step, min_qty, min_notional = rules[sym]
            qty_dec = self._quantize_qty(target_usd, exec_px, step, min_qty, min_notional, round_down_only=True)
            if qty_dec <= 0:
                self._log_event("info", f"Skipped entry: rounded qty below exchange min ({target_usd:.2f} USDT)", symbol=sym)
                continue
            exec_notional = float(qty_dec) * exec_px
            req_margin = max(MIN_MARGIN_BUFFER_USD, exec_notional / float(cfg["exchange_leverage"]) * MARGIN_BUFFER_MULT)
            if avail < req_margin:
                self._log_event("warn", f"Skipped entry: free margin {avail:.2f} < required {req_margin:.2f} USDT", symbol=sym)
                continue

            # Place order
            try:
                await self._ensure_leverage(sym, cfg["exchange_leverage"])
                cid = f"bgb_e_{uuid.uuid4().hex[:14]}"
                resp = await self.binance_client.create_order(
                    symbol=sym,
                    side="BUY" if d > 0 else "SELL",
                    quantity=float(qty_dec),
                    order_type="MARKET",
                    reduce_only=False,
                    client_order_id=cid,
                )
                fill_px = float(resp.get("avgPrice") or exec_px)
                if fill_px <= 0:
                    fill_px = exec_px
                fill_qty = float(resp.get("executedQty") or qty_dec)
                if fill_qty <= 0:
                    fill_qty = float(qty_dec)
                now_ms = _now_ms()
                self.state["positions"][sym] = {
                    "side": "LONG" if d > 0 else "SHORT",
                    "qty": fill_qty,
                    "entry_price": fill_px,
                    "entry_time_ms": now_ms,
                    "expire_time_ms": now_ms + int(cfg["max_hold_hours"]) * 3600 * 1000,
                    "target_weight": round(tgt_abs_w * d, 4),
                    "p_real": ev.get("p_real"),
                    "ml_mult": ev.get("ml_mult"),
                    "model_set": ev.get("model_set"),
                    "bar_close_s": bar_close_s,
                    "order_id": resp.get("orderId"),
                }
                self.state["last_traded_bar_s"][sym] = bar_close_s
                cur_gross += fill_qty * fill_px
                avail -= exec_notional / float(cfg["exchange_leverage"])
                self._log_event(
                    "trade",
                    f"Opened {'LONG' if d > 0 else 'SHORT'} {fill_qty:g} @ {fill_px:.4g} "
                    f"(~{fill_qty * fill_px:,.1f} USDT, P={((ev.get('p_real') or 0)*100):.1f}%, {ev.get('model_set')}, spread {spread_bps:.1f}bp)",
                    symbol=sym,
                )
                self._save_state()
            except Exception as exc:
                self._log_event("error", f"Entry order failed: {exc}", symbol=sym)
                self._save_state()

    async def run_once(self) -> None:
        """One background tick: exit checks (~30s), plus full 1h scan & entries on new closed UTC hour."""
        async with self._lock:
            if self.state['strategy_id'] in hold.IDS:
                try:
                    await self.tick_hold()
                    self._last_scan_error = None
                except Exception as exc:
                    self._last_scan_error = str(exc)
                    logger.warning("Hold execution blocked: %s", exc)
                return
            now_s = _now_s()
            latest_closed_s = (int(now_s) // 3600) * 3600
            need_scan = (self._live_feat_bar_s != latest_closed_s) or (self._live_feat is None)
            need_exit_check = bool(self.state["positions"])

            overview = None
            if need_exit_check or need_scan:
                try:
                    # Use fresh execution overview when enabled, cached telemetry otherwise
                    if self.state["enabled"]:
                        overview = await self.binance_client.get_detailed_account_overview()
                    else:
                        overview = await self.binance_client.get_detailed_account_telemetry()
                    self._last_account = overview
                except Exception as exc:
                    logger.warning("BurstGbBot account fetch failed: %s", exc)
                    overview = {"authenticated": False, "error": str(exc), "positions": []}
                    self._last_account = overview

            ex_pos = (overview or {}).get("positions") or []
            is_fresh_overview = bool(overview and overview.get("authenticated") and not overview.get("stale"))
            if is_fresh_overview:
                self._reconcile_positions(ex_pos, allow_clear=True)
                if bool(self.state["positions"]):
                    await self._check_live_exits(ex_pos)

            if need_scan:
                scanner = None
                try:
                    feat = await self.fetch_live_features(force=True)
                    scanner = self._evaluate_scanner(feat, ex_pos)
                    self._schedule_replay_prewarm()
                except Exception as exc:
                    self._last_scan_error = str(exc)
                    logger.warning("BurstGbBot live scan failed: %s", exc)
                if scanner is not None and self.state["enabled"]:
                    try:
                        # Refresh account once if there are actionable signals and overview was missing/stale
                        has_sig = any(ev.get("signal_dir", 0) != 0 for ev in scanner.values())
                        if has_sig and (not overview or not overview.get("authenticated") or overview.get("stale")):
                            try:
                                overview = await self.binance_client.get_detailed_account_overview()
                                self._last_account = overview
                            except Exception:
                                pass
                        if overview is not None:
                            await self._maybe_execute_entries(scanner, overview)
                    except Exception as exc:
                        self._log_event("error", f"Entry evaluation failed: {exc}")
                        self._save_state()
                        logger.warning("BurstGbBot entry execution failed: %s", exc)

    # ---- Public API endpoints ----

    async def get_status(self, *, refresh: bool = False) -> Dict[str, Any]:
        started = time.monotonic()
        before = self.state["strategy_id"]
        status = await self._status(refresh)
        if self.state["strategy_id"] != before:
            return await self.get_status()
        status["saved_configs"] = copy.deepcopy(self.state.get("saved_configs",{}))
        status["defaults"] = {STRATEGY_ID: DEFAULT_CONFIG, **{
            key: hold.config({"strategy_id": key}) for key in hold.IDS
        }}
        status["market_conflicts"] = {
            s: reason for s in ALL_SYMBOLS
            if self.conflict_checker and (reason := self.conflict_checker(s))
        }
        status["tab4_review"] = candidate(self.tab4_bot) if before == STRATEGY_ID else None
        status["hold_ready"] = False
        try:
            # hold_status already obtained and validated this panel. Avoid
            # queueing another disk worker after taking the account snapshot.
            stamp = status.get("last_completed_bar_s") if before in hold.IDS else None
            if not stamp or stamp != int(time.time() // 3600) * 3600:
                panel = await asyncio.to_thread(hold.current)
                stamp = int(panel["close_s"][-1])
            status["hold_ready"] = True
            status["hold_bar_s"] = stamp
        except Exception as exc:
            status["hold_error"] = str(exc)
        # Report the server-side duration so a browser can distinguish time
        # spent waiting for a new snapshot from time the snapshot has aged.
        status["server_elapsed_ms"] = int(1000 * (time.monotonic() - started))
        status["server_time_ms"] = _now_ms()
        status["server_time_kst"] = fmt_kst(status["server_time_ms"] / 1000)
        account = status["account"]
        if account.get("authenticated"):
            age = status["server_time_ms"] - account["timestamp_ms"]
            if not -2000 <= age < 15000:
                account.update(stale=True, cache_age_seconds=age / 1000)
        return status

    async def get_account_status(self) -> Dict[str, Any]:
        """A read-only refresh independent of model fits, scanner locks and replay."""
        started = time.monotonic()
        # The dashboard polls again on failure. Don't wait for a second
        # exchange timeout here. Other callers retain their one retry.
        account = self._account_summary(await self._status_overview(retry=False))
        cfg = self.state["config"]
        now = _now_ms()
        if account["authenticated"]:
            age = now - account["timestamp_ms"]
            account.update(cache_age_seconds=max(0, age) / 1000,
                           stale=account["stale"] or not -2000 <= age < 15000)
        return {
            "success": True,
            "server_time_ms": now,
            "server_elapsed_ms": int(1000 * (time.monotonic() - started)),
            "strategy_id": self.state["strategy_id"],
            "enabled": self.state["enabled"],
            "config": copy.deepcopy(cfg),
            "positions": copy.deepcopy(self.state["positions"]),
            "account": account,
            "safeguards": self._build_safeguards(account, cfg),
        }

    async def _status_overview(self, *, retry=True):
        try:
            overview = await self.binance_client.get_detailed_account_telemetry()
            if overview.get("stale"):
                overview = await self.binance_client.get_detailed_account_overview()
            if retry and not overview.get("authenticated") and str(overview.get("error", "")).endswith("timed out"):
                # One read-only retry after the client's one-second failure
                # cache. Concurrent polls share the same in-flight refresh.
                await asyncio.sleep(1.05)
                overview = await self.binance_client.get_detailed_account_overview()
            if overview.get("authenticated"):
                summary = overview.get("summary") or {}
                fields = ("total_equity_usd", "total_wallet_balance_usd", "available_margin_usd", "total_unrealized_pnl_usd")
                if not isinstance(overview.get("positions"), list) or not overview.get("timestamp") or not all(
                    math.isfinite(float(summary.get(key, "nan"))) for key in fields
                ):
                    raise ValueError("Incomplete Binance account response")
                age = time.time() - overview["timestamp"] / 1000
                if not -2 <= age <= 15:
                    overview = dict(overview, stale=True, cache_age_seconds=age)
            self._last_account = overview
        except Exception as exc:
            overview = {"authenticated": False, "error": str(exc), "positions": []}
        return overview

    async def _status(self, refresh):
        cfg = self.state["config"]
        if self.state["strategy_id"] in hold.IDS:
            return await self.hold_status()

        overview = await self._status_overview()
        ex_pos = overview.get("positions") or [] if overview.get("authenticated") else []
        # Never mutate/clear tracked positions from read-only cached telemetry in get_status!

        now_s = _now_s()
        latest_closed_s = (int(now_s) // 3600) * 3600
        if refresh or self._live_feat is None or self._live_feat_bar_s != latest_closed_s:
            try:
                feat = await self.fetch_live_features(force=refresh)
                self._evaluate_scanner(feat, ex_pos)
                self._schedule_replay_prewarm()
            except Exception as exc:
                self._last_scan_error = str(exc)
        elif self._live_feat is not None:
            self._evaluate_scanner(self._live_feat, ex_pos)

        scanner = {}
        for sym in TRADED_SYMBOLS:
            if sym in self._last_scanner and not self._last_scan_error:
                scanner[sym] = self._last_scanner[sym]
            else:
                scanner[sym] = unavailable_coin_snapshot(sym, cfg, self._last_scan_error or "Loading market data…", source="LIVE")

        acc = self._account_summary(overview)
        model_info = None
        try:
            model_info = bundle_public_summary(self._bundle())
        except Exception as exc:
            model_info = {"error": str(exc)}

        last_bar_s = self._live_feat_bar_s
        return {
            "success": True,
            "strategy_id": STRATEGY_ID,
            "enabled": bool(self.state["enabled"]),
            "venue": "binance_futures",
            "server_time_ms": _now_ms(),
            "server_time_kst": fmt_kst(now_s),
            "last_scan_ms": self._last_scan_ms,
            "last_scan_kst": fmt_kst(self._last_scan_ms / 1000.0) if self._last_scan_ms else None,
            "last_completed_bar_s": last_bar_s,
            "last_completed_bar_kst": fmt_kst(last_bar_s),
            "data_age_seconds": round(max(0.0, now_s - last_bar_s), 1) if last_bar_s else None,
            "scan_error": self._last_scan_error,
            "config": copy.deepcopy(cfg),
            "default_config": copy.deepcopy(DEFAULT_CONFIG),
            "account": acc,
            "scanner": scanner,
            "forming_1h": self._last_forming,
            "positions": copy.deepcopy(self.state["positions"]),
            "reconcile_warnings": copy.deepcopy(self.state.get("reconcile_warnings") or {}),
            "safeguards": self._build_safeguards(acc, cfg),
            "models": model_info,
            "history": list(reversed(self.state["history"][-40:])),
            "events": list(reversed(self.state["events"][-50:])),
        }

    async def configure(self, body: Dict[str, Any]) -> Dict[str, Any]:
        async with self._lock:
            if body.get("strategy_id", STRATEGY_ID)!=self.state["strategy_id"]:
                raise ValueError("Strategy changes require explicit replacement confirmation")
            if self.state["strategy_id"] in hold.IDS and (self.state["enabled"] or self.state["positions"] or self.state.get("pending_order")):
                raise ValueError("Pause Hold and reconcile to flat before changing its live rules")
            merged = dict(self.state["config"])
            if isinstance(body, dict):
                merged.update(body)
            self.state["config"] = (hold.config if self.state["strategy_id"] in hold.IDS else normalize_config)(merged)
            self._log_event("info", "Updated live strategy configuration")
            self._save_state()
        return await self.get_status(refresh=False)

    async def toggle(self, enabled: bool, strategy_id: str = STRATEGY_ID) -> Dict[str, Any]:
        async with self._lock:
            if enabled:
                if self.state["enabled"]:
                    raise ValueError("Already armed")
                if strategy_id != self.state["strategy_id"]:
                    raise ValueError("Active strategy changed. Refresh before arming.")
                if strategy_id in hold.IDS:
                    await self.hold_decisions(self.state["config"])
                    if self.state.get('pending_order'):
                        raise ValueError("Reconcile pending Hold order first")
                # Verify model bundle and exchange filters before arming
                self._bundle()
                overview = await self.binance_client.get_detailed_account_overview()
                if not overview.get("authenticated"):
                    raise ValueError(overview.get("error") or "Binance Futures API not authenticated")
                await self._ensure_exchange_rules(force=True)
                if strategy_id in hold.IDS:
                    verify_account(overview)
                    if differences(overview,self.state["positions"]):
                        raise ValueError("Position mismatch")
                    if not self.state["positions"]:
                        await self.verify_flat(overview)
                        self.state["armed_at_s"] = int(time.time())
                else:
                    self._reconcile_positions(overview.get("positions") or [], allow_clear=True)
                self.state["enabled"] = True
                self._log_event("warn", "Autonomous live trading ARMED (Binance Futures)")
            else:
                self.state["enabled"] = False
                self._log_event("info", "Autonomous live trading PAUSED")
            self._save_state()
        return await self.get_status(refresh=False)

    async def reconcile(self) -> Dict[str, Any]:
        async with self._lock:
            if self.state["strategy_id"] in hold.IDS:
                await self.reconcile_hold()
                if self.state["reconcile_warnings"]:
                    raise ValueError("Review unmatched exchange positions")
                return await self.get_status()
            overview = await self.binance_client.get_detailed_account_overview()
            if not overview.get("authenticated"):
                raise ValueError(overview.get("error") or "Binance Futures API not authenticated")
            self._last_account = overview
            warns = self._reconcile_positions(overview.get("positions") or [], allow_clear=True)
            self._log_event("info", f"Manual reconcile complete ({len(warns)} warning(s))")
            self._save_state()
        return await self.get_status(refresh=True)

    async def flatten(self) -> Dict[str, Any]:
        async with self._lock:
            self.state["enabled"] = False
            self._save_state()
            if self.state["strategy_id"] in hold.IDS:
                await self.reconcile_hold()
                if self.state["reconcile_warnings"]:
                    raise ValueError("Cannot flatten positions with unmatched exchange quantities")
                for sym,pos in list(self.state["positions"].items()):
                    await self.place_hold(sym,-signed(pos),True,int(time.time()),0.,"MANUAL_FLATTEN")
                if self.state["positions"]:
                    raise ValueError("Partial flatten, reconcile remaining inventory")
                return await self.get_status()
            overview = await self.binance_client.get_detailed_account_overview()
            ex_map = {p.get("symbol"): p for p in (overview.get("positions") or [])}
            closed = []
            errors = []
            for sym in list(self.state["positions"].keys()):
                mark = float((ex_map.get(sym) or {}).get("mark_price") or self.state["positions"][sym]["entry_price"])
                try:
                    await self._close_position(sym, "MANUAL_FLATTEN", mark)
                    closed.append(sym)
                except Exception as exc:
                    errors.append(f"{sym}: {exc}")
                    self._log_event("error", f"Manual flatten failed: {exc}", symbol=sym)
            self._log_event("warn", f"Emergency flatten complete (closed: {closed or 'none'}) — bot paused")
            self._save_state()
            if errors:
                raise RuntimeError("; ".join(errors))
        return await self.get_status(refresh=True)

    async def run_replay(
        self,
        *,
        days: int = 14,
        fee_bps: Optional[float] = None,
        config_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        days_c = max(1, min(30, int(days)))
        strategy = (config_override or {}).get('strategy_id',self.state['strategy_id'])
        if strategy not in (STRATEGY_ID, *hold.IDS):
            raise ValueError("Unknown strategy")
        stored = self.state["config"] if strategy==self.state["strategy_id"] else self.state.get("saved_configs",{}).get(strategy,{})
        merged = dict(stored)
        if strategy in hold.IDS:
            cfg = hold.config({**merged, **(config_override or {}), "strategy_id": strategy})
            fee = fee_bps if fee_bps is not None else cfg['fee_bps']
            async with self._hold_replay_lock:
                panel = await asyncio.to_thread(hold.current)
                key = (int(panel["close_s"][-1]), cfg, days_c, fee)
                if self._hold_replay_cache and self._hold_replay_cache[0]==key:
                    return self._hold_replay_cache[1]
                # A paper calculation must neither lock live decisions nor
                # evict their one-hour cache. Drop its arrays after replay.
                def simulate():
                    decisions = hold.decide(panel, cfg, days_c)
                    return hold.replay(panel, decisions, cfg, days_c, fee)
                result = await asyncio.to_thread(simulate)
                self._hold_replay_cache = (key,result)
                return result
        if isinstance(config_override, dict):
            merged.update(config_override)
        cfg = normalize_config(merged)
        feat = await self.fetch_replay_features(days_c)
        bundle = self._bundle()
        return await asyncio.to_thread(run_paper_replay, feat, bundle, cfg, days=days_c, fee_bps=fee_bps)
