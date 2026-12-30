import asyncio
from dataclasses import replace

import pytest

from backend.lighter_btc_scalp import (
    BtcScalpConfig,
    BtcScalpCollector,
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
    _first_after,
    _quote_asof,
    _quote_for_execution,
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


def test_sliding_paper_window_matches_full_replay_and_invalidates(tmp_path, monkeypatch):
    import backend.lighter_btc_scalp as engine

    runtime = BtcScalpRuntime(tmp_path / "state.json", tmp_path / "tape")
    rows = frames_until_signal()
    runtime.config = replace(runtime.config, ratio_lookback_ms=500)
    runtime.frames.extend(rows[:-24])
    runtime.replay(limit=500)
    runtime.frames.extend(rows[-24:])
    calls = []
    original = engine.evaluate_entry

    def counted(*args, **kwargs):
        calls.append(args[0][-1].timestamp_ms)
        return original(*args, **kwargs)

    monkeypatch.setattr(engine, "evaluate_entry", counted)
    updated = runtime.replay(limit=500)
    assert 24 <= len(calls) < 50
    assert updated["entry_signals"]
    cold = BtcScalpRuntime(tmp_path / "cold.json", tmp_path / "cold")
    cold.config = runtime.config
    cold.frames.extend(rows)
    assert updated == cold.replay(limit=500)
    calls.clear()
    runtime.config = cold.config = replace(runtime.config, reference_move_bps=100)
    changed = runtime.replay(limit=500)
    assert len(calls) == 500
    assert changed == cold.replay(limit=500)
    assert not changed["entry_signals"]
    # Expanding the window adds older quotes that can change former results.
    assert runtime.replay(limit=900) == cold.replay(limit=900)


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


def test_reference_books_keep_bbo_without_materializing_reference_ladders():
    b, y = BinanceBookBuilder(), BybitBookBuilder()
    bids, asks = [[99, 2], [100, 1]], [[102, 1], [101, 3]]
    b.apply_snapshot(9, bids, asks)
    assert b.apply_event({"U": 10, "u": 10, "pu": 9, "b": [], "a": []})
    assert y.apply({"type": "snapshot", "data": {"u": 10, "b": bids, "a": asks}})
    for builder in (b, y):
        full = builder.quote(1000, 987)
        compact = builder.quote(1000, 987, depth=0)
        assert compact == replace(full, bids=(), asks=(), depth_valid=False)


def test_packed_live_frames_preserve_signals_levels_and_simulated_fills(tmp_path, monkeypatch):
    runtime = BtcScalpRuntime(tmp_path / "state.json", tmp_path / "tape")
    collector = BtcScalpCollector(runtime, None)
    monkeypatch.setattr(runtime, "_schedule_live_evaluation_locked", lambda *a: None)
    original = frames_until_signal()

    async def record():
        for frame in original:
            # Live collection records once per grid tick. Stage the reference
            # feeds first so this fixture has the same observation clock.
            for venue in ("binance", "bybit"):
                collector._latest[venue] = replace(frame.quotes[venue], bids=(), asks=(), depth_valid=False)
            await collector._publish("lighter", frame.quotes["lighter"], {"seq": frame.timestamp_ms})

    asyncio.run(record())
    compact = runtime._recent_frames_locked(len(original))
    assert runtime._recent_frames_locked(3) == compact[-3:]
    assert runtime._queue.qsize() == len(original)
    for row, old in zip(compact, original):
        assert row.quotes["lighter"].json() == old.quotes["lighter"].json()
    cfg = BtcScalpConfig()
    base = build_entry_signal_stream(original, cfg)
    packed = build_entry_signal_stream(compact, cfg)
    assert packed["entry_signals"] == base["entry_signals"] != []
    for scenario in ("base", "moderate", "severe", "size_250", "size_5000"):
        assert simulate_scenario(compact, cfg, scenario, entry_stream=packed) == simulate_scenario(
            original, cfg, scenario, entry_stream=base)


def test_quote_search_handles_sparse_timestamps_and_execution_boundary():
    first = quote("lighter", 5, 100)
    last = quote("lighter", 110, 101)
    frames = [QuoteFrame(5, {"lighter": first}), QuoteFrame(110, {"lighter": last}), QuoteFrame(202, {})]
    assert [_first_after(frames, t) for t in (4, 5, 109, 110, 222)] == [0, 1, 1, 2, 3]
    assert _quote_asof(frames, "lighter", 4) is None
    assert _quote_asof(frames, "lighter", 222) == last
    assert _quote_for_execution(frames, 9, side=1, conservative=True) == (first, True)
    assert _quote_for_execution(frames, 10, side=1, conservative=True) == (last, False)
    assert _quote_for_execution(frames, 10, side=1, conservative=False) == (first, False)
