"""Forward-only Inventory Carry paper portfolios. No exchange clients."""
from __future__ import annotations

import copy
import json
import logging
import math
import os
import threading
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from .upbit_inventory_carry import (
    InventoryCarryConfig, InventoryCarryTracker, PASS, WAITING, OFF,
    _extract_two_way_quotes, _format_kst, evaluate_carry_candidates,
)
from .upbit_transfer_loop import TransferLoop
from .upbit_sequential import SequentialTransfer
from .upbit_relative_rotation import DEFAULTS as ROTATION_DEFAULTS, RotationScan

log = logging.getLogger("skhynix-daemon")
ARMS = ("four", "basket", "rotation", "basket_rotation")
BASKETS = ("basket", "basket_rotation")
ROTATIONS = ("rotation", "basket_rotation")
# Measurement only, never gates an entry or exit.
SPIKE_PREMIUM_PCT = 0.50
RULE_KEYS = (
    "use_min_funding_8h", "min_funding_8h_pct", "use_max_entry_premium",
    "max_entry_premium_pct", "use_take_profit", "take_profit_spread_pct",
    "use_funding_bleed_exit", "funding_bleed_exit_8h_pct", "reentry_cooldown_sec",
    "funding_exit_lead_min", "funding_exit_immediate_pct",
)
BASKET_DEFAULTS = {
    "min_funding_8h_pct": -0.05, "max_entry_premium_pct": 0.25,
    "ticket_usd": 10.0, "weight_spikes": True, "use_spike_budget": True,
    "use_funding_budget": True, "funding_budget_pct": 0.20,
}


def trial_rules(key, edits):
    """Only experiment parameters are editable. Each arm always starts flat at $500 + $500."""
    defaults = asdict(InventoryCarryConfig())
    rules = {k: defaults[k] for k in RULE_KEYS}
    if key in ROTATIONS:
        rules.update(ROTATION_DEFAULTS)
    if key in BASKETS:
        rules.update(BASKET_DEFAULTS)
        rules["use_max_entry_premium"] = defaults["use_max_entry_premium"]
    if not isinstance(edits, dict) or set(edits) - rules.keys():
        raise ValueError("Unknown trial settings")
    for k, v in edits.items():
        if isinstance(rules[k], bool):
            if not isinstance(v, bool):
                raise ValueError(f"Expected switch for {k}")
        elif type(v) not in (int, float) or not math.isfinite(v):
            raise ValueError(f"Expected a number for {k}")
        rules[k] = v
    normalized = asdict(InventoryCarryConfig.from_dict(rules))
    for k in RULE_KEYS:
        if normalized[k] != rules[k]:
            raise ValueError(f"Invalid range or precision for {k}")
    if key in BASKETS and not (1 <= rules["ticket_usd"] <= 500 and 0.01 <= rules["funding_budget_pct"] <= 5):
        raise ValueError("Invalid ticket or funding budget")
    if key in ROTATIONS:
        for name, lo, hi, precision in (("baseline_scans", 1, 4320, 0), ("funding_hours", 1, 72, 0),
                                        ("min_discount_pct", -5, 5, 3), ("min_rotation_pct", 0, 10, 3)):
            n = rules[name]
            if not lo <= n <= hi or n != round(n, precision):
                raise ValueError(f"Invalid range or precision for {name}")
    return rules


def basket_candidates(rows, insights, config, rules, history, depth=None):
    """Use only previously completed spikes. A peak is a screening proxy, never booked income."""
    # The public insights restrict profiles to 20 symbols. Include all completed events.
    if history:
        peaks = defaultdict(list)
        for event in history:
            peaks[event["symbol"]].append(float(event["peak_net_pct"]))
        profiles = [dict(symbol=s, count=len(v), avg_peak_net_pct=sum(v)/len(v), peak_net_pct=max(v))
                    for s, v in peaks.items()]
        insights = dict(insights, symbol_profiles=profiles)
    def weight(n):
        return 1 + n / (1 + n) if rules["weight_spikes"] else 1

    if depth is not None:
        counts = {p["symbol"]: p["count"] for p in insights.get("symbol_profiles", [])}
        rows = depth.signal_rows(rows, lambda s: rules["ticket_usd"] * weight(counts.get(s, 0)))
    candidates = evaluate_carry_candidates(rows, insights, config)
    hours = max(8.0, float(insights.get("data_span_hours") or 0))
    for c in candidates:
        count = c["hist_spikes"]
        c["size_weight"] = weight(count)
        if depth is None:
            c["signal_ticket_usd"] = rules["ticket_usd"] * c["size_weight"]
        # Cap each historical opportunity at the intended harvest. Ignore negative room.
        room = max(0, c["hist_avg_peak_pct"] - max(0, c["entry_premium_pct"]) - c["rt_fee_pct"])
        credit = (min(config.take_profit_spread_pct, room) if config.use_take_profit else room) * count * 8 / hours
        rate = c["funding_8h_pct"]
        status = OFF
        if rules["use_spike_budget"]:
            status = "UNAVAILABLE" if rate is None else PASS if rate >= -credit else WAITING
        if status == PASS and rate < 0 and count:
            c["max_funded_premium_pct"] = c["hist_avg_peak_pct"] - c["rt_fee_pct"] + rate * hours / (count * 8)
        c["conditions"]["spike_budget"] = {
            "value": rate, "threshold": round(-credit, 6), "status": status,
        }
        c["entry_signal"] = c["entry_signal"] and status in (PASS, OFF)
    return candidates


def _metrics():
    return dict(peak=1000.0, max_dd_pct=0.0, closed=0, wins=0, captured=0,
                covered=0, signals=0, deployed_sum=0.0, fills=0)


class CarryComparison:
    """Synchronized portfolios, stored together, independent of the standalone tracker."""

    def __init__(self, path: Optional[Path] = None, *, with_transfer=False, with_sequential=False):
        self.with_sequential = with_sequential
        self.with_transfer = with_transfer or with_sequential
        self.path = path
        self.lock = threading.RLock()
        self.error = None
        self._new({})
        if path and path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                self._new(data["rules"])
                saved = set(data["ledgers"])
                if (saved not in (set(ARMS[:2]), set(ARMS[:3]), set(ARMS))
                        or saved != set(data["rules"]) or saved != set(data["stats"])):
                    raise ValueError("Incomplete carry checkpoint")
                self.stats.update(data["stats"])
                if "rotation" in saved:
                    self.offsets = data["offsets"]
                    self.rotation_spike_start = data["rotation_spike_start"]
                    self.previous_matched = data["matched"]
                if "basket_rotation" in saved:
                    self.matched = data["matched"]
                    self.previous_matched = data["previous_matched"]
                    self.basket_offsets = data["basket_offsets"]
                    self.basket_spike_start = data["basket_spike_start"]
                if data.get("transfer") is not None:
                    self.with_transfer = True
                    self.transfer = TransferLoop(data["transfer"]["rules"], data["transfer"]["state"])
                    self.five_matched = data["five_matched"]
                if data.get("sequential") is not None:
                    if not data.get("transfer"):
                        raise ValueError("Missing fifth portfolio")
                    self.with_sequential = True
                    seq = data["sequential"]
                    self.sequential = SequentialTransfer(seq["rules"], seq["state"])
                    self.six_matched = data["six_matched"]
                self.active = data["active"]
                self.spikes = data["spikes"]
                self.curve = data["curve"]
                self.last_ms = data["last_ms"]
                for key, book in self.books.items():
                    if key not in saved:
                        continue  # Start new portfolios on the next scan.
                    book.restore_state(data["ledgers"][key])
                    if book.last_eval_ms != self.last_ms or book.config != InventoryCarryConfig.from_dict(self.rules[key]):
                        raise ValueError("Mismatched carry checkpoint")
                if self.last_ms and self.books["four"].started_at_ms != self.books["basket"].started_at_ms:
                    raise ValueError("Mismatched start")
            except Exception:
                self.error = "Comparison checkpoint unavailable. Original paper tracker unaffected."
                log.exception("Unable to restore carry ledgers")

    def _new(self, settings):
        rules = {k: trial_rules(k, settings.get(k, {})) for k in ARMS[:3]}
        # During migration inherit the active basket and only the switch-specific
        # settings from Rotation. Never inherit the four-slot premium or funding filters.
        inherited = dict(rules["basket"])
        inherited.update({k: rules["rotation"][k] for k in ROTATION_DEFAULTS if k not in RULE_KEYS})
        rules["basket_rotation"] = trial_rules("basket_rotation", {**inherited, **settings.get("basket_rotation", {})})
        self.transfer = TransferLoop(settings.get("transfer")) if self.with_transfer else None
        self.five_matched = None
        self.sequential = SequentialTransfer(settings.get("sequential")) if self.with_sequential else None
        self.six_matched = None
        self.rules = rules
        self.books = {k: InventoryCarryTracker(storage_path=None) for k in ARMS}
        self.stats = {k: _metrics() for k in ARMS}
        self.offsets = {}
        self.basket_offsets = {}
        self.matched = None
        self.previous_matched = None
        self.rotation_spike_start = 0
        self.basket_spike_start = 0
        self.active = {}
        self.spikes = 0
        self.curve = []
        self.last_ms = 0
        self.current = None
        for key, book in self.books.items():
            book.config = InventoryCarryConfig.from_dict(rules[key])

    def _save(self):
        if not self.path:
            return
        state = dict(rules=self.rules, stats=self.stats, active=self.active, spikes=self.spikes,
                     offsets=self.offsets, matched=self.matched, rotation_spike_start=self.rotation_spike_start,
                     basket_offsets=self.basket_offsets, previous_matched=self.previous_matched,
                     basket_spike_start=self.basket_spike_start,
                     curve=self.curve, last_ms=self.last_ms, five_matched=self.five_matched,
                     six_matched=self.six_matched,
                     sequential=dict(rules=self.sequential.rules, state=self.sequential.s) if self.sequential else None,
                     transfer=dict(rules=self.transfer.rules, state=self.transfer.s) if self.transfer else None,
                     ledgers={k: b.export_state() for k, b in self.books.items()})
        temp = self.path.with_suffix(".tmp")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp.write_text(json.dumps(state, allow_nan=False, separators=(",", ":")), encoding="utf-8")
        os.replace(temp, self.path)

    def restart(self, settings, expected_start_ms):
        with self.lock:
            if self.error or not self.current or self.current["started_at_ms"] != expected_start_ms:
                raise ValueError("Refresh the comparison before starting a new run")
            if not isinstance(settings, dict) or set(settings) != set(self.current["rules"]):
                raise ValueError("All paper portfolios are required")
            # Commit the replacement before retiring the current comparison in memory.
            fresh = CarryComparison(with_transfer=self.with_transfer, with_sequential=self.with_sequential)
            fresh._new(settings)
            fresh.path = self.path
            fresh._save()
            self._new(settings)

    def held_symbols(self):
        with self.lock:
            held = set().union(*(book.open_positions for book in self.books.values()))
            if self.transfer:
                held.update(self.transfer.s["positions"])
            if self.sequential and self.sequential.s["active"]:
                held.add(self.sequential.s["active"]["symbol"])
            return held

    def snapshot(self):
        # Only complete snapshots are published. Serve the last one while
        # the scanner is gathering deeper quotes instead of blocking the API.
        latest = self.current
        if self.error:
            return {"ok": False, "error": self.error}
        return latest or {"ok": False, "error": "Waiting for a synchronized scan"}

    def update(self, rows, insights, now_ms, active_spikes=None, extra_rows=(), history=(), expected_books=None, depth=None, transfer_market=None):
        with self.lock:
            if self.error or now_ms <= self.last_ms:
                return
            try:
                self._advance(rows, insights or {}, now_ms, active_spikes, extra_rows, history, expected_books, depth, transfer_market)
                self._save()
            except Exception:
                self.error = "Comparison paused after a processing or checkpoint error."
                log.exception("Carry comparison failed")

    def _advance(self, rows, insights, now_ms, active_spikes, extra_rows, history, expected_books, depth, transfer_market):
        # A fallback ticker is never an executable quote. Fetch extra books for exits only.
        def quoted(row):
            return row.get("used_orderbook") and row.get("upbit_buy_vwap_krw") and _extract_two_way_quotes(row)
        quotes = {r["symbol"]: q for r in rows if (q := quoted(r))}
        universe = [r for r in rows if r["symbol"] in quotes]
        marks = {r["symbol"]: q for r in extra_rows if (q := quoted(r))}
        for key, book in self.books.items():
            if not book.last_eval_ms:
                book.reset(now_ms=now_ms)
                if key == "rotation":
                    self.rotation_spike_start = self.spikes
                elif key == "basket_rotation":
                    self.basket_spike_start = self.spikes
        if not self.last_ms:
            self.curve = [[now_ms, 0, 0]]
        cfg = self.books["four"].config
        ticket = min(cfg.upbit_capital_usd, cfg.hedge_capital_usd * cfg.hedge_leverage) / cfg.max_positions
        control_rows = depth.signal_rows(universe, lambda sym: ticket) if depth is not None else universe
        control = evaluate_carry_candidates(control_rows, insights, cfg)
        reference = {**marks, **quotes}
        if active_spikes is None:
            # The transfer recorder requires working wallets. Hedged inventory needs no transfer.
            # A missing book cannot end a spike and then manufacture another on reconnect.
            active_spikes = {s: now_ms for s in self.active if s not in quotes}
            for c in control:
                if c["all_safeguards_pass"] and quotes[c["symbol"]]["exit_premium_pct"] >= SPIKE_PREMIUM_PCT:
                    active_spikes[c["symbol"]] = now_ms
        spike_starts = self._observe_spikes(active_spikes)
        rotation_book = self.books["rotation"]
        scan = RotationScan(self.rules["rotation"], self.offsets)
        paired = (depth.signal_rows(universe, lambda sym: ticket, paired=True)
                  if depth is not None else universe)
        ranked = scan.rank(paired, insights, rotation_book.config, now_ms)
        hybrid = self.books["basket_rotation"]
        basket_scan = RotationScan(self.rules["basket_rotation"], self.basket_offsets)
        basket_ranked = basket_candidates(universe, insights, hybrid.config, basket_scan.rules, history, depth)
        basket_scan.measure(basket_ranked, now_ms, depth)
        if depth is not None:
            # Quote planning follows independent signal generation. A holding in
            # another paper portfolio cannot exclude a rotation candidate.
            positions = [p for book in self.books.values() for p in book.open_positions.values()]
            if self.transfer:
                positions.extend(dict(symbol=p["symbol"], qty=p["qty"], perp_source="BINANCE_FUT_BOOK")
                                 for p in self.transfer.s["positions"].values())
            replacements = scan.replacements(ranked, rotation_book, now_ms)
            if hybrid.open_positions:
                replacements.extend(basket_scan.replacements(basket_ranked, hybrid, now_ms))
            depth.prepare(positions, replacements)
        results = {}
        for key, book in self.books.items():
            rules = self.rules[key]
            rotation = None
            if key == "rotation":
                rotation, candidates = scan, ranked
            elif key == "basket_rotation":
                rotation, candidates = basket_scan, basket_ranked
            elif key == "basket":
                candidates = basket_candidates(universe, insights, book.config, rules, history, depth)
            else:
                candidates = control
            if depth is None:
                for c in candidates:
                    c.update(quotes[c["symbol"]])
            budget = rules.get("funding_budget_pct") if rules.get("use_funding_budget") else None
            book.process_candidates(candidates, now_ms, exit_marks=reference, depth=depth,
                                    basket_ticket_usd=rules.get("ticket_usd"), funding_budget_pct=budget,
                                    rotation=rotation)
            results[key] = self._result(key, book, candidates, reference, budget, now_ms, depth is not None)
            if rotation:
                results[key]["median_pct"] = rotation.market
                results[key]["switch_count"] = self.stats[key].get("switches", 0)
                for p in results[key]["open_positions"]:
                    p["rotation"] = rotation.check(p["symbol"])

        self.last_ms = now_ms
        four, basket = results["four"], results["basket"]
        valid = not (four["stale_symbols"] or basket["stale_symbols"])
        point = [now_ms, four["net_if_closed_usd"], basket["net_if_closed_usd"]]
        if valid and (len(self.curve) == 1 or now_ms - self.curve[-1][0] >= 300_000):
            self.curve.append(point)
            self.curve = self.curve[-288:]
        curve = self.curve.copy()
        if valid and point != curve[-1]:
            curve.append(point)
        start = self.books["four"].started_at_ms
        matched = self._matched_result(results, now_ms, ARMS, self.matched)
        previous = (self._matched_result(results, now_ms, ARMS[:3], self.previous_matched)
                    if self.previous_matched is not None else None)
        public_rules = dict(self.rules)
        four_matched, transfer_error = None, None
        if self.transfer:
            public_rules["transfer"] = self.transfer.rules
            four_matched, matched = matched, None
            try:
                # A bad route or book must not interrupt the original portfolios
                # or mutate their last published snapshot.
                trial = TransferLoop(self.transfer.rules, copy.deepcopy(self.transfer.s))
                ready = all(not results[k]["stale_symbols"] for k in ARMS)
                market = transfer_market or {}
                results["transfer"] = trial.advance(market, history, now_ms, depth=depth,
                                                     allow_stock=ready or self.five_matched is not None)
                matched = self._matched_result(results, now_ms, ARMS+("transfer",), self.five_matched)
                self.transfer = trial
            except Exception:
                results.pop("transfer", None)
                transfer_error = "Transfer loop unavailable on this scan. Retrying."
                log.exception("Paper transfer simulation failed")
        five_matched, sequential_error = None, None
        if self.sequential:
            public_rules["sequential"] = self.sequential.rules
            five_matched, matched = matched, None
            try:
                trial = SequentialTransfer(self.sequential.rules, copy.deepcopy(self.sequential.s))
                ready = five_matched and five_matched["changes"]["transfer"] is not None
                results["sequential"] = trial.advance(transfer_market or {}, now_ms,
                                                       enabled=ready or self.six_matched is not None)
                if "transfer" in results and (ready or self.six_matched is not None):
                    matched = self._matched_result(results, now_ms, ARMS+("transfer","sequential"), self.six_matched)
                self.sequential = trial
            except Exception:
                results.pop("sequential", None)
                sequential_error = "All-in transfer unavailable on this scan. Retrying."
                log.exception("Sequential paper transfer failed")
        self.current = dict(
            quote_sync=getattr(depth, "sync", None),
            ok=True, paper_only=True, started_at_ms=start, started_at_kst=_format_kst(start),
            last_eval_ms=now_ms, last_eval_kst=_format_kst(now_ms), scans=self.books["four"].eval_count,
            five_matched=five_matched, sequential_error=sequential_error,
            rules=public_rules, four_matched=four_matched, transfer_error=transfer_error,
            spike_count=self.spikes, spike_starts=spike_starts, curve=curve, matched=matched,
            previous_matched=previous,
            spike_premium_pct=SPIKE_PREMIUM_PCT, quoted_books=len(quotes), expected_books=expected_books,
            eligible_books=sum(c["all_safeguards_pass"] for c in control),
            net_difference_usd=round(point[2] - point[1], 6) if valid else None, **results,
        )

    def _matched_result(self, results, now_ms, keys, state):
        """Keep earlier comparison windows separate from the new common clock."""
        # Sequential transfers usually have no flat scan. Compare all six on
        # destination marks after estimated exit fees. Preserve prior windows.
        six = "sequential" in keys
        def value(k):
            a = results[k]
            if six and k == "sequential":
                return a["marked_usd"]
            if six and k == "transfer" and a["active"]:
                c = a["accounts"]["combined"]
                return c["pnl_usd"] - c["est_close_fees_usd"]
            return a["net_if_closed_usd"]
        values = [value(k) for k in keys]
        priced = all(not results[k]["stale_symbols"] and v is not None for k,v in zip(keys,values))
        if state is None:
            if not priced:
                return None
            new_arm = "sequential" if six else "transfer"
            base = [0 if results[k]["scans"] == 1 or k == new_arm else v for k, v in zip(keys, values)]
            state = dict(start=now_ms, base=base, curve=[[now_ms] + [0]*len(keys)])
            if six:
                self.six_matched = state
            elif "transfer" in keys:
                self.five_matched = state
            else:
                self.matched = state
        curve = state["curve"]
        changes = [round(v-b, 6) for v, b in zip(values, state["base"])] if priced else [None]*len(keys)
        point = [now_ms, *changes]
        if priced and (len(curve) == 1 or now_ms - curve[-1][0] >= 300_000):
            curve.append(point)
            del curve[:-288]
        # Preserve the latest priced scan between five-minute samples, even
        # if the next scan is in transit or has insufficient depth.
        if priced:
            state["last_priced"] = point
        last = state.get("last_priced", curve[-1])
        return dict(started_at_kst=_format_kst(state["start"]), started_at_ms=state["start"],
                    changes=dict(zip(keys, changes)), curve=curve + ([last] if last != curve[-1] else []))

    def _observe_spikes(self, active_spikes):
        # A spike is covered only by an existing position at its first qualifying scan.
        starts = []
        self.active = {s: ev for s, ev in self.active.items() if s in active_spikes}
        for sym, started in active_spikes.items():
            if sym in self.active or started < self.books["four"].started_at_ms:
                continue
            self.spikes += 1
            starts.append(sym)
            self.active[sym] = {}
            for k, book in self.books.items():
                if sym in book.open_positions:
                    self.active[sym][k] = book.open_positions[sym]["entry_ms"]
                    self.stats[k]["covered"] += 1
        return starts

    def _result(self, key, book, candidates, reference, budget, now_ms, sized):
        m = self.stats[key]
        snapshot = book.snapshot(now_ms=now_ms)
        for trade in reversed(book.closed_trades):
            if trade["exit_ms"] != now_ms:
                break
            m["closed"] += 1
            if trade["exit_reason"] == "RELATIVE_ROTATION":
                m["switches"] = m.get("switches", 0) + 1
            m["wins"] += int(trade["net_pnl_usd"] > 0)
            event = self.active.get(trade["symbol"], {})
            if trade["exit_reason"] == "TAKE_PROFIT" and event.get(key) == trade["entry_ms"]:
                m["captured"] += 1
        positions = snapshot["open_positions"]
        stale = []
        spot_delta = hedge_delta = 0.0
        for p in positions:
            sym = p["symbol"]
            if p["last_seen_ms"] != now_ms:
                stale.append(sym)
                continue
            pos, quote = book.open_positions[sym], book.last_marks[sym]
            mtm = book._compute_position_mtm(pos, quote)
            if sized:
                # Price identical holdings against the old $1,000 Upbit VWAP and
                # the best hedge ask from the very same book. Only exit costs vary.
                qty = pos["qty"]
                spot = qty * (quote["up_sell_usd"] - reference[sym]["up_sell_usd"]) * (1 - pos["upbit_fee_bps"]/10000)
                hedge = qty * (quote["top_ask_usd"] - quote["perp_ask_usd"]) * (1 + pos["perp_fee_bps"]/10000)
                spot_delta += spot
                hedge_delta += hedge
                p["exit_size_delta_usd"] = round(spot + hedge, 6)
                p["exit_spot_usd"] = quote["up_sell_usd"]
                p["exit_perp_usd"] = quote["perp_ask_usd"]
            p["exits"] = book.exit_conditions(pos, quote, mtm, now_ms, budget)
        combined = snapshot["accounts"]["combined"]
        net = combined["net_if_closed_usd"]
        if not stale:
            equity = combined["start_usd"] + net
            m["peak"] = max(m["peak"], equity)
            m["max_dd_pct"] = max(m["max_dd_pct"], 100 * (1 - equity / m["peak"]))
        deployed = sum(p["notional_usd"] + p["margin_locked_usd"] for p in book.open_positions.values())
        utilization = 100 * deployed / combined["start_usd"]
        m["deployed_sum"] += utilization
        signals = [c["symbol"] for c in candidates if c["entry_signal"]]
        m["signals"] += len(signals)
        m["fills"] += sum(p["entry_ms"] == now_ms for p in positions)
        # The underlying ledger bounds its display history. Report full-run totals here.
        combined.update(closed_trades_count=m["closed"], entry_signals_count=m["signals"],
                        win_rate_pct=round(100*m["wins"]/m["closed"], 1) if m["closed"] else None)
        return dict(
            started_at_ms=book.started_at_ms, started_at_kst=_format_kst(book.started_at_ms), scans=book.eval_count,
            spike_count=self.spikes - {"rotation":self.rotation_spike_start,
                                       "basket_rotation":self.basket_spike_start}.get(key, 0),
            net_if_closed_usd=net, accounts=snapshot["accounts"], open_positions=positions,
            exit_pricing=None if stale or not sized else {
                "fixed_net_usd": round(net - spot_delta - hedge_delta, 6),
                "delta_usd": round(spot_delta + hedge_delta, 6),
                "spot_delta_usd": round(spot_delta, 6),
                "hedge_delta_usd": round(hedge_delta, 6),
            },
            closed_trades=snapshot["closed_trades"], stale_symbols=stale,
            max_dd_pct=round(m["max_dd_pct"], 4), closed=m["closed"], wins=m["wins"],
            captured=m["captured"], covered=m["covered"], signal_count=m["signals"],
            entry_signals=[dict(symbol=s, ts_ms=now_ms) for s in signals], fills=m["fills"],
            utilization_pct=round(utilization, 2), mean_utilization_pct=round(m["deployed_sum"]/book.eval_count, 2),
            candidates=[{k: c[k] for k in ("symbol", "conditions", "entry_signal", "all_safeguards_pass",
                                          "entry_premium_pct", "funding_8h_pct", "hist_spikes", "signal_ticket_usd",
                                          "perp_source", "funding_source", "book_ms", "funding_ms", "funding_1h_pct")}
                        for c in candidates],
        )
