"""Inventory, timing and attribution checks for the fifth paper portfolio."""
from copy import deepcopy

import pytest

from backend.upbit_arb_scanner import transfer_market
from backend.upbit_carry_comparison import CarryComparison
from backend.upbit_carry_depth import CarryDepth
from backend.upbit_transfer_loop import TransferLoop, transfer_rules

START = 1798800000000
MIN = 60_000


def market(high=10):
    result = {}
    for sym, rail, up in [("A", "out", 10), ("B", "in", high)]:
        top = dict(askPrice=10, bidPrice=10, askQty=100, bidQty=100)
        quote = dict(bn=top, future=top.copy(), up=dict(bid=[(up*1300, 100)], ask=[(up*1300, 100)]),
                     safe=True, fx=1300, funding=.01, next=START+60*MIN)
        quote[rail] = dict(network=sym, fee=.001, minimum=.02, eta=5 if rail=="out" else 20)
        result[sym] = quote
    return result


def test_preposition_fees_hedging_and_settlement():
    t = TransferLoop()
    initial = t.advance(market(), [], START)
    assert initial["accounts"]["combined"]["total_fees_usd"] == pytest.approx(.12)
    assert initial["net_if_closed_usd"] == pytest.approx(-.24)
    launched = t.advance(market(10.2), [], START+MIN)
    assert len(launched["active"]) == launched["fills"] == 1
    c = launched["active"][0]
    assert c["out"]["qty"]*10*.999 == pytest.approx(35)
    assert (c["in"]["qty"]+.001)*10*1.001 == pytest.approx(35)
    profit = c["in"]["qty"]*10.2*.9995 - (c["out"]["qty"]+.001)*10*1.0005
    assert c["net_usd"] == pytest.approx(profit)
    assert launched["network_usd"] == pytest.approx(.02)
    assert launched["trade_usd"] == pytest.approx(.12+c["out"]["trade_fees"]+c["in"]["trade_fees"])
    assert launched["net_if_closed_usd"] is None and launched["settled_usd"] == 0
    t = TransferLoop(saved=deepcopy(t.s))
    for i in (2, 10, 11, 20):
        d = t.advance(market(10.2), [], START+i*MIN)
        assert len(d["entry_signals"]) == 1 and d["fills"] == 1
        assert all(p["short_qty"] == p["qty"] == 4.8 for p in d["open_positions"])
        assert bool(t.s["positions"]["A"]["locked"]) == (i < 11)
        assert t.s["positions"]["B"]["locked"] > 0
    missing = market()
    del missing["B"]["in"]
    assert t.advance(missing, [], START+21*MIN)["closed"] == 0
    done = t.advance(market(), [], START+22*MIN)
    assert done["closed"] == done["wins"] == 1 and not done["active"]
    assert done["settled_usd"] == pytest.approx(profit)
    assert done["net_if_closed_usd"] == pytest.approx(profit-.24, abs=1e-6)
    assert done["cash"]["Binance"] == pytest.approx(100-48*1.001)
    assert done["cash"]["Upbit"] == pytest.approx(400-48*1.0005+profit)


def test_independent_signals_and_safeguards():
    t = TransferLoop()
    d = t.advance(market(10.2), [], START)
    assert d["entry_signals"] and not d["fills"] and not d["open_positions"]
    assert d["seeds"][1]["basis_check"] == "WAITING"
    bad = market()
    del bad["A"]["out"]
    unavailable = t.advance(bad, [], START+1)
    assert not unavailable["open_positions"] and unavailable["net_if_closed_usd"] is None
    for bad_key in ("bn", "future"):
        bad = market()
        bad["A"][bad_key]["bidQty"] = 1
        assert not t.advance(bad, [], START+(2 if bad_key=="bn" else 3))["open_positions"]
    t.advance(market(), [], START+4)
    bad = market(10.2)
    bad["B"]["future"] = {}
    d = t.advance(bad, [], START+5)
    assert d["stale_symbols"] == ["B"] and d["entry_signals"] and not d["fills"]
    assert d["net_if_closed_usd"] is None
    bad = market(10.2)
    bad["A"]["up"]["ask"] = [(13000,1)]
    assert not t.advance(bad, [], START+6)["entry_signals"]
    damaged = deepcopy(t.s)
    damaged["positions"]["A"]["qty"] = 3
    with pytest.raises(ValueError):
        TransferLoop(saved=damaged)


def test_funding_and_guard_during_transit():
    t = TransferLoop()
    t.advance(market(), [], START)
    m = market(10.2)
    t.advance(m, [], START+59*MIN)
    m["B"]["future"]["askPrice"] = 17
    for q in m.values():
        q.update(next=START+120*MIN, funding=-.01)
    d = t.advance(m, [], START+60*MIN)
    assert d["stopped"] and len(d["open_positions"]) == 2
    paid = (48+4.8*17)*.0001
    assert d["accounts"]["combined"]["total_funding_usd"] == pytest.approx(paid)
    d = t.advance(m, [], START+70*MIN)
    assert len(d["open_positions"]) == 1 and d["open_positions"][0]["symbol"] == "B"
    d = t.advance(m, [], START+80*MIN)
    assert d["closed"] == 1 and not d["active"] and not d["open_positions"]
    assert d["accounts"]["combined"]["total_funding_usd"] == pytest.approx(paid)
    assert d["net_if_closed_usd"] == pytest.approx(d["accounts"]["combined"]["realized_pnl_usd"])
    assert not t.advance(m, [], START+81*MIN)["open_positions"]


def test_rule_effects():
    for rules in ({"min_edge_pct":-1}, {"use_edge":1}, {"ticket_usd":50}, {"foo":1}, {"in_minutes":1.1}):
        with pytest.raises(ValueError):
            transfer_rules(rules)
    m = market(10.2)
    m["B"]["funding"] = -.001
    f = TransferLoop(dict(use_max_seed_basis=False, min_edge_pct=4))
    assert not f.advance(m, [], START)["entry_signals"] and not f.s["positions"]
    t = TransferLoop(dict(use_edge=False, use_max_seed_basis=False, use_min_funding=False,
                          out_minutes=35, upbit_bps=0, binance_bps=0, perp_bps=0, ticket_usd=20))
    first = t.advance(m, [], START)
    assert len(first["open_positions"]) == 2 and first["entry_signals"] and not first["fills"]
    d = t.advance(market(), [], START+1)
    assert d["active"][0]["out"]["minutes"] == 35 and d["active"][0]["out"]["qty"] == 2
    assert d["trade_usd"] == 0 and d["active"][0]["net_usd"] == pytest.approx(-.02)


def test_matching_network_and_verified_terms():
    checks = {k:{"status":"PASS"} for k in ("identity_match","binance_trading","upbit_no_warning")}
    rows = [dict(symbol="XLM", safeguards=checks, usdt_mid_krw=1300, used_orderbook=True, bn_funding_8h_pct=.01)]
    depth = CarryDepth({"XLM":[]}, {}, {})
    wallet = {"XLM":[dict(wallet_state="working", net_type="XLM")]}
    n = dict(network="XLM", withdrawEnable=True, depositEnable=True, withdrawFee="0.02", withdrawMin="1",
             estimatedArrivalTime=25)
    coins = {"XLM":{"networkList":[n]}}
    def get(terms=None):
        return transfer_market(rows,depth,wallet,coins,terms or {},{})["XLM"]
    assert "out" not in get() and get()["in"]["fee"] == .02
    assert get({"XLM":dict(fee=.005, minimum=.01)})["out"]["fee"] == .005
    n["withdrawEnable"] = False
    assert "in" not in get() and "XLM" in get()["receiving"]["in"]
    n["network"] = "BSC"
    assert "in" not in get() and "out" not in get({"XLM":dict(fee=.005, minimum=.01)})


def test_migrate_resume_compare_and_explicit_reset(tmp_path):
    path = tmp_path/"comparison.json"
    old = CarryComparison(path)
    old.update([], {}, START)
    trial = CarryComparison(path, with_transfer=True)
    trial.update([], {}, START+MIN, transfer_market=market())
    d = trial.snapshot()
    assert d["four_matched"]["started_at_ms"] == START
    assert d["matched"]["started_at_ms"] == START+MIN
    assert d["matched"]["changes"]["transfer"] == pytest.approx(-.24)
    trial.update([], {}, START+2*MIN, transfer_market=market(10.2))
    assert not d["transfer"]["active"]
    assert trial.snapshot()["matched"]["changes"]["transfer"] is None
    restored = CarryComparison(path)
    restored.update([], {}, START+25*MIN, transfer_market=market())
    d = restored.snapshot()
    assert d["transfer"]["closed"] == 1 and d["transfer"]["scans"] == 3 and d["four"]["scans"] == 4
    assert d["matched"]["changes"]["transfer"] > 0 and len(d["matched"]["curve"][-1]) == 6
    with pytest.raises(ValueError):
        restored.restart(old.rules, START)
    rules = deepcopy(d["rules"])
    rules["transfer"]["ticket_usd"] = 15
    restored.restart(rules, START)
    assert CarryComparison(path).transfer.rules["ticket_usd"] == 15
    assert restored.transfer.s["scans"] == 0


def test_hedge_depth_and_last_priced_curve_across_missing_quotes():
    t = CarryComparison(with_transfer=True)
    t.update([], {}, START, transfer_market=market())
    m = market()
    m["B"]["future"]["askQty"] = 1
    def depth(book):
        return CarryDepth({}, {k:v["future"] for k,v in m.items()}, {}, lambda sym, proxy:book)
    t.update([], {}, START+MIN, transfer_market=m, depth=depth({"asks":[[10.1,1], [10.2,4]]}))
    d = t.snapshot()
    assert not d["transfer"]["stale_symbols"]
    pos = d["transfer"]["open_positions"][1]
    assert pos["cover"] == pytest.approx(10.1+3.8*10.2)
    assert d["matched"]["curve"][-1][0] == START+MIN
    t.update([], {}, START+2*MIN, transfer_market=m, depth=depth({"asks":[[10,1]]}))
    missing = t.snapshot()
    assert missing["transfer"]["stale_symbols"] == ["B"]
    assert missing["matched"]["changes"]["transfer"] is None
    assert missing["matched"]["curve"] == d["matched"]["curve"]


def test_missing_cut_does_not_charge_funding_against_a_stale_cover():
    t = TransferLoop()
    m = market()
    m["A"].update(next=START+MIN, quote_times={"cutoff_ms": START})
    t.advance(m, [], START)
    d = t.advance({}, [], START+2*MIN)
    assert d["accounts"]["combined"]["total_funding_usd"] == 0
    assert "A" in d["stale_symbols"]
    m["A"].update(next=START+60*MIN, quote_times={"cutoff_ms": START+3*MIN})
    m["A"]["future"]["askPrice"] = 11
    d = t.advance(m, [], START+3*MIN)
    a = next(p for p in d["open_positions"] if p["symbol"] == "A")
    assert a["entry_quotes"]["cutoff_ms"] == START
    assert a["quote_times"]["cutoff_ms"] == START+3*MIN
    assert a["funding"] == pytest.approx(11*a["qty"]*.0001)
