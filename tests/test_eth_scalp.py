from scripts.research_eth_scalp import (
    ScalpSettings,
    evaluate_entry_signals,
    normalize_settings,
    simulate,
)


def _bar(index, open_price, high, low, close):
    return {
        "time": 1_700_000_000 + index * 60,
        "close_time": 1_700_000_000 + index * 60 + 59,
        "open": float(open_price),
        "high": float(high),
        "low": float(low),
        "close": float(close),
    }


def _quiet(index, price=100.0):
    return _bar(index, price, price + 0.01, price - 0.01, price)


def test_long_target_nets_eight_basis_points_after_taker_cost():
    bars = [
        _bar(0, 100, 100, 99.8, 99.85),
        _bar(1, 99.85, 100.10, 99.84, 100.0),
        _quiet(2),
    ]
    result = simulate(bars, ScalpSettings())
    assert len(result["signals"]) == 1
    assert result["signals"][0]["side"] == 1
    assert result["summary"]["trades"] == 1
    trade = result["trades"][0]
    assert trade["reason"] == "target"
    assert trade["fee_bps"] == 10
    assert abs(trade["net_return"] * 10_000 - 8) < 1e-6


def test_same_bar_stop_wins_when_target_also_trades():
    bars = [
        _bar(0, 100, 100, 99.8, 99.85),
        _bar(1, 99.85, 100.50, 99.50, 100.0),
    ]
    trade = simulate(bars, ScalpSettings())["trades"][0]
    assert trade["reason"] == "stop"
    assert abs(trade["net_return"] * 10_000 - (-26)) < 1e-6


def test_entry_signal_remains_while_a_fill_is_open():
    bars = [
        _bar(0, 100, 100, 99.8, 99.85),
        _bar(1, 99.90, 99.91, 99.70, 99.75),
        _quiet(2, 99.75),
        _quiet(3, 99.75),
        _quiet(4, 99.75),
        _quiet(5, 99.75),
        _quiet(6, 99.75),
    ]
    settings = ScalpSettings(use_target=False, use_stop=False, max_hold_bars=4)
    result = simulate(bars, settings)
    assert [signal["signal_index"] for signal in result["signals"]] == [0, 1]
    assert len(result["trades"]) == 1
    assert result["trades"][0]["signal_index"] == 0
    assert result["trades"][0]["reason"] == "time"


def test_disabled_side_and_blank_predicates_emit_nothing():
    bars = [_bar(0, 100, 100, 99.8, 99.85), _quiet(1)]
    assert evaluate_entry_signals(bars, ScalpSettings(use_long=False)) == []
    assert evaluate_entry_signals(bars, ScalpSettings(use_stretch=False, use_shock=False, use_location=False)) == []


def test_stretch_threshold_changes_the_signal_stream():
    bars = [_bar(0, 100, 100, 99.8, 99.85), _quiet(1)]
    loose = evaluate_entry_signals(bars, ScalpSettings(stretch_bps=12))
    strict = evaluate_entry_signals(bars, ScalpSettings(stretch_bps=20))
    assert len(loose) == 1
    assert strict == []


def test_maker_target_uses_maker_fees_on_both_sides():
    bars = [
        _bar(0, 100, 100, 99.8, 99.85),
        _bar(1, 99.90, 100.20, 99.80, 100.0),
        _quiet(2, 100),
    ]
    result = simulate(bars, ScalpSettings(fee_mode="maker", improve_bps=2, rest_bars=2))
    trade = result["trades"][0]
    assert trade["reason"] == "target"
    assert trade["fee_bps"] == 4
    assert abs(trade["entry_price"] - 99.85 * (1 - 2 / 10_000)) < 1e-9
    assert abs(trade["net_return"] * 10_000 - 14) < 1e-6


def test_maker_signal_stays_visible_when_the_limit_is_not_traded():
    bars = [
        _bar(0, 100, 100, 99.8, 99.85),
        _bar(1, 99.90, 99.95, 99.86, 99.90),
        _bar(2, 99.90, 99.95, 99.86, 99.90),
    ]
    result = simulate(bars, ScalpSettings(fee_mode="maker", improve_bps=2, rest_bars=2))
    assert len(result["signals"]) == 1
    assert result["summary"]["trades"] == 0


def test_normalize_rejects_an_unknown_fee_mode():
    settings = normalize_settings({"fee_mode": "rebate", "stretch_bps": 0, "max_hold_bars": 99})
    assert settings.fee_mode == "taker"
    assert settings.stretch_bps == 1
    assert settings.max_hold_bars == 60
