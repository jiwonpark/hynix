"""Focused tests for the zero-transfer Upbit spot / perp carry paper tracker."""

from backend.upbit_inventory_carry import (
    InventoryCarryConfig,
    InventoryCarryTracker,
    evaluate_carry_candidates,
)


def _row(*, funding=0.0, up_buy=100.0, up_sell=None, perp_bid=100.0, perp_ask=None):
    if up_sell is None:
        up_sell = up_buy
    if perp_ask is None:
        perp_ask = perp_bid
    return {
        "symbol": "HOME",
        "hedge_venue": "BINANCE_FUT",
        "usdt_mid_krw": 1300.0,
        "upbit_buy_vwap_krw": up_buy * 1300.0,
        "upbit_vwap_krw": up_sell * 1300.0,
        "bn_fut_bid_usd": perp_bid,
        "bn_fut_ask_usd": perp_ask,
        "bn_funding_8h_pct": funding,
        "upbit_l15_depth_usd": 5000.0,
        "used_orderbook": True,
        "safeguards": {
            "binance_trading": {"status": "PASS"},
            "identity_match": {"status": "PASS"},
            "upbit_no_warning": {"status": "PASS"},
        },
    }


def test_strict_entry_requires_nonnegative_funding_and_nonpositive_premium():
    cfg = InventoryCarryConfig()

    clean = evaluate_carry_candidates([_row(funding=0.0)], None, cfg)[0]
    assert cfg.min_funding_8h_pct == 0.0
    assert cfg.max_entry_premium_pct == 0.0
    assert clean["entry_signal"] is True

    negative_funding = evaluate_carry_candidates([_row(funding=-0.001)], None, cfg)[0]
    assert negative_funding["conditions"]["min_funding_8h"]["status"] == "WAITING"
    assert negative_funding["entry_signal"] is False

    positive_premium = evaluate_carry_candidates([_row(up_buy=100.2)], None, cfg)[0]
    assert positive_premium["conditions"]["max_entry_premium"]["status"] == "WAITING"
    assert positive_premium["entry_signal"] is False


def test_tracker_opens_harvests_and_rearms_after_snapback(tmp_path):
    tracker = InventoryCarryTracker(storage_path=tmp_path / "carry.json")
    now = 1_800_000_000_000

    tracker.update([_row(funding=0.0)], None, now)
    first = tracker.snapshot(now_ms=now)
    assert len(first["entry_signals"]) == 1
    assert len(first["open_positions"]) == 1

    # Upbit spikes while the perp stays near entry: the paper pair should harvest.
    spike_time = now + 60_000
    tracker.update(
        [_row(up_buy=102.0, up_sell=102.0, perp_bid=100.2, perp_ask=100.2, funding=0.0)],
        None,
        spike_time,
    )
    harvested = tracker.snapshot(now_ms=spike_time)
    assert harvested["open_positions"] == []
    assert harvested["closed_trades"][0]["exit_reason"] == "TAKE_PROFIT"
    assert harvested["closed_trades"][0]["net_pnl_usd"] > 0

    # Once the premium snaps back and the cooldown expires, it can re-arm.
    rearm_time = spike_time + 121_000
    tracker.update([_row(funding=0.0)], None, rearm_time)
    rearmed = tracker.snapshot(now_ms=rearm_time)
    assert len(rearmed["open_positions"]) == 1


def test_matched_trial_broad_entries_are_capacity_independent_and_fully_collateralized(tmp_path):
    from backend.upbit_carry_comparison import CarryComparison
    trial = CarryComparison(tmp_path / "trial.json")
    now = 1_800_000_000_000
    rows = [dict(_row(), symbol=f"C{i}") for i in range(70)]
    trial.update(rows, {}, now, {})
    snap = trial.snapshot()
    assert snap["started_at_ms"] == now
    assert snap["four"]["fills"] == 4
    assert snap["basket"]["fills"] == 70
    for key in ("four", "basket"):
        arm = snap[key]
        assert len(arm["entry_signals"]) == 70
        assert arm["accounts"]["combined"]["start_usd"] == 1000
        assert arm["accounts"]["hedge"]["free_collateral_usd"] >= 0
        assert arm["accounts"]["upbit"]["cash_usd"] >= 0
        assert 99 < arm["utilization_pct"] <= 100
        assert abs(arm["net_if_closed_usd"] + 0.9995) < 0.001
        assert abs(arm["max_dd_pct"] - 0.09995) < 0.0001
    trial.update(rows, {}, now + 1000, {})
    assert trial.snapshot()["basket"]["signal_count"] == 140
    assert trial.snapshot()["basket"]["fills"] == 70
    assert trial.snapshot()["four"]["fills"] == 4


def test_spike_credit_sizing_capture_reentry_and_restart(tmp_path):
    from backend.upbit_carry_comparison import CarryComparison
    path = tmp_path / "trial.json"
    trial = CarryComparison(path)
    now = 1_800_000_000_000
    rows = [dict(_row(funding=-0.03, up_buy=100.2), symbol=s) for s in ("A", "B", "C")]
    rows.append(dict(_row(funding=-0.06), symbol="D"))
    history = [{"symbol": s, "peak_net_pct": 1.3} for s in ("A", "A", "C", "D")]
    ins = {"data_span_hours": 48}
    trial.update(rows, ins, now, {}, history=history)
    snap = trial.snapshot()
    basket = snap["basket"]
    assert not snap["four"]["entry_signals"]
    sizes = {p["symbol"]: p["notional_usd"] for p in basket["open_positions"]}
    assert sizes == {"A": 16.67, "C": 15.0}
    scan2 = now + 15_000
    # A new scanner spike can persist across scans. An exit-only quote never creates a signal.
    trial.update([], ins, scan2, {"A": scan2}, [dict(_row(up_buy=100.3), symbol="A")])
    assert trial.snapshot()["basket"]["stale_symbols"] == ["C"]
    assert trial.snapshot()["net_difference_usd"] is None
    trial = CarryComparison(path)
    assert trial.held_symbols() == {"A","C"}
    trial.update([], ins, now + 30_000, {"A": scan2}, [dict(_row(up_buy=102), symbol="A"), rows[2]])
    snap = trial.snapshot()
    assert snap["spike_count"] == 1
    assert snap["basket"]["covered"] == snap["basket"]["captured"] == 1
    assert snap["basket"]["closed"] == snap["basket"]["wins"] == 1
    assert snap["basket"]["entry_signals"] == []
    assert snap["four"]["captured"] == 0
    assert snap["basket"]["net_if_closed_usd"] > 0
    assert snap["net_difference_usd"] == snap["basket"]["net_if_closed_usd"]
    trial.update(rows, ins, now + 45_000, {}, history=history)
    assert trial.snapshot()["basket"]["fills"] == 2
    trial.update(rows, ins, now + 160_000, {}, history=history)
    assert trial.snapshot()["basket"]["fills"] == 3
    assert trial.snapshot()["basket"]["captured"] == 1


def test_trial_settings_and_funding_debit_do_not_change_original_tracker(tmp_path):
    from backend.upbit_arb_scanner import UpbitArbScanner
    import pytest
    scanner = UpbitArbScanner(storage_path=None, carry_state_path=tmp_path / "carry.json")
    trial = scanner.carry_comparison
    now = 1_800_000_000_000
    scanner.inventory_carry.update([_row()], {}, now)
    original = (tmp_path / "carry.json").read_bytes()
    trial.update([_row()], {}, now, {})
    settings = {k: dict(v) for k, v in trial.snapshot()["rules"].items()}
    with pytest.raises(ValueError):
        trial.restart(settings, 0)
    settings["basket"].update(ticket_usd=25, use_spike_budget=False, funding_budget_pct=0.02,
                              use_take_profit=False, use_max_entry_premium=False)
    trial.restart(settings, now)
    trial.update([_row(funding=-0.03, up_buy=100.5)], {}, now + 1, {})
    assert trial.snapshot()["basket"]["open_positions"][0]["notional_usd"] == 25
    trial.update([_row(funding=-0.03, up_buy=102)], {}, now + 2, {})
    assert trial.snapshot()["basket"]["closed"] == 0
    trial.update([_row(funding=-0.03, up_buy=102)], {}, now + 28_800_001, {})
    result = trial.snapshot()["basket"]
    assert result["closed_trades"][0]["exit_reason"] == "FUNDING_BUDGET"
    assert result["accounts"]["combined"]["total_funding_usd"] < 0
    assert (tmp_path / "carry.json").read_bytes() == original
    assert len(scanner.inventory_carry.open_positions) == 1


def test_trial_never_assumes_ticker_exit_or_overwrites_invalid_state(tmp_path):
    from backend.upbit_carry_comparison import CarryComparison
    path = tmp_path / "trial.json"
    trial = CarryComparison(path)
    now = 1_800_000_000_000
    trial.update([_row()], {}, now, {})
    trial.update([dict(_row(up_buy=110), used_orderbook=False)], {}, now + 1, {})
    assert trial.snapshot()["basket"]["stale_symbols"] == ["HOME"]
    assert trial.snapshot()["four"]["closed"] == 0
    path.write_text("broken")
    trial = CarryComparison(path)
    trial.update([_row()], {}, now + 2, {})
    assert not trial.snapshot()["ok"]
    assert path.read_text() == "broken"


def test_no_transfer_spikes_ignore_wallet_outages_and_require_preexisting_inventory():
    from backend.upbit_carry_comparison import CarryComparison
    trial = CarryComparison()
    now = 1_800_000_000_000
    start = _row()
    start["safeguards"]["upbit_wallet_working"] = {"status":"BLOCKED"}
    trial.update([start], {}, now, expected_books=1)
    assert trial.snapshot()["eligible_books"] == 1
    for i, rows in enumerate(([_row(up_buy=100.6)], [], [_row(up_buy=102)])):
        trial.update(rows, {}, now + (i + 1) * 20_000)
    snap = trial.snapshot()
    assert snap["spike_count"] == 1
    for key in ("four", "basket"):
        assert snap[key]["covered"] == snap[key]["captured"] == 1
    trial.update([start], {}, now + 70_000)
    trial.update([_row(up_buy=101)], {}, now + 90_000)
    assert trial.snapshot()["spike_count"] == 2
    assert trial.snapshot()["four"]["covered"] == 1


def _depth(asks, bids, top=(100, 100, 1000, 1000), load=None):
    from backend.upbit_carry_depth import CarryDepth
    from itertools import zip_longest
    levels = [dict(ask_price=a*1300, ask_size=aq, bid_price=b*1300, bid_size=bq)
              for (a, aq), (b, bq) in zip_longest(asks, bids, fillvalue=(0, 0))]
    bid, ask, bq, aq = top
    return CarryDepth({"HOME": levels}, {"HOME": dict(bidPrice=bid, askPrice=ask,
                                                       bidQty=bq, askQty=aq)}, {}, load)


def test_sized_entry_and_exact_coin_exit_use_separate_books_and_preserve_signal_size(tmp_path):
    from backend.upbit_carry_comparison import CarryComparison
    import pytest
    now = 1_800_000_000_000
    path = tmp_path / "trial.json"
    trial = CarryComparison(path)
    # The nominal $1k ask fails both premium tests. Actual tickets cost $125 and $10.
    depth = _depth([(99, 0.5), (100, 2), (101, 20)], [(98, 0.2), (97, 20)])
    row = _row(up_buy=100.8, up_sell=97.01)
    trial.update([row], {}, now, depth=depth)
    first = trial.snapshot()
    assert first["ok"]
    for key, budget, qty in [("four", 125, .5 + (125-49.5)/100), ("basket", 10, 10/99)]:
        arm = first[key]
        assert arm["candidates"][0]["signal_ticket_usd"] == budget
        assert arm["entry_signals"][0]["symbol"] == "HOME"
        p = arm["open_positions"][0]
        assert p["qty"] == pytest.approx(qty, abs=1e-6)
        assert p["notional_usd"] == budget
        proceeds = min(qty, .2)*98 + max(0, qty-.2)*97
        assert p["exit_spot_usd"] == pytest.approx(proceeds/qty)
        assert arm["net_if_closed_usd"] == pytest.approx(proceeds*.9995-budget*1.0005-qty*100*.001,abs=2e-6)
        old = 97.01*qty*.9995 - budget*1.0005 - qty*100*.001
        assert arm["exit_pricing"]["fixed_net_usd"] == pytest.approx(old,abs=2e-6)
        assert arm["exit_pricing"]["delta_usd"] == pytest.approx((proceeds-97.01*qty)*.9995,abs=1e-6)

    # A rise makes only the smaller, fully covered sale profitable. No $1k TP shortcut.
    trial = CarryComparison(path)
    trial.update([_row(up_buy=104, up_sell=98)], {}, now + 1000,
                 depth=_depth([(104, 30)], [(102, .16), (98, 20)]))
    snap = trial.snapshot()
    assert snap["four"]["closed"] == 0
    assert snap["basket"]["closed"] == 1
    assert snap["basket"]["closed_trades"][0]["net_pnl_usd"] == pytest.approx(
        10/99*102*.9995 - 10*1.0005 - 10/99*.1, abs=0.0001)
    assert snap["basket"]["exit_pricing"]["delta_usd"] == 0


def test_exact_holdings_with_partial_hedge_depth_and_missing_quotes(tmp_path):
    from backend.upbit_carry_comparison import CarryComparison
    import pytest
    path = tmp_path / "trial.json"
    trial = CarryComparison(path)
    now = 1_800_000_000_000
    # Already open under the old method. No changes to entry fills during migration.
    trial.update([_row()], {}, now, {})
    trial = CarryComparison(path)
    calls = []

    def load(sym, proxy):
        calls.append((sym, proxy))
        return dict(asks=[["100", "0.25"], ["101", "1.25"]], bids=[["99", "4"]])

    top = (99, 100, 3, .25)
    depth = _depth([(102, 30)], [(101.1, 30)], top, load)
    trial.update([_row(up_buy=102, up_sell=100, perp_bid=99)], {}, now + 1000, {}, depth=depth)
    snap = trial.snapshot()
    p = snap["four"]["open_positions"][0]
    assert p["qty"] == 1.25
    assert p["entry_kst"] == snap["started_at_kst"]
    assert p["exit_perp_usd"] == pytest.approx(100.8)
    pricing = snap["four"]["exit_pricing"]
    assert pricing["spot_delta_usd"] == pytest.approx(1.25*1.1*.9995)
    assert pricing["hedge_delta_usd"] == pytest.approx(-1.0005)
    assert pricing["fixed_net_usd"] == pytest.approx(-.25)
    assert calls == [("HOME", False)]
    assert snap["basket"]["closed"] == 1
    # No TP or invented mark when there is insufficient hedge depth.
    trial.update([_row(up_buy=110)], {}, now + 2000, {},
                 depth=_depth([(110, 30)], [(110, 30)], top))
    snap = trial.snapshot()
    assert snap["four"]["stale_symbols"] == ["HOME"]
    assert snap["four"]["exit_pricing"] is None and snap["net_difference_usd"] is None
    assert snap["four"]["closed"] == 0


def test_scaled_basket_reprices_entry_after_cash_limits():
    from backend.upbit_carry_comparison import CarryComparison
    import pytest
    trial = CarryComparison()
    now = 1_800_000_000_000
    trial.update([], {}, now, {})
    book = trial.books["basket"]
    book.hedge_cash_usd = 4.002
    depth = _depth([(98, .05), (100, 10)], [(97, 10)])
    trial.update([_row(up_buy=101, up_sell=96)], {}, now+1, {}, depth=depth)
    p = book.open_positions["HOME"]
    assert p["qty"] == pytest.approx(.04)
    assert p["entry_upbit_usd"] == pytest.approx(98)
    assert p["margin_locked_usd"] == pytest.approx(4)
    assert book.hedge_cash_usd >= -1e-10
    assert trial.snapshot()["basket"]["candidates"][0]["signal_ticket_usd"] == 10


def test_hedge_price_slippage_rejects_fill_but_preserves_signal():
    from backend.upbit_carry_comparison import CarryComparison
    trial = CarryComparison()
    depth = _depth([(100, 30)], [(99, 30)], (100, 100, .01, 30),
                   lambda *_: dict(bids=[[100, .01], [98, 30]], asks=[[100, 30]]))
    trial.update([_row()], {}, 1_800_000_000_000, {}, depth=depth)
    for key in ("basket","four"):
        assert trial.snapshot()[key]["signal_count"] == 1
        assert trial.snapshot()[key]["fills"] == 0


def _rotation_universe(**prices):
    return [dict(_row(up_buy=prices.get(s, 99.8 if s in "ABCD" else 100.0)), symbol=s)
            for s in "ABCDEFGHIJK"]


def test_rotation_migrates_paired_checkpoint_without_restarting_or_backdating(tmp_path):
    import json
    from backend.upbit_carry_comparison import CarryComparison
    path = tmp_path / "trial.json"
    trial = CarryComparison(path)
    now = 1_800_000_000_000
    trial.update(_rotation_universe(), {}, now, {"E": now})
    old = json.loads(path.read_text())
    for k in ("ledgers", "stats", "rules"):
        del old[k]["rotation"]
        del old[k]["basket_rotation"]
    for k in ("offsets", "matched", "rotation_spike_start", "basket_offsets", "basket_spike_start", "previous_matched"):
        del old[k]
    path.write_text(json.dumps(old))
    trial = CarryComparison(path)
    trial.update(_rotation_universe(), {}, now+20_000, {"E": now})
    snap = trial.snapshot()
    assert snap["ok"]
    assert snap["four"]["started_at_ms"] == snap["basket"]["started_at_ms"] == now
    assert snap["four"]["scans"] == snap["basket"]["scans"] == 2
    assert snap["rotation"]["scans"] == 1
    assert snap["rotation"]["started_at_ms"] == now+20_000
    assert snap["rotation"]["accounts"]["combined"]["start_usd"] == 1000
    assert snap["rotation"]["spike_count"] == 0 and snap["spike_count"] == 1
    assert snap["rotation"]["fills"] == 4
    assert snap["matched"]["changes"] == {"four": 0, "basket": 0, "rotation": snap["rotation"]["net_if_closed_usd"],
                                          "basket_rotation": snap["basket_rotation"]["net_if_closed_usd"]}
    assert snap["matched"]["curve"][0] == [now+20_000, 0, 0, 0, 0]
    assert all(p["entry_ms"] == now for p in snap["four"]["open_positions"])
    restored = CarryComparison(path)
    assert restored.offsets == trial.offsets
    assert restored.matched == trial.matched
    restored.update(_rotation_universe(), {}, now+40_000)
    assert restored.snapshot()["rotation"]["started_at_ms"] == now+20_000
    assert restored.snapshot()["rotation"]["fills"] == 4


def test_full_book_rotation_is_funded_and_never_books_the_predicted_advantage(tmp_path):
    import pytest
    from backend.upbit_carry_comparison import CarryComparison
    path = tmp_path / "trial.json"
    now = 1_800_000_000_000
    trial = CarryComparison(path)
    trial.update(_rotation_universe(), {}, now)
    trial.update(_rotation_universe(A=100.1, E=99.6), {}, now+20_000)
    result = trial.snapshot()["rotation"]
    assert {c["symbol"] for c in result["entry_signals"]} == set("BCDE")
    assert {p["symbol"] for p in result["open_positions"]} == set("BCDE")
    assert result["switch_count"] == result["closed"] == 1
    close = result["closed_trades"][0]
    assert close["symbol"] == "A" and close["exit_reason"] == "RELATIVE_ROTATION"
    assert close["rotation"]["target"] == "E" and close["rotation"]["status"] == "PASS"
    assert close["rotation"]["value"] == pytest.approx(.302, abs=.001)
    assert close["net_pnl_usd"] == pytest.approx(125/99.8*.3 - close["fees_usd"], abs=.00011)
    ledger = trial.books["rotation"]
    realized = ledger.upbit_realized_pnl_usd + ledger.hedge_realized_pnl_usd
    assert close["net_pnl_usd"] == round(realized, 4)
    assert result["accounts"]["combined"]["realized_pnl_usd"] == round(realized, 2)
    assert result["accounts"]["hedge"]["free_collateral_usd"] >= -1e-8
    assert result["accounts"]["upbit"]["cash_usd"] >= -1e-8
    assert trial.snapshot()["four"]["closed"] == 0
    assert trial.snapshot()["basket"]["closed"] == 0
    again = CarryComparison(path)
    again.update(_rotation_universe(A=99.55,E=100.1), {}, now+40_000)
    # Cooldown prevents a fill but never hides the signal.
    assert "A" in {s["symbol"] for s in again.snapshot()["rotation"]["entry_signals"]}
    assert again.snapshot()["rotation"]["switch_count"] == 1
    assert again.snapshot()["rotation"]["fills"] == 5


def test_rotation_respects_fees_funding_switches_and_earlier_tp():
    from backend.upbit_carry_comparison import CarryComparison, trial_rules
    import pytest
    now = 1_800_000_000_000
    def simulate(changes, mark=100.1, funding=.25):
        t = CarryComparison()
        t._new({"rotation": changes})
        t.update(_rotation_universe(), {}, now)
        rows = _rotation_universe(A=mark, E=99.6)
        rows[0]["bn_funding_8h_pct"] = funding
        t.update(rows, {}, now+20_000)
        return t.snapshot()["rotation"]
    def check(a):
        return next(p["rotation"] for p in a["open_positions"] if p["symbol"] == "A")
    assert check(simulate({}))["status"] == "WAITING"
    assert check(simulate({}))["funding_cost_pct"] == .25
    assert check(simulate({"use_rotation": False}))["status"] == "OFF"
    assert simulate({"use_funding_adjustment": False})["switch_count"] == 1
    assert simulate({"funding_hours": 2})["switch_count"] == 1
    assert simulate({"min_rotation_pct": .35}, funding=0)["switch_count"] == 0
    assert simulate({"min_discount_pct": .5})["fills"] == 0
    assert simulate({"use_discount": False, "min_discount_pct": .5})["fills"] >= 4
    assert simulate({"use_baseline": False}, funding=0)["closed_trades"][0]["rotation"]["value"] == pytest.approx(.30, abs=.001)
    tp = simulate({}, 101)
    assert tp["closed_trades"][0]["exit_reason"] == "TAKE_PROFIT" and tp["switch_count"] == 0
    for invalid in ({"baseline_scans":1.5},{"min_rotation_pct":-1},{"use_discount":1},{"funding_hours":0}):
        with pytest.raises(ValueError):
            trial_rules("rotation", invalid)


def test_rotation_rejects_thin_depth_without_selling_and_requires_fresh_exit():
    from backend.upbit_carry_comparison import CarryComparison
    from backend.upbit_carry_depth import CarryDepth
    now = 1_800_000_000_000
    t = CarryComparison()
    t.update(_rotation_universe(), {}, now)
    rows = _rotation_universe(A=100.1, E=99.6)
    spot = {r["symbol"]: [dict(ask_price=r["upbit_buy_vwap_krw"], ask_size=100,
                               bid_price=r["upbit_vwap_krw"], bid_size=100)] for r in rows}
    hedge = {s: dict(bidPrice=100, askPrice=100, bidQty=100, askQty=100) for s in spot}
    hedge["E"]["bidQty"] = .01
    t.update(rows, {}, now+20_000, depth=CarryDepth(spot, hedge, {}))
    a = t.snapshot()["rotation"]
    assert a["closed"] == 0 and a["fills"] == 4
    assert "E" in {c["symbol"] for c in a["entry_signals"]}
    hedge["E"]["bidQty"] = 100
    hedge["A"]["askQty"] = 0
    t.update(rows, {}, now+40_000, depth=CarryDepth(spot, hedge, {}))
    assert t.snapshot()["rotation"]["stale_symbols"] == ["A"]
    assert t.snapshot()["matched"]["changes"]["rotation"] is None
    assert not t.snapshot()["rotation"]["closed"]
    hedge["A"]["askQty"] = 100
    t.update(rows, {}, now+60_000, depth=CarryDepth(spot, hedge, {}))
    assert t.snapshot()["rotation"]["switch_count"] == 1


def test_shared_depth_primes_exits_first_and_reuses_parallel_switch_quotes():
    from collections import Counter
    from threading import Barrier
    from backend.upbit_carry_depth import CarryDepth, MAX_EXTRA_BOOKS

    calls = []
    gate = Barrier(4, timeout=3)
    def load(sym, proxy):
        calls.append((sym, proxy))
        if sym in "ABCD":
            gate.wait()
        return {"asks":[[100, 50]], "bids":[[100, 50]]}

    top = {sym: dict(askQty=.01, bidQty=.01) for sym in "ABCDEFGHIJKLMNOP"}
    depth = CarryDepth({}, top, {}, load)
    positions = [dict(symbol=s, qty=2, perp_source="BINANCE_FUT_BOOK") for s in "ABBCD"]
    entries = [dict(symbol=s, signal_ticket_usd=125, entry_signal=s!="F", up_buy_usd=100,
                    perp_source="BINANCE_FUT_BOOK") for s in "ABCDEFGHIJKLMNOP"]
    depth.prepare(positions, entries)
    assert set(calls[:4]) == {(s,False) for s in "ABCD"}
    assert ("E",False) in calls and ("F",False) not in calls
    assert len(calls) == MAX_EXTRA_BOOKS - 2 and max(Counter(calls).values()) == 1
    assert depth._hedge("E", entries[4], 1.25, opening=True)["bid"] == [(100,50)]
    assert calls.count(("E", False)) == 1


def test_fourth_portfolio_migrates_without_repricing_the_three_running_histories(tmp_path):
    import json
    from backend.upbit_carry_comparison import CarryComparison
    now = 1_800_000_000_000
    path = tmp_path / "trial.json"
    t = CarryComparison(path)
    t._new({"basket":{"ticket_usd": 12, "weight_spikes": False}, "rotation":{"min_rotation_pct":.22}})
    t.update(_rotation_universe(), {}, now, {"A":now})
    t.update(_rotation_universe(), {}, now+20_000)
    old = json.loads(path.read_text())
    for k in ("ledgers","stats","rules"):
        del old[k]["basket_rotation"]
    for k in ("basket_offsets","basket_spike_start","previous_matched"):
        del old[k]
    old["matched"]["base"].pop()
    for p in old["matched"]["curve"]:
        p.pop()
    path.write_text(json.dumps(old))
    t = CarryComparison(path)
    assert not t.error
    assert t.previous_matched == old["matched"]
    t.update(_rotation_universe(), {}, now+40_000, {})
    d = t.snapshot()
    new = d["basket_rotation"]
    assert new["scans"] == 1 and new["started_at_ms"] == now+40_000
    assert new["accounts"]["combined"]["start_usd"] == 1000 and new["spike_count"] == 0
    assert new["net_if_closed_usd"] < 0
    for k in old["ledgers"]:
        assert d[k]["started_at_ms"] == now and d[k]["scans"] == 3
        assert all(p["entry_ms"] == now for p in d[k]["open_positions"])
    assert d["rules"]["basket_rotation"]["min_rotation_pct"] == .22
    assert all(d["rules"]["basket_rotation"][k]==v for k,v in d["rules"]["basket"].items())
    assert d["matched"]["changes"] == {"four":0,"basket":0,"rotation":0,"basket_rotation":new["net_if_closed_usd"]}
    assert d["previous_matched"]["started_at_ms"] == now
    assert d["previous_matched"]["curve"][:len(old["matched"]["curve"])] == old["matched"]["curve"]
    restored = CarryComparison(path)
    assert not restored.error and restored.matched == t.matched and restored.previous_matched == t.previous_matched
    assert restored.basket_offsets == t.basket_offsets and restored.basket_offsets is not restored.offsets
    restored.update(_rotation_universe(), {}, now+60_000)
    assert restored.snapshot()["basket_rotation"]["started_at_ms"] == now+40_000


def _broad_scan(count=70, switch=False, bid=99.7):
    from backend.upbit_carry_depth import CarryDepth
    prices = {f"C{i:02}":100 for i in range(count)}
    if switch:
        prices.update(C00=100.35, NEW=bid)
    rows = [dict(_row(up_buy=p),symbol=s) for s,p in prices.items()]
    spot = {s:[dict(ask_price=p*1300,ask_size=100,bid_price=p*1300,bid_size=100)] for s,p in prices.items()}
    futures = {s:dict(askPrice=100, bidPrice=100, askQty=100, bidQty=100) for s in prices}
    return rows, CarryDepth(spot, futures, {})


def test_basket_rotation_funds_one_small_switch_and_preserves_broad_entry_stream(tmp_path):
    from backend.upbit_carry_comparison import CarryComparison
    now = 1_800_000_000_000
    path = tmp_path / "trial.json"
    t = CarryComparison(path)
    rows, depth = _broad_scan()
    t.update(rows, {}, now, depth=depth)
    d = t.snapshot()
    assert d["basket"]["fills"] == d["basket_rotation"]["fills"] == 70
    assert d["basket"]["accounts"] == d["basket_rotation"]["accounts"]
    assert d["basket_rotation"]["candidates"][0]["conditions"]["switch_discount"]["status"] == "WAITING"
    assert all(c["entry_signal"] for c in d["basket_rotation"]["candidates"])
    rows, depth = _broad_scan(switch=True)
    t.update(rows, {}, now+20_000, depth=depth)
    d = t.snapshot()
    new, control = d["basket_rotation"], d["basket"]
    assert new["entry_signals"] == control["entry_signals"]
    assert new["switch_count"] == 1 and new["fills"] == 71 and len(new["open_positions"]) == 70
    close = new["closed_trades"][0]
    assert close["symbol"] == "C00" and close["rotation"]["target"] == "NEW"
    assert close["rotation"]["status"] == "PASS"
    assert control["closed"] == 0 and not any(p["symbol"]=="NEW" for p in control["open_positions"])
    target = next(p for p in new["open_positions"] if p["symbol"]=="NEW")
    assert 7 < target["notional_usd"] < 8
    assert new["accounts"]["upbit"]["cash_usd"] >= 0 and new["accounts"]["hedge"]["free_collateral_usd"] >= 0
    again = CarryComparison(path)
    again.update(rows, {}, now+40_000, depth=depth)
    assert again.snapshot()["basket_rotation"]["switch_count"] == 1


def test_smaller_replacement_does_not_rebuy_the_sale_in_the_same_scan():
    from backend.upbit_carry_comparison import CarryComparison
    now = 1_800_000_000_000
    t = CarryComparison()
    t._new({"basket":{"reentry_cooldown_sec":0, "max_entry_premium_pct":0.40}})
    insights = {"symbol_profiles":[dict(symbol="C00", count=10, avg_peak_net_pct=1, peak_net_pct=1)]}
    rows, depth = _broad_scan()
    t.update(rows, insights, now, depth=depth)
    rows, depth = _broad_scan(switch=True)
    t.update(rows, insights, now+20_000, depth=depth)
    new = t.snapshot()["basket_rotation"]
    assert new["switch_count"] == 1 and new["accounts"]["upbit"]["cash_usd"] > 1
    assert "C00" in {s["symbol"] for s in new["entry_signals"]}
    assert "C00" not in {p["symbol"] for p in new["open_positions"]}


def test_basket_rotation_switch_controls_and_quote_failure_keep_regular_entries():
    from backend.upbit_carry_comparison import CarryComparison
    now = 1_800_000_000_000
    for changes, count, thin in (({"use_rotation":False},70,False), ({"min_discount_pct":.4},70,False),
                                  ({"min_rotation_pct":1},70,False), ({},70,True), ({},8,False)):
        t = CarryComparison()
        t._new({"basket_rotation":changes})
        rows, depth = _broad_scan(count)
        t.update(rows, {}, now, depth=depth)
        rows, depth = _broad_scan(count, switch=True)
        if thin:
            depth.futures["NEW"]["bidQty"] = .001
        t.update(rows, {}, now+20_000, depth=depth)
        d = t.snapshot()
        new, control = d["basket_rotation"], d["basket"]
        assert new["switch_count"] == 0 and new["entry_signals"] == control["entry_signals"]
        assert new["accounts"] == control["accounts"]
        assert new["fills"] == count + (count == 8)
        if changes.get("use_rotation") is False:
            assert all(p["rotation"]["status"]=="OFF" for p in new["open_positions"])
