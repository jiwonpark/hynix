import json

import pytest

from research.stream_rl.paper import (
    BAR, BOOK, TRADE, SYMBOL, SIZE, START, Experiment, Step, Wallet,
    learn, prior, targets, vwap,
)


def depth(n, bid=100, ask=100.02, heavy=True):
    return {"stream": BOOK, "data": {
        "lastUpdateId": n,
        "bids": [[bid - i / 100, 2 if heavy else 1] for i in range(10)],
        "asks": [[ask + i / 100, 1 if heavy else 2] for i in range(10)]}}


def trade(n, ms, qty=1, seller=False):
    return {"stream": TRADE, "data": {
        "s": SYMBOL, "e": "trade", "t": n, "T": ms, "p": 100, "q": qty, "m": seller}}


def candle(sec, closed=True, price=100):
    return {"stream": BAR, "data": {
        "s": SYMBOL, "e": "kline", "k": {
            "s": SYMBOL, "i": "1s", "t": sec * 1000, "T": sec * 1000 + 999,
            "x": closed, "o": price, "c": price, "h": price, "l": price}}}


def warm():
    exp = Experiment(0)
    for sec in range(6):
        exp.ingest(candle(sec), sec * 1000 + 1010)
    exp.ingest(depth(1), 6020)
    return exp


def test_print_and_book_independently_change_signal_before_next_close():
    exp = warm()
    assert exp.waiting(6020) and not exp.reading
    exp.ingest(trade(1, 6021), 6021)
    assert exp.reading["entry"] and exp.reading["source"] == "trade"
    exp.ingest(depth(2, heavy=False), 6040)
    assert not exp.reading["entry"]
    exp.ingest(depth(3), 6070)
    assert exp.reading["entry"]
    exp.ingest(trade(2, 6071, 2, True), 6071)
    assert exp.reading["flow"] == -1 and not exp.reading["entry"]
    assert exp.data["candles"] == 6 and list(exp.signals) == [[6000, 1, 1, 0]]


def test_delayed_fill_learns_only_after_later_book_and_marks_to_mid():
    exp = warm()
    exp.ingest(trade(1, 6030), 6030)
    exp.ingest(depth(2), 6129)
    assert not exp.online.count
    exp.ingest(depth(3, 102, 102.02), 6130)
    assert exp.online.fills[0]["price"] == pytest.approx(102.02)
    assert exp.data["updates"] == 0
    exp.ingest(depth(4, 102, 102.02), 6300)
    exp.ingest(depth(5, 103, 103.02), 6400)
    assert exp.data["updates"] == 1
    assert exp.data["last_update"]["rewards"][3] == pytest.approx(10000 / 102.01)
    assert exp.data["q"]["221"] != prior("221")
    assert exp.online.count == exp.frozen.count == 1
    assert exp.online.cash == pytest.approx(START - 102.02 * SIZE * 1.001)
    assert exp.snapshot(6400)["online"]["equity"] == pytest.approx(exp.online.cash + SIZE * 103.01)


def test_entry_stream_and_learning_independent_of_capacity_and_inventory():
    a, b = warm(), warm()
    b.online.cash = b.frozen.cash = 0
    for e in a, b:
        e.ingest(trade(1, 6030), 6030)
        for i in range(2, 12):
            e.ingest(depth(i), 5940 + i * 100)
        e.ingest(candle(6), 7050)
    assert a.online.count == 1 and b.online.blocked > 0 and b.online.count == 0
    assert a.signals == b.signals and a.data["q"] == b.data["q"]
    assert a.signals[-1][3] == 1 and a.data["signals"] == 12


def test_invalid_inputs_stale_gaps_reconnect_and_checkpoint():
    exp = warm()
    exp.ingest(trade(1, 6030), 6030)
    exp.ingest(trade(1, 6030), 6031)
    exp.ingest(depth(1), 6040)
    exp.ingest(candle(6, False), 6050)
    assert exp.data["events"] == 1
    for event in [trade(3, 6060), trade(2, 3000), depth(2, ask=99),
                  depth(2, ask=float("nan")), candle(30)]:
        with pytest.raises(ValueError):
            exp.ingest(event, 6060)
    exp.ingest(depth(2), 7200)
    assert not exp.online.count and exp.data["updates"] == 0
    exp.ingest(depth(3), 7300)
    assert exp.online.count == 1
    exp.ingest(depth(4), 7500)
    exp.ingest(depth(5), 7600)
    assert exp.data["updates"] == 1
    saved = json.loads(json.dumps(exp.checkpoint()))
    restored = Experiment(8000, saved)
    assert restored.data["q"] == exp.data["q"]
    assert restored.online.fills == exp.online.fills
    assert restored.previous is restored.pending is None
    for e in exp, restored:
        snap = e.snapshot(22000)
        assert snap["waiting"] and not snap["reading"] and snap["online"]["equity"] is None
        assert "q" not in snap and "state" not in snap


def test_depth_cost_and_round_trip():
    assert vwap([(100, SIZE / 2), (102, 1)]) == pytest.approx(101)
    assert vwap([(100, 0.001)]) is None
    wallet = Wallet()
    step = Step("222", 1000, "depth", (), (), buy=101, sell=104, ms=1120)
    wallet.execute(step, (1, 1))
    wallet.execute(step, (1, 1))
    wallet.execute(step, (0, 0))
    assert wallet.count == 2 and wallet.closed == 1
    assert wallet.fees == pytest.approx(SIZE * 0.205)
    assert wallet.realized == pytest.approx(SIZE * (3 - 0.205))
    assert wallet.cash == pytest.approx(START + wallet.realized)


def test_q_backup_uses_future_inventory_and_can_change_action():
    old = Step("222", 0, "depth", (), (), 100, 100.01, 99.99, 100)
    new = Step("000", 1000, "trade", (), (), 99, 99.01, 98.99, 1100)
    q = {}
    assert targets(prior(old.key)) == (1, 1)
    learn(q, old, new)
    # Holding leads to the better of sell (-10) and hold (-13) in state 000.
    assert q["222"][3] == pytest.approx(13 * .96 + .04 * (-100 - .99 * 10))
    assert targets(q["222"]) == (0, 1)
    assert targets(prior(old.key)) == (1, 1)


def test_forecast_scores_saved_prediction_only_at_maturity():
    from research.stream_rl.comparison import Horizon, WIDTH

    m = Horizon(5)
    x = (1.,) + (0.,) * (WIDTH - 1)
    m.pending.append((100, 100., x, None))
    m.mature(5099, 150.)
    assert not m.data['trained']
    m.mature(5100, 100.1)
    assert m.data['trained'] == 1 and m.data['tests'] == 0
    first = m.predict(x)
    assert first > 0
    m.pending.append((5100, 100., x, first))
    m.pending.append((6100, 100., x, first))
    m.data['weights'][0] = -50
    m.mature(10100, 100.2)
    assert m.data['hits'] == m.data['tests'] == 1
    assert m.data['last']['estimate'] == first
    assert m.report(0)['mae'] == pytest.approx(20 - first)
    assert m.report(0)['zero_mae'] == pytest.approx(20)
    m.mature(11100, 100.)
    assert m.data['trained'] == 3 and m.data['tests'] == 1
    m.pending.append((12000, 100., x, 4.))
    m.mature(17501, 120.)
    assert m.data['dropped'] == 1 and m.data['trained'] == 3


def test_forecast_excludes_flats_from_direction_and_breaks_on_gap():
    from research.stream_rl.comparison import Horizon, WIDTH

    m = Horizon(1)
    m.pending.append((1000, 100., (0.,) * WIDTH, 3.))
    m.mature(2000, 100.)
    assert m.data["tests"] == 1 and m.data["directions"] == 0
    assert m.report(None)["zero_mae"] == 0 and m.report(None)["mae"] == 3
    m.pending.append((2200, 100., (0.,) * WIDTH, 5.))
    m.drop()
    m.mature(3200, 120.)
    assert m.data["trained"] == 1 and m.data["dropped"] == 1


def feed_seconds(experiments, seconds):
    for sec in range(seconds):
        stamp = (sec + 1) * 1000
        price = 100 + (sec % 23) / 50
        stream = [(candle(sec, price=price), stamp+10),
                  (trade(sec+1, stamp+15, 1, sec % 11 < 4), stamp+15)]
        for j in range(5):
            stream.append((depth(5*sec+j+1, price, price+.02, sec % 7 < 3), stamp+30+200*j))
        for event, ms in stream:
            for exp in experiments:
                exp.ingest(event, ms)


def test_same_feed_preserves_incumbent_and_compares_after_warmup():
    from research.stream_rl.comparison import Comparison, HORIZONS

    old = Experiment(0)
    c = Comparison()
    paired = Experiment(0, comparison=c)
    feed_seconds([old, paired], 132)
    before = old.snapshot(132900)
    after = paired.snapshot(132900)
    group = after.pop('comparison')
    assert before == after
    assert group['ready_ms'] - group['started'] >= 60000
    assert [r['seconds'] for r in group['forecasts']] == list(HORIZONS)
    for r in group['forecasts']:
        assert r['trained'] and r['tests']
        assert r['last']['settled'] - r['last']['issued'] == r['seconds'] * 1000
    assert group['execution_updates'] > 0 and group['states'] > 0
    assert group['wallets']['hold']['count'] == 1
    for w in group['wallets'].values():
        for f in w['fills']:
            assert f['decision_ms'] >= group['ready_ms']
            assert f['ms'] - f['decision_ms'] >= 100
        assert w['equity'] == pytest.approx(w['cash'] + after['mid']*w['qty'])
        assert w['equity'] == pytest.approx(START + w['realized'] + w['open'])
    assert 'offsets' not in group and 'weights' not in group['forecasts'][0]
    saved = json.loads(json.dumps(paired.checkpoint()))
    restored = Experiment(134000, saved, comparison=Comparison(saved['comparison']))
    assert restored.online.fills == paired.online.fills
    assert restored.comparison.wallets['hold'].count == 1
    assert restored.comparison.stats == c.stats
    assert restored.comparison.execution.data == c.execution.data
    assert restored.comparison.models[-1].data['weights'] == c.models[-1].data['weights']
    assert not restored.comparison.models[-1].pending
    assert restored.comparison.models[-1].data['dropped'] == len(c.models[-1].pending)
    assert restored.snapshot(134000)['comparison']['wallets']['hold']['equity'] is None


def test_execution_cannot_leak_into_predictions_or_filter_signal_stream():
    from research.stream_rl.comparison import Comparison

    a, b = Comparison(), Comparison()
    for c in (a, b):
        for m in c.models:
            m.data['trained'] = 1
            m.data['weights'][0] = 100
    b.wallets['split'].cash = 0
    b.wallets['original'].cash = 0
    feed_seconds([Experiment(0, comparison=c) for c in (a, b)], 10)
    assert a.wallets['split'].count and not b.wallets['split'].count
    assert b.wallets['split'].blocked > 0
    assert a.signals == b.signals and a.stats == b.stats
    assert sum(row[3] for row in a.signals) > 0
    assert a.execution.data == b.execution.data
    assert [m.data for m in a.models] == [m.data for m in b.models]
    assert a.predictions == b.predictions
    assert a.execution.data['offsets']
    a.suspend()
    assert a.pending is a.execution.previous is None and all(not m.pending for m in a.models)


def test_old_checkpoint_migrates_without_reset_and_fills_use_later_prices():
    from research.stream_rl.comparison import Comparison

    old = warm()
    old.ingest(trade(1, 6030), 6030)
    old.ingest(depth(2), 6130)
    saved = json.loads(json.dumps(old.checkpoint()))
    comparison = Comparison(saved.get('comparison'))
    exp = Experiment(9000, saved, comparison=comparison)
    assert exp.online.count == 1 and exp.data['started'] == 0
    assert not comparison.fill_count and comparison.stats['started'] is None
    step = Step('222', 11000, 'trade', (1, 1), (1, 1), 110, 110.02, 109.98, 11200)
    comparison.stats['ready_ms'] = 10000
    comparison.pending = (11000, '222222', 25., (1, 1))
    comparison.settle(step)
    assert comparison.fill_count == 4
    assert all(w.fills[0]['price'] == 110.02 for w in comparison.wallets.values())
    assert all(w.fills[0]['ms'] == 11200 for w in comparison.wallets.values())
    assert exp.online.count == 1


@pytest.fixture(scope="module")
def native(tmp_path_factory):
    import subprocess
    from pathlib import Path
    from research.stream_rl.sequence import library

    source = Path(__file__).resolve().parents[1] / "research/stream_rl/sequence.cpp"
    import shutil
    import sys
    stage = tmp_path_factory.mktemp("neural")
    binary = stage / "native_sequence.so"
    subprocess.run(["c++", "-O3", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                    "-shared", "-fPIC", str(source), "-o", str(binary)], check=True)
    for name in ("sequence", "paper", "comparison"):
        shutil.copy(source.with_name(name+".py"), stage)
    subprocess.run([sys.executable, "-B", "-c", "import sequence; sequence.SequenceTrial(sequence.library())"],
                   cwd=stage, check=True)
    return library(binary)


@pytest.mark.parametrize("name", ["gru", "tcn"])
def test_backprop_all_layers_and_real_training(native, name):
    import ctypes
    import random
    from research.stream_rl.sequence import Network, Output, Window

    net = Network(native, name)
    rand = random.Random(17)
    x = Window(*(rand.uniform(-1, 1) for _ in range(len(Window()))))
    grad = (ctypes.c_double * net.size)()
    native.forward(net.kind, net.weights, x, Output(), 0, grad)
    # Numerical derivative of the largest gradient in every gate/conv and head.
    layers = [448]*3 if name == "gru" else [760]+[136]*4
    before = list(net.weights)
    offset = 0
    for size in layers + [45]:
        i = max(range(offset, offset+size), key=lambda j: abs(grad[j]))
        assert abs(grad[i]) > 1e-8
        net.weights[i] += 1e-5
        pos = net.predict(x)[0]
        net.weights[i] -= 2e-5
        neg = net.predict(x)[0]
        net.weights[i] = before[i]
        assert grad[i] == pytest.approx((pos - neg) / 2e-5, rel=1e-5, abs=1e-9)
        offset += size
    assert offset == net.size
    error = abs(net.predict(x)[0] - .5)
    for _ in range(100):
        net.train(x, 0, .5)
    assert abs(net.predict(x)[0] - .5) < error * .6
    assert list(net.weights[:-45]) != before[:-45]
    assert list(net.weights[-36:]) == before[-36:]
    assert Network(native, name, net.checkpoint()).predict(x) == net.predict(x)


def test_neural_input_keeps_level_ten_and_each_print_in_order(native):
    from research.stream_rl.sequence import Events, Network, NETWORKS, FEATURES, STEPS
    book = depth(1)["data"]
    def window(reverse=False, qty=1, price=100):
        events = Events()
        for i in range(STEPS-2):
            book["asks"][-1][1] = qty
            assert events.append(i, 100.01, book["bids"], book["asks"], None) is None
        for signed in ((-1, 1) if reverse else (1, -1)):
            x = events.append(40, 100.01, book["bids"], book["asks"], [39, price, signed])
        return x

    x = window()
    assert x[-2] == -1 and x[-FEATURES-2] == 1
    assert x[39] != window(qty=2)[39]
    for k in NETWORKS:
        model = Network(native, k)
        for other in (window(True), window(qty=2), window(price=100.02)):
            assert model.predict(x) != model.predict(other)


def test_matched_forecasts_use_locked_calls_and_exclude_overlap_gaps_and_late_labels():
    from research.stream_rl.sequence import MatchedHorizon, PREDICTORS
    h = MatchedHorizon(5)
    calls = dict(zip(PREDICTORS, (1., -2., 0.)))
    h.pending.extend((t, 100., None, calls) for t in (0, 1000, 5100, 7000, 15000))
    h.mature(5000, 100.01, 1, {})
    h.mature(6000, 90., 1, {})  # overlapping, train only
    h.mature(10100, 100., 1, {})  # flat
    h.mature(12501, 101., 1, {})  # late
    h.drop()
    r = h.report(1, None)
    assert r['tests'] == 2 and r['trained'] == 3 and r['dropped'] == 2
    assert r['zero_mae'] == pytest.approx(.5)
    assert r['scores']['split']['mae'] == pytest.approx(.5)
    assert r['scores']['gru']['mae'] == pytest.approx(2.5)
    assert r['scores']['tcn']['directions'] == r['scores']['gru']['hits'] == 0
    assert r['scores']['split']['hits'] == r['scores']['gru']['directions'] == 1
    assert r['scores']['tcn']['previous_skill'] is None


def test_sequence_parallel_windows_checkpoint_and_legacy_parity(native):
    from research.stream_rl.comparison import Comparison
    from research.stream_rl.sequence import SequenceTrial, NETWORKS
    control = Experiment(0, comparison=Comparison())
    trial = SequenceTrial(native)
    new = Experiment(0, comparison=Comparison(trial=trial))
    feed_seconds([control, new], 178)
    snap = new.snapshot(178900)
    s = snap['comparison'].pop('sequence')
    assert snap == control.snapshot(178900)
    assert s['ready_ms'] - s['started'] >= 60000
    assert s['books'] == 5 * s['prints'] == 5 * (178 - 5)
    assert s['books'] + s['prints'] == snap['comparison']['events'] - (178 - 5)
    assert s['wallets']['hold']['count'] == 1
    assert all(s['execution_updates'][k] == s['samples'] - 1 > 0 for k in NETWORKS)
    assert 'weights' not in s and 'execution' not in s
    for row in s['forecasts']:
        assert 0 < row['tests'] < row['trained']
        assert row['last']['issued'] >= s['ready_ms']
        assert row['last']['settled'] - row['last']['issued'] == row['seconds'] * 1000
        assert all(r['mae'] is not None for r in row['scores'].values())
    assert s['forecasts'][0]['scores']['gru']['previous_skill'] is not None
    for w in s['wallets'].values():
        assert all(f['ms']-f['decision_ms'] >= 100 and f['decision_ms'] >= s['ready_ms'] for f in w['fills'])
        assert w['equity'] == pytest.approx(START + w['realized'] + w['open'])
    old = json.loads(json.dumps(control.checkpoint()))
    cold = Comparison(old["comparison"], trial=SequenceTrial(native, old["comparison"].get("sequence")))
    assert not cold.trial.fill_count and cold.execution.data == control.comparison.execution.data
    saved = json.loads(json.dumps(new.checkpoint(), allow_nan=False))
    restore = SequenceTrial(native, saved['comparison']['sequence'])
    assert restore.stats == trial.stats and restore.fill_count == trial.fill_count
    assert all(restore.nets[k].checkpoint() == trial.nets[k].checkpoint() for k in NETWORKS)
    assert all(restore.execution[k].data == trial.execution[k].data for k in NETWORKS)
    assert not restore.predictions and not restore.events.rows
    assert all(not h.pending and h.data['dropped'] for h in restore.horizons)
    new.reset()
    assert not trial.readings and not trial.pending
    assert all(not e.previous for e in trial.execution.values())
    assert not trial.report(179000, None)['wallets']['hold']['equity']


def test_neural_candle_signals_and_learning_ignore_paper_inventory(native):
    from research.stream_rl.comparison import Comparison
    from research.stream_rl.sequence import SequenceTrial, NETWORKS
    a, b = SequenceTrial(native), SequenceTrial(native)
    for trial in (a, b):
        for k in NETWORKS:
            trial.nets[k].weights[-1] = 5.
            if trial is b:
                trial.wallets[k].cash = 0
    feed_seconds([Experiment(0, comparison=Comparison(trial=t)) for t in (a, b)], 85)
    for k in NETWORKS:
        assert a.wallets[k].count and b.wallets[k].blocked and not b.wallets[k].count
        assert a.signals[k] == b.signals[k]
        assert sum(row[3] for row in a.signals[k]) > 0
        assert a.execution[k].data == b.execution[k].data
        assert a.nets[k].checkpoint() == b.nets[k].checkpoint()


def test_checkpoint_stall_does_not_block_ingestion_or_mutate_pending_snapshot(tmp_path, monkeypatch):
    import threading
    from research.stream_rl import feed

    path = tmp_path / "state.json"
    entered, release = threading.Event(), threading.Event()
    original = feed.write_atomic

    def slow_write(filename, text, durable):
        assert durable
        entered.set()
        assert release.wait(5)
        original(filename, text, durable)

    monkeypatch.setattr(feed, "write_atomic", slow_write)
    exp = warm()
    exp.ingest(trade(1, 6030), 6030)
    writer = feed.Checkpoints(path)
    try:
        writer.update(exp, 15000)
        assert entered.wait(5)
        first = writer.pending
        exp.ingest(depth(2), 6130)
        assert exp.online.count == 1
        writer.update(exp, 15100)
        assert writer.pending is first and not path.exists()
        release.set()
        first.result(timeout=5)
        assert json.loads(path.read_text())["online"]["count"] == 0
        writer.update(exp, 15101)
        assert writer.pending is not first
        exp.ingest(depth(3), 6400)
    finally:
        release.set()
        writer.close(exp)
    saved = json.loads(path.read_text())
    assert saved["online"]["count"] == 1 and saved["book_id"] == 3
    assert not path.with_suffix(".tmp").exists()


def test_background_checkpoint_errors_are_visible_and_shutdown_flushes(tmp_path, monkeypatch):
    from research.stream_rl import feed
    path = tmp_path / "state.json"
    exp = Experiment(0)
    writer = feed.Checkpoints(path)
    def failed(*args):
        raise OSError("simulated disk error")
    with monkeypatch.context() as m:
        m.setattr(feed, "write_atomic", failed)
        writer.update(exp, 15000)
        assert isinstance(writer.pending.exception(timeout=5), OSError)
    with pytest.raises(OSError, match="disk error"):
        writer.close(exp)
    assert json.loads(path.read_text())["started"] == 0


def test_large_move_requires_both_fees_and_executable_prices():
    from research.stream_rl.large_moves import result, UP, DOWN, NEITHER

    # A 20bp rise relative to the ask still falls short after both fees.
    assert result(100., 99.99, 100.21, 100.20)[0] == NEITHER
    assert result(100.05, 99.99, 100.24, 100.21)[0] == NEITHER
    event, net = result(100., 99.99, 100.32, 100.30)
    assert event == UP and net == pytest.approx(1e4*(100.30*.999/(100.*1.001) - 1))
    assert result(100., 99.99, 99.70, 99.69)[0] == DOWN
    assert result(100., 99.99, 99.80, 99.79)[0] == NEITHER


@pytest.mark.parametrize("kind", ["gru", "tcn"])
def test_large_classifier_trains_encoder_and_both_durations(native, kind):
    from research.stream_rl.large_moves import Classifier, UP, DOWN, NEITHER
    from research.stream_rl.sequence import Window
    import random
    rng = random.Random(394)
    x = Window(*(rng.uniform(-1, 1) for _ in range(len(Window()))))
    net = Classifier(native, kind)
    initial = list(net.weights)
    p = net.predict(x)
    for i in range(100):
        net.train(x, 0, UP)
    assert list(net.weights[:-45]) != initial[:-45]
    assert list(net.weights[-27:]) == initial[-27:]
    assert net.predict(x)[0][UP] > p[0][UP]
    for i in range(100):
        net.train(x, 1, DOWN)
    assert net.predict(x)[1][DOWN] > p[1][DOWN]
    before = net.predict(x)[1][NEITHER]
    net.train(x, 1, NEITHER)
    assert net.predict(x)[1][NEITHER] > before
    assert all(sum(v) == pytest.approx(1.) and min(v) >= 0. for v in net.predict(x))
    assert Classifier(native, kind, net.checkpoint()).predict(x) == net.predict(x)


def test_large_scoring_uses_frozen_calls_and_independent_check_windows():
    from research.stream_rl.large_moves import Market, NETWORKS, UP, NEITHER, BLOCK, PROBES
    m = Market(0)
    x = (1., 0., 0., 0., 0., 0., 0.)
    calls = m.predict({k: [(.9,.05,.05) if k == 'gru' else (.01,.01,.98)] for k in NETWORKS}, x)
    values = {k: -10. for k in calls}
    values['gru'] = 2.
    def sample(t):
        return (t, 100., 99.99, None, x, calls, values)
    def grade(t, bid):
        m.mature(Step("abc", t, "trade", (), (), bid+.01, bid+.02, bid, t+120), {})
    m.pending.extend([sample(1000),sample(2000),sample(4000)])
    grade(60999, 110.)
    assert not sum(m.data['trained'])
    grade(61000, 101.)
    assert m.data['last']['calls']['gru'][UP] == .9
    assert m.data['scores']['gru']['brier'] == pytest.approx(.015)
    assert m.data['scores']['gru']['wins'] == 1
    assert m.weights['gru'] > m.weights['tcn']
    weights = m.weights.copy()
    grade(62000, 100.)
    assert m.data['trained'][NEITHER] == 1 and m.data['checks'][NEITHER] == 0
    assert m.weights == weights
    grade(65001, 101.)
    assert m.data['dropped'] == 1
    for i in range(1, BLOCK):
        start = 1000+i*62000
        m.pending.append(sample(start))
        grade(start+60000, 101.)
    assert m.data['completed'][0]['name'] == PROBES[0][0]
    assert m.data['probe']['name'] == PROBES[1][0] and not m.data['probe']['tests']
    fresh = list(m.data['probe']['rows'][0])
    m.pending.append(sample(start+1000))
    grade(start+61000, 101.)
    assert m.data['probe']['rows'][0] == fresh
    assert sum(m.data['checks']) == BLOCK and m.data['trained'][UP] == BLOCK + 1


def test_parallel_large_run_preserves_existing_policies_and_restarts(native):
    from research.stream_rl.comparison import Comparison
    from research.stream_rl.sequence import SequenceTrial
    from research.stream_rl.large_moves import LargeMoves, KEYS
    ctrl = Experiment(0, comparison=Comparison(trial=SequenceTrial(native)))
    large = LargeMoves(native)
    exp = Experiment(0, comparison=Comparison(trial=SequenceTrial(native, large=large)))
    feed_seconds([ctrl, exp], 320)
    snap = exp.snapshot(320900)
    result = snap['comparison']['sequence'].pop('large')
    assert snap == ctrl.snapshot(320900)
    assert result['samples'] == snap['comparison']['sequence']['samples']
    assert result['wallets']['hold']['count'] == 1
    assert set(result['entry_signals']) == set(KEYS)
    assert 'weights' not in result and 'rows' not in result['forecasts'][0]['probe']
    for row in result['forecasts']:
        assert 0 < row['tests'] < sum(row['trained'])
        assert row['last']['settled']-row['last']['issued'] >= row['seconds']*1000+100
        assert sum(row['weights'].values()) == pytest.approx(1)
        assert all(r['brier'] is not None for r in row['scores'].values())
    for wallet in result['wallets'].values():
        assert wallet['cash']+wallet['qty']*snap['mid'] == pytest.approx(wallet['equity'])
    saved = json.loads(json.dumps(exp.checkpoint(), allow_nan=False))
    restored = LargeMoves(native, saved['comparison']['sequence']['large'])
    assert restored.stats == large.stats and restored.fill_count == large.fill_count
    assert restored.nets['gru'].checkpoint() == large.nets['gru'].checkpoint()
    assert restored.markets[0].data['checks'] == large.markets[0].data['checks']
    assert all(h.data['dropped'] and not h.pending for h in restored.markets)
    exp.reset()
    assert large.reading is None and large.pending is None and not large.markets[1].pending
    assert large.report(330000, None)['forecasts'][0]['scores']['gru']['p'] is None


def test_large_signals_ignore_capacity_and_exit_on_delayed_horizon(native):
    from research.stream_rl.large_moves import LargeMoves, UP
    from research.stream_rl.sequence import Window, POLICIES
    a, b = LargeMoves(native), LargeMoves(native)
    b.wallets['gru_60'].cash = 0
    for run in (a, b):
        run.markets[0].data['trained'][UP] = 10
        run.markets[0].data['totals'][UP] = 500.
        run.markets[0].refresh()
        run.nets['gru'].weights[-37] = 10.
    def tick(run, now, price, source):
        reading = dict(ms=now, source=source, depth=.1, flow=0., move=0., entry=False, exit=False)
        run.observe(reading, price, Window() if source=='depth' else None, {k:reading for k in POLICIES}, True)
        run.settle(Step('010',now,source,(),(),price,price+.01,price-.01,now+120))
    for run in a,b:
        tick(run,1000,100.,'depth')
        tick(run,1500,100.,'candle')
        tick(run,60999,100.,'candle')
    assert a.wallets['gru_60'].count == 1 and not b.wallets['gru_60'].count
    assert b.wallets['gru_60'].blocked == 3
    assert a.signals == b.signals and a.signals['gru_60'][0][3] == 1
    assert a.stats['signals']['gru_60'] == 3
    saved = json.loads(json.dumps(a.checkpoint()))
    resumed = LargeMoves(native, saved)
    for run in a,b,resumed:
        tick(run,61000,101.,'depth')
    assert a.nets['gru'].checkpoint() == b.nets['gru'].checkpoint()
    assert a.wallets['gru_60'].closed == resumed.wallets['gru_60'].closed == 1
    assert a.wallets['gru_60'].fills[0]['ms'] == 61120
    assert a.wallets['gru_60'].realized == pytest.approx(SIZE*(100.99*.999-100.01*1.001))
    assert a.stats['signals'] == b.stats['signals']


def test_historical_receipt_order_features_future_quotes_and_gaps():
    from research.stream_rl.history import decisions, labels, SECOND
    from research.stream_rl.sequence import Events
    from research.stream_rl.large_moves import UP

    def book(t, p):
        fields = [f"{p+i*.01:.2f},1,{p-.01-i*.01:.2f},2" for i in range(10)]
        return (t, False, False, ("binance,ETHUSDT,0,0," + ",".join(fields)).encode())

    def sample(t):
        events = [book(t-350000+i*10000, 100) for i in range(34)]
        events.append((t, True, False, f"binance,ETHUSDT,{t-2000},{t},1,sell,99.99,2".encode()))
        return events

    t, u = 60*SECOND, 120*SECOND
    raw = sample(t) + [book(t+99999, 400), book(t+100000, 101)] + sample(u) + [book(u+200000, 102)]
    points = list(decisions(raw, 0))
    assert len(points) == 2
    assert points[0][3:] == pytest.approx((t+100000, 101, 100.99))
    live = Events()
    for now, trade_flag, _, _ in sample(t):
        x = live.append(now//1000, (100+99.99)/2, [(99.99-i*.01, 2) for i in range(10)],
                        [(100+i*.01, 1) for i in range(10)],
                        (t//1000-2, 99.99, -2) if trade_flag else None)
    assert list(points[0][2]) == pytest.approx(list(x), abs=1e-10)
    assert list(labels(points))[0][4] == UP
    assert not list(labels(list(decisions(raw[:37]+[(t+SECOND, True, True, None)]+raw[37:], 0))))
    assert not list(decisions(sample(t) + [book(t+SECOND+1, 100)], 0))


def test_frozen_holdout_and_split(native, tmp_path):
    np = pytest.importorskip("numpy")
    from research.stream_rl.history import DATES, TRAIN, VALID, TEST, STRIDE
    from research.stream_rl.large_moves import Classifier, Market, pretrained_bundle
    from research.stream_rl.pretrain import auc, evaluate, records
    from research.stream_rl.sequence import Window

    assert TRAIN + VALID + TEST == DATES == tuple(sorted(set(DATES)))
    day = TEST[0]
    np.savez(tmp_path / (day + ".npz"), stamps=[10, 20, 30],
             features=np.zeros((3, len(Window())), dtype=np.float32),
             samples=[[10, 21, 0, 2, -20], [20, 31, 0, 0, 5], [30, 41, 0, 0, 10],
                      [10, 51, 1, 1, -70]],
             metadata=json.dumps(dict(date=day, stride_s=STRIDE)))
    bundle = pretrained_bundle()
    models = {k: Classifier(native, k, w) for k, w in bundle["weights"].items()}
    forecasts, _ = evaluate(records(tmp_path, [day], True, {}), models, [Market(0), Market(1)])
    assert forecasts['60']['checks'] == [1, 0, 1] and forecasts['180']['tests'] == 1
    assert {k: m.checkpoint() for k, m in models.items()} == bundle["weights"]
    assert auc([(.1, True), (.1, False)]) == .5
    assert auc([(.1, False), (.7, True)]) == 1
    assert auc([(.7, True)]) is None
    assert list(TEST) == bundle["test"] and list(TRAIN) == bundle["train"]
    assert all(sum(s['checks']) == s['tests'] > 0 for s in bundle["heldout"].values())
    bundle['weights']['gru'] = bundle['weights']['tcn']
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(bundle))
    with pytest.raises(ValueError):
        pretrained_bundle(path)


def test_historical_pair_preserves_live_models_and_resumes(native):
    from research.stream_rl.large_moves import LargeMoves, NETWORKS, pretrained_bundle, MATCH_ARMS
    from research.stream_rl.sequence import Window, POLICIES
    bundle = pretrained_bundle()
    old = LargeMoves(native)

    def tick(run, now, price, source="depth"):
        r = dict(ms=now, source=source, depth=.1, flow=0., move=0., entry=False, exit=False)
        run.observe(r, price, Window() if source == "depth" else None, {k:r for k in POLICIES}, True)
        run.settle(Step("010", now, source, (), (), price, price+.01, price-.01, now+120))
    tick(old, 1000, 100.)
    saved = json.dumps(old.checkpoint())
    control = LargeMoves(native, json.loads(saved))
    paired = LargeMoves(native, json.loads(saved), bundle=bundle)
    assert paired.stats['ready_ms'] == 1000 and paired.stats['pretraining']['ready_ms'] is None
    assert all(paired.wallets[k].count == 0 for k in MATCH_ARMS)
    assert paired.nets['pregru'].checkpoint() == bundle['weights']['gru']
    paired.nets['pregru'].weights[-37] = 12
    for run in (control, paired):
        tick(run, 2000, 100.)
        tick(run, 2500, 100., "candle")
        tick(run, 62000, 101.)
        tick(run, 182000, 102.)
    assert paired.wallets['pregru_60'].closed == 1
    assert paired.signals['pregru_60'][0][3] == 1
    assert paired.stats['pretraining']['ready_ms'] == 2000
    assert paired.stats['pretraining']['samples'] == 4
    assert all(paired.nets[k].checkpoint() == control.nets[k].checkpoint() for k in NETWORKS)
    assert paired.nets['pretcn'].checkpoint() != bundle['weights']['tcn']
    for k, w in control.wallets.items():
        assert vars(w) == vars(paired.wallets[k])
    public = paired.report(182120, 102.)
    assert "weights" not in json.dumps(public['history'])
    for m, ctrl in zip(public["forecasts"], control.report(182120, 102.)["forecasts"]):
        matched = m.pop("match")
        assert m == ctrl
        assert matched["tests"] == 1 and matched["checks"] == [1,0,0]
        assert matched["updates"] == 1
        for k in NETWORKS:
            assert matched["scores"]["live"+k]["brier"] == m["scores"][k]["brier"]
    saved = json.dumps(paired.checkpoint(), allow_nan=False)
    restored = LargeMoves(native, json.loads(saved), bundle=bundle)
    assert restored.stats == paired.stats and restored.signals == paired.signals
    assert restored.nets['pregru'].checkpoint() == paired.nets['pregru'].checkpoint()
    assert restored.markets[0].data['match'] == paired.markets[0].data['match']
    assert restored.wallets["pregru_60"].closed == 1
    with pytest.raises(ValueError):
        LargeMoves(native, json.loads(saved), bundle=dict(bundle, id="different"))


def test_five_horizon_input_is_causal_and_matches_pretrained_hidden_units(native):
    from research.stream_rl.large_moves import Classifier, pretrained_bundle
    from research.stream_rl.multiscale import Context, Encoders
    from research.stream_rl.sequence import Window, NETWORKS, Network
    ctx = Context()
    ctx.add_book(1, [(100, 3)], [(101, 1)])
    ctx.add_trade(1, 2.)
    ctx.add_trade(1, -1.)
    assert not any(ctx.features(1))
    assert ctx.features(2)[:3] == pytest.approx((.1, .5, 1/3.01))
    assert not any(ctx.features(302))
    ctx.add_book(20, [(102, 1)], [(103, 3)])
    assert ctx.features(21)[5] == 0  # Never infer a return across missing seconds.
    assert ctx.features(21)[7] == pytest.approx(2/60)
    bundle = pretrained_bundle()
    raw = Window(*(i%12/11 for i in range(len(Window()))))
    activations = Encoders(native, bundle).features(raw, ctx.features(21))
    for k in NETWORKS:
        old = Classifier(native, k, bundle["weights"][k])
        hidden = activations[k][:8]
        for i, prediction in enumerate(Network.predict(old, raw)):
            from research.stream_rl.sequence import SCALES
            weights = old.weights[-45+i*9:-45+i*9+8]
            assert prediction/SCALES[i] == pytest.approx(
                sum(w*v for w,v in zip(weights,hidden))+old.weights[-45+i*9+8])


def make_horizons(native, saved=None):
    from research.stream_rl.horizon_trial import load_bundle, HorizonTrial
    from research.stream_rl.large_moves import pretrained_bundle
    base = pretrained_bundle()
    return HorizonTrial(native, base, load_bundle(base), saved)


def test_five_forecasts_per_network_preserve_legacy_and_checkpoint(native):
    from research.stream_rl.horizon_trial import ARMS
    trial = make_horizons(native)
    plain, paired = Experiment(0), Experiment(0, horizons=trial)
    feed_seconds([plain, paired], 941)
    before = paired.snapshot(941900)
    report = before.pop("horizons")
    assert before == plain.snapshot(941900)
    assert report["reading"]["source"] == "candle"
    assert set(report["wallets"]) == set(report["entry_signals"]) == set(ARMS)
    assert len(ARMS) == 10
    assert [r["seconds"] for r in report["forecasts"]] == [60,180,300,600,900]
    assert "weights" not in json.dumps(report)
    for f in report["forecasts"]:
        assert f["tests"] == f["continuous"] > 0
        assert sum(f["updates"]) >= f["tests"]
        assert sum(f["updates"]) + f["pending"] + f["dropped"] == report["issued"]
        assert f["last"]["settled"]-f["last"]["issued"] >= 1000*f["seconds"]+100
        assert not f["interrupted"]
        for k in ("gru","tcn"):
            assert sum(f["scores"][k]["p"]) == pytest.approx(1.)
            assert f["scores"][k]["brier"] is not None
            key = k+'_'+str(f["seconds"])
            assert trial.heads[str(f["seconds"])].data["weights"][k] != trial.bundle[
                "stats"][str(f["seconds"])]["models"][k]["weights"]
            w = report["wallets"][key]
            assert w["cash"]+w["qty"]*before["mid"] == pytest.approx(w["equity"])
    saved = json.loads(json.dumps(paired.checkpoint(),allow_nan=False))["horizons"]
    new = make_horizons(native, saved)
    assert new.stats == trial.stats and new.signals == trial.signals
    for k,head in new.heads.items():
        original = trial.heads[k]
        assert head.data["dropped"] == original.data["dropped"]+len(original.queue)
        assert not head.queue and head.data["weights"] == original.data["weights"]
    with pytest.raises(ValueError):
        make_horizons(native, dict(saved, id="new run"))


def test_five_endpoint_labels_gaps_stale_quotes_and_inventory(native):
    from research.stream_rl.horizon_trial import ARMS
    from research.stream_rl.sequence import Window
    a, b = make_horizons(native), make_horizons(native)
    for w in b.wallets.values():
        w.cash = 0
    for trial in (a,b):
        for head in trial.heads.values():
            for rows in head.data["weights"].values():
                rows[0][0] = 100.
        trial.decide(1000, Window())
        trial.settle(1099, [(100.,1)], [(100.01,1)])
        assert not trial.fill_count
        trial.settle(1100, [(100.,1)], [(100.01,1)])
        trial.decide(2000, Window())
        trial.settle(2100, [(100.,1)], [(100.01,1)])
        trial.decide(3000, Window())
        trial.suspend()
        assert not trial.order and not trial.reading
        assert len(trial.heads["60"].queue) == 1
        trial.settle(61099, [(101.,1)], [(101.01,1)])
        assert not sum(trial.heads["60"].data["updates"])
        trial.settle(61100, [(101.,1)], [(101.01,1)])
        f = trial.heads["60"].report(None)
        assert f["updates"] == [1,0,0] and f["interrupted"] == 1
        assert f["tests"] == 1 and f["continuous"] == 0 and f["last"]["interrupted"]
        assert f["scores"]["gru"]["brier"] < .00001
        trial.settle(182001, [(102.,1)], [(102.01,1)])
        assert trial.heads["180"].data["dropped"] == 1
        assert not sum(trial.heads["180"].data["updates"])
        trial.settle(301200, [(102.,.001)], [(102.01,1)])
        assert trial.heads["300"].data["dropped"] == 1
        assert not sum(trial.heads["300"].data["updates"])
    assert a.signals == b.signals and all(a.stats["signals"][k] == 3 for k in ARMS)
    assert a.wallets["gru_60"].closed == 1 and not b.fill_count
    assert a.wallets["tcn_900"].cost and a.wallets["tcn_900"].count == 1
    assert a.heads["60"].data == b.heads["60"].data


def test_longer_offline_labels_use_executable_endpoints_and_exact_times():
    np = pytest.importorskip("numpy")
    pytest.importorskip("scipy")
    from research.stream_rl.fit_horizons import samples
    seconds = 1_000_000
    def quote(t, price, segment):
        return [t*seconds, segment, t*seconds+120000, price+.01,price]
    quotes = np.array([quote(10,100,0),quote(20,100,0),quote(310,101,1),
                       quote(320,99,1),quote(911,99,1)])
    day = [("training",quotes,{"gru":np.arange(5)})]
    points = samples(day,300,False)
    assert len(points) == 2 and points[0][1]["gru"] == 0
    assert points[0][2] == 0 and points[1][2] == 1 and points[0][4]
    assert len(samples(day,300,True)) == 1
    assert not samples(day,900,False)


def make_staged(native, saved=None):
    from research.stream_rl.horizon_trial import load_bundle, HorizonTrial
    from research.stream_rl.large_moves import pretrained_bundle
    from research.stream_rl.stages import load_stages

    base = pretrained_bundle()
    bundle = load_bundle(base)
    return HorizonTrial(native, base, bundle, saved, load_stages(bundle))


def test_staged_direction_ignores_quiet_windows_and_auc_requires_both_classes():
    from research.stream_rl.stages import predict, update, separate, auc

    x = (1., 0.)
    model = dict(move=[0., 0.], direction=[0., 0.])
    assert predict(model, x) == (.25, .25, .5)
    update(model, x, 2)
    assert model["move"][0] < 0 and model["direction"] == [0., 0.]
    update(model, x, 0)
    assert separate(predict(model, x))[1] > .5
    update(model, x, 1)
    assert separate(predict(model, x))[1] < .5
    assert auc([]) is None and auc([(.9, True)]) is None
    assert auc([(.9, True), (.3, False), (.9, False)]) == .75


def test_two_stage_preserves_run_compares_same_checkpoints_and_restores(native):
    from research.stream_rl.stages import MODELS
    single = make_horizons(native)
    staged = make_staged(native)
    feed_seconds([Experiment(0, horizons=x) for x in (single, staged)], 941)
    actual = staged.report(941900, 100.)
    paired = actual.pop("paired")
    assert actual == single.report(941900, 100.)
    assert len(paired["wallets"]) == 20
    assert paired["issued"] == actual["issued"]
    assert "weights" not in json.dumps(paired, allow_nan=False)
    for f, old in zip(paired["forecasts"], actual["forecasts"]):
        assert f["tests"] == old["tests"] > 0
        assert f["updates"] == old["updates"] and f["checks"] == old["checks"]
        assert set(f["scores"]) == set(MODELS)
        for k in ("gru", "tcn"):
            assert f["scores"][k]["p"] == old["scores"][k]["p"]
            assert f["scores"][k]["value"] == old["scores"][k]["value"]
            assert f["scores"][k]["brier"] == old["scores"][k]["brier"]
            score = f["scores"]["split_"+k]
            assert sum(score["p"]) == pytest.approx(1.)
            assert score["p"][0] == pytest.approx(score["move"]*score["up_given_move"])
            assert score["move_brier"] is not None
            assert (score["direction_brier"] is None) == (not sum(f["checks"][:2]))
    saved = json.loads(json.dumps(staged.checkpoint(), allow_nan=False))
    new = make_staged(native, saved)
    assert new.paired.stats == staged.paired.stats
    for h, head in new.paired.heads.items():
        original = staged.paired.heads[h]
        assert head.data["weights"] == original.data["weights"]
        assert head.data["dropped"] == original.data["dropped"] + len(original.queue)
        assert head.report(None)["scores"] == original.report(None)["scores"]
    saved["paired"]["id"] = "wrong bundle"
    with pytest.raises(ValueError):
        make_staged(native, saved)


def test_two_stage_upgrade_signals_inventory_delayed_labels_and_gaps(native):
    from research.stream_rl.sequence import Window
    incumbent = make_horizons(native)
    incumbent.stats["decisions"] = 9000
    a, b = [make_staged(native, json.loads(json.dumps(incumbent.checkpoint()))) for _ in range(2)]
    for wallet in b.paired.wallets.values():
        wallet.cash = 0
    for trial in (a, b):
        matched = trial.paired
        assert not matched.stats["decisions"]
        assert trial.stats["decisions"] == 9000
        head = matched.heads["60"]
        for model in head.data["weights"].values():
            for row in model.values():
                row[0] = 100.
        trial.decide(1000, Window())
        issued = matched.current["60"][1]["split_gru"]
        trial.settle(1099, [(100., 1)], [(100.01, 1)])
        assert not matched.fill_count
        trial.settle(1100, [(100., 1)], [(100.01, 1)])
        trial.decide(2000, Window())
        trial.settle(2100, [(100., 1)], [(100.01, 1)])
        trial.suspend()
        trial.settle(61100, [(99., 1)], [(99.01, 1)])
        result = head.report(None)
        assert result["checks"] == [0, 1, 0] and not result["continuous"]
        assert result["last"]["calls"]["split_gru"] == issued
        assert result["scores"]["split_gru"]["direction_brier"] > .99
        assert result["scores"]["split_gru"]["direction_auc"] is None
        assert result["scores"]["split_gru"]["direction_correct"] == 0
        trial.settle(182001, [(101., 1)], [(101.01, 1)])
        assert matched.heads["180"].data["dropped"] == 1
        assert not sum(matched.heads["180"].data["updates"])
    assert a.paired.signals == b.paired.signals
    assert a.paired.stats["signals"]["split_gru_60"] == 2
    assert a.paired.wallets["split_gru_60"].closed == 1 and not b.paired.fill_count


def make_tuning(native, saved=None):
    from research.stream_rl.horizon_trial import load_bundle, HorizonTrial
    from research.stream_rl.large_moves import pretrained_bundle
    from research.stream_rl.stages import load_stages

    base = pretrained_bundle()
    bundle = load_bundle(base)
    return HorizonTrial(native, base, bundle, saved, load_stages(bundle), tune=True)


@pytest.mark.parametrize("key", ["gru", "split_gru", "tcn", "split_tcn"])
def test_encoder_loss_gradients_and_bounded_update(native, key):
    import ctypes
    import math
    import random
    from research.stream_rl.encoder_training import RATE, architecture, hidden_gradient, predict_head
    from research.stream_rl.multiscale import inputs
    from research.stream_rl.sequence import Window

    model = make_tuning(native)
    adaptive = model.adaptive
    name = architecture(key)
    net = adaptive.models[key]
    head = model.tuning.heads["900"]
    params = head.params["models"][name]
    weights = head.data["weights"][key]
    rng = random.Random(52)
    window = Window(*(rng.uniform(-.4, .4) for _ in Window()))
    context = [0.] * 21

    def features():
        return inputs(adaptive.encode(key, window, context), params)

    def loss(y):
        return -math.log(predict_head(key, weights, features())[y])

    for outcome in [0, 1, 2]:
        dh = hidden_gradient(key, weights, features(), params, outcome)
        grad = (ctypes.c_double * net.size)()
        size = native.encoder_gradient(net.kind, net.weights, window, dh, len(dh), grad)
        assert size == net.size - 45
        offset = 0
        for n in ([448]*3 if name == 'gru' else [760]+[136]*4):
            i = max(range(offset, offset+n), key=lambda j: abs(grad[j]))
            w = net.weights[i]
            net.weights[i] = w + 1e-5
            hi = loss(outcome)
            net.weights[i] = w - 1e-5
            lo = loss(outcome)
            net.weights[i] = w
            assert abs(grad[i]) > 1e-10
            assert grad[i] == pytest.approx((hi-lo)/2e-5, rel=1e-4, abs=1e-8)
            offset += n
    old = loss(0)
    before = list(net.weights)
    adaptive.train(key, weights, params, window, context, 0)
    assert loss(0) < old
    assert net.weights[-45:] == before[-45:]
    assert 0 < math.dist(net.weights, before) <= RATE+1e-12
    assert math.dist(net.weights, before) == pytest.approx(adaptive.stats[key]["distance"])
    assert list(model.encoders.models[name].weights) == before
    assert all(v["steps"] == int(k == key) for k,v in adaptive.stats.items())


def test_live_encoders_clone_current_heads_then_score_common_forecasts(native):
    from research.stream_rl.stages import MODELS
    from research.stream_rl.sequence import Window
    old = make_staged(native)
    old.heads["60"].data["weights"]["gru"][0][0] += .7
    old.paired.heads["60"].data["weights"]["tcn"]["direction"][0] -= .2
    original = json.dumps(old.checkpoint())
    trial = make_tuning(native, json.loads(original))
    other = make_tuning(native, json.loads(original))
    for w in other.tuning.wallets.values():
        w.cash = 0
    for t in (trial, other):
        t.decide(1000, Window())
        r = t.report(1000, 100.)
        assert len(r["tuning"]["wallets"]) == 40
        for f,p in zip(r["tuning"]["forecasts"],r["paired"]["forecasts"]):
            for k in MODELS:
                assert f["scores"][k]["p"] == p["scores"][k]["p"]
                assert f["scores"][k] == f["scores"]["adaptive_"+k]
        t.settle(1100, [(100.,1)], [(100.01,1)])
        t.suspend()
        t.settle(61099, [(101.,1)], [(101.01,1)])
        assert not any(a["steps"] for a in t.adaptive.stats.values())
        t.settle(61100, [(101.,1)], [(101.01,1)])
        head = t.tuning.heads["60"]
        assert head.data["interrupted"] == 1
        assert head.data["checks"] == [1,0,0]
        for k in MODELS:
            assert head.data["last"]["calls"][k] == r["tuning"]["forecasts"][0]["scores"][k]["p"]
            assert head.data["scores"][k] == head.data["scores"]["adaptive_"+k]
        t.settle(182001, [(102.,1)], [(102.01,1)])
        assert t.tuning.heads["180"].data["dropped"] == 1
        assert all(a["steps"] == 1 for a in t.adaptive.stats.values())
        t.tuning.heads["60"].data["weights"]["split_tcn"]["move"][0] = 100.
        t.tuning.heads["60"].data["weights"]["split_tcn"]["direction"][0] = 100.
        for stamp in (183000, 184000):
            t.decide(stamp, Window())
            t.settle(stamp+100, [(100.,1)], [(100.01,1)])
    assert trial.tuning.signals == other.tuning.signals
    assert trial.tuning.stats["signals"]["adaptive_split_tcn_60"] == 2
    assert trial.tuning.wallets["adaptive_split_tcn_60"].count == 1
    assert not other.tuning.fill_count


def test_encoder_checkpoint_preserves_incumbents_all_horizons_and_predictions(native):
    from research.stream_rl.stages import MODELS
    previous, learning = make_staged(native), make_tuning(native)
    feed_seconds([Experiment(0,horizons=t) for t in (previous, learning)], 941)
    public = learning.report(941900, 100.)
    run = public.pop("tuning")
    assert public == previous.report(941900, 100.)
    assert "weights" not in json.dumps(run, allow_nan=False)
    total = sum(sum(f["updates"]) for f in run["forecasts"])
    for f,p in zip(run["forecasts"], public["paired"]["forecasts"]):
        assert f["tests"] > 0 and f["checks"] == p["checks"]
        assert sum(f["updates"])+f["pending"]+f["dropped"] == run["issued"]
        for k in MODELS:
            assert f["scores"][k] == p["scores"][k]
            assert f["scores"]["adaptive_"+k]["p"] != f["scores"][k]["p"]
            assert run["encoders"][k]["steps"] == total
            assert run["encoders"][k]["distance"] > 0
    saved = json.dumps(learning.checkpoint(),allow_nan=False)
    restored = make_tuning(native, json.loads(saved))
    assert restored.adaptive.checkpoint() == learning.adaptive.checkpoint()
    assert restored.tuning.stats == learning.tuning.stats
    for h,head in learning.tuning.heads.items():
        new = restored.tuning.heads[h]
        assert new.data["weights"] == head.data["weights"]
        assert new.data["dropped"] == head.data["dropped"] + len(head.queue)
    with pytest.raises(ValueError):
        make_staged(native, json.loads(saved))


def test_feed_late_event_breaks_sequence_without_reconnecting(tmp_path, monkeypatch):
    from research.stream_rl import feed
    exp = warm()
    exp.ingest(trade(1, 6030), 6030)
    assert exp.pending
    writer = feed.Checkpoints(tmp_path / "state.json")
    worker = feed.Worker(exp, writer, tmp_path / "public.json")

    def send(ms, message):
        monkeypatch.setattr(feed, "now_ms", lambda: ms + 40)
        worker.process([feed.Packet(ms, message)])

    try:
        send(6130, trade(2, 4000))
        assert not exp.pending and not exp.reading and not exp.online.count
        assert exp.data["trade_id"] == 1 and not exp.flow and not exp.tape
        assert worker.health["last_reset"]["age_ms"] == 2130
        send(6200, depth(2))
        send(6210, trade(3, 6200))
        assert exp.waiting(6210) and not exp.online.count
        for sec in range(6, 12):
            send(sec * 1000 + 1000, depth(sec))
            send(sec * 1000 + 1010, candle(sec))
        assert exp.reading["ms"] == 12010 and not exp.waiting(12010)
        assert worker.health["resets"] == {"late trade": 1}
        assert worker.health["reconnects"] == 0 and worker.health["queue_ms"] == 40
        send(12020, trade(5, 12020))
        assert worker.health["resets"]["missing trade"] == 1
        send(15100, candle(12))
        assert worker.health["resets"]["late candle"] == 1
        assert exp.data["close_ms"] == 11999
        send(15200, trade(7, 16000))
        assert worker.health["resets"]["future trade"] == 1
        worker.process([feed.Packet(16000, error="Reconnecting in 1s")])
        snap = json.loads(worker.public.read_text())
        assert snap["feed"]["reconnects"] == 1 and snap["mid"] is None
        assert snap["waiting"] == "Reconnecting in 1s"
    finally:
        writer.close(exp)


def test_overload_cancels_pending_orders_and_never_retimestamps_depth(tmp_path, monkeypatch):
    import asyncio
    from research.stream_rl import feed
    inbox = asyncio.Queue(maxsize=3)
    exp = warm()
    exp.ingest(trade(1, 6030), 6030)
    writer = feed.Checkpoints(tmp_path / "state.json")
    worker = feed.Worker(exp, writer, tmp_path / "public.json")
    monkeypatch.setattr(feed, "now_ms", lambda: 11300)
    try:
        worker.process([feed.Packet(6200, depth(2)), feed.Packet(6250, depth(3))])
        assert not exp.pending and not exp.online.count and not exp.book_ms
        assert worker.health["resets"] == {"queue delay": 1}
        for i in range(6):
            feed.offer(inbox, feed.Packet(11110 + i, depth(4 + i)))
        worker.process([inbox.get_nowait() for _ in range(inbox.qsize())])
        assert exp.book_ms == 11115 and exp.data["books"] == 2
        assert worker.health["discarded"] == 7
        assert worker.health["resets"]["queue overflow"] == 1
        assert exp.waiting(11300) and not exp.online.count
    finally:
        writer.close(exp)


def test_timely_burst_replays_causally_while_live_display_waits(tmp_path, monkeypatch):
    from research.stream_rl import feed

    direct, buffered = warm(), warm()
    writer = feed.Checkpoints(tmp_path / "state.json")
    worker = feed.Worker(buffered, writer, tmp_path / "public.json")
    packets = [feed.Packet(6030, trade(1, 6020)), feed.Packet(6129, depth(2)),
               feed.Packet(6130, depth(3, 101, 101.02)), feed.Packet(6320, depth(4, 109, 109.02))]
    try:
        monkeypatch.setattr(feed, "now_ms", lambda: 7840)
        worker.process(packets[:2])
        assert not buffered.online.count
        snap = json.loads(worker.public.read_text())
        assert snap["waiting"].startswith("Catching up") and snap["mid"] is None
        assert snap["ms"] == 6129 and snap["online"]["equity"] is None
        worker.process(packets[2:])
        for packet in packets:
            direct.ingest(packet.message, packet.ms)
        assert buffered.checkpoint() == direct.checkpoint()
        assert buffered.online.fills[0]["ms"] == 6130
        assert buffered.online.fills[0]["price"] == pytest.approx(101.02)
        worker.process([feed.Packet(7020, candle(6))])
        snap = json.loads(worker.public.read_text())
        assert not snap["waiting"] and snap["ms"] == 7020
        assert snap["feed"]["buffered"] == 4 and not snap["feed"]["discarded"]
        worker.process([feed.Packet(7090, trade(2, 4000))])
        assert worker.health["resets"] == {"late trade": 1}
    finally:
        writer.close(buffered)


def test_reader_keeps_receiving_while_model_is_busy_and_detects_stall(monkeypatch):
    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    import threading
    from types import SimpleNamespace
    from research.stream_rl import feed
    busy, release = threading.Event(), threading.Event()
    seen = []
    clock = [6000]
    monkeypatch.setattr(feed, "now_ms", lambda: clock[0])

    class Model:
        def process(self, batch):
            busy.set()
            assert release.wait(5)
            seen.extend(p.ms for p in batch)

    class Socket:
        async def receive(self, timeout):
            clock[0] += 100
            if clock[0] == 6200:
                while not busy.is_set():
                    await asyncio.sleep(.001)
            # New books and prints, but no fresh closed second.
            ms = clock[0]
            msg = depth(ms) if ms % 200 else trade(ms, ms)
            if ms == 7000:
                msg = candle(1)
            return SimpleNamespace(type=feed.aiohttp.WSMsgType.TEXT, json=lambda: msg)

    async def simulate():
        inbox = asyncio.Queue(maxsize=feed.QUEUE_LIMIT)
        with ThreadPoolExecutor(1) as pool:
            task = asyncio.create_task(feed.consume(inbox, Model(), pool))
            try:
                with pytest.raises(ConnectionError, match="stalled .*kline"):
                    await asyncio.wait_for(feed.read_socket(Socket(), inbox), 3)
                assert not seen and inbox.qsize() == 39
                release.set()
                while len(seen) < 40:
                    await asyncio.sleep(.001)
                assert seen == list(range(6100, 10001, 100))
            finally:
                release.set()
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
    asyncio.run(asyncio.wait_for(simulate(), 6))


def test_snapshot_reuses_ranks_until_new_outcome_and_rebuilds_after_restore(native, monkeypatch):
    from research.stream_rl import horizon_trial
    original = horizon_trial.auc
    calls = []

    def counted(pairs):
        calls.append(len(pairs))
        return original(pairs)

    monkeypatch.setattr(horizon_trial, "auc", counted)
    trial = make_tuning(native)
    head = trial.tuning.heads["60"]
    for outcome, p in [(0, (.8, .1, .1)), (1, (.1, .3, .6))]:
        head.data["checks"][outcome] += 1
        head.score_stages({k: p for k in head.data["scores"]}, outcome)
        first = head.report(None)
        assert head.report(None) == first
    assert len(calls) == 2 * 2 * len(head.data["scores"])
    assert first["scores"]["adaptive_gru"]["direction_auc"] == 1.
    saved = json.loads(json.dumps(trial.checkpoint()))
    assert make_tuning(native, saved).tuning.heads["60"].report(None) == first
