"""Cross-sectional premium signals and funded swaps for the forward paper comparison."""
from __future__ import annotations

from statistics import median

from .upbit_inventory_carry import OFF, PASS, UNAVAILABLE, WAITING, evaluate_carry_candidates

DEFAULTS = {
    "use_max_entry_premium": False,  # Relative discounts can exist in a positive market.
    "use_baseline": True, "baseline_scans": 180,
    "use_discount": True, "min_discount_pct": 0.05,
    "use_rotation": True, "min_rotation_pct": 0.15,
    "use_funding_adjustment": True, "funding_hours": 8,
}


class RotationScan:
    """A single synchronized scan. Only the EMA state survives between scans."""

    def __init__(self, rules, offsets):
        self.rules = rules
        self.offsets = offsets
        self.fair = {}
        self.checks = {}
        self.market = None

    def rank(self, rows, insights, config, now_ms):
        # The ledger has no part in the universe, reference prices or ranking.
        candidates = evaluate_carry_candidates(rows, insights, config)
        mids = {c["symbol"]: (c["entry_premium_pct"] + c["exit_premium_pct"]) / 2
                for c in candidates if c["all_safeguards_pass"]}
        if len(mids) >= 2:
            self.market = median(mids.values())
        r = self.rules
        alpha = 2 / (r["baseline_scans"] + 1)
        for c in candidates:
            sym = c["symbol"]
            prior = self.offsets.get(sym)
            offset = 0.0
            if prior and prior["source"] == c["perp_source"] and now_ms - prior["ts"] <= 86_400_000:
                offset = prior["ema"]
            discount = None
            if self.market is not None and sym in mids:
                fair = self.market + (offset if r["use_baseline"] else 0)
                self.fair[sym] = fair
                discount = fair - c["entry_premium_pct"]
                if r["use_discount"]:
                    c["discount_ceiling"] = fair - r["min_discount_pct"]
                # Seed at the market median. Never fit the current observation to itself.
                self.offsets[sym] = dict(source=c["perp_source"], ts=now_ms,
                                         ema=offset + alpha * (mids[sym] - self.market - offset))
            status = (OFF if not r["use_discount"] else UNAVAILABLE if discount is None else
                      PASS if discount >= r["min_discount_pct"] else WAITING)
            c["conditions"]["discount"] = dict(status=status, value=discount, threshold=r["min_discount_pct"])
            c["entry_signal"] = c["entry_signal"] and status in (PASS, OFF)
            c["relative_score"] = (discount if discount is not None else -c["entry_premium_pct"]) - c["rt_fee_pct"]

        for sym in list(self.offsets):
            if now_ms - self.offsets[sym]["ts"] > 86_400_000:
                del self.offsets[sym]
        return sorted(candidates, key=lambda c: (not c["entry_signal"], -c["relative_score"], c["symbol"]))

    def check(self, sym):
        return self.checks.get(sym, dict(status=UNAVAILABLE if self.rules["use_rotation"] else OFF,
                                         threshold=self.rules["min_rotation_pct"], target=None, value=None))

    def switch(self, book, candidates, now_ms, depth):
        """After ordinary exits, replace at most one full slot. Never sell on an unfilled plan."""
        r = self.rules
        if not r["use_rotation"]:
            return False
        eligible = [c for c in candidates if c["entry_signal"] and c["symbol"] in self.fair
                    and c["symbol"] not in book.open_positions and now_ms >= book._cooldown_until_ms.get(c["symbol"], 0)]
        best = None
        for sym, pos in book.open_positions.items():
            quote = book.last_marks.get(sym)
            if sym not in self.fair or not quote or pos["last_seen_ms"] != now_ms:
                continue
            mtm = book._compute_position_mtm(pos, quote)
            sale = mtm["spot_value_usd"]
            spot_cash = book.upbit_cash_usd + sale * (1 - pos["upbit_fee_bps"] / 10000)
            hedge_cash = (book.hedge_cash_usd + mtm["slot_hedge_equity_usd"]
                          - mtm["cover_notional_usd"] * pos["perp_fee_bps"] / 10000)
            for c in eligible:
                funding_cost = 0.0
                if r["use_funding_adjustment"]:
                    old, new = quote["bn_funding_8h_pct"], c["bn_funding_8h_pct"]
                    if old is None or new is None:
                        continue
                    funding_cost = max(0, old - new) * r["funding_hours"] / 8
                plan = book._plan_entry(c, now_ms, depth, c["signal_ticket_usd"], 25.0, spot_cash, hedge_cash)
                if not plan:
                    continue
                fill, incoming, notional, _ = plan
                # Score the potential convergence in percentage points. Only actual fills,
                # fees and funding settlements enter the ledger, never this estimate.
                gap = mtm["exit_premium_pct"] - fill["entry_premium_pct"]
                fees = 100 * (mtm["est_exit_fees_usd"] / sale + incoming["entry_fees_usd"] / notional)
                edge = gap - (self.fair[sym] - self.fair[c["symbol"]]) - fees - funding_cost
                if sym in self.checks and edge <= self.checks[sym]["value"]:
                    continue
                passed = edge >= r["min_rotation_pct"]
                self.checks[sym] = dict(status=PASS if passed else WAITING, value=edge,
                                        threshold=r["min_rotation_pct"], target=c["symbol"],
                                        gap_pct=gap, fees_pct=fees, funding_cost_pct=funding_cost)
                if passed and (best is None or edge > best[0]):
                    best = (edge, sym, mtm, plan)
        if best is None:
            return False
        _, sym, mtm, plan = best
        book._close_position_locked(sym, mtm, "RELATIVE_ROTATION", now_ms)
        book.closed_trades[-1]["rotation"] = self.checks[sym]
        book._open_planned(plan)
        return True
