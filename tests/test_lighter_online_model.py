"""Tests for the causal persisted Lighter quote-overturn learner."""

import json
from collections import deque

from backend.lighter_microstructure import BookLevel, OrderBookSnapshot, TradePrint
from backend.lighter_online_model import (
    ENTRY_EXECUTION_DELAY_MS,
    LighterOnlineQuoteModel,
    _accuracy_guard,
    _capture_entry_quotes,
    _executable_label,
)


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


def capture_entry(model, timestamp_ms, mid):
    """Inject a valid delayed quote without adding another forecast sample."""
    _capture_entry_quotes(
        model._pending,
        {"timestamp_ms": timestamp_ms, "best_bid": mid - 0.01, "best_ask": mid + 0.01},
    )


def test_collector_skips_status_work_without_skipping_learning(tmp_path, monkeypatch):
    model = LighterOnlineQuoteModel(tmp_path / "model.json", tmp_path / "events.jsonl")
    def unexpected_report():
        raise AssertionError("unexpected report")

    with monkeypatch.context() as patch:
        patch.setattr(model, "status", unexpected_report)
        for index in range(8):
            frame = snapshot(1_800_000_000_000 + index * 1000, 100 + index * 0.02)
            assert model.observe(frame, include_status=False) is None
        assert model.observe(frame, include_status=False) is None
    status = model.observe(frame)
    assert status["recorded_events"] == 8
    assert status["labeled_samples"] == 3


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
    assert status["regime_prior_window"] == 160
    assert status["regime_prior"]["samples"] == status["labeled_samples"]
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


def test_sequence_mlp_is_causal_and_reported_separately(tmp_path):
    model = LighterOnlineQuoteModel(tmp_path / "model.json", tmp_path / "events.jsonl")
    base = 1_800_000_000_000
    for index in range(18):
        model.observe(snapshot(base + index * 1_000, 100 + index * 0.03))
    status = model.status()
    assert status["architecture"]["sequence_length"] == 16
    assert status["architecture"]["hidden_units"] == 24
    assert status["sequence_mlp"]["samples"] == status["adaptive"]["samples"]
    assert "sequence_mlp" in model.backtest(limit=100)
    assert len(model.status()["last_prediction"]["sequence_mlp"]["probabilities"]) == 3


def test_quote_inside_the_label_window_is_scored(tmp_path):
    model = LighterOnlineQuoteModel(
        tmp_path / "model.json", tmp_path / "events.jsonl"
    )
    base = 1_800_000_000_000
    model.observe(snapshot(base, 100))
    model.observe(snapshot(base + 500, 100.01))
    model.observe(snapshot(base + 1_000, 100.02))
    model.observe(snapshot(base + 1_500, 100.03))
    model.observe(snapshot(base + 2_000, 100.04))
    model.observe(snapshot(base + 7_000, 100.05))
    status = model.status()
    assert status["labeled_samples"] == 4
    assert status["late_labels"] == 1
    assert status["pending_labels"] == 1
    assert sum(status["label_counts"].values()) == 4


def test_executable_label_requires_the_delayed_entry_quote():
    pending = deque([{"timestamp_ms": 1_000}])
    _capture_entry_quotes(
        pending,
        {"timestamp_ms": 1_000 + ENTRY_EXECUTION_DELAY_MS + 50,
         "best_bid": 99.99, "best_ask": 100.01},
    )
    sample = pending[0]
    assert sample["entry_timestamp_ms"] == 1_400
    assert sample["entry_capture_lag_ms"] == 50

    label, move_bps = _executable_label(
        sample, {"best_bid": 100.03, "best_ask": 100.05}
    )
    assert label == 2
    assert round(move_bps, 3) == 2.0
    assert _executable_label(
        {"best_bid": 100.0, "best_ask": 100.02},
        {"best_bid": 100.03, "best_ask": 100.05},
    ) is None


def test_accuracy_guard_falls_back_only_when_learners_lose_to_baseline():
    guard = _accuracy_guard(
        [12, 5, 3],
        {"samples": 20, "accuracy": 0.35},
        {"samples": 20, "accuracy": 0.40},
    )
    assert guard["active"] is True
    assert guard["policy"] == "majority_floor"
    assert guard["class"] == "down"

    assert _accuracy_guard(
        [12, 5, 3],
        {"samples": 20, "accuracy": 0.65},
        {"samples": 20, "accuracy": 0.40},
    )["active"] is False

    prior = _accuracy_guard(
        [8, 7, 5],
        {"samples": 20, "accuracy": 0.35},
        {"samples": 20, "accuracy": 0.40},
        {"samples": 20, "accuracy": 0.55},
    )
    assert prior["active"] is True
    assert prior["policy"] == "regime_prior"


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

    for offset in range(30_500, 36_001, 500):
        model.observe(snapshot(base + offset, 110 + (offset - 30_000) / 100_000))
    status = model.status()
    assert status["labeled_samples"] > 0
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
    assert status["version"] == 3
    assert status["recorded_events"] == 0
    assert status["pending_labels"] == 0
    assert model.adaptive_weights == [[0.0] * 6 for _ in range(3)]
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 3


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
        if offset == 0:
            capture_entry(model, base + 500, 100)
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


def _comparison(model):
    return model.status(dashboard=True)["comparison"]


def test_matched_forecasts_signal_without_capacity_and_resume_open_wallet(tmp_path):
    paths = (tmp_path / "model.json", tmp_path / "tape.jsonl")
    model = LighterOnlineQuoteModel(*paths)
    model._weights()[2][2] = 3  # Strong up prediction on a buy print
    model.observe(snapshot(1000, 100))
    assert _comparison(model)["models"]["adaptive"]["unrealized"] < 0
    model._weights()[0][2] = 6  # Only adaptive changes to down
    model.observe(snapshot(2000, 105))
    assert "comparison" not in model.status()
    first = _comparison(model)
    assert first["scored"] == 0 and first["pending"] == 2
    assert len(first["entry_signals"]) == 4
    assert first["models"]["adaptive"]["entries"] == 1
    assert first["models"]["adaptive"]["unrealized"] > 0
    assert first["models"]["adaptive"]["available"] == 9900
    assert first["models"]["frozen"]["entries"] == 0
    assert first["predictions"][0]["adaptive"]["execution"] == "occupied"
    model.flush()
    model = LighterOnlineQuoteModel(*paths)
    assert _comparison(model) == first
    model.observe(snapshot(6000, 110))
    report = _comparison(model)
    assert report["scored"] == 1 and report["predictions"][-1]["actual"] == 2
    assert report["models"]["adaptive"]["accuracy"] == 1
    adaptive_classes = report["models"]["adaptive"]["class_stats"]
    assert sum(row["predicted"] for row in adaptive_classes.values()) == report["scored"]
    assert sum(row["hits"] for row in adaptive_classes.values()) == report["models"]["adaptive"]["correct"]
    assert report["class_stats_coverage"] == report["scored"]
    adaptive_moves = report["models"]["adaptive"]["move_stats"]
    assert sum(row["samples"] for row in adaptive_moves.values()) == report["scored"]
    assert sum(row["hits"] for row in adaptive_moves.values()) == report["models"]["adaptive"]["correct"]
    assert report["move_stats_coverage"] == report["scored"]
    assert report["models"]["adaptive"]["direction_accuracy"] == 1
    assert report["models"]["frozen"]["direction_accuracy"] is None
    assert report["models"]["adaptive"]["position"]["side"] == -1
    assert report["models"]["anchor"]["position"]["side"] == 1
    assert report["models"]["adaptive"]["trades"][0]["entry"] == 100.01
    assert abs(report["models"]["adaptive"]["realized"] - (109.99 - 100.01) * 100 / 100.01) < 1e-9
    model.observe(snapshot(11000, 90))
    model.observe(snapshot(11000, 500))
    end = _comparison(model)
    assert end["models"]["adaptive"]["equity"] > 10000
    assert end["models"]["anchor"]["equity"] < 10000
    assert end["models"]["frozen"]["equity"] == 10000
    assert end["models"]["adaptive"]["trades"][-1]["pnl"] > 0
    assert end["models"]["adaptive"]["closed"] == 2
    assert end["curve"][-1]["equity"]["adaptive"] == end["models"]["adaptive"]["equity"]
    model.flush()
    assert _comparison(LighterOnlineQuoteModel(*paths)) == end


def test_missed_labels_and_delayed_wallet_exit_are_separate(tmp_path):
    model = LighterOnlineQuoteModel(tmp_path / "model.json", tmp_path / "tape.jsonl")
    model._weights()[2][2] = 3
    model.observe(snapshot(1000, 100))
    model.observe(snapshot(12000, 110), executable=False)
    report = _comparison(model)
    assert report["missed"] == 1 and report["scored"] == 0
    assert report["predictions"][-1]["actual"] is None
    assert report["predictions"][0]["adaptive"]["execution"] == "stale"
    assert report["curve"][-1]["equity"]["adaptive"] is None
    assert report["models"]["adaptive"]["closed"] == 0
    model.observe(snapshot(13000, 95))
    trade = _comparison(model)["models"]["adaptive"]["trades"][0]
    assert trade["late"] and trade["closed_ms"] == 13000 and trade["pnl"] < 0


def test_expected_edge_gate_blocks_directional_action_after_spread(tmp_path):
    model = LighterOnlineQuoteModel(tmp_path / "model.json", tmp_path / "tape.jsonl")
    model.configure_edge_filter(enabled=True, min_expected_edge_bps=0.50)
    model._weights()[2][2] = 3
    model.observe(snapshot(1000, 100))
    call = _comparison(model)["predictions"][0]["adaptive"]
    assert call["raw_action"] == 1
    assert call["action"] == 0
    assert call["execution"] == "edge"
    assert call["edge_filter_passed"] is False
    assert model.status()["edge_filter"]["enabled"] is True


def test_legacy_model_migrates_without_retroactive_wallet_or_lost_updates(tmp_path):
    paths = (tmp_path / "model.json", tmp_path / "tape.jsonl")
    model = LighterOnlineQuoteModel(*paths)
    model._weights()[2][2] = 3
    model.observe(snapshot(1000, 100), executable=False)
    capture_entry(model, 1_500, 100)
    model.flush()
    restored = LighterOnlineQuoteModel(*paths)
    assert _comparison(restored) is None
    assert restored.adaptive_weights == model.adaptive_weights
    restored.observe(snapshot(6000, 102))
    capture_entry(restored, 6_500, 102)
    assert restored.status()["labeled_samples"] == 1
    report = _comparison(restored)
    assert report["started_ms"] == 6000 and report["scored"] == 0
    assert report["models"]["adaptive"]["closed"] == 0
    for i in range(1, 215):
        timestamp = 6000 + i * 5000
        restored.observe(snapshot(timestamp, 102 + i * .1))
        capture_entry(restored, timestamp + 500, 102 + i * .1)
    report = _comparison(restored)
    assert report["models"]["adaptive"]["recent_accuracy"] == 1
    assert report["models"]["adaptive"]["previous_accuracy"] == 1
    assert report["scored"] == 214
    assert len(report["predictions"]) == 60
    assert len(report["models"]["adaptive"]["trades"]) == 30
    assert report["models"]["adaptive"]["closed"] == 214
    report["models"]["adaptive"]["trades"].clear()
    assert len(_comparison(restored)["models"]["adaptive"]["trades"]) == 30


def test_stream_traces_match_original_forecasts_through_updates_and_restart(tmp_path):
    from backend.lighter_online_model import _softmax

    paths = (tmp_path / "model.json", tmp_path / "tape.jsonl")
    model = LighterOnlineQuoteModel(*paths)
    assert model.forecast_batch() is None
    model._weights()[2][2] = 1.5
    model.observe(snapshot(1000, 100))
    first = model.forecast_batch()
    initial = first["predictions"][0]
    assert initial["trace"]["weights"] == first["anchor_weights"]
    assert initial["trace"]["updates"] == 0
    assert "resolved_ms" not in initial
    assert model.forecast_batch(1000) is None
    model.observe(snapshot(2000, 101))
    assert [r["time_ms"] for r in model.forecast_batch(1000)["predictions"]] == [2000]
    model.observe(snapshot(6000, 102))
    batch = model.forecast_batch(2000)
    new, resolved = batch["predictions"]
    assert resolved["trace"] == initial["trace"]
    assert resolved["actual"] == 2 and resolved["resolved_ms"] == 6000
    assert new["trace"]["weights"] != batch["anchor_weights"]
    assert new["trace"]["updates"] == 1
    assert batch["anchor_weights"] == first["anchor_weights"]
    for row in model.forecast_batch()["predictions"]:
        trace = row["trace"]
        for key, weights in (("adaptive", trace["weights"]), ("anchor", batch["anchor_weights"])):
            assert row[key]["probabilities"] == _softmax(weights, trace["features"])
    new["trace"]["weights"][0][0] = 555
    assert model.forecast_batch()["predictions"][0]["trace"]["weights"] == model.adaptive_weights
    dashboard = _comparison(model)
    assert dashboard["predictions"][0]["trace"]["weights"] == model.adaptive_weights
    assert "trace" not in dashboard["predictions"][-1]
    model.flush()
    restored = LighterOnlineQuoteModel(*paths)
    assert restored.forecast_batch() == model.forecast_batch()
    restored.observe(snapshot(20000, 105))
    missed = restored.forecast_batch(6000)["predictions"]
    assert len(missed) == 3 and missed[1]["actual"] is None and missed[2]["actual"] is None
    assert missed[1]["resolved_ms"] == 20000


def test_traces_do_not_invent_old_weights_or_reset_existing_wallets(tmp_path):
    paths = (tmp_path / "model.json", tmp_path / "tape.jsonl")
    model = LighterOnlineQuoteModel(*paths)
    model._weights()[2][2] = 2
    for i in range(80):
        model.observe(snapshot(1000 * (i+1), 100+i))
    assert len(model.forecast_batch()["predictions"]) == 60
    model.flush()
    doc = json.loads(paths[0].read_text())
    for row in doc["comparison"]["predictions"]:
        row.pop("trace")
    for item in doc["pending"]:
        item["comparison"].pop("trace")
    paths[0].write_text(json.dumps(doc))
    restored = LighterOnlineQuoteModel(*paths)
    assert restored.forecast_batch() is None
    assert _comparison(restored)["models"] == _comparison(model)["models"]
    restored.observe(snapshot(81000, 180))
    batch = restored.forecast_batch()
    assert len(batch["predictions"]) == 1
    assert batch["anchor_weights"] == doc["comparison"]["anchor_weights"]
    assert batch["predictions"][0]["trace"]["updates"] == 76
    assert _comparison(restored)["scored"] == 76


def test_mlp_wallet_matches_execution_and_preserves_forecast_time_network(tmp_path):
    import math

    paths = tmp_path / "state.json", tmp_path / "tape.jsonl"
    model = LighterOnlineQuoteModel(*paths)
    model._weights()[2][2] = 5
    model._state["sequence_mlp"]["output_bias"][2] = 5
    model.observe(snapshot(1000, 100))
    capture_entry(model, 1_500, 100)
    model.observe(snapshot(2000, 101))
    capture_entry(model, 2_500, 101)
    model.observe(snapshot(3000, 102), executable=False)
    capture_entry(model, 3_500, 102)
    initial = _comparison(model)
    wallets = initial["models"]
    assert wallets["sequence_mlp"]["position"] == wallets["anchor"]["position"] == wallets["adaptive"]["position"]
    assert wallets["sequence_mlp"]["signals"] == 3
    assert wallets["sequence_mlp"]["entries"] == 1
    assert [r["sequence_mlp"]["execution"] for r in initial["predictions"]] == ["stale", "occupied", "filled"]
    assert len([s for s in initial["entry_signals"] if s["model"] == "sequence_mlp"]) == 3
    first = model.forecast_batch()["predictions"][-1]
    network = first["trace"]["mlp"]
    assert len(network["inputs"]) == 96 and len(network["hidden"]) == 24
    for weights, (wi, w, ci, effect) in zip(model._state["sequence_mlp"]["input_weights"], network["incoming"]):
        assert abs(weights[wi]) == max(map(abs, weights))
        assert w == round(weights[wi], 6)
        assert abs(effect - weights[ci] * network["inputs"][ci]) < 1e-5
    logits = [sum(x * w for x, w in zip(network["hidden"], row)) + b
              for row, b in zip(network["weights"], network["bias"])]
    denom = sum(map(math.exp, logits))
    for actual, logit in zip(first["sequence_mlp"]["probabilities"], logits):
        assert abs(actual - math.exp(logit) / denom) < 1e-5

    model.flush()
    model = LighterOnlineQuoteModel(*paths)
    assert _comparison(model) == initial
    model.configure_edge_filter(enabled=True, min_expected_edge_bps=10000)
    model.observe(snapshot(6000, 105))
    report = _comparison(model)
    for key in ("adaptive", "anchor", "sequence_mlp"):
        assert report["predictions"][0][key]["execution"] == "edge"
        assert report["models"][key]["position"] is None
        assert report["models"][key]["trades"] == report["models"]["adaptive"]["trades"]
        assert report["models"][key]["closed"] == 1
        assert report["models"][key]["wins"] == 1
        assert report["matched"]["models"][key]["up_down_accuracy"] == 1
        assert report["matched"]["models"][key]["equity_change"] > 0
    assert report["matched"]["models"]["sequence_mlp"]["entries"] == 1
    assert report["matched"]["models"]["sequence_mlp"]["signals"] == 3
    assert report["matched"]["models"]["frozen"]["up_down_accuracy"] == .5
    assert model.forecast_batch()["predictions"][-1]["trace"]["mlp"] == network
    assert model.forecast_batch()["predictions"][0]["trace"]["mlp"]["updates"] == 1
    model.observe(snapshot(7000, 101))
    assert _comparison(model)["matched"]["moves"] == 1
    model.observe(snapshot(20000, 95))
    assert _comparison(model)["matched"]["missed"] == 3


def test_mlp_wallet_joins_legacy_session_without_backfill_or_reset(tmp_path):
    paths = tmp_path / "state.json", tmp_path / "tape.jsonl"
    model = LighterOnlineQuoteModel(*paths)
    model._weights()[2][2] = 4
    model._state["sequence_mlp"]["output_bias"][0] = 5
    model.observe(snapshot(1000, 100))
    capture_entry(model, 1_500, 100)
    model.observe(snapshot(6000, 105))
    capture_entry(model, 6_500, 105)
    model.flush()
    doc = json.loads(paths[0].read_text())
    old = doc["comparison"]
    del old["matched"], old["models"]["sequence_mlp"]
    for wallet in old["models"].values():
        del wallet["started_ms"], wallet["scored"]
    for point in old["curve"]:
        for metric in ("equity", "accuracy"):
            del point[metric]["sequence_mlp"]
    for row in old["predictions"] + [s["comparison"] for s in doc["pending"]]:
        del row["sequence_mlp"], row["trace"]["mlp"]
    paths[0].write_text(json.dumps(doc))
    model = LighterOnlineQuoteModel(*paths)
    assert _comparison(model)["models"]["anchor"]["position"] == old["models"]["anchor"]["position"]
    assert model._state["sequence_mlp"] == doc["sequence_mlp"]
    model.observe(snapshot(6500, 106), executable=False)
    capture_entry(model, 7_000, 106)
    assert "sequence_mlp" not in _comparison(model)["models"]
    model.observe(snapshot(7000, 107))
    joined = _comparison(model)
    assert joined["started_ms"] == 1000 and joined["matched"]["started_ms"] == 7000
    assert joined["matched"]["pending"] == 1
    assert joined["models"]["sequence_mlp"]["accuracy"] is None
    assert joined["models"]["sequence_mlp"]["position"]["side"] == -1
    assert joined["models"]["adaptive"]["position"]["side"] == 1
    assert joined["anchor_weights"] == old["anchor_weights"]
    assert all("sequence_mlp" not in p for p in joined["predictions"][1:])
    assert len([s for s in joined["entry_signals"] if s["model"] == "sequence_mlp"]) == 1
    capture_entry(model, 7_500, 107)
    model.observe(snapshot(11000, 110))
    capture_entry(model, 11_500, 110)
    assert _comparison(model)["matched"]["scored"] == 0
    model.observe(snapshot(12000, 99))
    report = _comparison(model)
    assert report["scored"] == 4
    assert report["matched"]["scored"] == report["matched"]["moves"] == 1
    assert report["models"]["sequence_mlp"]["scored"] == 1
    assert report["models"]["sequence_mlp"]["accuracy"] == 1
    assert report["models"]["adaptive"]["scored"] == 4
    assert report["matched"]["models"]["adaptive"]["accuracy"] == 0
    assert report["models"]["sequence_mlp"]["closed"] == 1
    assert report["models"]["sequence_mlp"]["realized"] > 0
    assert report["curve"][-1]["accuracy"]["sequence_mlp"] == 1
    model.flush()
    assert _comparison(LighterOnlineQuoteModel(*paths)) == report


def test_move_histogram_uses_symmetric_basis_point_edges_and_inclusive_flat():
    from backend import lighter_paper_comparison as paper
    from backend.lighter_online_model import MIN_MOVE_BPS

    assert paper.MOVE_EDGES_BPS == (-4, -2, -1, -.5, -MIN_MOVE_BPS, MIN_MOVE_BPS, .5, 1, 2, 4)
    keys = [b["key"] for b in paper.MOVE_BUCKETS]
    assert len(set(keys)) == 11
    assert {paper._move_bucket(x) for x in (-.2, -.001, 0, .1, .2)} == {keys[5]}
    for sign in (-1, 1):
        for i, edge in enumerate((.2, .5, 1, 2, 4)):
            assert paper._move_bucket(sign * edge) == keys[5 + sign*i]
            assert paper._move_bucket(sign * (edge + .0001)) == keys[5 + sign*(i+1)]
    for invalid in (None, "", float("nan"), float("inf")):
        assert paper._move_bucket(invalid) is None


def test_histogram_upgrade_preserves_scores_and_rebins_only_retained_results(tmp_path):
    from backend import lighter_paper_comparison as paper

    paths = tmp_path / "model.json", tmp_path / "tape.jsonl"
    model = LighterOnlineQuoteModel(*paths)
    model._weights()[2][2] = 4
    for i in range(75):
        timestamp = 1000 + 5000 * i
        mid = 100 + (i % 5) * .01
        model.observe(snapshot(timestamp, mid))
        capture_entry(model, timestamp + 500, mid)
    model.flush()
    doc = json.loads(paths[0].read_text())
    state = doc["comparison"]
    state["move_stats_version"] = 2
    for group in (state, state["matched"]):
        for wallet in group["models"].values():
            wallet["move_stats"] = {"0_to_2": {"samples":74, "hits":20, "misses":54}}
    tail = state["predictions"]
    state["matched"]["started_ms"] = tail[3]["time_ms"]
    tail[3]["actual"] = None
    tail[4].pop("sequence_mlp")
    paths[0].write_text(json.dumps(doc))
    restored = LighterOnlineQuoteModel(*paths)
    report = _comparison(restored)
    assert report["move_buckets_bps"] == list(paper.MOVE_BUCKETS)
    assert report["move_stats_coverage"] == 58
    assert report["matched"]["move_stats_coverage"] == 55
    assert report["scored"] == report["matched"]["scored"] == 74
    assert restored._state["sequence_mlp"] == doc["sequence_mlp"]
    for k, w in report["models"].items():
        old = state["models"][k]
        for field in ("equity", "position", "trades", "correct", "class_stats"):
            assert w[field] == old[field]
        stats = report["matched"]["models"][k]["move_stats"]
        assert "0_to_2" not in stats
        assert sum(r["samples"] for r in stats.values()) == 55
        assert sum(r["hits"] for r in stats.values()) == sum(
            row[k]["class"] == row["actual"] for row in tail[5:]
        )
    restored.flush()
    resumed = LighterOnlineQuoteModel(*paths)
    assert _comparison(resumed) == report
    resumed.observe(snapshot(1000+5000*75, 100.04))
    updated = _comparison(resumed)["matched"]
    assert updated["move_stats_coverage"] == 56
    assert updated["models"]["sequence_mlp"]["move_stats"]["bps_-0.2_to_0.2"]["samples"] == 1


def test_equity_archive_remains_bounded_and_preserves_discontinuities(tmp_path, monkeypatch):
    from backend import lighter_paper_comparison as paper

    monkeypatch.setattr(paper, "CHART_POINTS", 3)
    monkeypatch.setattr(paper, "EQUITY_ARCHIVE_POINTS", 12)
    paths = (tmp_path / "model.json", tmp_path / "tape.jsonl")
    model = LighterOnlineQuoteModel(*paths)
    marks = {}
    for i in range(60):
        now = 1000 + i * 10000 + (3600000 if i >= 24 else 0)
        model.observe(snapshot(now, 100+i*.01), executable=i != 42)
        marks[now] = _comparison(model)["curve"][-1]["equity"]
    report = _comparison(model)
    history = report["equity_archive"]
    assert len(history) == 12
    assert len(report["curve"]) == 3
    assert history[0]["time_ms"] == report["started_ms"]
    assert history[-1]["time_ms"] < report["curve"][0]["time_ms"]
    assert any(p["gap"] for p in history)
    assert any(p["equity"]["adaptive"] is None for p in history)
    assert all(p["equity"] == marks[p["time_ms"]] for p in history)
    assert all(a["time_ms"] < b["time_ms"] for a, b in zip(history, history[1:]))
    assert all("accuracy" not in p for p in history)
    model.flush()
    assert _comparison(LighterOnlineQuoteModel(*paths)) == report


def test_archived_marks_can_only_fill_older_history_of_same_session(tmp_path, monkeypatch):
    from backend import lighter_paper_comparison as paper

    monkeypatch.setattr(paper, "CHART_POINTS", 3)
    paths = (tmp_path / "model.json", tmp_path / "tape.jsonl")
    model = LighterOnlineQuoteModel(*paths)
    for i in range(6):
        model.observe(snapshot(1000+i*10000, 100+i*.01))
    state = model._state["comparison"]
    original = state.pop("equity_archive")
    state["models"]["sequence_mlp"]["started_ms"] = 21000
    before = _comparison(model)
    model.flush()
    source = tmp_path / "lighter_paper_equity_history.json"
    source.write_text('{"curve": [')
    assert _comparison(LighterOnlineQuoteModel(*paths)) == before
    source.write_text(json.dumps(dict(started_ms=123, curve=original)))
    assert _comparison(LighterOnlineQuoteModel(*paths)) == before
    source.write_text(json.dumps(dict(started_ms=1000, curve=[
        *reversed(original), original[1], {"time_ms":31000, "equity":{"adaptive":0}},
        {"time_ms":0, "equity":{"adaptive":0}}])))
    restored = LighterOnlineQuoteModel(*paths)
    report = _comparison(restored)
    history = report["equity_archive"]
    assert [p["time_ms"] for p in history] == [1000, 11000, 21000]
    assert "sequence_mlp" not in history[0]["equity"]
    assert history[-1]["equity"] == original[-1]["equity"]
    assert dict(report, equity_archive=[]) == before
    restored.flush()
    assert _comparison(LighterOnlineQuoteModel(*paths)) == report
