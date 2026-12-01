import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from research_eth_rl_mtf import (  # noqa: E402
    FLAT,
    LONG,
    SHORT,
    apply_normalization,
    fit_normalization,
    FEATURE_WIDTH,
    simulate,
    span_features,
    split_indexes,
)
from research_eth_rl_swing import HOLDOUT_START, MA_PERIOD  # noqa: E402


def test_repeated_short_is_one_held_position():
    result = simulate([0.01, -0.02, 0.03], [SHORT, SHORT, SHORT], FLAT)
    assert result["changes"] == 1
    assert result["held"] == 2
    assert result["ending_position"] == SHORT
    assert abs(result["nets"][0] - (SHORT * 0.01 - 0.5 / 10_000)) < 1e-12
    assert abs(result["nets"][1] - (SHORT * -0.02)) < 1e-12
    assert abs(result["nets"][2] - (SHORT * 0.03)) < 1e-12


def test_flat_earns_nothing_and_reentry_pays_again():
    result = simulate([0.01, 0.02, -0.03, 0.04], [SHORT, FLAT, FLAT, SHORT], FLAT)
    assert result["changes"] == 3
    assert result["held"] == 1
    assert result["nets"][1] == -0.5 / 10_000
    assert result["nets"][2] == 0.0
    assert result["flat_bars"] == 2
    assert result["short_bars"] == 2


def test_each_span_has_the_same_width_and_ignores_a_future_bar():
    from research_eth_rl_swing import features_for

    bars = []
    price = 100.0
    for index in range(22):
        price *= 1.001
        bars.append({
            "time": index * 60,
            "close_time": (index + 1) * 60 - 1,
            "open": price / 1.001,
            "high": price * 1.01,
            "low": price * 0.99,
            "close": price,
        })
    decision = bars[20]["close_time"]
    seen = span_features([decision], bars)[0]
    assert len(seen) == FEATURE_WIDTH == 19
    assert seen == features_for(bars)[20]
    bars[21]["close"] *= 5
    assert span_features([decision], bars)[0] == seen
    assert span_features([bars[21]["close_time"]], bars)[0] != seen


def test_normalization_is_frozen_from_the_training_rows():
    rows = [[], [0.0, 0.0], [2.0, 4.0], [100.0, 100.0]]
    mean, spread = fit_normalization(rows, [2, 3])
    assert mean == [1.0, 2.0]
    assert spread == [1.0, 2.0]
    assert apply_normalization(rows, mean, spread)[3] == [99.0, 49.0]


def test_holdout_bars_are_not_training_bars():
    bars = []
    start = HOLDOUT_START - 4 * 5 * 60
    for index in range(MA_PERIOD + 6):
        bars.append({"time": start + index * 5 * 60, "close": 100.0})
    groups = split_indexes(bars)
    assert groups["train"] == []
    assert all(bars[index]["time"] >= HOLDOUT_START for index in groups["holdout"])
    assert all(bars[index]["time"] < HOLDOUT_START for index in groups["validation"])
