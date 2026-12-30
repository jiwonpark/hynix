import asyncio

import pytest

from backend.lighter_btc_scalp import (
    BtcScalpConfig,
    BtcScalpRuntime,
    BookLevel,
    BybitBookBuilder,
    BinanceBookBuilder,
    QuoteFrame,
    VenueQuote,
    build_entry_signal_stream,
    evaluate_entry,
    simulate_scenario,
    walk_book,
)


def quote(venue, timestamp_ms, mid, *, depth=True):
    spread = 0.5
    bids = tuple(BookLevel(mid - spread - index * 0.5, 0.03) for index in range(3))
    asks = tuple(BookLevel(mid + spread + index * 0.5, 0.03) for index in range(3))
    return VenueQuote(
        venue,
        timestamp_ms,
        bids[0].price,
        asks[0].price,
        source_timestamp_ms=timestamp_ms,
        sequence=str(timestamp_ms),
        bids=bids,
        asks=asks,
        ticker_mid=mid,
        depth_valid=depth,
    )


def frames_until_signal():
    rows = []
    for timestamp_ms in range(0, 65_001, 50):
        external_mid = 100_000.0
        lighter_mid = 100_000.0
        if timestamp_ms >= 60_000:
            external_mid = 100_000.0 * (1.0 + 0.0003)
            lighter_mid = 100_000.0 * (1.0 + 0.00005)
        rows.append(QuoteFrame(timestamp_ms, {
            "lighter": quote("lighter", timestamp_ms, lighter_mid),
            "binance": quote("binance", timestamp_ms, external_mid),
            "bybit": quote("bybit", timestamp_ms, 100_000.0 * (1.0 + (0.00028 if timestamp_ms >= 60_000 else 0.0))),
        }))
    return rows


def test_signal_stream_is_causal_and_independent_of_position_state():
    frames = frames_until_signal()
    config = BtcScalpConfig(max_lighter_spread_bps=1.0)
    result = build_entry_signal_stream(frames, config)

    assert result["entry_signals"]
    latest = result["entry_signals"][-1]
    assert latest["side"] == 1
    assert latest["conditions"]["entry_lag_gap"] is True
    assert latest["source"]["quotes"]["binance"]["received_at_ms"] == latest["timestamp_ms"]
    # The stream retains every qualifying grid point; simulated capacity is not
    # an argument and cannot remove a marker.
    assert len(result["entry_signals"]) > 1


def test_quality_failure_blocks_signal_but_keeps_condition_evidence():
    frames = frames_until_signal()
    latest = frames[-1]
    bad_lighter = quote("lighter", latest.timestamp_ms, 100_000.0, depth=False)
    frames[-1] = QuoteFrame(latest.timestamp_ms, {**latest.quotes, "lighter": bad_lighter})
    evaluation = evaluate_entry(frames, BtcScalpConfig())

    assert evaluation["entry_signal"] is False
    assert evaluation["quality"]["pass"] is False
    assert evaluation["safeguards"]["ticker_depth_agreement"]["state"] == "WAITING"
    assert evaluation["conditions"]["entry_lag_gap"]["source_timestamp_ms"] == latest.timestamp_ms


def test_walk_book_records_partial_quantity_and_remainder():
    row = quote("lighter", 1_000, 100.0)
    result = walk_book(row, side=1, quantity=0.1, limit_price=100.6)
    assert result["filled_quantity"] == pytest.approx(0.03)
    assert result["residual_quantity"] == pytest.approx(0.07)
    assert result["complete"] is False


def test_delayed_scenarios_keep_signal_stream_separate_from_fills():
    frames = frames_until_signal()
    result = simulate_scenario(frames, BtcScalpConfig(), "base")
    assert result["entry_signals"]
    assert len(result["entry_signals"]) >= len(result["trades"])
    assert result["attempts"]
    assert result["attempts"][0]["entry_arrival_ms"] == 60_350
    assert result["attempts"][0]["entry_report_ms"] == 60_400


def test_runtime_config_persists_and_replay_is_explicitly_paper_only(tmp_path):
    runtime = BtcScalpRuntime(tmp_path / "state.json", tmp_path / "events.jsonl")
    runtime.update_config({"min_lag_gap_bps": 2.25, "use_reference_agreement": False})
    for frame in frames_until_signal()[:3]:
        runtime.record_frame(frame)
    assert runtime.config.min_lag_gap_bps == pytest.approx(2.25)
    assert runtime.config.use_reference_agreement is False
    assert runtime.status()["paper_only"] is True
    assert runtime.status()["order_submission_implemented"] is False
    assert runtime.replay(limit=3)["audit"]["live_orders_submitted"] is False


def test_binance_and_bybit_builders_fail_closed_on_book_gaps():
    binance = BinanceBookBuilder()
    binance.apply_snapshot(10, [[100, 1]], [[101, 1]])
    # The first buffered event may advertise a predecessor older than the
    # snapshot; Binance's documented overlap rule is U <= lastId+1 <= u.
    assert binance.apply_event({"U": 11, "u": 11, "pu": 9, "b": [[100, 2]], "a": []})
    assert not binance.apply_event({"U": 20, "u": 20, "pu": 19, "b": [], "a": []})
    assert binance.gap is True

    bybit = BybitBookBuilder()
    assert bybit.apply({"type": "snapshot", "data": {"u": 1, "b": [["100", "1"]], "a": [["101", "1"]]}})
    assert bybit.quote(1_000, 1) is not None
    assert not bybit.apply({"type": "delta", "data": {"b": [["102", "1"]], "a": []}})
