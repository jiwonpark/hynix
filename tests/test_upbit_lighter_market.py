import threading

import pytest

from backend.upbit_carry_comparison import CarryComparison
from backend.upbit_carry_depth import CarryDepth
from backend.upbit_inventory_carry import InventoryCarryTracker, evaluate_carry_candidates
from backend.upbit_lighter_market import (
    HOUR, LEGACY, SOURCE, LighterBooks, current_rates, short_payments, update_book,
)

NOW = HOUR * 500_000


def quote(sym="ETH", bid=101, ask=101.1, rate=.0012, fx=1):
    return dict(symbol=sym, hedge_venue="LIGHTER_0BP", usdt_mid_krw=1300, used_orderbook=True,
                upbit_buy_vwap_krw=130000, upbit_vwap_krw=129870, upbit_l15_depth_usd=5000,
                bn_fut_bid_usd=5, bn_fut_ask_usd=6, binance_bid_usd=7, binance_ask_usd=8,
                bn_funding_8h_pct=-1, bn_next_funding_ms=NOW+8*HOUR,
                lighter=dict(bid_usd=bid*fx, ask_usd=ask*fx, market_id=0, book_ms=NOW,
                             funding_ms=NOW, funding_1h_pct=rate, usdc_usdt=fx),
                safeguards={k: {"status": "PASS"} for k in
                            ("identity_match", "binance_trading", "upbit_no_warning")})


def depth(*rows, payments=None):
    spot = {r["symbol"]: [dict(ask_price=130000, bid_price=129870, ask_size=100, bid_size=100)]
            for r in rows}
    books = {r["symbol"]: {s: [(r["lighter"][s+"_usd"], 100)] for s in ("bid", "ask")} for r in rows}
    return CarryDepth(spot, {}, {}, lambda *_: pytest.fail("unexpected Binance request"),
                      lighter=books, payments=payments)


def test_native_rate_and_book_only_and_no_cross_venue_fallback():
    row = quote()
    tracker = InventoryCarryTracker(None)
    tracker.update([row], None, NOW, depth=depth(row))
    cand = tracker.snapshot()["candidates"][0]
    assert cand["funding_8h_pct"] == .0096 and cand["funding_source"] == "LIGHTER"
    assert cand["next_funding_ms"] == NOW+HOUR
    assert cand["entry_signal"] and cand["perp_bid_usd"] == 101
    assert cand["entry_premium_pct"] == pytest.approx((100/101-1)*100)
    assert tracker.open_positions["ETH"]["perp_source"] == SOURCE
    for absent in (None, dict(row["lighter"], funding_1h_pct=None)):
        assert not evaluate_carry_candidates([dict(row, lighter=absent)], {}, tracker.config)
    tracker.update([dict(row, hedge_venue="BINANCE_FUT")], None, NOW+20_000, depth=depth(row))
    assert tracker.snapshot()["stale_symbols"] == ["ETH"]
    assert not tracker.closed_trades
    costly = quote(rate=-.03)
    tracker.update([costly], None, NOW+20*60_000, depth=depth(costly))
    assert tracker.closed_trades[-1]["exit_reason"] == "FUNDING_BLEED_GUARD"


def test_four_comparison_arms_sweep_native_depth_and_reject_inadequate_size():
    rows = [quote(), quote("ABC", bid=100, ask=100.1)]
    d = depth(*rows)
    d.lighter["ETH"]["bid"] = [(101, .25), (100.5, 5)]
    d.lighter["ETH"]["ask"] = [(101.1, .25), (101.2, 5)]
    trial = CarryComparison()
    trial.update(rows, {}, NOW, depth=d)
    for key, arm in trial.books.items():
        item = trial.snapshot()[key]
        cand = next(c for c in item["candidates"] if c["symbol"] == "ETH")
        assert cand["funding_8h_pct"] == .0096
        assert cand["perp_source"] == SOURCE
        assert arm.open_positions["ETH"]["entry_perp_bid_usd"] == pytest.approx(
            101 if key.startswith("basket") else 100.6)
    d.lighter["ETH"]["ask"] = [(101.1, .000001)]
    trial.update(rows, {}, NOW+20_000, depth=d)
    for key in trial.books:
        assert "ETH" in trial.snapshot()[key]["stale_symbols"]


def test_signed_settlements_missing_hour_retry_restart_and_no_eight_hour_double_count(tmp_path):
    tracker = InventoryCarryTracker(tmp_path/"state.json")
    row = quote()
    tracker.update([row], None, NOW-HOUR-1, depth=depth(row))
    qty = tracker.open_positions["ETH"]["qty"]
    events = [dict(timestamp=ts//1000, value=v, direction=side) for ts,v,side in (
        (NOW-2*HOUR, "25", "long"), (NOW-HOUR, ".10", "long"),
        (NOW-HOUR, ".10", "long"), (NOW, ".04", "short"), (NOW+HOUR, ".20", "long"))]
    paid = short_payments(events, NOW-HOUR, NOW)
    assert paid == {NOW-HOUR: .1, NOW: -.04}
    tracker.update([row], None, NOW, depth=depth(row, payments={"ETH": {NOW: -.04}}))
    assert tracker.snapshot()["stale_symbols"] == ["ETH"]
    assert tracker.hedge_funding_usd == 0
    d = depth(row, payments={"ETH": paid})
    tracker.update([row], None, NOW+1, depth=d)
    assert tracker.hedge_funding_usd == pytest.approx(.06*qty)
    tracker = InventoryCarryTracker(tracker.storage_path)
    tracker.update([row], None, NOW+2, depth=d)
    assert tracker.open_positions["ETH"]["funding_events"] == 2
    assert tracker.hedge_funding_usd == pytest.approx(.06*qty, abs=1e-6)
    assert tracker.lighter_due() == {"ETH": NOW+HOUR}


@pytest.mark.parametrize("proxy", sorted(LEGACY))
def test_rebase_preserves_prior_pnl_and_pays_native_spread_once(proxy, tmp_path):
    t = InventoryCarryTracker(tmp_path/"state.json")
    old = dict(quote(), hedge_venue="BINANCE_FUT", bn_fut_bid_usd=100,
               bn_fut_ask_usd=100.02, bn_funding_8h_pct=0)
    t.update([old], None, NOW-1)
    pos = t.open_positions["ETH"]
    pos.update(hedge_venue="LIGHTER_0BP", perp_source=proxy, funding_usd=.01, perp_fee_bps=0)
    new = quote(bid=108, ask=108.2)
    t.update([new], None, NOW, depth=depth(new))
    assert pos["migrated_ms"] == NOW and pos["entry_perp_bid_usd"] == 108
    assert pos["funding_usd"] == .01 and pos["legacy_funding_usd"] == .01
    assert t._compute_position_mtm(pos, None)["hedge_upnl_usd"] == pytest.approx(-.22*pos["qty"])
    restored = InventoryCarryTracker(t.storage_path)
    later = quote(bid=107.9, ask=108, fx=.995)
    restored.update([later], None, NOW+20_000, depth=depth(later))
    p = restored.open_positions["ETH"]
    assert p["migrated_ms"] == NOW
    assert restored._compute_position_mtm(p, None)["hedge_upnl_usd"] == pytest.approx(-.02*p["qty"])


def test_stream_deltas_rate_selection_and_staleness():
    stream = LighterBooks(threading.Event())
    markets = {"ETH": 0}
    rate = dict(symbol="ETH", market_id=0, exchange="lighter", rate=-.000096)
    rates = current_rates([rate, dict(rate, exchange="binance", rate=.1), dict(rate, market_id=2, rate=.2)],
                          markets, NOW)
    assert rates["ETH"] == (-.0012, NOW)
    data = dict(code=0, asks=[dict(price="101", size="10")], bids=[dict(price="99", size="1")], nonce=8)
    book = update_book(None, dict(type="subscribed/order_book", timestamp=NOW, order_book=data))
    delta = dict(type="update/order_book", timestamp=NOW, order_book=dict(data, begin_nonce=8, nonce=10,
                 bids=[dict(price="99", size="0"), dict(price="100", size="2")]))
    stream.books[0] = update_book(book, delta)
    assert stream.snapshot(markets, rates, 1.01, NOW)["ETH"]["bid"] == [(101, 2)]
    assert not stream.snapshot(markets, {}, 1, NOW)
    assert not stream.snapshot(markets, rates, 1, NOW+10_001)
    assert not stream.snapshot(markets, {"ETH": (.01, NOW+31_000)}, 1, NOW+31_000)
    with pytest.raises(ValueError):
        update_book(book, delta)
