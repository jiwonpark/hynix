"""One paper shipment at a time, fully hedged from purchase to actual simulated sale."""
from __future__ import annotations

import math

from .upbit_carry_depth import _number, _sweep
from .upbit_inventory_carry import _format_kst, WAITING
from .upbit_transfer_loop import _condition, transfer_rules

SIDES = ("out", "in")
SOURCE = {"out": "Upbit", "in": "Binance"}
DEST = {"out": "Binance", "in": "Upbit"}
REVERSE = {"out": "in", "in": "out"}
COSTS = ("out_minutes", "in_minutes", "upbit_bps", "binance_bps", "perp_bps")
DEFAULTS = {k: v for k,v in transfer_rules({}).items() if k in COSTS}
DEFAULTS.update(use_out_limit=False, max_out_pct=0., use_in_limit=False, min_in_pct=0.)


def sequential_rules(edits):
    if not isinstance(edits, dict) or set(edits) - DEFAULTS.keys():
        raise ValueError("Unknown sequential transfer settings")
    r = {**DEFAULTS, **edits}
    transfer_rules({k: r[k] for k in COSTS})
    for k in ("use_out_limit", "use_in_limit"):
        if type(r[k]) is not bool:
            raise ValueError("Expected switch for " + k)
    for k in ("max_out_pct", "min_in_pct"):
        n = r[k]
        if type(n) not in (int, float) or not -100 <= n <= 100 or n != round(n, 4):
            raise ValueError("Invalid premium threshold")
    return r


def _levels(q, venue, side):
    if venue == "Upbit":
        return [(p/q["fx"], n) for p, n in q["up"][side]]
    if venue in q.get("books", {}):
        return q["books"][venue][side]
    top = q["future" if venue == "perp" else "bn"]
    return [(_number(top.get(side+"Price")), _number(top.get(side+"Qty")))]


def _exit(q, side, qty):
    sale = _sweep(_levels(q, DEST[side], "bid"), quantity=qty)
    cover = _sweep(_levels(q, "perp", "ask"), quantity=qty)
    if sale and cover:
        return sale[0], cover[0]
    return None


def _fee(r, venue):
    return r["upbit_bps" if venue == "Upbit" else "binance_bps"]/10000


def _quote(sym, q, side, now, rules, cash, collateral):
    rail = q.get("sequential_out", q.get("out")) if side == "out" else q.get("in")
    if not rail or not q["safe"] or q["funding"] is None or q["next"] <= now:
        return None
    buy_fee = _fee(rules, SOURCE[side])
    perp_fee = rules["perp_bps"]/10000
    coin_fee = rail["fee"]
    asks, bids = _levels(q, SOURCE[side], "ask"), _levels(q, "perp", "bid")
    # Size to the wallet and 1x collateral, never downsize to a thin book.
    bought = _sweep(asks, cash=cash/(1+buy_fee))
    if not bought or bought[1] <= coin_fee:
        return None
    qty = bought[1]-coin_fee
    short = _sweep(bids, quantity=qty)
    if short is None:
        return None
    if short[0]*(1+perp_fee) > collateral:
        short = _sweep(bids, cash=collateral/(1+perp_fee))
        if not short:
            return None
        qty = short[1]
        bought = _sweep(asks, quantity=qty+coin_fee)
    if not bought or qty < rail["minimum"] or qty <= 0:
        return None
    mark = _exit(q, side, qty)
    if not mark:
        return None
    sale, cover = mark
    spot, margin = bought[0], short[0]
    buy_px, sell_px = spot/bought[1], sale/qty
    premium = 100*((buy_px/sell_px if side == "out" else sell_px/buy_px)-1)
    status = (_condition(rules["use_out_limit"], premium <= rules["max_out_pct"]) if side == "out"
              else _condition(rules["use_in_limit"], premium >= rules["min_in_pct"]))
    # The coin fee is already in spot cost. It must not be subtracted again.
    opening = spot*buy_fee + margin*perp_fee
    closing = sale*_fee(rules, DEST[side]) + cover*perp_fee
    return dict(symbol=sym, side=side, network=rail["network"], qty=qty, short_qty=qty,
                entry_quotes=q.get("quote_times"), quote_times=q.get("quote_times"),
                minutes=max(rules[side+"_minutes"], rail["eta"]), premium_pct=premium,
                fee_coin=coin_fee, fee_usd=coin_fee*buy_px, buy_px=buy_px, cost=spot,
                margin=margin, sale=sale, cover=cover, spot_fee=spot*buy_fee, hedge_fee=margin*perp_fee,
                quote_net_usd=sale-spot+margin-cover-opening-closing, check=status)


def _signals(market, rules, now):
    """One extreme per direction at the same $500 size, independent of account state."""
    ranked, signals = {}, []
    for side in SIDES:
        rows = [p for sym, q in market.items() if (p := _quote(sym, q, side, now, rules, 500., 500.))]
        rows.sort(key=lambda p: (p["premium_pct"]*(1 if side == "out" else -1),
                                 -p["quote_net_usd"], p["symbol"]))
        ranked[side] = rows
        if rows and rows[0]["check"] != WAITING:
            p = rows[0]
            signals.append(dict(symbol=p["symbol"], side=side, ts_ms=now, premium_pct=p["premium_pct"]))
    return ranked, signals


class SequentialTransfer:
    def __init__(self, rules=None, saved=None):
        self.rules = sequential_rules({} if rules is None else rules)
        self.s = dict(start=0, scans=0, side="out", cash={"Upbit":500., "Binance":0.},
                      collateral=500., active=None, stopped=False, fees=0., hedge_fees=0.,
                      funding=0., network=0., signals=0, fills=0, closed=0, wins=0, cycles=0,
                      realized=0., pending_out=None, trades=[], peak=1000., dd=0., usage=0.)
        if saved is not None:
            if saved.keys() != self.s.keys():
                raise ValueError("Incomplete sequential transfer checkpoint")
            self.s = saved
            self._check()

    def _check(self):
        s, p = self.s, self.s["active"]
        if s["side"] not in SIDES or min(s["cash"].values()) < -1e-7:
            raise ValueError("Invalid sequential transfer balance")
        if s["closed"] + int(bool(p)) != s["fills"] or s["cycles"] != s["closed"]//2 or (
                s["closed"] % 2 != int(s["side"] == "in")):
            raise ValueError("Inconsistent sequential transfer counters")
        if p and (p["qty"] <= 0 or p["short_qty"] != p["qty"] or p["side"] != s["side"]
                  or p["due_ms"] <= p["entry_ms"]):
            raise ValueError("Unmatched shipment and short")
        if (s["side"] == "in") != (s["pending_out"] is not None):
            raise ValueError("Lost outbound leg")
        deployed = p["cost"]+p["spot_fee"]+p["margin"]+p["hedge_fee"] if p else 0.
        if not math.isclose(sum(s["cash"].values())+s["collateral"]+deployed,
                            1000+s["realized"], abs_tol=1e-6):
            raise ValueError("Unbalanced settled ledger")

    def _open(self, ranked, market, now):
        s = self.s
        side = s["side"]
        if not ranked[side] or ranked[side][0]["check"] == WAITING:
            return
        sym = ranked[side][0]["symbol"]
        q = market[sym]
        home = SOURCE[side]
        p = _quote(sym, q, side, now, self.rules, s["cash"][home], s["collateral"])
        if not p or p["check"] == WAITING:
            return
        s["cash"][home] = max(0., s["cash"][home]-p["cost"]-p["spot_fee"])
        s["collateral"] = max(0., s["collateral"]-p["margin"]-p["hedge_fee"])
        s["fees"] += p["spot_fee"]
        s["hedge_fees"] += p["hedge_fee"]
        s["network"] += p["fee_usd"]
        p.update(entry_ms=now, entry_kst=_format_kst(now), due_ms=now+math.ceil(60000*p["minutes"]),
                 next=q["next"], rate=q["funding"], funding=0., delivered_ms=0)
        s["active"] = p
        s["fills"] += 1

    def _costs(self, p):
        return p["sale"]*_fee(self.rules, DEST[p["side"]]), p["cover"]*self.rules["perp_bps"]/10000

    def _settle(self, p, now):
        s = self.s
        u, f = self._costs(p)
        s["cash"][DEST[p["side"]]] += p["sale"]-u
        s["collateral"] += 2*p["margin"]-p["cover"]+p["funding"]-f
        s["fees"] += u
        s["hedge_fees"] += f
        paid = p["spot_fee"]+p["hedge_fee"]+u+f
        net = p["sale"]-p["cost"]+p["margin"]-p["cover"]+p["funding"]-paid
        p.update(exit_ms=now, exit_kst=_format_kst(now), trade_fees=paid, net_usd=net)
        if p["side"] == "out":
            s["pending_out"] = net
        else:
            p["cycle_usd"] = s["pending_out"]+net
            s["pending_out"] = None
            s["cycles"] += 1
        s["realized"] += net
        s["closed"] += 1
        s["wins"] += int(net > 0)
        s["trades"].insert(0,p)
        del s["trades"][40:]
        s["active"] = None
        s["side"] = REVERSE[p["side"]]
        self._check()

    def advance(self, market, now, *, enabled=True):
        s = self.s
        ranked, signals = _signals(market, self.rules, now)
        if not s["scans"]:
            s["start"] = now
        s["scans"] += 1
        s["signals"] += len(signals)
        stale = []
        p = s["active"]
        if p:
            q = market.get(p["symbol"])
            if q and q.get("mark_books"):
                q = dict(q, books={**q.get("books",{}), **q["mark_books"]})
            mark = _exit(q, p["side"], p["qty"]) if q else None
            p["quote_times"] = q.get("quote_times") if mark else None
            if mark:
                p["sale"], p["cover"] = mark
            if mark and p["next"] and p["next"] <= now:
                payment = p["cover"]*p["rate"]/100
                p["funding"] += payment
                s["funding"] += payment
                p["next"] = 0
            if mark and q["next"] > now and q["funding"] is not None:
                p.update(next=q["next"], rate=q["funding"])
            if not mark or not q["safe"] or q["next"] <= now or q["funding"] is None:
                stale.append(p["symbol"])
            if mark and _margin(p) < 35:
                s["stopped"] = True
            if q and not p["delivered_ms"] and now >= p["due_ms"]:
                rail = q.get("sequential_out", q.get("out")) if p["side"] == "out" else q.get("in")
                networks = q.get("receiving", {}).get(p["side"], [rail["network"]] if rail else [])
                if p["network"] in networks:
                    p["delivered_ms"] = now
            if p["delivered_ms"] and not stale:
                self._settle(p, now)
        if enabled and not s["active"] and not s["stopped"]:
            self._open(ranked, market, now)
        self._check()
        return self._snapshot(ranked, signals, stale)

    def _snapshot(self, ranked, signals, stale):
        s, p = self.s, self.s["active"]
        positions = [p] if p else []
        cash = sum(s["cash"].values())
        margin = p["margin"] if p else 0.
        value = p["sale"] if p else 0.
        hedge = s["collateral"] + (2*margin-p["cover"]+p["funding"] if p else 0.)
        eq = cash+value+hedge
        exit_fees = sum(self._costs(p)) if p else 0.
        marked = None if stale else round(eq-exit_fees-1000., 6)
        net = None if p else marked
        if marked is not None:
            s["peak"] = max(s["peak"], 1000+marked)
            s["dd"] = max(s["dd"], 100*(1-(1000+marked)/s["peak"]))
        usage = 100*(p["cost"]+margin)/(1000+s["realized"]) if p else 0.
        s["usage"] += usage
        fees = s["fees"]+s["network"]+s["hedge_fees"]
        combined = dict(start_usd=1000., equity_usd=eq, pnl_usd=eq-1000, pnl_pct=(eq-1000)/10,
                        realized_pnl_usd=s["realized"], unrealized_pnl_usd=eq-1000-s["realized"],
                        total_fees_usd=fees, total_funding_usd=s["funding"], est_close_fees_usd=exit_fees,
                        net_if_closed_usd=net, open_positions_count=len(positions),
                        closed_trades_count=s["closed"],
                        win_rate_pct=round(100*s["wins"]/s["closed"],1) if s["closed"] else None)
        accounts = dict(combined=combined,
                        spot=dict(equity_usd=cash+value, cash_usd=cash, spot_value_usd=value,
                                  pnl_usd=cash+value-500, fees_usd=s["fees"]+s["network"]),
                        hedge=dict(equity_usd=hedge, free_collateral_usd=s["collateral"],
                                   margin_used_usd=margin, pnl_usd=hedge-500,
                                   funding_usd=s["funding"], fees_usd=s["hedge_fees"],
                                   min_margin_ratio_pct=_margin(p) if p else None))
        return dict(accounts=accounts, started_at_ms=s["start"], started_at_kst=_format_kst(s["start"]),
                    scans=s["scans"], side=s["side"], stopped=s["stopped"], cash=s["cash"],
                    marked_usd=marked, net_if_closed_usd=net, utilization_pct=usage,
                    mean_utilization_pct=s["usage"]/s["scans"], max_dd_pct=s["dd"],
                    closed=s["closed"], wins=s["wins"], cycles=s["cycles"], fills=s["fills"],
                    settled_usd=s["realized"], network_usd=s["network"], trade_usd=fees-s["network"],
                    open_positions=positions, active=positions, closed_trades=s["trades"],
                    stale_symbols=stale, signal_count=s["signals"], entry_signals=signals,
                    eligible={k:len(v) for k,v in ranked.items()},
                    candidates=ranked["out"][:6]+ranked["in"][:6])


def _margin(p):
    return 100*(2*p["margin"]-p["cover"]+p["funding"])/p["cover"]
