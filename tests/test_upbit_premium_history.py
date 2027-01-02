from types import SimpleNamespace

import pytest

from backend.upbit_carry_comparison import CarryComparison
from backend.upbit_premium_history import DAY_MS, PremiumHistory, RESERVE

NOW = 1_800_000_000_000


def market(symbol="ETH", sale=101, hedge="BINANCE_FUT"):
    return dict(symbol=symbol, used_orderbook=True, hedge_venue=hedge,
                usdt_mid_krw=1350, upbit_vwap_krw=sale*1350, upbit_buy_vwap_krw=(sale+0.01)*1350,
                binance_ask_usd=101, binance_bid_usd=100.9, bn_fut_bid_usd=99.9, bn_fut_ask_usd=100,
                upbit_l15_depth_usd=2000, bn_funding_8h_pct=0,
                safeguards={k: {"status": "PASS"} for k in
                            ("identity_match", "binance_trading", "upbit_no_warning")})


@pytest.fixture
def history(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.upbit_premium_history.shutil.disk_usage",
                        lambda path: SimpleNamespace(free=2*RESERVE))
    return PremiumHistory(tmp_path / "data" / "test.sqlite3")


def test_premiums_track_real_spike_starts_through_gaps_and_trial_restart(history):
    trial = CarryComparison()
    for n, rows in enumerate(([market(sale=99)], [market()], [], [market()], [market(sale=100)], [market()])):
        ts = NOW + n * 20_000
        trial.update(rows, {}, ts)
        history.record(rows, trial.snapshot(), ts)
    result = PremiumHistory(history.path).read("eth", now_ms=ts)
    points = result["points"]
    assert len(points) == 6
    assert [p[-1] for p in points] == [False, True, False, False, False, True]
    assert trial.snapshot()["spike_count"] == 2
    assert points[1][1:4] == [1, 0, "BINANCE_FUT_BOOK"]
    assert points[0][1] == -1
    assert points[2][1:4] == [None, None, None]
    assert points[4][1] == 0
    assert result["markets"][0]["preview"] == [-1, 1, None, 1, 0, 1]
    trial.restart(trial.rules, NOW)
    assert history.read("ETH", now_ms=ts)["points"] == points


def test_symbols_are_stable_and_disconnected_quotes_are_never_fabricated(history):
    collision = market("AI")
    collision["safeguards"]["identity_match"]["status"] = "BLOCKED"
    fallback = dict(market("LIGHT", hedge="LIGHTER_0BP"), bn_fut_bid_usd=None, bn_fut_ask_usd=None)
    history.record([market(), collision, dict(market("BTC"), used_orderbook=False)], {}, NOW)
    history.record([market("AAA", sale=200, hedge="NONE"), fallback], {}, NOW+20_000)
    history.record([market("ETH", sale=92)], {}, NOW+20_000)
    data = history.read("ETH", now_ms=NOW+20_000)
    assert {m["symbol"] for m in data["markets"]} == {"AAA", "ETH", "LIGHT"}
    assert len(data["points"]) == 2 and data["points"][-1][1] is None
    assert history.read("AI", now_ms=NOW+20_000)["points"] == []
    a = history.read("AAA", now_ms=NOW+20_000)["points"]
    assert a[0][1:3] == [None, None]
    assert a[1][1] is None and a[1][2] == pytest.approx(100*(200/101-1))
    assert history.read("LIGHT", now_ms=NOW+20_000)["points"][-1][1:4] == [None, 0, "SPOT_ONLY"]
    native = dict(fallback, lighter=dict(bid_usd=100, ask_usd=100.5, market_id=0,
                                        book_ms=NOW, funding_ms=NOW, funding_1h_pct=.001, usdc_usdt=1))
    history.record([native], {}, NOW+40_000)
    data = history.read("LIGHT", now_ms=NOW+40_000)
    assert data["points"][-1][3] == "LIGHTER_BOOK"
    assert data["points"][-1][1] == pytest.approx((101/100.5-1)*100, abs=1e-6)
    assert data["buys"][-1][0] == pytest.approx(1.01)
    from backend.upbit_premium_history import decode, CELL
    assert decode(CELL.pack(1, 2, 3))[2] == "LIGHTER_SPOT_PROXY"


def test_retention_window_and_low_disk_recovery(history, monkeypatch):
    assert not history.read(now_ms=NOW)["ok"]
    history.record([market()], {}, NOW)
    history.record([market()], {}, NOW+DAY_MS-80_000)
    history.record([market()], {}, NOW+DAY_MS+1)
    assert len(history.read("ETH", 1440, NOW+DAY_MS+1)["points"]) == 2
    assert len(history.read("ETH", 1, NOW+DAY_MS+1)["points"]) == 1
    with monkeypatch.context() as m:
        m.setattr("backend.upbit_premium_history.shutil.disk_usage", lambda _: SimpleNamespace(free=1))
        history.record([market()], {}, NOW+DAY_MS+10)
        data = history.read(now_ms=NOW+DAY_MS+10)
        assert "paused" in data["warning"] and data["last_scan_ms"] == NOW+DAY_MS+1
    history.record([market()], {}, NOW+DAY_MS+20)
    assert not history.read(now_ms=NOW+DAY_MS+20)["warning"]


def test_buy_archive_migrates_legacy_rows_and_keeps_both_sides_aligned(history):
    import sqlite3
    from backend.upbit_premium_history import CELL
    history.path.parent.mkdir()
    with sqlite3.connect(history.path) as db:
        db.execute("CREATE TABLE markets (symbol TEXT PRIMARY KEY, slot INTEGER UNIQUE)")
        db.execute("INSERT INTO markets VALUES ('ETH', 0)")
        db.execute("CREATE TABLE scans (ts INTEGER PRIMARY KEY, data BLOB NOT NULL)")
        db.execute("INSERT INTO scans VALUES (?,?)", (NOW, CELL.pack(1, 0, 1)))
    assert history.read("ETH", now_ms=NOW)["buys"] == [[None, None]]
    t = NOW + 20_000
    history.record([market(), market("AAA", hedge="NONE"), dict(market("BBB"), upbit_buy_sufficient=False)], {}, t)
    result = history.read("ETH", now_ms=t)
    assert result["points"][0] == [NOW, 1, 0, "BINANCE_FUT_BOOK", False]
    assert result["buys"][0] == [None, None]
    expected = [100*(101.01/99.9-1), 100*(101.01/100.9-1)]
    assert result["buys"][1] == pytest.approx(expected, abs=1e-6)
    assert history.read("AAA", now_ms=t)["buys"][1] == [None, result["buys"][1][1]]
    assert history.read("BBB", now_ms=t)["buys"] == [[None, None], [None, None]]
    history.record([], {}, t+10_000)
    assert history.read("ETH", now_ms=t+10_000)["buys"][-1] == [None, None]
    assert history.read("ETH", now_ms=t+10_000)["points"][-1][1] is None


def test_scan_can_commit_during_24h_reader(history):
    import sqlite3
    from contextlib import closing

    history.record([market()], {}, NOW)
    with closing(sqlite3.connect(history.path.as_uri() + "?mode=ro", uri=True)) as reader:
        reader.execute("BEGIN")
        assert reader.execute("SELECT count(*) FROM scans").fetchone()[0] == 1
        history.record([market()], {}, NOW+20_000)
        assert not history.error
        assert reader.execute("SELECT count(*) FROM scans").fetchone()[0] == 1
    assert len(history.read("ETH", now_ms=NOW+20_000)["points"]) == 2
