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


def test_quote_inside_the_label_window_is_scored(tmp_path):
    model = LighterOnlineQuoteModel(
        tmp_path / "model.json", tmp_path / "events.jsonl"
    )
    base = 1_800_000_000_000
    model.observe(snapshot(base, 100))
    model.observe(snapshot(base + 7_000, 100.05))
    status = model.status()
    assert status["labeled_samples"] == 1
    assert status["late_labels"] == 0
    assert status["pending_labels"] == 1
    assert sum(status["label_counts"].values()) == 1


def test_quote_after_the_label_window_does_not_train(tmp_path):
    model = LighterOnlineQuoteModel(
        tmp_path / "model.json", tmp_path / "events.jsonl"
    )
    base = 1_800_000_000_000
    model.observe(snapshot(base, 100))
    model.observe(snapshot(base + 1_000, 100.01))
    before = model.adaptive_weights
    model.observe(snapshot(base + 30_000, 110))
    status = model.status()
    assert status["labeled_samples"] == 0
    assert status["late_labels"] == 2
    assert status["pending_labels"] == 1
    assert model.adaptive_weights == before
    assert status["adaptive"]["samples"] == 0

    model.observe(snapshot(base + 36_000, 110.02))
    model.observe(snapshot(base + 42_000, 110.04))
    status = model.status()
    assert status["labeled_samples"] == 2
    assert status["late_labels"] == 2
    assert status["majority_accuracy"] is not None


def test_duplicate_timestamp_does_not_record_another_event(tmp_path):
    model = LighterOnlineQuoteModel(
        tmp_path / "model.json", tmp_path / "events.jsonl"
    )
    base = 1_800_000_000_000
    model.observe(snapshot(base, 100))
    model.observe(snapshot(base, 101))
    assert model.status()["recorded_events"] == 1
    assert len((tmp_path / "events.jsonl").read_text().splitlines()) == 1


def test_version_one_state_is_reset(tmp_path):
    path = tmp_path / "model.json"
    path.write_text(json.dumps({
        "version": 1,
        "adaptive_weights": [[1, 0, 0, 0, 0, 0]] * 3,
        "pending": [{"timestamp_ms": 1}],
        "recorded_events": 40,
    }), encoding="utf-8")
    model = LighterOnlineQuoteModel(path, tmp_path / "events.jsonl")
    status = model.status()
    assert status["version"] == 2
    assert status["recorded_events"] == 0
    assert status["pending_labels"] == 0
    assert model.adaptive_weights == [[0.0] * 6 for _ in range(3)]
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 2


def test_later_trades_are_absent_from_features_and_tape(tmp_path):
    from dataclasses import replace
    base = 1_800_000_000_000
    book = snapshot(base, 100)
    model = LighterOnlineQuoteModel(tmp_path / "model.json", tmp_path / "events.jsonl")
    model.observe(replace(book, trades=book.trades + (TradePrint(base + 1, 99, 200, "sell"),)))
    row = json.loads(model.tape_path.read_text())
    assert row["trade_count"] == len(row["trades"]) == 1
    assert row["features"][2] == 1
    assert row["flow_sell"] == 0


def test_coverage_counts_only_resolved_forecasts_and_expires(tmp_path, monkeypatch):
    import backend.lighter_online_model as module
    base = 1_800_000_000_000
    monkeypatch.setattr(module.time, "time", lambda: (base + 20_000) / 1000)
    model = LighterOnlineQuoteModel(tmp_path / "model.json", tmp_path / "events.jsonl")
    for offset in (0, 5_000, 20_000):
        model.observe(snapshot(base + offset, 100))
    status = model.status()
    assert status["pending_labels"] == 1
    assert status["recent"] == dict(window_ms=300_000, observations=3,
                                    labeled_samples=1, late_labels=1, max_gap_ms=15_000)
    monkeypatch.setattr(module.time, "time", lambda: base / 1000 + 321)
    assert model.status()["recent"]["observations"] == 0
    assert model.status()["labeled_samples"] == 1


def test_rotation_and_tail_replay_are_bounded(tmp_path, monkeypatch):
    import backend.lighter_online_model as module
    monkeypatch.setattr(module, "MAX_TAPE_ROWS", 100)
    monkeypatch.setattr(module, "TAPE_COMPACTION_BATCH", 10)
    model = LighterOnlineQuoteModel(tmp_path / "model.json", tmp_path / "events.jsonl")
    base = 1_800_000_000_000
    for i in range(132):
        model.observe(snapshot(base + i * 1000, 100 + i / 10))
    assert len(model.tape_path.read_text().splitlines()) == model.status()["recorded_events"] == 102
    assert model.status()["dropped_events"] == 30
    tail = model.backtest(95)
    assert tail["source"]["first_timestamp_ms"] == base + 37_000
    assert tail["samples"] == 90
