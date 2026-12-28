"""Tests for the causal persisted Lighter quote-overturn learner."""

import json

from backend.lighter_microstructure import BookLevel, OrderBookSnapshot, TradePrint
from backend.lighter_online_model import LighterOnlineQuoteModel


def snapshot(timestamp_ms, mid):
    return OrderBookSnapshot(
        timestamp_ms=timestamp_ms,
        bids=(BookLevel(mid - 0.01, 10), BookLevel(mid - 0.02, 8)),
        asks=(BookLevel(mid + 0.01, 4), BookLevel(mid + 0.02, 5)),
        trades=(TradePrint(timestamp_ms - 10, mid, 2, "buy"),),
        source="TEST",
        instrument="BTC",
        sequence=timestamp_ms,
    )


def test_online_model_waits_for_future_label_and_persists_compact_tape(tmp_path):
    model = LighterOnlineQuoteModel(
        tmp_path / "model.json", tmp_path / "events.jsonl"
    )
    base = 1_800_000_000_000
    for index in range(8):
        model.observe(snapshot(base + index * 1_000, 100 + index * 0.02))

    status = model.status()
    assert status["recorded_events"] == 8
    assert status["labeled_samples"] == 3
    assert status["pending_labels"] == 5
    assert status["mode"] == "PAPER_ONLY"
    assert status["exchange_fee_bps"] == 0.0
    rows = [json.loads(line) for line in (tmp_path / "events.jsonl").read_text().splitlines()]
    assert len(rows) == 8
    assert len(rows[0]["bids"]) == 2
    assert len(rows[0]["trades"]) == 1
    assert len(rows[0]["features"]) == 6

    model.flush()
    restored = LighterOnlineQuoteModel(tmp_path / "model.json", tmp_path / "events.jsonl")
    assert restored.status()["recorded_events"] == 8
    assert restored.status()["pending_labels"] == 5


def test_backtest_is_walk_forward_and_reports_adaptive_vs_frozen(tmp_path):
    model = LighterOnlineQuoteModel(
        tmp_path / "model.json", tmp_path / "events.jsonl"
    )
    base = 1_800_000_000_000
    for index in range(12):
        model.observe(snapshot(base + index * 1_000, 100 + index * 0.05))
    report = model.backtest(limit=100)
    assert report["source"]["persisted"] is True
    assert report["source"]["event_count"] == 12
    assert report["samples"] == 7
    assert set(report["frozen"]) >= {"samples", "accuracy", "brier", "net_bps"}
    assert set(report["adaptive"]) >= {"samples", "accuracy", "brier", "net_bps"}
    assert report["improvement"]["net_bps_delta"] == report["adaptive"]["net_bps"] - report["frozen"]["net_bps"]
