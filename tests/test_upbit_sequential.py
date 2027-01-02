"""Forward paper ledger tests. Synthetic quotes only, no exchange requests."""
from copy import deepcopy

import pytest

from backend.upbit_carry_comparison import CarryComparison
from backend.upbit_sequential import SequentialTransfer, sequential_rules
from backend.upbit_arb_scanner import _sequential_markets

NOW = 1_798_800_000_000
MIN = 60_000


def market(a=9.9, b=10.4, c=10.1):
    result = {}
    for sym, px in (("A",a), ("B",b), ("C",c)):
        rail = dict(network=sym, eta=5, fee=.01, minimum=.05)
        top = dict(bidPrice=10, askPrice=10, bidQty=200, askQty=200)
        q = dict(up={side:[(px*1250, 200)] for side in ("bid","ask")}, bn=top,
                 future=top.copy(), fx=1250, funding=.01, next=NOW+60*MIN, safe=True,
                 out=rail, out_networks={sym:rail}, receiving={"out":[sym],"in":[sym]})
        q["in"] = dict(rail, eta=20)
        result[sym] = q
    return result


def test_all_in_reselect_only_on_delivery_and_settle_at_new_prices():
    t = SequentialTransfer()
    first = t.advance(market(), NOW)
    a = first["active"][0]
    assert a["symbol"] == "A" and a["qty"] == a["short_qty"]
    assert a["margin"]*1.0005 == pytest.approx(500.)
    assert a["cost"] == pytest.approx((a["qty"]+.01)*9.9)
    assert first["cash"]["Upbit"] == pytest.approx(500-a["cost"]*1.0005)
    assert first["net_if_closed_usd"] is None and first["marked_usd"] == pytest.approx(a["quote_net_usd"], abs=1e-6)
    assert first["settled_usd"] == 0 and len(first["entry_signals"]) == 2
    t = SequentialTransfer(saved=deepcopy(t.s))
    m = market(c=10.7)
    for key in ("bn", "future"):
        m["A"][key].update(bidPrice=11,askPrice=11)
    m["A"]["receiving"]["out"] = []
    for minute in (9,10,11):
        d = t.advance(m, NOW+minute*MIN)
        assert d["active"][0]["symbol"] == "A" and d["fills"] == 1
        assert d["entry_signals"][1]["symbol"] == "C"
    m["A"]["receiving"]["out"] = ["A"]
    d = t.advance(m, NOW+12*MIN)
    assert d["closed"] == 1 and d["fills"] == 2 and d["cycles"] == 0
    sale = 11*a["qty"]
    pnl = sale*.999 - a["cost"]*1.0005 + a["margin"]*.9995 - sale*1.0005
    assert d["settled_usd"] == pytest.approx(pnl)
    assert d["closed_trades"][0]["sale"] == pytest.approx(sale)
    c = d["active"][0]
    assert c["symbol"] == "C" and c["side"] == "in"
    assert c["due_ms"] == NOW+32*MIN
    assert c["short_qty"] == pytest.approx(c["cost"]/10-.01)
    assert d["cash"]["Binance"] == pytest.approx(sale*.999-c["cost"]*1.001)
    assert min(d["cash"]["Binance"],d["accounts"]["hedge"]["free_collateral_usd"]) < 1e-6
    t = SequentialTransfer(saved=deepcopy(t.s))
    # A premium can vanish before arrival. No more outgoing rails.
    m = market(c=9.8)
    for q in m.values():
        q.pop("out")
    assert t.advance(m,NOW+31*MIN)["closed"] == 1
    done = t.advance(m,NOW+32*MIN)
    assert not done["active"] and done["cycles"] == 1
    pnl += 9.8*c["qty"]*.9995 - c["cost"]*1.001 - .001*c["margin"]
    assert done["net_if_closed_usd"] == pytest.approx(pnl, abs=1e-6)
    assert done["closed_trades"][0]["cycle_usd"] == pytest.approx(pnl)
    assert done["network_usd"] == pytest.approx(.199)
    assert done["accounts"]["combined"]["equity_usd"] == pytest.approx(1000+pnl)


def test_losing_legs_default_switches_and_signals_independent_of_funds():
    m = market(a=10.05)
    open_trial = SequentialTransfer()
    d = open_trial.advance(m,NOW)
    assert d["active"][0]["quote_net_usd"] < 0 and d["cash"]["Upbit"] < 1e-8
    assert SequentialTransfer().advance(m,NOW,enabled=False)["entry_signals"] == d["entry_signals"]
    wait = SequentialTransfer({"use_out_limit":True})
    d = wait.advance(m,NOW)
    assert not d["active"] and [s["side"] for s in d["entry_signals"]] == ["in"]
    assert d["candidates"][0]["check"] == "WAITING"
    wait = SequentialTransfer({"use_in_limit":True,"min_in_pct":5,"out_minutes":12})
    wait.advance(m,NOW)
    assert wait.advance(m,NOW+10*MIN)["active"]
    flat = wait.advance(m,NOW+12*MIN)
    assert flat["side"] == "in" and not flat["active"] and flat["closed"] == 1
    assert wait.advance(market(c=10.6),NOW+13*MIN)["active"][0]["symbol"] == "C"
    for rules in ({"max_out_pct":200}, {"min_in_pct":float("nan")}, {"use_in_limit":1},
                  {"ticket_usd":10}, {"in_minutes":0}):
        with pytest.raises(ValueError):
            sequential_rules(rules)


def test_missing_mark_funding_once_and_safety_stop_waits_for_delivery():
    t = SequentialTransfer()
    m = market()
    m["A"]["next"] = NOW+MIN
    a = t.advance(m,NOW)["active"][0]
    m["A"].update(next=NOW+90*MIN,funding=-.02)
    m["A"]["future"]["askPrice"] = 17
    d = t.advance(m,NOW+2*MIN)
    payment = 17*a["qty"]*.0001
    assert d["stopped"] and d["active"][0]["funding"] == pytest.approx(payment)
    empty = t.advance({}, NOW+11*MIN)
    assert empty["stale_symbols"] == ["A"] and empty["marked_usd"] is None and empty["closed"] == 0
    d = t.advance(m,NOW+12*MIN)
    assert d["stopped"] and not d["active"] and d["closed"] == 1
    assert d["accounts"]["combined"]["total_funding_usd"] == pytest.approx(payment)
    assert d["entry_signals"]


def test_migrate_five_no_rebase_of_older_portfolios_and_resume(tmp_path):
    path = tmp_path/"paper.json"
    old = CarryComparison(path,with_transfer=True)
    old.update([],{},NOW,transfer_market=market())
    older = old.snapshot()
    six = CarryComparison(path,with_sequential=True)
    six.update([],{},NOW+MIN,transfer_market=market())
    d = six.snapshot()
    assert d["ok"] and d["five_matched"]["started_at_ms"] == NOW
    assert d["transfer"]["started_at_ms"] == older["transfer"]["started_at_ms"]
    assert d["matched"]["started_at_ms"] == NOW+MIN
    assert d["matched"]["changes"]["transfer"] == 0
    assert d["matched"]["changes"]["sequential"] == d["sequential"]["marked_usd"]
    assert d["sequential"]["net_if_closed_usd"] is None
    fresh = CarryComparison(path)
    fresh.update([],{},NOW+11*MIN,transfer_market=market(c=10.7))
    current = fresh.snapshot()
    assert len(current["matched"]["curve"][-1]) == 7
    assert current["sequential"]["active"][0]["symbol"] == "C"
    assert current["sequential"]["closed"] == 1 and d["sequential"]["closed"] == 0
    with pytest.raises(ValueError):
        fresh.restart(older["rules"],NOW)
    settings = deepcopy(current["rules"])
    settings["sequential"]["in_minutes"] = 37
    fresh.restart(settings,NOW)
    assert CarryComparison(path).sequential.rules["in_minutes"] == 37


def test_verified_network_fee_expiry_does_not_expand_fifth_ledger(monkeypatch):
    seen = []
    def terms(sym, network):
        seen.append((sym,network))
        return {"fee":.03,"minimum":1}
    monkeypatch.setattr("backend.upbit_arb_scanner._upbit_withdrawal_terms",terms)
    cache = {}
    for ts in (10,20,930):
        m = market()
        del m["A"]["out"]
        m["A"]["out_networks"] = {"ETH":dict(network="ETH",eta=16)}
        _sequential_markets(m,cache,ts)
        assert "out" not in m["A"] and m["A"]["sequential_out"]["fee"] == .03
        assert SequentialTransfer().advance(m,NOW)["active"][0]["network"] == "ETH"
    assert seen == [("A","ETH")]*2


def test_deeper_mark_cannot_change_rank_and_hedge_quantities_survive_restart():
    t = SequentialTransfer()
    t.advance(market(), NOW)
    before = deepcopy(t.s)
    m = market()
    m["A"]["future"]["askQty"] = 1
    missing = t.advance(m,NOW+MIN)
    assert missing["stale_symbols"] == ["A"]
    m["A"]["mark_books"] = {"perp":{"ask":[(10.,1.), (10.02,100.)]}}
    d = SequentialTransfer(saved=deepcopy(before)).advance(m,NOW+MIN)
    assert not d["stale_symbols"] and d["entry_signals"] == missing["entry_signals"]
    before["active"]["short_qty"] -= 1
    with pytest.raises(ValueError):
        SequentialTransfer(saved=before)


def test_missing_cut_defers_funding_and_delivery_until_both_legs_are_priced():
    t = SequentialTransfer()
    m = market()
    m["A"].update(next=NOW+MIN, quote_times={"cutoff_ms": NOW})
    first = t.advance(m, NOW)["active"][0]
    assert first["entry_quotes"] == {"cutoff_ms": NOW}
    d = t.advance({}, NOW+11*MIN)
    assert d["active"][0]["funding"] == 0 and d["active"][0]["quote_times"] is None
    assert d["closed"] == 0 and d["stale_symbols"] == ["A"]
    m["A"].update(next=NOW+60*MIN, quote_times={"cutoff_ms": NOW+12*MIN})
    m["A"]["future"]["askPrice"] = 11
    d = t.advance(m, NOW+12*MIN)
    assert d["accounts"]["combined"]["total_funding_usd"] == pytest.approx(11*first["qty"]*.0001)
    assert d["closed_trades"][0]["quote_times"]["cutoff_ms"] == NOW+12*MIN
