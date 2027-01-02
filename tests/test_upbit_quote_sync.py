"""Kimchi scanner regressions. Synthetic public data only."""
import json
import threading

import pytest

from backend import upbit_quote_sync as sync
from backend.upbit_arb_scanner import paper_row
from backend.upbit_carry_comparison import CarryComparison
from backend.upbit_carry_depth import CarryDepth
from backend.upbit_inventory_carry import InventoryCarryTracker, _extract_two_way_quotes
from backend.upbit_lighter_market import LighterBooks

NOW = 1_798_800_000_000
VENUES = tuple(sync.QUIET_MS)


@pytest.fixture
def window(monkeypatch):
    monkeypatch.setattr(sync, "clock_ms", lambda: NOW)
    return sync.QuoteWindow()


def test_cut_includes_in_flight_packets_but_never_future_versions(window):
    for v in VENUES:
        window.put(v, "BTC", NOW-300, "old", NOW-100)
    window.begin()
    for v in VENUES:
        window.put(v, "BTC", NOW-5, "at cut", NOW+50)
        window.put(v, "BTC", NOW+10, "future", NOW+60)
    assert all(v == {"BTC": (NOW-5, "at cut")} for v in window.read(VENUES).values())


def test_quiet_book_requires_continuous_feed_and_lagged_changes_invalidate(window):
    for v in VENUES:
        window.put(v, "quiet", NOW-20_000, 10, NOW-1, initial=True)
        window.put(v, "expired", NOW-sync.QUIET_MS[v]-1, 10, NOW, initial=True)
        window.put(v, "lagged", NOW-5000, 10, NOW-4990)
        window.put(v, "lagged", NOW-2000, 11, NOW)
        window.put(v, "active", NOW, 12, NOW)
    window.begin()
    assert all(set(v) == {"quiet", "active"} for v in window.read(VENUES).values())


def test_disconnect_stalled_feed_and_deadline_block_whole_scan(window, monkeypatch):
    window.put("lighter", 1, NOW, 17, NOW, initial=True)
    window.begin()
    with pytest.raises(RuntimeError, match="lighter"):
        window.read(["lighter"])
    window.begin()
    window.reset("lighter")
    window.put("lighter", 1, NOW, 18, NOW)
    with pytest.raises(RuntimeError, match="reset"):
        window.read(["lighter"])
    window.begin()
    monkeypatch.setattr(sync, "clock_ms", lambda: NOW+1001)
    with pytest.raises(RuntimeError, match="deadline"):
        window.read(["lighter"])


@pytest.mark.parametrize("reverse", [False, True])
def test_spot_timestamp_must_match_symbol_and_update_id(window, reverse):
    pairs = sync.SpotPairs()
    packets = [
        json.dumps(dict(stream="ethusdt@depth20@100ms", data=dict(lastUpdateId=12,
                        bids=[["3","1"], ["2","10"]], asks=[["4","1"]]))),
        json.dumps(dict(stream="ethusdt@depth@100ms", data=dict(E=NOW, u=12))),
    ]
    if reverse:
        packets.reverse()
    sym, first = sync.binance_header(packets[0])
    assert sym == "ETH" and pairs.match(sym, first) is None
    assert pairs.match("BTC", {"E": NOW, "u": 12}) is None
    assert pairs.match("ETH", {"E": NOW, "u": 11}) is None
    stamp, full = pairs.match(sym, sync.binance_header(packets[1])[1])
    assert stamp == NOW
    window.put("spot", sym, stamp, full, NOW)
    window.begin()
    spot = sync.binance_books(window.read(["spot"])["spot"])
    assert spot["ETH"]["levels"]["bid"][1] == (2, 10)
    window.begin()
    window.pending(sym, 13, NOW)
    assert not window.read(["spot"])["spot"]


def test_crossed_books_or_invalid_depth_cannot_price_fills():
    assert sync.upbit_books({"BTC": (NOW, [dict(bid_price=2, ask_price=1, ask_size=3, bid_size=3)])}) == {}
    assert sync.binance_books({"BTC": (NOW, dict(b=[[2, 3]], a=[[1, 4]]))}) == {}
    assert sync.binance_books({"BTC": (NOW, dict(b=[[2, 3]], a=[[3, "nan"]]))}) == {}
    futures = sync.binance_books({"BTC": (NOW, dict(b=[[2, 3]], a=[[3, 1], [4, 5]]))})
    depth = CarryDepth({"BTC": [dict(bid_price=1300, bid_size=10)]}, futures, {},
                       lambda *_: pytest.fail("late REST depth request"))
    mark = depth.exit_quote("BTC", dict(perp_source="BINANCE_FUT_BOOK", usdt_mid_krw=1300), 2)
    assert mark["perp_ask_usd"] == 3.5


def test_native_snapshot_uses_frozen_depth_even_when_newer_book_exists():
    live = LighterBooks(threading.Event())
    old = dict(book_ms=NOW-10, bid={10: 2}, ask={11: 1})
    live.books[3] = dict(old, bid={9: 5}, book_ms=NOW+10)
    args = ({"ETH": 3}, {"ETH": (.003, NOW-100)}, 1., NOW)
    assert live.snapshot(*args, {3: (NOW-10, old)})["ETH"]["bid"] == [(10, 2)]
    assert live.snapshot(*args, {}) == {}


def test_common_inventory_cut_does_not_require_unused_spot_leg():
    units = [dict(bid_price=129870, ask_price=130000, ask_size=500, bid_size=500)]
    raw = dict(timestamp_ms=NOW, usdt_bid_krw=1299, usdt_ask_krw=1301,
               upbit_markets={"ETH": dict(english_name="Ethereum")},
               binance_coins={"ETH": dict(name="Ethereum")}, binance_trading_syms={"ETH"},
               binance_spot={"USDC": dict(book_ms=NOW-40)}, binance_fut={}, binance_prem={},
               lighter_active_syms={"ETH"})
    book = dict(bid=[(101., 20)], ask=[(101.1, 20)], book_ms=NOW-20,
                funding_ms=NOW-150, market_id=1, funding_1h_pct=.001, usdc_usdt=1)
    versions = {"upbit": {"ETH": (NOW-100, units), "USDT": (NOW-400, [])}}
    row = paper_row("ETH", units, raw, {"ETH": book}, versions)
    assert row["quote_times"]["spot_ms"] is None
    assert _extract_two_way_quotes(paper_row("ETH", units, raw, {}, versions)) is None
    assert _extract_two_way_quotes(dict(row, upbit_buy_vwap_krw=None)) is None
    info = {"cutoff_ms": NOW}
    second = dict(book, bid=[(100., 20)], ask=[(100.1, 20)])
    other = dict(row, symbol="BTC", lighter=dict(row["lighter"], bid_usd=100., ask_usd=100.1))
    d = CarryDepth({"ETH": units, "BTC": units}, {}, {}, lighter={"ETH": book, "BTC": second}, sync=info)
    trial, single = CarryComparison(), InventoryCarryTracker(None)
    trial.update([row, other], {}, NOW, depth=d)
    single.update([row], {}, NOW, depth=d)
    assert trial.snapshot()["quote_sync"] == single.snapshot()["quote_sync"] == info
    for book in [single, *trial.books.values()]:
        assert book.last_marks["ETH"]["quote_times"]["cutoff_ms"] == NOW
        book.process_candidates([], NOW+20000, depth=d)
        assert "ETH" in book.snapshot()["stale_symbols"]
        assert not book.closed_trades


def test_book_subscriptions_match_cadences_and_lazy_upbit_decode():
    assert sync.binance_streams("spot", ["ETH"]) == ["ethusdt@depth20", "ethusdt@depth"]
    assert sync.binance_streams("spot", ["USDC"]) == ["usdcusdt@depth20@100ms", "usdcusdt@depth@100ms"]
    assert sync.binance_streams("futures", ["SOL"]) == ["solusdt@depth20@500ms"]
    levels = [dict(bid_price=1, ask_price=2, bid_size=3, ask_size=4)]
    packet = json.dumps(dict(code="KRW-ETH", timestamp=NOW, stream_type="SNAPSHOT",
                             orderbook_units=levels))
    for msg in [packet, packet.encode()]:
        sym, stamp, initial, raw = sync.upbit_header(msg)
        assert initial and stamp == NOW and sym == "ETH"
        assert sync.upbit_books({sym: (stamp, raw)}) == {sym: levels}


def test_retry_starts_a_new_cut_without_carrying_over_partial_books(monkeypatch, window):
    partial = dict(upbit={"USDT": "old", "A": "old"}, spot={}, futures={}, lighter={})
    ready = dict(upbit={"USDT": "fresh"}, spot={"USDC": "fresh"}, futures={}, lighter={0: "fresh"})
    calls = iter([(NOW-200, partial), (NOW, ready)])
    monkeypatch.setattr(window, "capture", lambda v: next(calls))
    cutoff, books, status = sync.capture_ready(window, {"A"}, {"A": 0})
    assert status["attempts"] == 2 and cutoff == NOW and books == ready
    monkeypatch.setattr(window, "capture", lambda v: (NOW, partial))
    with pytest.raises(sync.SyncUnavailable):
        sync.capture_ready(window, {"A"}, {"A": 0}, attempts=2)


def test_private_book_worker_start_and_cleanup_without_subscriptions():
    worker = sync.BookWorker()
    worker._start()
    process = worker.process
    worker.close()
    assert process.returncode == 0
    assert worker.channel is worker.process is None
