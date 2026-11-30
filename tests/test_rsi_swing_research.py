from dataclasses import replace

from scripts.research_eth_rsi_swing import (
    SwingSettings,
    evaluate_entry_signals,
    simulate,
)


def _state(index, daily, previous, hourly=30.0, weekly=50.0, advanced=True):
    return {
        "time": 1_700_000_000 + index * 14_400,
        "source_close_times": {
            "1h": 1_700_000_000 + index * 14_400,
            "1d": 1_700_000_000 + index * 14_400,
            "1w": 1_700_000_000 + index * 14_400,
        },
        "source_advanced": advanced,
        "rsi": {
            "1h": {"5": hourly},
            "1d": {"2": daily},
            "1w": {"3": weekly},
        },
        "previous_daily_rsi": {"2": previous},
    }


def _bar(index, price=100.0):
    return {
        "time": 1_700_000_000 + index * 14_400,
        "open": price,
        "high": price * 1.02,
        "low": price * 0.98,
        "close": price * 1.01,
    }


def test_entry_signals_ignore_open_position_state():
    states = [
        _state(0, 30, 35),
        _state(1, 18, 30),
        _state(2, 25, 18),
        _state(3, 19, 25),
        _state(4, 40, 19),
        _state(5, 65, 40),
    ]
    signals = evaluate_entry_signals(states, SwingSettings(), 0, len(states))
    assert [row["signal_index"] for row in signals] == [1, 3]

    bars = [_bar(index, 100 + index) for index in range(len(states))]
    result = simulate(bars, states, signals, SwingSettings(), 0, len(states))
    assert result["entry_signals"] == 2
    assert result["trades"] == 1


def test_every_condition_switch_and_threshold_is_real():
    states = [
        _state(0, 30, 35),
        _state(1, 18, 30, hourly=45, weekly=25),
        _state(2, 25, 18),
    ]
    defaults = SwingSettings()
    assert evaluate_entry_signals(states, defaults, 0, len(states)) == []
    hourly_off = replace(defaults, use_hourly_confirmation=False)
    assert evaluate_entry_signals(states, hourly_off, 0, len(states)) == []
    both_off = replace(defaults, use_hourly_confirmation=False, use_weekly_regime=False)
    assert [row["signal_index"] for row in evaluate_entry_signals(states, both_off, 0, len(states))] == [1]
    relaxed = replace(defaults, hourly_max=50, weekly_min=20)
    assert [row["signal_index"] for row in evaluate_entry_signals(states, relaxed, 0, len(states))] == [1]


def test_stop_changes_replay_path():
    states = [
        _state(0, 30, 35),
        _state(1, 18, 30),
        _state(2, 30, 18),
        _state(3, 65, 30),
    ]
    bars = [_bar(index) for index in range(len(states))]
    bars[2]["low"] = 90.0
    signals = evaluate_entry_signals(states, SwingSettings(), 0, len(states))
    without_stop = simulate(bars, states, signals, SwingSettings(), 0, len(states))
    with_stop = simulate(
        bars,
        states,
        signals,
        replace(SwingSettings(), use_stop=True, stop_pct=5),
        0,
        len(states),
    )
    assert without_stop["trades_detail"][0]["reason"] != "stop"
    assert with_stop["trades_detail"][0]["reason"] == "stop"
