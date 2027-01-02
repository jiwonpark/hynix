"""Per-scan executable paper quotes for long Upbit spot / short perp inventory."""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor

from .upbit_lighter_market import SOURCE


MAX_EXTRA_BOOKS = 12


def _number(value):
    try:
        n = float(value)
    except (TypeError, ValueError):
        return 0.0
    return n if math.isfinite(n) and n > 0 else 0.0


def _sweep(levels, *, cash=None, quantity=None):
    """Fill a quote-currency budget or exact coin count. Never extrapolate missing depth."""
    if (cash is None) == (quantity is None):
        raise ValueError("Specify one sweep unit")
    target = _number(cash if cash is not None else quantity)
    if not target:
        return None
    value = qty = 0.0
    for price, available in levels:
        if not price or not available:
            continue
        take = min(available, (target - value) / price if cash is not None else target - qty)
        value += take * price
        qty += take
        if (value if cash is not None else qty) >= target * (1 - 1e-12):
            return value, qty
    return None


class CarryDepth:
    """All strategies share the same raw levels. No account state in signal pricing."""

    def __init__(self, upbit, futures, spot, load_depth=None, *, lighter=None, payments=None, sync=None):
        self.sync = sync
        self.spot = {}
        for sym, units in upbit.items():
            self.spot[sym] = {
                side: [(_number(u.get(side + "_price")), _number(u.get(side + "_size")))
                       for u in units]
                for side in ("ask", "bid")
            }
        self.futures = futures
        self.proxy = spot
        self.lighter = lighter or {}
        self.payments = payments or {}
        self.load_depth = load_depth
        self.supplemental = {}

    def signal_rows(self, rows, ticket, *, paired=False):
        """Test the planned ticket, before cash, cooldown or capacity constraints."""
        result = []
        for row in rows:
            sym = row["symbol"]
            budget = ticket(sym)
            buy = _sweep(self.spot.get(sym, {}).get("ask", ()), cash=budget * row["usdt_mid_krw"])
            if buy:
                if row.get("hedge_venue") == "LIGHTER_0BP":
                    prices = self.lighter_prices(sym, buy[1])
                    if not prices:
                        continue
                    row = dict(row, lighter=dict(row["lighter"], **prices))
                if paired:
                    sell = _sweep(self.spot[sym]["bid"], quantity=buy[1])
                    if not sell:
                        continue
                    row = dict(row, upbit_vwap_krw=sell[0]/sell[1])
                result.append(dict(row, upbit_buy_vwap_krw=buy[0]/buy[1], signal_ticket_usd=budget))
        return result

    def sell_premium(self, candidate):
        """Sell the planned ticket's coins for the baseline, independent of holdings."""
        qty = candidate["signal_ticket_usd"] / candidate["up_buy_usd"]
        sale = _sweep(self.spot.get(candidate["symbol"], {}).get("bid", ()), quantity=qty)
        if not sale:
            return None
        return (sale[0] / qty / candidate["usdt_mid_krw"] / candidate["perp_ask_usd"] - 1) * 100

    def lighter_prices(self, sym, qty):
        book = self.lighter.get(sym, {})
        bid = _sweep(book.get("bid", ()), quantity=qty)
        ask = _sweep(book.get("ask", ()), quantity=qty)
        if bid and ask:
            return dict(bid_usd=bid[0]/qty, ask_usd=ask[0]/qty)

    def prepare(self, positions, entries):
        """Reserve scarce depth requests for held quantities before prospective switches."""
        if self.load_depth is None:
            return
        needed = {}
        for pos in positions:
            sym = pos["symbol"]
            if pos["perp_source"] != "BINANCE_FUT_BOOK":
                continue
            top = self.futures.get(sym)
            if top and pos["qty"] > _number(top.get("askQty")):
                needed[sym, False] = None
        held_count = len(needed)
        for c in entries:
            sym = c["symbol"]
            if not c["entry_signal"]:
                continue
            if c["perp_source"] != "BINANCE_FUT_BOOK":
                continue
            top = self.futures.get(sym)
            qty = c["signal_ticket_usd"] / c["up_buy_usd"]
            if top and any(qty > _number(top.get(side + "Qty")) for side in ("bid", "ask")):
                needed[sym, False] = None
        # Leave capacity for ordinary fills. The scanner enforces one shared
        # deadline and request cap across both the parallel and on-demand calls.
        keys = list(needed)[:min(MAX_EXTRA_BOOKS, max(held_count, MAX_EXTRA_BOOKS - 2))]
        if keys:
            with ThreadPoolExecutor(max_workers=4, thread_name_prefix="carry-book") as pool:
                jobs = {key: pool.submit(self.load_depth, *key) for key in keys}
                for key, job in jobs.items():
                    self.supplemental[key] = job.result()

    def _hedge(self, sym, quote, qty, *, opening=False):
        if quote["perp_source"] == SOURCE:
            return self.lighter.get(sym, {"bid": [], "ask": []})
        if quote["perp_source"] != "BINANCE_FUT_BOOK":
            return {"bid": [], "ask": []}
        key = (sym, False)
        top = self.futures.get(sym, {})
        if "levels" in top:
            return top["levels"]
        sides = ("bid", "ask") if opening else ("ask",)
        if key not in self.supplemental and any(qty > _number(top.get(s+"Qty")) for s in sides):
            # A larger fill needs a whole fresh book, never a mixture of ticker and depth levels.
            self.supplemental[key] = self.load_depth(sym, False) if self.load_depth else None
        raw = self.supplemental.get(key)
        if isinstance(raw, dict) and raw:
            books = {}
            for s in sides:
                levels = raw.get(s + "s")
                if not isinstance(levels, list):
                    books[s] = []
                    continue
                books[s] = [(px, size) for level in levels
                            if isinstance(level, (tuple, list)) and len(level) >= 2
                            and (px := _number(level[0])) and (size := _number(level[1]))]
            return books
        return {s: [(_number(top.get(s+"Price")), _number(top.get(s+"Qty")))] for s in sides}

    def exit_quote(self, sym, quote, qty):
        sale = _sweep(self.spot.get(sym, {}).get("bid", ()), quantity=qty)
        hedge = self._hedge(sym, quote, qty)
        cover = _sweep(hedge["ask"], quantity=qty)
        if not sale or not cover:
            return None
        sale_krw = sale[0] / qty
        sale_usd = sale_krw / quote["usdt_mid_krw"]
        ask = cover[0] / qty
        return dict(quote, up_sell_krw=sale_krw, up_sell_usd=sale_usd, perp_ask_usd=ask,
                    top_ask_usd=hedge["ask"][0][0], exit_premium_pct=(sale_usd/ask-1)*100)

    def fill_quote(self, cand, budget_usd, hedge_limit_usd):
        """Buy the funded dollar amount. Short exactly those coins, respecting both wallets."""
        sym, fx = cand["symbol"], cand["usdt_mid_krw"]
        asks = self.spot.get(sym, {}).get("ask", ())
        buy = _sweep(asks, cash=budget_usd * fx)
        if not buy or hedge_limit_usd <= 0:
            return None
        qty = buy[1]
        hedge = self._hedge(sym, cand, qty, opening=True)
        short = _sweep(hedge["bid"], quantity=qty)
        if not short:
            return None
        if short[0] > hedge_limit_usd:
            # The two cash limits are in different currencies and the hedge ratio
            # changes at every price level. Re-sweep both sides at the smaller size.
            limited = _sweep(hedge["bid"], cash=hedge_limit_usd)
            if not limited:
                return None
            qty = limited[1]
            buy = _sweep(asks, quantity=qty)
            short = limited
        mark = self.exit_quote(sym, cand, qty)
        if not buy or not mark:
            return None
        ask_krw = buy[0] / qty
        bid = short[0] / qty
        return dict(mark, fill_usd=buy[0]/fx, fill_qty=qty, up_buy_krw=ask_krw,
                    up_buy_usd=ask_krw/fx, perp_bid_usd=bid,
                    entry_premium_pct=(ask_krw/fx/bid-1)*100)
