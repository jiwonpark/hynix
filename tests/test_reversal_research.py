import math

from scripts.research_eth_reversal_nn import (
    ReversalConfig,
    ReversalEvent,
    causal_trend_states,
    reversal_barrier_event,
    simulate_compound,
)


def _bar(index, open_price, high, low, close):
    return {
        "time": index * 14_400,
        "open": float(open_price),
        "high": float(high),
        "low": float(low),
        "close": float(close),
    }


def test_causal_trend_state_does_not_change_when_future_prices_change():
    config = ReversalConfig(trend_lookback=4, trend_persistence=2, min_trend_atr=0.5)
    bars = [_bar(i, 100 + i, 101 + i, 99 + i, 100 + i) for i in range(12)]
    atr = [1.0] * len(bars)
    original = causal_trend_states(bars, atr, config)

    changed = [dict(bar) for bar in bars]
    for index in range(8, len(changed)):
        changed[index].update(open=20.0, high=21.0, low=19.0, close=20.0)
    mutated = causal_trend_states(changed, atr, config)

    assert original[:8] == mutated[:8]
    assert original[7] == 1


def test_reversal_event_fills_next_open_and_treats_ambiguous_bar_as_stop_first():
    config = ReversalConfig(horizon_bars=2, target_atr=1.0, stop_atr=1.0)
    bars = [
        _bar(0, 100, 101, 99, 100),
        _bar(1, 101, 103, 99, 102),
        _bar(2, 102, 103, 101, 102),
    ]
    event = reversal_barrier_event(bars, signal_index=0, trend_side=-1, atr_value=1.0, config=config)

    assert event is not None
    assert event.side == 1
    assert event.entry_index == 1
    assert event.entry_price == 101.0
    assert event.reason == "stop"
    assert event.exit_price == 100.0
    assert event.label == 0


def test_compound_metric_uses_modeled_cost_and_elapsed_days():
    bars = [
        _bar(0, 100, 100, 100, 100),
        _bar(1, 100, 102, 100, 102),
        _bar(6, 100, 100, 100, 100),
        _bar(7, 100, 102, 100, 102),
    ]
    # Give the two signals a six-day timestamp span while retaining adjacent list indices.
    bars[2]["time"] = 6 * 86_400
    bars[3]["time"] = 6 * 86_400 + 14_400
    events = [
        ReversalEvent(0, 1, 1, 1, -1, 100.0, 102.0, 1.0, "target", 1),
        ReversalEvent(2, 3, 3, 1, -1, 100.0, 102.0, 1.0, "target", 1),
    ]
    result = simulate_compound(bars, events, [0.9, 0.9], threshold=0.5, cost_bps=20.0)

    expected_equity = (1.0 + 0.018) ** 2
    expected_days = (bars[2]["time"] - bars[0]["time"]) / 86_400
    assert result["trades"] == 2
    assert math.isclose(result["return_pct"], (expected_equity - 1.0) * 100.0, rel_tol=1e-9)
    assert math.isclose(
        result["daily_compound_pct"],
        (expected_equity ** (1.0 / expected_days) - 1.0) * 100.0,
        rel_tol=1e-9,
    )
