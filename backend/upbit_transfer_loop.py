"""Two-venue, pre-positioned transfer simulation. No order or withdrawal client."""
from __future__ import annotations

import math
from collections import Counter

from .upbit_carry_depth import _number, _sweep
from .upbit_inventory_carry import _format_kst, OFF, PASS, WAITING

# Portfolio dollars include long inventory AND separate 1x perpetual collateral.
# Ten $48 lots leave $20 for spot fees and working cash before costs.
HOME = {"Binance": 2, "Upbit": 8}
LOT = 48.0
DEFAULTS = dict(ticket_usd=35.0, use_edge=True, min_edge_pct=0.05,
                use_max_seed_basis=True, max_seed_basis_pct=0.25,
                use_min_funding=True, min_funding_pct=0.0,
                out_minutes=10, in_minutes=10, upbit_bps=5, binance_bps=10, perp_bps=5)
LIMITS = dict(ticket_usd=(10, 45), min_edge_pct=(0, 10), max_seed_basis_pct=(-5, 5),
              min_funding_pct=(-5, 5), out_minutes=(1, 1440), in_minutes=(1, 1440),
              upbit_bps=(0, 100), binance_bps=(0, 100), perp_bps=(0, 100))


def transfer_rules(edits):
    if not isinstance(edits, dict) or set(edits) - DEFAULTS.keys():
        raise ValueError("Unknown transfer settings")
    r = dict(DEFAULTS, **edits)
    for k, v in r.items():
        if k in LIMITS:
            lo, hi = LIMITS[k]
            if type(v) not in (int, float) or not lo <= v <= hi or v != round(v, 0 if k.endswith("minutes") else 4):
                raise ValueError("Invalid transfer setting " + k)
        elif type(v) is not bool:
            raise ValueError("Expected switch for " + k)
    return r


def _top(book, side, qty):
    if _number(book.get(side + "Qty")) < qty:
        return None
    px = _number(book.get(side + "Price"))
    return px * qty if px else None


def _spot(q, home, side, qty):
    if home == "Binance":
        return _top(q["bn"], side, qty)
    sweep = _sweep(q["up"][side], quantity=qty)
    return sweep[0] / q["fx"] if sweep else None


def _prices(q, home, qty):
    sale = _spot(q, home, "bid", qty)
    cover = _top(q["future"], "ask", qty)
    return (sale, cover) if sale and cover else None


def _condition(enabled, passed):
    return OFF if not enabled else PASS if passed else WAITING


def _route(sym, q, side, r):
    """One half of a self-financing circuit. Both Binance fills have equal net USDT."""
    rail = q.get(side)
    if not rail or not q["safe"]:
        return None
    out = side == "out"
    fee = rail["fee"]
    ticket = r["ticket_usd"]
    b = r["binance_bps"] / 10000
    u = r["upbit_bps"] / 10000
    bn_side = "bid" if out else "ask"
    # Sell A for ticket net USDT, spend precisely that much on B including fees.
    bn_px = _number(q["bn"].get(bn_side + "Price"))
    if not bn_px:
        return None
    bn_qty = ticket / ((1-b if out else 1+b) * bn_px)
    qty = bn_qty if out else bn_qty - fee
    if qty <= 0 or qty < rail["minimum"] or not _top(q["bn"], bn_side, bn_qty):
        return None
    up_qty = qty + fee if out else qty
    spot = _spot(q, "Upbit", "ask" if out else "bid", up_qty)
    if not spot:
        return None
    up_px = spot / up_qty
    usd = spot * (1+u if out else 1-u)
    # Coin fees are bought in the same sweep and consumed at dispatch. The
    # delivered quantity exactly replaces the sale, so the short stays unchanged.
    return dict(symbol=sym, network=rail["network"], qty=qty, fee_coin=fee,
                quote_times=q.get("quote_times"),
                fee_usd=fee * (up_px if out else bn_px),
                trade_fees=spot*u + bn_px*bn_qty*b, usd=usd,
                buy_px=up_px if out else bn_px, sell_px=bn_px if out else up_px,
                premium_pct=(up_px / bn_px - 1)*100,
                minutes=max(r[side+"_minutes"], rail["eta"]))


def _seeds(sym, q, home, r):
    bn = home == "Binance"
    rail = q.get("out" if bn else "in")
    if not rail or not q["safe"] or q["funding"] is None or not q["next"]:
        return None
    if bn:
        px = _number(q["bn"].get("askPrice"))
        qty = LOT/px if px else 0
    else:
        paid = _sweep(q["up"]["ask"], cash=LOT*q["fx"])
        qty = paid[1] if paid else 0
    if not qty or not _prices(q, home, qty):
        return None
    cost = _spot(q, home, "ask", qty)
    short = _top(q["future"], "bid", qty)
    if not cost or not short:
        return None
    basis = 100*(cost/short-1)
    rate = q["funding"]
    basis_check = _condition(r["use_max_seed_basis"], basis <= r["max_seed_basis_pct"])
    rate_check = _condition(r["use_min_funding"], rate >= r["min_funding_pct"])
    return dict(symbol=sym, home=home, qty=qty, cost=cost, margin=short,
                entry_quotes=q.get("quote_times"),
                seed_basis=basis, seed_funding=rate, basis_check=basis_check,
                rate_check=rate_check, qualified=WAITING not in (basis_check, rate_check))


def opportunities(market, history, r):
    """Every quote check precedes inventory, balance and in-flight checks."""
    counts = Counter(x["symbol"] for x in history)
    routes, seeds = {}, []
    for side, home in (("out","Binance"), ("in","Upbit")):
        routes[side] = []
        for sym, q in market.items():
            half = _route(sym, q, side, r)
            if not half:
                continue
            routes[side].append(half)
            lot = _seeds(sym, q, home, r)
            if lot and lot["qty"] >= half["qty"]:
                lot.update(spikes=counts[sym], network_cost=half["fee_usd"])
                seeds.append(lot)
    # Prefer inexpensive return rails and frequent historical spike coins.
    seeds.sort(key=lambda p: (p["home"] != "Binance",
               -p["spikes"] if p["home"] == "Upbit" else 0,
               p["network_cost"], p["seed_basis"], p["symbol"]))
    pairs = []
    for a in routes["out"]:
        for b in routes["in"]:
            if a["symbol"] == b["symbol"]:
                continue
            profit = b["usd"] - a["usd"]
            pct = 100 * profit / r["ticket_usd"]
            status = _condition(r["use_edge"], pct >= r["min_edge_pct"])
            pairs.append(dict(out=a, **{"in":b}, net_usd=profit, net_pct=pct,
                              edge_check=status, entry_signal=status != WAITING))
    pairs.sort(key=lambda p: -p["net_usd"])
    return pairs, seeds


class TransferLoop:
    """The two spot wallets and perpetual wallet are private to this experiment."""

    def __init__(self, rules=None, saved=None):
        self.rules = transfer_rules({} if rules is None else rules)
        self.s = dict(start=0, scans=0, positions={}, cash={"Upbit":400., "Binance":100.},
                      collateral=500., fees=0., hedge_fees=0., funding=0., network=0.,
                      active=[], closed=[], settled=0., wins=0, cycles=0, launched=0,
                      signals=0, peak=1000., dd=0., usage=0., stopped=False, guard_pnl=0.)
        if saved is not None:
            if set(saved) != self.s.keys():
                raise ValueError("Invalid transfer checkpoint")
            self.s = saved
            self._check()

    def _check(self):
        s = self.s
        locked = Counter()
        for cycle in s["active"]:
            for side in ("out","in"):
                leg = cycle[side]
                if not leg["delivered_ms"]:
                    locked[leg["symbol"]] += leg["qty"]
        if not locked.keys() <= s["positions"].keys():
            raise ValueError("Transfer without inventory")
        for sym, p in s["positions"].items():
            if (p["qty"] <= 0 or p["short_qty"] != p["qty"] or p["home"] not in HOME
                    or not math.isclose(p["locked"], locked[sym], abs_tol=1e-10)
                    or not 0 <= p["locked"] <= p["qty"]):
                raise ValueError("Unmatched spot, transfer or hedge")
        if s["cycles"] + len(s["active"]) != s["launched"]:
            raise ValueError("Inconsistent transfer counters")
        if min(s["cash"].values()) < -1e-7:
            raise ValueError("Negative spot cash")

    def _arrive(self, market, now):
        s = self.s
        for c in list(s["active"]):
            for side in ("out", "in"):
                leg = c[side]
                if leg["delivered_ms"] or now < leg["due_ms"]:
                    continue
                quote = market.get(leg["symbol"], {})
                rail = quote.get(side)
                # A different route can become cheaper after dispatch.
                if leg["network"] not in quote.get("receiving", {}).get(
                        side, [rail["network"]] if rail else []):
                    continue
                leg["delivered_ms"] = now
                pos = s["positions"][leg["symbol"]]
                pos["locked"] = max(0., pos["locked"] - leg["qty"])
            if c["out"]["delivered_ms"] and c["in"]["delivered_ms"]:
                s["active"].remove(c)
                c.update(exit_ms=now, exit_kst=_format_kst(now))
                s["cycles"] += 1
                s["wins"] += int(c["net_usd"] > 0)
                s["settled"] += c["net_usd"]
                s["closed"].insert(0,c)
                del s["closed"][40:]

    def _dispatch(self, pairs, now):
        s = self.s
        for pair in pairs:
            if not pair["entry_signal"]:
                break
            a, b = pair["out"], pair["in"]
            x, y = (s["positions"].get(i["symbol"]) for i in (a,b))
            if not x or not y or x["home"] != "Binance" or y["home"] != "Upbit":
                continue
            if (x["locked"] or y["locked"] or x["entry_ms"] == now or y["entry_ms"] == now
                    or x["qty"] < a["qty"] or y["qty"] < b["qty"]
                    or s["cash"]["Upbit"] + pair["net_usd"] < 0):
                continue
            # Sell the two existing lots first. The local sales fund both buys.
            # No margin or cash from the other four portfolios can be used.
            cycle = dict(pair, entry_ms=now, entry_kst=_format_kst(now))
            for side, pos in (("out",x),("in",y)):
                leg = pair[side]
                cycle[side] = dict(leg, delivered_ms=0, due_ms=now+math.ceil(leg["minutes"]*60000))
                pos["locked"] = leg["qty"]
                s["network"] += leg["fee_usd"]
                s["fees"] += leg["trade_fees"]
            s["cash"]["Upbit"] += pair["net_usd"]
            s["active"].append(cycle)
            s["launched"] += 1
            break

    def _stock(self, lots, now):
        s, r = self.s, self.rules
        positions = s["positions"]
        counts = Counter(p["home"] for p in positions.values())
        for lot in lots:
            sym, home = lot["symbol"], lot["home"]
            if sym in positions or not lot["qualified"] or counts[home] >= HOME[home]:
                continue
            if home == "Binance" and not counts["Upbit"] and not any(
                    b["home"] == "Upbit" and b["symbol"] not in positions and b["symbol"] != sym
                    for b in lots):
                continue
            if home == "Upbit" and not counts["Binance"]:
                continue
            f = lot["cost"]*r["upbit_bps" if home == "Upbit" else "binance_bps"]/10000
            g = lot["margin"]*r["perp_bps"]/10000
            if s["cash"][home] < lot["cost"]+f or s["collateral"] < lot["margin"]+g:
                continue
            s["cash"][home] -= lot["cost"]+f
            s["collateral"] -= lot["margin"]+g
            s["fees"] += f
            s["hedge_fees"] += g
            counts[home] += 1
            positions[sym] = dict(lot, short_qty=lot["qty"], locked=0., entry_ms=now,
                                  entry_kst=_format_kst(now), funding=0., next=0, rate=None,
                                  sale=lot["cost"], cover=lot["margin"], entry_fees=f+g)

    def advance(self, market, history, now, *, allow_stock=True, depth=None):
        s, r = self.s, self.rules
        pairs, seeds = opportunities(market, history, r)
        signals = [dict(ts_ms=now, outbound=p["out"]["symbol"], inbound=p["in"]["symbol"],
                        net_pct=p["net_pct"]) for p in pairs if p["entry_signal"]]
        s["signals"] += len(signals)
        if not s["scans"]:
            s["start"] = now
        s["scans"] += 1
        self._arrive(market, now)
        if allow_stock and not s["stopped"]:
            usable = [p for p in seeds if p["qualified"] and market[p["symbol"]]["next"] > now]
            self._stock(usable, now)
        stale = []
        positions = s["positions"]
        for sym, p in positions.items():
            q = market.get(sym)
            mark = _prices(q, p["home"], p["qty"]) if q else None
            if not mark and q and depth is not None:
                # Reuse full depth requested for the held size. Never mix
                # cached top prices with levels from a newer depth snapshot.
                sell = _spot(q, p["home"], "bid", p["qty"])
                hedge = depth._hedge(sym, {"perp_source": "BINANCE_FUT_BOOK"}, p["qty"])
                cover = _sweep(hedge["ask"], quantity=p["qty"])
                if sell and cover:
                    mark = sell, cover[0]
            p["quote_times"] = q.get("quote_times") if mark else None
            if mark:
                p["sale"], p["cover"] = mark
            if mark and p["next"] and p["next"] <= now:
                # Last known pre-settlement rate, once per announced settlement.
                payment = p["cover"] * p["rate"]/100
                p["funding"] += payment
                s["funding"] += payment
                p["next"] = 0
            if not q or not mark or q["funding"] is None or q["next"] <= now:
                stale.append(sym)
            else:
                p.update(next=q["next"], rate=q["funding"])
            p["margin_ratio_pct"] = 100*(2*p["margin"]-p["cover"]+p["funding"])/p["cover"]
            if mark and p["margin_ratio_pct"] < 35:
                s["stopped"] = True

        # The safety stop is latched. Never cover a short against missing or
        # undelivered spot. Fully priced pairs close together, including both fees.
        if s["stopped"]:
            for sym,p in list(positions.items()):
                if sym in stale or p["locked"]:
                    continue
                f, g = self._close_costs(p)
                s["cash"][p["home"]] += p["sale"] - f
                s["collateral"] += 2*p["margin"] - p["cover"] + p["funding"] - g
                s["fees"] += f
                s["hedge_fees"] += g
                s["guard_pnl"] += (p["sale"]-p["cost"]+p["margin"]-p["cover"]+
                                  p["funding"]-p["entry_fees"]-f-g)
                del positions[sym]
        elif not stale:
            self._dispatch(pairs, now)
        self._check()
        ready = {p["home"]:set() for p in positions.values()}
        for sym,p in positions.items():
            if not p["locked"] and p["entry_ms"] != now:
                ready[p["home"]].add(sym)
        stocked = [p for p in pairs if p["out"]["symbol"] in ready.get("Binance",set())
                   and p["in"]["symbol"] in ready.get("Upbit",set())
                   and p["out"]["qty"] <= positions[p["out"]["symbol"]]["qty"]
                   and p["in"]["qty"] <= positions[p["in"]["symbol"]]["qty"]]
        return self._snapshot(stale, signals, pairs, stocked, seeds, now)

    def _close_costs(self, p):
        bps = self.rules["upbit_bps" if p["home"]=="Upbit" else "binance_bps"]
        return p["sale"]*bps/10000, p["cover"]*self.rules["perp_bps"]/10000

    def _snapshot(self, stale, signals, pairs, stocked, seeds, now):
        s = self.s
        ps = list(s["positions"].values())
        cash = sum(s["cash"].values())
        spot = sum(p["sale"] for p in ps)
        margin = sum(p["margin"] for p in ps)
        hedge = s["collateral"] + sum(2*p["margin"]-p["cover"]+p["funding"] for p in ps)
        exit_fees = sum(sum(self._close_costs(p)) for p in ps)
        eq = cash + spot + hedge
        fees = s["fees"] + s["hedge_fees"] + s["network"]
        realized = s["settled"] + s["guard_pnl"]
        deployed = (sum(p["cost"] for p in ps)+margin)/10
        s["usage"] += deployed
        priced = not stale and not s["active"] and bool(ps or pairs or s["stopped"])
        if not stale:
            s["peak"] = max(s["peak"], eq-exit_fees)
            s["dd"] = max(s["dd"], 100*(1-(eq-exit_fees)/s["peak"]))
        # Mark in-flight inventory at the receiving bid for indicative equity.
        # A same-scan liquidation or comparison is impossible before delivery.
        net = round(eq-exit_fees-1000,6) if priced else None
        combined = dict(start_usd=1000., equity_usd=eq, pnl_pct=(eq-1000)/10, pnl_usd=eq-1000,
                        realized_pnl_usd=realized, unrealized_pnl_usd=eq-1000-realized,
                        total_fees_usd=fees, total_funding_usd=s["funding"], est_close_fees_usd=exit_fees,
                        net_if_closed_usd=net, open_positions_count=len(ps), closed_trades_count=s["cycles"],
                        win_rate_pct=round(100*s["wins"]/s["cycles"],1) if s["cycles"] else None)
        accounts = dict(combined=combined,
                        spot=dict(equity_usd=cash+spot, cash_usd=cash, spot_value_usd=spot,
                                  pnl_usd=cash+spot-500, fees_usd=s["fees"]+s["network"]),
                        hedge=dict(equity_usd=hedge, free_collateral_usd=s["collateral"], margin_used_usd=margin,
                                   pnl_usd=hedge-500, funding_usd=s["funding"], fees_usd=s["hedge_fees"],
                                   min_margin_ratio_pct=min((p["margin_ratio_pct"] for p in ps),default=None)))
        return dict(accounts=accounts, started_at_ms=s["start"], started_at_kst=_format_kst(s["start"]),
                    scans=s["scans"], max_dd_pct=round(s["dd"],4), utilization_pct=deployed,
                    mean_utilization_pct=s["usage"]/s["scans"], net_if_closed_usd=net,
                    closed=s["cycles"], wins=s["wins"], fills=s["launched"], signal_count=s["signals"],
                    open_positions=ps, stale_symbols=stale, closed_trades=s["closed"], entry_signals=signals,
                    candidates=pairs[:8], stocked=stocked[:8], route_count=len(pairs), stocked_count=len(stocked),
                    seeds=seeds, active=s["active"], cash=s["cash"], stopped=s["stopped"],
                    settled_usd=s["settled"], network_usd=s["network"], trade_usd=fees-s["network"])
