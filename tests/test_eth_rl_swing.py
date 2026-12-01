import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from research_eth_rl_swing import (  # noqa: E402
    HOLDOUT_START,
    MA_PERIOD,
    Policy,
    bar_return,
    features_for,
    learn_segment,
    run_policy,
    split_indexes,
)


def _bars(count, start=1_700_000_000):
    bars = []
    price = 100.0
    for index in range(count):
        opened = start + index * 4 * 60 * 60
        price *= 1.001
        bars.append({
            "time": opened,
            "close_time": opened + 4 * 60 * 60 - 1,
            "open": price / 1.001,
            "high": price * 1.002,
            "low": price / 1.002,
            "close": price,
        })
    return bars


def test_features_ignore_the_next_close():
    bars = _bars(MA_PERIOD + 5)
    before = features_for(bars)
    bars[-1]["close"] = bars[-1]["close"] * 2
    after = features_for(bars)
    assert before[-2] == after[-2]
    assert before[-1] != after[-1]


def test_flip_cost_is_charged_only_when_the_side_changes():
    bars = _bars(MA_PERIOD + 4)
    rows = features_for(bars)
    indexes = list(range(MA_PERIOD + 1, len(bars)))

    class LongThenShort(Policy):
        def __init__(self):
            self.calls = 0

        def action(self, features, rng, sample):
            self.calls += 1
            side = 1 if self.calls == 1 else -1
            return side, [0.0], 0.0, 0.5

    result = run_policy(bars, rows, indexes, LongThenShort(), random.Random(0), sample=False, starting_side=0)
    assert [step["side"] for step in result["trace"]] == [1, -1, -1]
    assert result["flips"] == 2
    first_gross = bar_return(bars, indexes[0])
    assert abs(result["trace"][0]["net"] - (first_gross - 0.5 / 10_000)) < 1e-12
    assert abs(result["trace"][2]["net"] - (-bar_return(bars, indexes[2]))) < 1e-12


def test_holdout_starts_on_2026_06_01_and_is_excluded_from_training():
    bars = _bars(MA_PERIOD + 8, start=HOLDOUT_START - 4 * 4 * 60 * 60)
    groups = split_indexes(bars)
    assert groups["train"] == []
    assert all(bars[index]["time"] >= HOLDOUT_START for index in groups["holdout"])
    assert all(bars[index]["time"] < HOLDOUT_START for index in groups["validation"])


def test_the_better_long_state_gains_logit_against_the_worse_one():
    rng = random.Random(1)
    policy = Policy(4, 4, rng)
    good = [1.0, 0.0, 0.0, 0.0]
    bad = [0.0, 1.0, 0.0, 0.0]
    rows = [good, good, bad]
    first = policy.forward(good)
    second = policy.forward(bad)
    before = policy.forward(good)[1] - policy.forward(bad)[1]
    learn_segment(policy, [
        {"index": 1, "side": 1, "hidden": first[0], "logit": first[1], "probability": first[2], "net": 0.2},
        {"index": 2, "side": 1, "hidden": second[0], "logit": second[1], "probability": second[2], "net": 0.0},
    ], rows)
    after = policy.forward(good)[1] - policy.forward(bad)[1]
    assert after > before
