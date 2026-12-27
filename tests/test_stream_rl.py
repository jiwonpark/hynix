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
