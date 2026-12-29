"""Hold execution, owned by the existing Burst bot lock, state file and terminal auth."""

import asyncio
import copy
import math
import time
import uuid
from decimal import Decimal

from . import burst_gb_strategy as gb
from . import burst_handover as handover
from . import burst_hold as hold


def signed(p):
    return p["qty"] * (1 if p["side"] == "LONG" else -1)


def verify_account(account):
    if (
        not account
        or not account.get("authenticated")
        or account.get("stale")
        or account.get("can_trade") is False
    ):
        raise ValueError("Fresh authenticated Binance account required")
    ts = int(account.get("timestamp") or 0)
    if not -2 <= time.time() - ts / 1000 <= 15 or not isinstance(account.get("positions"), list):
        raise ValueError("Incomplete or expired account snapshot")
    summary = account.get("summary") or {}
    for key in ("total_equity_usd", "available_margin_usd"):
        if not math.isfinite(float(summary.get(key, "nan"))):
            raise ValueError("Balance unavailable")
    for row in account["positions"]:
        if not all(
            math.isfinite(float(row.get(key, "nan"))) for key in ("position_amt", "notional", "mark_price")
        ):
            raise ValueError("Incomplete position data")
        if row["position_amt"] and (not row["notional"] or row["mark_price"] <= 0):
            raise ValueError("Invalid position quote")


def differences(account, tracked):
    live = {p["symbol"]: float(p["position_amt"]) for p in account["positions"] if p["position_amt"]}
    return {
        s: "Position differs from tracked quantity. Resolve before trading."
        for s in hold.SYMBOLS
        if abs(live.get(s, 0) - (signed(tracked[s]) if s in tracked else 0)) > 1.0e-8
    }


class HoldExecution:
    async def hold_decisions(self, c, days=1):
        async with self._hold_lock:
            panel = await asyncio.to_thread(hold.current)
            if self._hold_cache:
                p, config, span, result = self._hold_cache
                if panel is p and c == config and span == days:
                    return p, result
            decisions = await asyncio.to_thread(hold.decide, panel, c, days)
            self._hold_cache = (panel, copy.deepcopy(c), days, decisions)
            return panel, decisions

    async def verify_flat(self, account):
        verify_account(account)
        if self.state["positions"] or self.state.get("pending_order") or differences(account, {}):
            raise ValueError("Switch requires flat Burst markets and no unresolved order")
        if (
            float(account["summary"]["total_equity_usd"]) <= 20
            or float(account["summary"]["available_margin_usd"]) < 10
        ):
            raise ValueError("Insufficient account equity or available margin")
        # All three reads are independent. Run them within the same account
        # freshness window and reject the switch on any missing or failed read.
        regular, conditional, mode = await asyncio.gather(*(
            self.binance_client.request("GET", "/fapi/v1/" + route, signed=True)
            for route in ("openOrders", "openAlgoOrders", "positionSide/dual")
        ))
        for orders in (regular, conditional):
            if not isinstance(orders, list) or any(
                not isinstance(o, dict) or not o.get("symbol") or o["symbol"] in hold.SYMBOLS for o in orders
            ):
                raise ValueError("Resolve working orders in Burst markets before switching")
        if not isinstance(mode, dict) or mode.get("dualSidePosition") is not False:
            raise ValueError("Hold requires verified one-way position mode")
        verify_account(account)

    async def replace_strategy(self, body):
        """The only path that changes a configured strategy. No orders in this method."""
        async with self._lock:
            target = body.get("strategy_id")
            old = self.state["strategy_id"]
            if (
                target not in (gb.STRATEGY_ID, *hold.IDS)
                or target == old
                or body.get("replace_strategy") != old
                or body.get("confirm_live_trading") is not True
                or body.get("enabled") is not True
                or not isinstance(body.get("config"), dict)
            ):
                raise ValueError("Refresh and explicitly confirm the current strategy replacement")
            if body["config"].get("strategy_id", target) != target:
                raise ValueError("Replay strategy differs from requested strategy")
            cfg = (hold.config(dict(body["config"], strategy_id=target))
                   if target in hold.IDS else gb.normalize_config(body["config"]))
            if not cfg["enabled_coins"]:
                raise ValueError("Select at least one market")
            if any(body["config"].get(k) != v for k, v in cfg.items() if k != "strategy_id"):
                raise ValueError("Run a fresh replay with valid settings before switching")
            if target in hold.IDS:
                await self.hold_decisions(cfg)
            else:
                self._bundle()
                feat = await self.fetch_live_features(force=True)
                if int(feat["close_s"][-1]) != int(time.time() // 3600) * 3600:
                    raise ValueError("HistGB candle is stale")
            rules = await self._ensure_exchange_rules(force=True)
            for s in cfg["enabled_coins"]:
                if s not in rules:
                    raise ValueError(f"{s} filters unavailable")
            if "archive_tab4" in body or "confirm_archive_tab4" in body:
                review = body.get("archive_tab4")
                if (
                    target not in hold.IDS
                    or body.get("confirm_archive_tab4") is not True
                    or not review
                    or not isinstance(review, dict)
                    or self.tab4_bot is None
                    or review.get("symbol") not in cfg["enabled_coins"]
                    or review != handover.candidate(self.tab4_bot)
                ):
                    raise ValueError("Refresh and separately confirm the paused Tab 4 entry")
                async with self.tab4_bot.lock:
                    proof = await handover.prove_closed(self.tab4_bot, review)
                    await self._finish_switch(cfg, target, review, proof)
            else:
                await self._finish_switch(cfg, target)
        return await self.get_status()

    async def _finish_switch(self, cfg, target, review=None, proof=None):
        await self.verify_flat(await self.binance_client.get_detailed_account_overview())
        final = await self.binance_client.get_detailed_account_overview()
        verify_account(final)
        if differences(final, {}):
            raise ValueError("Markets changed during activation")
        if target in hold.IDS:
            hold.current()

        # No awaits between checking ownership and persisting the two locked states.
        previous = copy.deepcopy(self.state)
        old = previous["strategy_id"]
        sibling = self.tab4_bot if review else None
        original = sibling.state if sibling else None
        wrote_pause = False
        try:
            if sibling:
                sibling.state = handover.archive_state(sibling, review, proof)
            for symbol in cfg["enabled_coins"]:
                conflict = self.conflict_checker(symbol) if self.conflict_checker else None
                if conflict:
                    raise ValueError(conflict)
            if sibling:
                # Even a crash between writes must not free BTC for the outgoing bot.
                self.state["enabled"] = False
                self._save_state()
                wrote_pause = True
                sibling._save()
                self._log_event(
                    "info",
                    "Archived verified flat Tab 4 entry. Original fill retained.",
                    symbol=review["symbol"],
                )
            self.state.setdefault("saved_configs", {})[old] = self.state["config"]
            self.state.update(
                strategy_id=target,
                config=cfg,
                enabled=True,
                reconcile_warnings={},
                last_traded_bar_s={},
                armed_at_s=int(time.time()),
                hold_step=0,
            )
            self._log_event("warn", f"Switched from {old} to {target}. Waiting for the next completed hour.")
            self._save_state()
            self._last_scan_error = None
        except Exception:
            self.state = previous
            if sibling:
                sibling.state = original
                if wrote_pause:
                    try:
                        sibling._save()
                        self._save_state()
                    except Exception:
                        self.state["enabled"] = False
                        raise
            raise

    async def hold_status(self):
        c = self.state["config"]
        error = self._last_scan_error
        scanner = {}
        stamp = None
        try:
            p, d = await self.hold_decisions(c)
            stamp = int(p["close_s"][-1])
        except (ValueError, OSError, RuntimeError, ArithmeticError, KeyError) as exc:
            error = str(exc)
        # Collect balances after a cold hourly fit so model work cannot age
        # a fresh account snapshot past the execution deadline.
        overview = await self._status_overview()
        acc = self._account_summary(overview)
        now = time.time()
        if stamp and stamp == int(now // 3600) * 3600:
            try:
                scanner = hold.scanner(p, d, c, self.state["positions"], "LIVE")
            except (ValueError, OSError, RuntimeError, ArithmeticError, KeyError) as exc:
                error = str(exc)
        elif stamp:
            error = "Awaiting the latest completed hour"
        pending = self.state.get("pending_order")
        if pending:
            error = f"{pending['symbol']} order outcome unresolved. Use Reconcile before trading."
        return {
            "success": True,
            "strategy_id": c["strategy_id"],
            "enabled": self.state["enabled"],
            "venue": "binance_futures",
            "server_time_ms": int(1000 * now),
            "server_time_kst": gb.fmt_kst(now),
            "last_scan_ms": int(1000 * now),
            "last_scan_kst": gb.fmt_kst(now),
            "last_completed_bar_s": stamp,
            "last_completed_bar_kst": gb.fmt_kst(stamp),
            "data_age_seconds": round(now - stamp, 1) if stamp else None,
            "scan_error": error,
            "config": copy.deepcopy(c),
            "default_config": hold.config({"strategy_id": c["strategy_id"]}),
            "account": acc,
            "scanner": scanner,
            "forming_1h": {},
            "models": {},
            "positions": copy.deepcopy(self.state["positions"]),
            "reconcile_warnings": self.state.get("reconcile_warnings", {}),
            "safeguards": self._build_safeguards(acc, c),
            "events": self.state["events"][-50:][::-1],
            "history": self.state["history"][-40:][::-1],
        }

    def settle_hold(self, resp):
        job = self.state["pending_order"]
        sym = job["symbol"]
        if (
            resp.get("side") != ("BUY" if job["buy"] else "SELL")
            or resp.get("clientOrderId") != job["cid"]
            or resp.get("symbol") != sym
            or resp.get("status") not in ("FILLED", "EXPIRED", "CANCELED", "REJECTED")
        ):
            raise ValueError(f"{sym} order not final. Reconcile before trading.")
        n = float(resp["executedQty"])
        px = float(resp.get("avgPrice") or 0)
        if (
            not 0 <= n <= job["qty"] + 1.0e-10
            or (n and not 0 < px < math.inf)
            or (not n and resp["status"] == "FILLED")
        ):
            raise ValueError("Invalid execution detail")
        when = int(resp.get("updateTime") or time.time() * 1000)
        positions = self.state["positions"]
        prev = positions.get(sym)
        if n and job["reduce"]:
            if not prev or n > prev["qty"] + 1.0e-9:
                raise ValueError("Unexpected reduction")
            price = prev["entry_price"]
            ret = (px / price - 1) * (100 if prev["side"] == "LONG" else -100)
            rec = dict(
                prev,
                symbol=sym,
                qty=n,
                exit_time_ms=when,
                entry_kst=gb.fmt_kst(prev["entry_time_ms"] / 1000),
                exit_kst=gb.fmt_kst(when / 1000),
                exit_price=px,
                reason=job["reason"],
                return_pct=ret,
                order_id=resp.get("orderId"),
            )
            self.state["history"] = (self.state["history"] + [rec])[-100:]
            prev["qty"] = round(prev["qty"] - n, 10)
            if prev["qty"] < 1.0e-10:
                del positions[sym]
        elif n:
            was = prev["qty"] if prev else 0.0
            avg = (px * n + was * (prev or {}).get("entry_price", px)) / (was + n)
            positions[sym] = {
                "side": "LONG" if job["buy"] else "SHORT",
                "qty": round(was + n, 10),
                "entry_price": avg,
                "entry_time_ms": (prev or {}).get("entry_time_ms", when),
                "order_id": resp.get("orderId"),
                "target_weight": job["weight"],
                "model_set": self.state["strategy_id"],
                "bar_close_s": job["bar"],
            }
        self._log_event(
            "trade" if n else "warn", f"{job['reason']} · {resp['status']} · {n:g} @ {px:g}", symbol=sym
        )
        self.state.pop("pending_order")
        self._save_state()

    async def place_hold(self, sym, delta, reduce, bar, weight, reason):
        if self.state.get("pending_order"):
            raise ValueError("Resolve pending order before trading")
        cid = "bhold_" + uuid.uuid4().hex[:20]
        self.state["pending_order"] = {
            "cid": cid,
            "symbol": sym,
            "qty": abs(delta),
            "buy": delta > 0,
            "reduce": reduce,
            "weight": weight,
            "reason": reason,
            "bar": bar,
        }
        self._save_state()
        # An interrupted request remains pending even across restarts.
        result = await self.binance_client.create_order(
            symbol=sym,
            side="BUY" if delta > 0 else "SELL",
            quantity=format(Decimal(str(abs(delta))), "f"),
            order_type="MARKET",
            reduce_only=reduce,
            client_order_id=cid,
        )
        self.settle_hold(result)

    async def reconcile_hold(self):
        pending = self.state.get("pending_order")
        if pending:
            resp = await self.binance_client.request(
                "GET",
                "/fapi/v1/order",
                {"symbol": pending["symbol"], "origClientOrderId": pending["cid"]},
                signed=True,
            )
            self.settle_hold(resp)
        snapshot = await self.binance_client.get_detailed_account_overview()
        verify_account(snapshot)
        self.state["reconcile_warnings"] = differences(snapshot, self.state["positions"])
        self._save_state()
        return snapshot

    async def tick_hold(self):
        if self.state.get("pending_order") or not (self.state["enabled"] or self.state["positions"]):
            return
        # Signals are evaluated at the hour. Execution starts on the next 5m boundary.
        now = int(time.time())
        step = now // 300 * 300 - 300
        bar = step // 3600 * 3600
        if step <= self.state.get("hold_step", 0):
            return
        if step != bar and not self.state["positions"]:
            return
        c = self.state["config"]
        p, d = await self.hold_decisions(c)
        i = int(p["close_s"].searchsorted(bar))
        if i >= len(p["close_s"]) or p["close_s"][i] != bar:
            raise ValueError("Missing Hold hour")
        targets = {}
        for j, sym in enumerate(hold.SYMBOLS):
            w, l, s = hold.intent(d, i, j, (step - bar) // 300)
            pos = self.state["positions"].get(sym)
            first = int(d["start"][i, j])
            # A new deployment never inherits an old signal as a fresh order.
            fresh = first >= 0 and int(p["close_s"][first]) > self.state.get("armed_at_s", 0)
            if not pos and (not w or step != bar or not self.state["enabled"] or not fresh):
                continue
            if pos and step != bar and w:
                turn = "turn_side" in d and d["turn_side"][i, j] != 0
                watch = (c["use_turn_tp"] or c["use_turn_sl"]) if turn else c["use_take_profit"]
                if not watch:
                    continue
                candles = await self._get_klines_paginated(sym, "5m", 14)
                prices, _ = gb.parse_raw_klines(candles, 300, step)
                ref = p["C1"][first, j]
                side = int(d["turn_side"][i, j]) if turn else (1 if d["raw"][first, j] > 0 else -1)
                moves = (side * (prices[a][3] / ref - 1) for a in range(bar, step, 300))
                if turn:
                    if not any(hold.turns.hit(move, c) for move in moves):
                        continue
                elif not any(move * 100 >= c["tp_pct"] - 1.0e-10 for move in moves):
                    continue
                w = 0.0
            label = "Turn" if "turn_side" in d and d["turn_side"][i, j] else "Breakout"
            targets[sym] = (w, l, s, fresh, label)
        if not targets:
            self.state["hold_step"] = step
            return
        rules = await self._ensure_exchange_rules()
        account = await self.binance_client.get_detailed_account_overview()
        verify_account(account)
        warns = differences(account, self.state["positions"])
        self.state["reconcile_warnings"] = warns
        if warns:
            # Never touch a mismatched or externally owned market.
            # Unaffected reductions still need to work.
            targets = {s: v for s, v in targets.items() if s not in warns and s in self.state["positions"]}
        acc = self._account_summary(account)
        equity, avail = acc["equity_usd"], acc["available_margin_usd"]
        if equity <= 0:
            raise ValueError("No positive equity")
        cap = max(0.0, equity * c["max_gross_leverage"] - acc["gross_notional_usd"])
        marks = {a["symbol"]: a["mark_price"] for a in account["positions"]}
        # Reserve a step before any order. Retrying a partially completed batch is unsafe.
        self.state["hold_step"] = step
        self._save_state()
        for sym, (weight, l, s, fresh, label) in targets.items():
            if sym not in rules:
                continue
            pos = self.state["positions"].get(sym)
            old = signed(pos) if pos else 0.0
            cur = old * marks.get(sym, 0) / equity
            goal = hold.desired(cur, weight, l, s, c["tolerance_pct"])
            if goal == cur:
                continue
            reducing = abs(goal) < abs(cur)
            if not reducing and (
                warns or not fresh or not self.state["enabled"] or step != bar or equity <= 20 or cap <= 0
            ):
                continue
            if not reducing and self.conflict_checker and self.conflict_checker(sym):
                self._log_event("warn", self.conflict_checker(sym), symbol=sym)
                continue
            lot, minimum, notional = rules[sym]
            if not goal:
                delta = -old
            else:
                bid, ask, _ = await self._book_quote(sym, c["max_book_spread_bps"])
                price = ask if goal > cur else bid
                usd = abs(goal - cur) * equity
                if not reducing:
                    usd = min(usd, cap, max(0, c["per_coin_cap"] * equity - abs(old) * price))
                qty = float(self._quantize_qty(usd, price, lot, minimum, notional))
                if not qty:
                    continue
                if reducing:
                    qty = min(qty, abs(old))
                else:
                    if avail < max(10.0, qty * price / c["exchange_leverage"] * 1.25):
                        continue
                    if self._leverage_set.get(sym) != c["exchange_leverage"]:
                        await self.binance_client.set_margin_type(sym, "CROSSED")
                        response = await self.binance_client.set_leverage(sym, c["exchange_leverage"])
                        if int(response.get("leverage", 0)) != c["exchange_leverage"]:
                            raise ValueError("Exchange leverage unavailable")
                        self._leverage_set[sym] = c["exchange_leverage"]
                    avail -= qty * price / c["exchange_leverage"]
                    cap -= qty * price
                delta = qty if goal > cur else -qty
            verify_account(account)
            if int(time.time() // 300) * 300 != step + 300:
                break
            await self.place_hold(
                sym,
                delta,
                reducing,
                bar,
                weight,
                "Release" if goal == 0 else "Adjust" if old else label,
            )
