import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from research_lighter_spread_skim import (  # noqa: E402
    evaluate_entry_signals,
    normalize_settings,
    perfect_ceiling,
    simulate,
)


def trade(index, price, maker_ask, time=None):
    return {
        "time": 1_700_000_000_000 + (index * 100 if time is None else time),
        "price": price,
        "maker_ask": maker_ask,
        "trade_id": index,
    }


def test_through_fill_captures_the_locked_spread():
    trades = [
        trade(0, 100.02, True),
        trade(1, 100.00, False),
        trade(2, 99.99, False),
        trade(3, 100.03, True),
    ]
    result = simulate(trades, normalize_settings())
    assert result["signals"][0]["side"] == 1
    assert result["signals"][0]["signal_index"] == 1
    assert result["summary"]["trades"] == 1
    fill = result["trades"][0]
    assert fill["reason"] == "target"
    assert fill["entry_price"] == 100.00
    assert fill["exit_price"] == 100.02
    assert abs(fill["net_return"] * 10000 - 2.0) < 1e-6


def test_same_price_print_does_not_fill_a_through_quote():
    trades = [
        trade(0, 100.02, True),
        trade(1, 100.00, False),
        trade(2, 100.00, False),
    ]
    result = simulate(trades, normalize_settings())
    assert result["summary"]["trades"] == 0


def test_touch_mode_fills_at_the_printed_touch():
    trades = [
        trade(0, 100.02, True),
        trade(1, 100.00, False),
        trade(2, 100.00, False),
        trade(3, 100.02, True),
    ]
    result = simulate(trades, normalize_settings({"queue_mode": "touch"}))
    assert result["summary"]["trades"] == 1
    assert result["trades"][0]["reason"] == "target"
    assert abs(result["trades"][0]["net_return"] * 10000 - 2.0) < 1e-6


def test_scratch_uses_the_print_after_the_taker_delay():
    trades = [
        trade(0, 100.02, True, time=0),
        trade(1, 100.00, False, time=100),
        trade(2, 99.99, False, time=200),
        trade(3, 99.90, False, time=4000),
    ]
    result = simulate(trades, normalize_settings())
    assert result["trades"][0]["reason"] == "scratch"
    assert result["trades"][0]["exit_price"] == 99.90
    assert result["trades"][0]["exit_time"] == 1_700_000_000_000 + 4000


def test_open_fill_does_not_remove_a_later_signal():
    trades = [
        trade(0, 100.02, True),
        trade(1, 100.00, False),
        trade(2, 99.99, False),
        trade(3, 100.01, True),
    ]
    result = simulate(trades, normalize_settings())
    assert result["summary"]["trades"] == 1
    assert any(signal["signal_index"] == 3 for signal in result["signals"])


def test_disabled_sides_emit_nothing():
    trades = [trade(0, 100.02, True), trade(1, 100.00, False)]
    assert evaluate_entry_signals(trades, normalize_settings({"use_long": False, "use_short": False})) == []
    assert evaluate_entry_signals(trades, normalize_settings({"use_long": False})) == []


def test_stale_opposite_side_emits_nothing():
    trades = [
        trade(0, 100.00, False, time=0),
        trade(1, 100.02, True, time=5000),
    ]
    assert evaluate_entry_signals(trades, normalize_settings()) == []


def test_ceiling_matches_the_stated_arithmetic():
    value = perfect_ceiling(0.241, 100, 30, 5)
    assert value is not None
    assert abs(value * 100 - 43.54) < 0.1
