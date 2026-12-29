"""Raw Lighter model math, causal learning and wallet invariants."""
import json

import numpy as np
import pytest

from backend import lighter_hybrid as net
from backend.lighter_microstructure import BookLevel, OrderBookSnapshot, TradePrint
from backend.lighter_online_model import LighterOnlineQuoteModel, _quote_from_snapshot
from scripts.pretrain_lighter_hybrid import dataset


def book(t, mid=50000):
    return OrderBookSnapshot(
        timestamp_ms=t,
        bids=tuple(BookLevel(mid-.1*i, .2*i) for i in range(1, 13)),
        asks=tuple(BookLevel(mid+.1*i, .1*i) for i in range(1, 13)),
        trades=(TradePrint(max(0, t-100), mid+.1, .01, "buy"), TradePrint(t, mid-.1, .06, "sell"),
                TradePrint(t+1, mid+100, 1000, "buy")),
        instrument="BTC", source="TEST", sequence=t)


def seed(tmp_path, force_up=False):
    params = net.initialize()
    if force_up:
        params["out_b"][:2] = 6.
    state = dict(version=net.VERSION, weights=net.serialize(params),
                 pretrain=dict(end_ms=100, horizons_ms=list(net.HORIZONS)))
    (tmp_path / "lighter_hybrid_seed.json").write_text(json.dumps(state))
    return params


def load(tmp_path):
    return LighterOnlineQuoteModel(tmp_path / "model.json", tmp_path / "tape.jsonl")


def report(model):
    return model.status(dashboard=True)["comparison"]


def test_raw_inputs_use_ten_levels_signed_prints_and_no_future_data():
    row = _quote_from_snapshot(book(1000))
    assert len(row["bids"]) == len(row["asks"]) == 10
    frame = net.encode(row)
    assert frame[37] > 0 and frame[39] > 0
    assert frame[-8] == 1 and frame[-4] == -1
    row["trades"].append(dict(timestamp_ms=1001))
    np.testing.assert_equal(frame, net.encode(row))
    row["bids"], row["asks"] = row["bids"][:5], row["asks"][:5]
    assert not net.encode(row)[20:40].any()


def test_gradients_through_all_layers_and_masked_heads():
    rng = np.random.default_rng(7)
    frames = rng.normal(size=(3, net.WINDOW, net.FRAME)).astype("f")
    params = net.initialize()
    targets = rng.normal(size=(3, 4, 2)).astype("f")
    valid = np.array([[1, 1, 0, 0], [1, 1, 1, 0], [1, 0, 0, 0]], "f")
    loss, grad = net.gradients(params, frames, targets, valid)
    assert np.isfinite(loss)
    assert not grad["out_b"][-4:].any()
    for k, original in params.items():
        i = np.unravel_index(np.abs(grad[k]).argmax(), grad[k].shape)
        plus = original.copy()
        minus = original.copy()
        plus[i] += .005
        minus[i] -= .005
        a = net.loss_gradient(net.forward({**params, k: plus}, frames)[0], targets, valid)[0]
        b = net.loss_gradient(net.forward({**params, k: minus}, frames)[0], targets, valid)[0]
        assert grad[k][i] == pytest.approx((a-b)/.01, abs=.00008, rel=.01), k


def test_split_purges_labels_and_excludes_paths_with_gaps():
    times = np.arange(300)*1000
    times[100:] += 12000
    boundary = times[170]
    idx, targets, masks = dataset(times, 50000. + np.arange(len(times)), boundary)
    for k, ms in enumerate(net.HORIZONS):
        rows = idx[masks[:, k].astype(bool)]
        ends = np.searchsorted(times, times[rows]+ms)
        assert not np.any((rows < 100) & (ends >= 100))
        assert not np.any((rows-7 < 170) & (ends >= 170))
        assert (targets[masks[:, k].astype(bool), k, 1] > 0).all()


def test_all_horizons_train_only_matured_heads_and_resume(tmp_path):
    ref = seed(tmp_path)
    model = load(tmp_path)
    for i in range(12):
        model.observe(book(1000+i*1000, 50000 + i))
    assert model.status()["hybrid"]["steps"] == 0
    model.observe(book(13000, 50012))
    assert model.status()["hybrid"]["steps"] == 1
    after = model._hybrid.params
    for k in ("cnn", "gru", "gru_rec", "tcn1", "tcn2", "tcn4", "out"):
        assert not np.array_equal(after[k], ref[k]), k
    np.testing.assert_equal(after["out"][:, 4:], ref["out"][:, 4:])
    for i in range(14, 76):
        model.observe(book(i*1000, 50000+i))
    s = model.status()["hybrid"]
    assert [m["scored"] for m in s["scores"]] == [63, 53, 38, 8]
    assert all(v > 0 for v in s["last_change"].values())
    assert all(f["volatility_bps"] >= 0 for f in s["latest"]["forecasts"])
    assert report(model)["matched"]["scored"] == 63
    assert report(model)["mlp_matched"]["scored"] == 70
    model.flush()
    other = load(tmp_path)
    assert other.status()["hybrid"] == s
    assert report(other) == report(model)
    for instance in (other, model):
        instance.observe(book(76000, 50076))
    assert other.status()["hybrid"] == model.status()["hybrid"]
    assert report(other)["matched"] == report(model)["matched"]


def test_existing_wallets_preserved_and_execution_matches(tmp_path):
    m = load(tmp_path)
    for i in range(1, 10):
        m.observe(book(i*1000))
    m.flush()
    seed(tmp_path, force_up=True)
    m = load(tmp_path)
    for i in range(10, 18):
        m.observe(book(i*1000), executable=False)
    assert "hybrid" not in report(m)["models"]
    m.observe(book(18000))
    b = report(m)
    assert b["matched"]["started_ms"] == 18000
    assert b["matched"]["scored"] == 0 and b["matched"]["pending"] == 1
    assert b["mlp_matched"]["scored"] == 13
    w = b["models"]["hybrid"]
    assert w["entries"] == 1 and w["available"] == pytest.approx(9900)
    assert w["position"]["entry"] == 50000.1
    m.observe(book(19000))
    assert report(m)["predictions"][0]["hybrid"]["execution"] == "occupied"
    assert len([s for s in report(m)["entry_signals"] if s["model"] == "hybrid"]) == 2
    m.configure_edge_filter(enabled=True, min_expected_edge_bps=1000)
    m.observe(book(23000, 50010))
    r = report(m)
    assert r["matched"]["scored"] == 1
    assert r["matched"]["models"]["hybrid"]["up_down_accuracy"] == 1
    assert r["predictions"][0]["hybrid"]["execution"] == "edge"
    assert r["models"]["hybrid"]["closed"] == 1
    assert r["models"]["hybrid"]["trades"][0]["exit"] == 50009.9
    assert r["models"]["hybrid"]["equity"] > 10000
    assert r["models"]["hybrid"]["position"] is None


def test_context_reset_cannot_suppress_exits_or_fabricate_calls(tmp_path):
    seed(tmp_path, force_up=True)
    m = load(tmp_path)
    for i in range(1, 9):
        m.observe(book(i*1000))
    m.observe(book(30000))
    s = m.status()["hybrid"]
    assert s["context"] == 1 and s["steps"] == 0
    assert all(x["missed"] == 1 for x in s["scores"])
    r = report(m)
    assert r["matched"]["missed"] == 1 and r["matched"]["pending"] == 0
    assert r["models"]["hybrid"]["trades"][0]["late"]
    assert "hybrid" not in r["predictions"][0]
    assert r["models"]["hybrid"]["signals"] == 1


def test_invalid_seed_or_historical_data_cannot_create_calls(tmp_path):
    seed(tmp_path)
    m = load(tmp_path)
    for t in range(10, 90):
        m.observe(book(t))
    assert "hybrid" not in report(m)["models"]
    (tmp_path / "lighter_hybrid_seed.json").write_text("{}")
    other = load(tmp_path)
    assert other.status()["hybrid_error"]
    other.observe(book(1234))
    assert "adaptive" in report(other)["models"]
