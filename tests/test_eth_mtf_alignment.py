from scripts.research_eth_mtf_alignment import (
    AlignmentSettings,
    align_signs,
    build_frame,
    evaluate_entry_signals,
    ma_signs,
    resample,
    simulate,
)


def _minute(index, price):
    opened = 1_699_999_800 + index * 60
    return {
        "time": opened,
        "close_time": opened + 59,
        "open": float(price),
        "high": float(price) + 0.2,
        "low": float(price) - 0.2,
        "close": float(price),
    }


def _rising_minutes(count, start=100.0):
    return [_minute(index, start + index * 0.05) for index in range(count)]


def test_resample_drops_an_incomplete_five_minute_bucket():
    bars = _rising_minutes(9)
    resampled = resample(bars, 300)
    assert len(resampled) == 1
    assert resampled[0]["open"] == bars[0]["open"]
    assert resampled[0]["close"] == bars[4]["close"]
    assert resampled[0]["close_time"] == bars[4]["close_time"]


def test_higher_timeframe_bar_is_ignored_until_it_closes():
    source = [
        {"time": 0, "close_time": 100, "close": 1.0},
        {"time": 200, "close_time": 300, "close": 9.0},
    ]
    signs = [1, -1]
    aligned = align_signs([100, 299, 300], source, signs)
    assert aligned == [1, 1, -1]


def _five(index, close, open_price=None):
    opened = 1_700_000_000 + index * 300
    open_price = close if open_price is None else open_price
    return {
        "time": opened,
        "close_time": opened + 299,
        "open": float(open_price),
        "high": max(float(open_price), float(close)) + 0.1,
        "low": min(float(open_price), float(close)) - 0.1,
        "close": float(close),
    }


def test_alignment_signal_ignores_an_open_position_and_exits_on_the_five_minute_flip():
    closes = [100.0 + index for index in range(12)] + [111.0 - index * 4 for index in range(8)]
    bars = [_five(index, close, close if index == 0 else closes[index - 1]) for index, close in enumerate(closes)]
    sign_5m = ma_signs(closes, 5)
    frame = {
        "bars_5m": bars,
        "sign_5m": sign_5m,
        "sign_1h": [1] * len(bars),
        "sign_1d": [1] * len(bars),
    }
    result = simulate(frame, AlignmentSettings(cost_bps=0.5))
    long_signals = [signal for signal in result["signals"] if signal["side"] == 1]
    assert len(long_signals) >= 2
    assert len(result["trades"]) == 1
    trade = result["trades"][0]
    assert trade["entry_index"] == trade["signal_index"] + 1
    assert trade["reason"] == "5m_flip"
    assert trade["exit_index"] > trade["entry_index"]
    assert abs(trade["net_return"] - (trade["gross_return"] - 0.5 / 10_000)) < 1e-12
    assert any(signal["signal_index"] > trade["entry_index"] and signal["signal_index"] < trade["exit_index"] for signal in long_signals)


def test_mixed_signs_and_disabled_timeframes_do_not_invent_a_signal():
    frame = build_frame(_rising_minutes(20 * 60 + 10), 20)
    assert evaluate_entry_signals(frame, AlignmentSettings(use_long=False, use_short=False)) == []
    assert evaluate_entry_signals(frame, AlignmentSettings(use_5m=False, use_1h=False, use_1d=False)) == []


def test_ma_sign_uses_only_completed_closes():
    closes = [float(value) for value in range(1, 25)]
    signs = ma_signs(closes, 20)
    assert signs[18] == 0
    assert signs[19] == 1
    shifted = closes.copy()
    shifted[-1] = 1.0
    assert ma_signs(shifted, 20)[22] == signs[22]
    assert ma_signs(shifted, 20)[23] != signs[23]
