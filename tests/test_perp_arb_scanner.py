import asyncio
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import server
from backend.perp_arb_scanner import (
    BLOCKED,
    OFF,
    PASS,
    WAITING,
    PerpArbConfig,
    PerpArbScanner,
    canonicalize_symbol,
    vwap_for_usd,
)


def _sample_markets():
    return {
        # Equity perp: Lighter USD index (116.93) vs Binance USDT index (117.11) with USDCUSDT=1.0013 -> ~2.1bp match
        "SKHY": {
            "Lighter": {
                "symbol": "SKHY",
                "market_id": 216,
                "index_price": 116.93,
                "mark_price": 116.54,
                "bid_price": None,
                "ask_price": None,
                "fr_8h_pct": -0.1336,
                "interval_h": 1,
                "vol_24h_usd": 10_300_000.0,
            },
            "Binance": {
                "symbol": "SKHYUSDT",
                "market_id": None,
                "index_price": 117.1075,
                "mark_price": 117.25,
                "bid_price": 117.07,
                "ask_price": 117.08,
                "fr_8h_pct": 0.0797,
                "interval_h": 8,
                "vol_24h_usd": 362_000_000.0,
            },
            "Bybit": {
                "symbol": "SKHYUSDT",
                "market_id": None,
                "index_price": 117.08,
                "mark_price": 116.90,
                "bid_price": 116.68,
                "ask_price": 116.70,
                "fr_8h_pct": -0.1175,
                "interval_h": 8,
                "vol_24h_usd": 30_200_000.0,
            },
        },
        # Crypto major: Lighter composite index (61728.1) matches Binance (61731.7) 1:1 (<1bp)
        "BTC": {
            "Lighter": {
                "symbol": "BTC",
                "market_id": 1,
                "index_price": 61728.1,
                "mark_price": 61699.9,
                "bid_price": None,
                "ask_price": None,
                "fr_8h_pct": 0.0048,
                "interval_h": 1,
                "vol_24h_usd": 250_000_000.0,
            },
            "Binance": {
                "symbol": "BTCUSDT",
                "market_id": None,
                "index_price": 61731.7,
                "mark_price": 61704.8,
                "bid_price": 61700.0,
                "ask_price": 61700.1,
                "fr_8h_pct": 0.0058,
                "interval_h": 8,
                "vol_24h_usd": 8_500_000_000.0,
            },
        },
        # Divergent pre-IPO oracle: MUST be blocked
        "OPENAI": {
            "Lighter": {
                "symbol": "OPENAI",
                "market_id": 192,
                "index_price": 1324.38,
                "mark_price": 1324.83,
                "bid_price": None,
                "ask_price": None,
                "fr_8h_pct": 0.0,
                "interval_h": 1,
                "vol_24h_usd": 180_000.0,
            },
            "Binance": {
                "symbol": "OPENAIUSDT",
                "market_id": None,
                "index_price": 1235.72,
                "mark_price": 1235.72,
                "bid_price": 1235.70,
                "ask_price": 1236.00,
                "fr_8h_pct": 0.005,
                "interval_h": 8,
                "vol_24h_usd": 3_200_000.0,
            },
        },
        # Ticker collision (BlackBerry stock vs BounceBit token): MUST be blocked
        "BB": {
            "Lighter": {
                "symbol": "BB",
                "market_id": 211,
                "index_price": 8.87,
                "mark_price": 8.87,
                "bid_price": None,
                "ask_price": None,
                "fr_8h_pct": 0.0,
                "interval_h": 1,
                "vol_24h_usd": 1_500_000.0,
            },
            "Binance": {
                "symbol": "BBUSDT",
                "market_id": None,
                "index_price": 0.00528,
                "mark_price": 0.00528,
                "bid_price": 0.00527,
                "ask_price": 0.00528,
                "fr_8h_pct": 0.005,
                "interval_h": 8,
                "vol_24h_usd": 2_000_000.0,
            },
        },
    }


def _sample_books():
    return {
        ("Lighter", "SKHY"): {
            "bids": [(116.32, 1000.0), (116.30, 1000.0)],
            "asks": [(116.34, 50.0), (116.40, 200.0)],  # $5,817 at 116.34, $23,280 at 116.40
            "fetched_ms": 1_760_000_000_000,
        },
        ("Binance", "SKHY"): {
            "bids": [(117.07, 100.0), (117.02, 500.0)],
            "asks": [(117.08, 100.0), (117.12, 500.0)],
            "fetched_ms": 1_760_000_000_000,
        },
        ("Lighter", "BTC"): {
            "bids": [(61699.0, 2.0)],
            "asks": [(61700.0, 2.0)],
            "fetched_ms": 1_760_000_000_000,
        },
        ("Binance", "BTC"): {
            "bids": [(61700.0, 5.0)],
            "asks": [(61700.1, 5.0)],
            "fetched_ms": 1_760_000_000_000,
        },
    }


def test_canonicalize_symbol():
    assert canonicalize_symbol("Binance", "SKHYNIXUSDT") == "SKHYNIXUSD"
    assert canonicalize_symbol("Bybit", "SAMSUNGUSDT") == "SAMSUNGUSD"
    assert canonicalize_symbol("Binance", "SKHYUSDT") == "SKHY"
    assert canonicalize_symbol("Hyperliquid", "kPEPE", known_1000={"1000PEPE"}) == "1000PEPE"
    assert canonicalize_symbol("Hyperliquid", "KAVA", known_1000={"1000PEPE"}) == "KAVA"


def test_vwap_for_usd_slippage_and_thin_book():
    levels = [(100.0, 10.0), (101.0, 10.0)]  # $1000 at 100, $1010 at 101
    r1 = vwap_for_usd(levels, 500.0)
    assert r1["fully_filled"] is True
    assert r1["vwap"] == 100.0
    assert r1["slippage_bps"] == 0.0

    r2 = vwap_for_usd(levels, 2000.0)
    assert r2["fully_filled"] is True
    assert 100.4 < r2["vwap"] < 100.6
    assert r2["slippage_bps"] > 40.0

    r3 = vwap_for_usd(levels, 5000.0)
    assert r3["fully_filled"] is False
    assert r3["book_depth_usd"] == 2010.0


def test_fx_alignment_oracle_audit_and_double_convergence():
    sc = PerpArbScanner()
    sc.seed_state_for_test(
        markets=_sample_markets(),
        books=_sample_books(),
        usdc_usdt={"bid": 1.00129, "ask": 1.00130, "mid": 1.001295},
        now_ms=1_760_000_000_000,
    )

    snap = sc.snapshot(PerpArbConfig(venue_scope="connected", trade_size_usd=1000.0), now_ms=1_760_000_001_000)
    assert snap["ok"] is True
    assert snap["read_only"] is True
    assert snap["summary"]["pairs_scanned"] == 2
    assert snap["summary"]["blocked_oracle_count"] == 2

    # Blocked audit must contain OPENAI & BB with BLOCKED status
    blocked_assets = {r["asset"]: r for r in snap["blocked_audit"]}
    assert set(blocked_assets.keys()) == {"OPENAI", "BB"}
    assert blocked_assets["OPENAI"]["safeguards"]["ORACLE_MATCH"]["status"] == BLOCKED
    assert "Divergent oracles" in blocked_assets["OPENAI"]["safeguards"]["ORACLE_MATCH"]["detail"]
    assert "ticker collision" in blocked_assets["BB"]["safeguards"]["ORACLE_MATCH"]["detail"].lower()

    # SKHY should rank #1 with L2_VWAP, USD_VS_USDT FX adjustment, positive net basis, and double convergence
    skhy = snap["opportunities"][0]
    assert skhy["asset"] == "SKHY"
    assert skhy["long_venue"] == "Lighter"
    assert skhy["short_venue"] == "Binance"
    assert skhy["quote_precision"] == "L2_VWAP"
    assert skhy["fx_mode"] == "USD_VS_USDT"
    assert 48.0 < skhy["exec_basis_bps"] < 52.0
    assert skhy["round_trip_fee_bps"] == 10.0  # 2 * (0 + 5)
    assert 38.0 < skhy["net_basis_bps"] < 42.0
    assert skhy["net_funding_apr"] > 220.0
    assert skhy["breakeven_hours"] == 0.0
    assert skhy["double_convergence"] is True
    assert skhy["qualified"] is True
    assert skhy["depth_tiers_bps"]["1k"] is not None
    assert skhy["depth_tiers_bps"]["25k"] < skhy["depth_tiers_bps"]["1k"]  # slippage at $25k

    # BTC should NOT get a false 13bp FX penalty (1:1 composite oracle)
    btc = [r for r in snap["opportunities"] if r["asset"] == "BTC"][0]
    assert btc["fx_mode"] == "USD_COMPOSITE_1TO1"
    assert abs(btc["exec_basis_bps"]) < 1.0
    assert btc["qualified"] is False
    assert btc["conditions"]["min_net_basis_bps"]["status"] == WAITING
    assert btc["conditions"]["min_funding_apr"]["status"] == OFF


def test_condition_toggles_and_fee_modes():
    sc = PerpArbScanner()
    sc.seed_state_for_test(
        markets=_sample_markets(),
        books=_sample_books(),
        usdc_usdt={"bid": 1.00129, "ask": 1.00130, "mid": 1.001295},
    )

    # Maker fees lower round-trip cost on Lighter+Binance from 10bp to 4bp
    maker_snap = sc.snapshot(
        PerpArbConfig(
            venue_scope="connected",
            fee_mode="maker",
            lighter_fee_bps=0.0,
            binance_fee_bps=2.0,
            use_min_funding_apr=True,
            min_funding_apr=200.0,
            require_l2_verified=True,
        )
    )
    skhy = maker_snap["opportunities"][0]
    assert skhy["round_trip_fee_bps"] == 4.0
    assert skhy["conditions"]["min_funding_apr"]["status"] == PASS
    assert skhy["conditions"]["require_l2_verified"]["status"] == PASS
    assert skhy["qualified"] is True

    # Raising min_funding_apr above 300% flips SKHY funding condition to WAITING
    strict_snap = sc.snapshot(
        PerpArbConfig(venue_scope="connected", use_min_funding_apr=True, min_funding_apr=300.0)
    )
    skhy_strict = strict_snap["opportunities"][0]
    assert skhy_strict["conditions"]["min_funding_apr"]["status"] == WAITING
    assert skhy_strict["qualified"] is False

    # Scope="all" adds Bybit pairs for SKHY (Lighter-Bybit & Bybit-Binance)
    all_snap = sc.snapshot(PerpArbConfig(venue_scope="all"))
    skhy_pairs = [r for r in all_snap["opportunities"] if r["asset"] == "SKHY"]
    assert len(skhy_pairs) == 3


def test_fastapi_routes_scan_and_history():
    client = TestClient(server.app)
    orig_markets = server.perp_arb_scanner._last_markets
    orig_books = server.perp_arb_scanner._last_books
    orig_usdc = server.perp_arb_scanner._last_usdc_usdt
    orig_vstat = server.perp_arb_scanner._last_venue_status
    orig_scan_ms = server.perp_arb_scanner._last_scan_ms
    orig_conn = server.perp_arb_scanner._connected

    try:
        server.perp_arb_scanner.seed_state_for_test(
            markets=_sample_markets(),
            books=_sample_books(),
            usdc_usdt={"bid": 1.00129, "ask": 1.00130, "mid": 1.001295},
            now_ms=1_760_000_000_000,
        )

        resp = client.get("/api/perp-arb/scan?venue_scope=connected&trade_size_usd=1000")
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert body["read_only"] is True
        assert body["opportunities"][0]["asset"] == "SKHY"
        assert len(body["blocked_audit"]) == 2

        # Mock external history calls for deterministic route test
        fake_l_candles = {1_760_000_000_000 + i * 3_600_000: 116.0 + i * 0.1 for i in range(5)}
        fake_s_candles = {1_760_000_000_000 + i * 3_600_000: 116.8 + i * 0.1 for i in range(5)}
        fake_funding = {
            "venue": "Binance",
            "symbol": "SKHYUSDT",
            "available": True,
            "interval_h": 8.0,
            "samples": 6,
            "avg_rate_pct": 0.0,
            "avg_apr_pct": 0.0,
            "zero_print_count": 6,
            "holiday_or_flat_warning": True,
            "rows": [{"time_ms": 1_760_000_000_000, "time_kst": "2026-12-30 09:00:00 KST", "rate_pct": 0.0}],
        }
        with (
            patch("backend.perp_arb_scanner._fetch_venue_hourly_candles", side_effect=[fake_l_candles, fake_s_candles]),
            patch("backend.perp_arb_scanner._fetch_realized_funding_history", side_effect=[{"venue": "Lighter", "available": False, "rows": []}, fake_funding]),
            patch("backend.perp_arb_scanner._fetch_single_l2", side_effect=[_sample_books()[("Lighter", "SKHY")], _sample_books()[("Binance", "SKHY")]]),
        ):
            h_resp = client.get("/api/perp-arb/history?asset=SKHY&long_venue=Lighter&short_venue=Binance&lookback_days=7&trade_size_usd=1000")
            assert h_resp.status_code == 200
            h_body = h_resp.json()
            assert h_body["ok"] is True
            assert len(h_body["bars"]) == 5
            assert h_body["stats"]["samples"] == 5
            assert h_body["l2"]["available"] is True
            assert h_body["funding_history"]["short"]["holiday_or_flat_warning"] is True
    finally:
        with server.perp_arb_scanner._lock:
            server.perp_arb_scanner._last_markets = orig_markets
            server.perp_arb_scanner._last_books = orig_books
            server.perp_arb_scanner._last_usdc_usdt = orig_usdc
            server.perp_arb_scanner._last_venue_status = orig_vstat
            server.perp_arb_scanner._last_scan_ms = orig_scan_ms
            server.perp_arb_scanner._connected = orig_conn
