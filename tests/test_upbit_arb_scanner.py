"""Unit tests for backend.upbit_arb_scanner (strictly offline, deterministic)."""

from pathlib import Path
import pytest

from backend.upbit_arb_scanner import (
    ArbStrategyConfig,
    BLOCKED,
    OFF,
    PASS,
    SpikeRecorder,
    WAITING,
    evaluate_market_opportunity,
    select_cheapest_open_network,
    sweep_orderbook_vwap,
    verify_token_identity,
)


def test_verify_token_identity_catches_collisions_and_allows_aliases():
    ok, reason = verify_token_identity("AI", "Gensyn", "Sleepless AI")
    assert not ok
    assert "Gensyn" in reason and "Sleepless AI" in reason

    ok, _ = verify_token_identity("PROS", "Pharos", "Prosper")
    assert not ok

    ok, _ = verify_token_identity("UNKNOWN", "Something", "")
    assert not ok

    # Audited legitimate aliases & standard names
    for sym, up_en, bn_name in [
        ("ADA", "Ada", "Cardano"),
        ("GMT", "Stepn", "Green Metaverse Token"),
        ("CKB", "Nervos Network", "CKB"),
        ("ONG", "ONG", "Ontology Gas"),
        ("AUCTION", "Bounce", "Auction"),
        ("ZRX", "0x Protocol", "0x"),
        ("SYRUP", "Maple Finance", "Maple Finance"),
        ("BTC", "Bitcoin", "Bitcoin"),
    ]:
        matched, _ = verify_token_identity(sym, up_en, bn_name)
        assert matched, f"Expected identity match for {sym}: {up_en} vs {bn_name}"


def test_sweep_orderbook_vwap_multi_level_and_insufficient_depth():
    units = [
        {"bid_price": 1000.0, "bid_size": 500.0, "ask_price": 1010.0, "ask_size": 500.0},
        {"bid_price": 990.0, "bid_size": 1000.0, "ask_price": 1020.0, "ask_size": 1000.0},
    ]
    # Target 1,000,000 KRW: 500,000 @ 1000 (500 qty) + 500,000 @ 990 (505.0505 qty)
    res = sweep_orderbook_vwap(units, "sell", 1_000_000.0)
    assert res["sufficient"] is True
    assert res["levels_used"] == 2
    expected_vwap = 1_000_000.0 / (500.0 + 500_000.0 / 990.0)
    assert res["vwap_krw"] == pytest.approx(expected_vwap, rel=1e-6)
    assert res["spread_bps"] == pytest.approx((10.0 / 1005.0) * 10000.0, rel=1e-4)

    # Requesting more than total L15 depth (1,490,000 KRW) fails DEPTH_SUFFICIENT
    short = sweep_orderbook_vwap(units, "sell", 2_000_000.0)
    assert short["sufficient"] is False


def test_select_cheapest_open_network_excludes_bsc_when_unverified_and_intersects_when_verified():
    nets = [
        {"network": "BSC", "withdrawEnable": True, "depositEnable": True, "withdrawFee": "0.0001"},
        {"network": "ETH", "withdrawEnable": True, "depositEnable": True, "withdrawFee": "0.002"},
        {"network": "ARBITRUM", "withdrawEnable": True, "depositEnable": True, "withdrawFee": "0.0002"},
    ]
    # Without Upbit net_type: excludes BSC, picks ARBITRUM over ETH
    est = select_cheapest_open_network(nets, coin_price_usd=2000.0, direction="withdraw")
    assert est["open"] is True
    assert est["network"] == "ARBITRUM"
    assert est["network_verified"] is False
    assert est["withdraw_fee_usd"] == pytest.approx(0.40, abs=1e-4)

    # With Upbit verified net_type=["ERC20"] -> intersects strictly to ETH
    ver = select_cheapest_open_network(nets, coin_price_usd=2000.0, direction="withdraw", upbit_net_types=["ERC20"])
    assert ver["open"] is True
    assert ver["network"] == "ETH"
    assert ver["network_verified"] is True
    assert ver["withdraw_fee_usd"] == pytest.approx(4.00, abs=1e-4)

    # If Upbit only supports SOL and Binance only has ETH/BSC -> fails closed
    none_match = select_cheapest_open_network(nets, coin_price_usd=2000.0, direction="withdraw", upbit_net_types=["SOL"])
    assert none_match["open"] is False

    # Audited Upbit net_type aliases (BASENET=BASE, GRAM=TON, NEO=NEO3, CHZ=CHZ2, WAXP=WAX)
    for up_net, bn_net in [("BASENET", "BASE"), ("GRAM", "TON"), ("NEO", "NEO3"), ("CHZ", "CHZ2"), ("WAXP", "WAX")]:
        m = select_cheapest_open_network(
            [{"network": bn_net, "withdrawEnable": True, "depositEnable": True, "withdrawFee": "0.1"}],
            coin_price_usd=1.0,
            upbit_net_types=[up_net],
        )
        assert m["open"] is True and m["network_verified"] is True and m["network"] == bn_net


def _sample_inputs(symbol="SOL", up_bid=137000.0, bn_ask=100.0, wallet_state="working", warning=False, up_en="Solana", bn_name="Solana"):
    return dict(
        symbol=symbol,
        market_meta={"english_name": up_en, "korean_name": up_en, "market_event": {"warning": warning, "caution": {}}},
        upbit_ticker={"trade_price": up_bid, "acc_trade_price_24h": 5_000_000_000.0},
        upbit_book_units=[
            {"bid_price": up_bid, "bid_size": 50.0, "ask_price": up_bid * 1.001, "ask_size": 50.0},
        ],
        upbit_wallet_entries=[{"currency": symbol, "wallet_state": wallet_state, "block_state": "normal", "net_type": "SOL"}],
        binance_spot_book={"bidPrice": str(bn_ask * 0.9995), "askPrice": str(bn_ask)},
        binance_trading=True,
        binance_coin_meta={
            "name": bn_name,
            "networkList": [
                {"network": "SOL", "withdrawEnable": True, "depositEnable": True, "withdrawFee": "0.005"},
            ],
        },
        binance_futures_book={"bidPrice": str(bn_ask * 0.999), "askPrice": str(bn_ask * 1.0001)},
        binance_premium={"lastFundingRate": "0.0001"},
        lighter_active=True,
        usdt_bid_krw=1343.0,
        usdt_ask_krw=1344.0,
    )


def test_evaluate_market_opportunity_exact_net_math_and_safeguards():
    # Gross: (137000 / 1344) / 100 - 1 = +1.9345%
    # Fees: 10bp BN + 5bp UP sell + 5bp UP KRW->USDT = 0.20%
    # Gas: 0.005 * $100 = $0.50 -> 0.05% on $1,000
    # Net: 1.9345 - 0.20 - 0.05 = +1.6845% (+$16.85)
    row = evaluate_market_opportunity(**_sample_inputs(), config=ArbStrategyConfig(trade_size_usd=1000.0, min_net_pct=0.80))
    assert row is not None
    assert row["all_safeguards_pass"] is True
    assert row["alert_qualified"] is True
    assert row["network_verified"] is True
    assert row["hedge_venue"] == "LIGHTER_0BP"
    assert row["gross_pct"] == pytest.approx(1.935, abs=0.01)
    assert row["trade_fee_pct"] == pytest.approx(0.20, abs=1e-4)
    assert row["withdraw_fee_usd"] == pytest.approx(0.50, abs=1e-4)
    assert row["net_pct"] == pytest.approx(1.685, abs=0.01)
    assert row["net_usd"] == pytest.approx(16.85, abs=0.10)

    # Disabling KRW->USDT repatriation uses mid (1343.5) and drops 5bp conversion fee -> higher net
    row_no_repat = evaluate_market_opportunity(
        **_sample_inputs(),
        config=ArbStrategyConfig(trade_size_usd=1000.0, include_krw_to_usdt=False),
    )
    assert row_no_repat["net_pct"] > row["net_pct"]

    # Suspended Upbit wallet blocks safeguard even on +1.9% spread
    blocked = evaluate_market_opportunity(**_sample_inputs(wallet_state="withdraw_only"), config=ArbStrategyConfig())
    assert blocked["all_safeguards_pass"] is False
    assert blocked["alert_qualified"] is False
    assert blocked["safeguards"]["upbit_wallet_working"]["status"] == BLOCKED

    # Symbol collision blocks identity safeguard
    collision = evaluate_market_opportunity(
        **_sample_inputs(symbol="AI", up_en="Gensyn", bn_name="Sleepless AI"),
        config=ArbStrategyConfig(),
    )
    assert collision["all_safeguards_pass"] is False
    assert collision["safeguards"]["identity_match"]["status"] == BLOCKED

    # Raising min_net_pct above net_pct moves condition to WAITING without breaking safeguards
    waiting = evaluate_market_opportunity(**_sample_inputs(), config=ArbStrategyConfig(min_net_pct=2.50))
    assert waiting["all_safeguards_pass"] is True
    assert waiting["conditions"]["min_net_pct"]["status"] == WAITING
    assert waiting["alert_qualified"] is False

    # Turning off max_withdraw_fee sets its condition status to OFF
    gas_off = evaluate_market_opportunity(**_sample_inputs(), config=ArbStrategyConfig(use_max_withdraw_fee=False))
    assert gas_off["conditions"]["max_withdraw_fee_usd"]["status"] == OFF


def test_spike_recorder_lifecycle_and_jsonl_persistence(tmp_path: Path):
    log_path = tmp_path / "spikes.jsonl"
    rec = SpikeRecorder(storage_path=log_path, min_net_pct=0.50)

    r1 = evaluate_market_opportunity(**_sample_inputs(symbol="SOL", up_bid=137000.0), config=ArbStrategyConfig())
    r2 = evaluate_market_opportunity(**_sample_inputs(symbol="ETH", up_en="Ethereum", bn_name="Ethereum", up_bid=138000.0), config=ArbStrategyConfig())
    opened = rec.update([r1, r2], now_ms=1_700_000_000_000)
    assert len(opened) == 2
    assert set(rec.active.keys()) == {"SOL", "ETH"}

    # Peak update on SOL, ETH closes after 90s
    r1_higher = evaluate_market_opportunity(**_sample_inputs(symbol="SOL", up_bid=139000.0), config=ArbStrategyConfig())
    rec.update([r1_higher], now_ms=1_700_000_090_000)
    assert "SOL" in rec.active and "ETH" not in rec.active
    assert rec.active["SOL"]["peak_net_pct"] > r1["net_pct"]
    assert rec.active["SOL"]["duration_sec"] == 90
    assert "bn_fut_basis_pct" in rec.active["SOL"]
    assert len(rec.history) == 1
    assert rec.history[0]["symbol"] == "ETH"
    assert rec.history[0]["duration_sec"] == 90
    assert "bn_fut_basis_pct" in rec.history[0]

    # Reload from persisted JSONL
    rec2 = SpikeRecorder(storage_path=log_path, min_net_pct=0.50)
    assert len(rec2.history) == 1
    assert rec2.history[0]["symbol"] == "ETH"
    assert "bn_fut_basis_pct" in rec2.history[0]
