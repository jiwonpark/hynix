import math

from scripts.research_eth_reversal_nn import (
    ReversalConfig,
    ReversalEvent,
    build_holdout_artifact,
    causal_trend_states,
    reversal_barrier_event,
    simulate_compound,
)
from scripts.research_eth_rsi_fusion import (
    RsiFusionConfig,
    aligned_rsi_input,
    completed_source_indices,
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


def test_holdout_artifact_keeps_entry_signals_independent_of_fills():
    bars = [
        {**_bar(0, 100, 101, 99, 100), "close_time": 14_399, "volume": 10},
        {**_bar(1, 100, 103, 99, 102), "close_time": 28_799, "volume": 11},
    ]
    event = ReversalEvent(0, 1, 1, 1, -1, 100.0, 102.0, 1.0, "target", 1)
    artifact = build_holdout_artifact(
        bars=bars,
        holdout_start=0,
        events=[event],
        probabilities=[0.72],
        selected_threshold=0.65,
        performance={"trades": 1},
        classification={"average_precision": 0.7},
        config=ReversalConfig(),
        seed=7,
        feature_names=["return_1_bps"],
    )

    assert artifact["entry_signals"] == [{
        "signal_index": 0,
        "time": 0,
        "probability": 0.72,
        "trend_side": -1,
        "side": 1,
        "atr": 1.0,
        "trained_entry_time": 14_400,
        "trained_exit_time": 14_400,
        "trained_entry_price": 100.0,
        "trained_exit_price": 102.0,
        "trained_reason": "target",
        "label": 1,
    }]
    assert artifact["backtest_defaults"]["threshold"] == 0.65


def test_multitimeframe_alignment_uses_only_completed_source_candles():
    decisions = [
        {"time": 0, "close_time": 100},
        {"time": 100, "close_time": 200},
    ]
    sources = [
        {"time": 0, "close_time": 50},
        {"time": 50, "close_time": 100},
        {"time": 100, "close_time": 201},
    ]

    assert completed_source_indices(decisions, sources) == [1, 1]


def test_rsi_input_is_direction_aligned_and_has_exact_declared_size():
    config = RsiFusionConfig(
        rsi_periods=(5,), history_5m=1, history_1h=1, history_1d=1, history_1w=1,
    )
    source_indices = {timeframe: [0] for timeframe in ("5m", "1h", "1d", "1w")}
    tables = {timeframe: {5: [80.0]} for timeframe in source_indices}

    short_input = aligned_rsi_input(
        side=-1, decision_index=0, source_indices=source_indices, tables=tables, config=config,
    )
    long_input = aligned_rsi_input(
        side=1, decision_index=0, source_indices=source_indices, tables=tables, config=config,
    )

    assert short_input == [0.6, 0.6, 0.6, 0.6]
    assert long_input == [-0.6, -0.6, -0.6, -0.6]
    assert len(short_input) == config.input_values()
