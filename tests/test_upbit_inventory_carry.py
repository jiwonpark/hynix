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
