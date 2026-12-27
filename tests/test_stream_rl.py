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
