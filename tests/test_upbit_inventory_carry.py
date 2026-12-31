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
