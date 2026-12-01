import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from research_eth_rl_mtf import (  # noqa: E402
    FLAT,
    LONG,
    SHORT,
    higher_context,
    simulate,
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


def test_a_higher_timeframe_bar_is_invisible_until_it_closes():
    bars = [
        {"close_time": 100, "close": 100.0},
        {"close_time": 200, "close": 110.0},
    ]
    before = higher_context([150], bars)
    after = higher_context([200], bars)
    assert before == [[0.0, 0.0]]
    assert after[0][0] == (110.0 / 100.0 - 1.0) * 100.0


def test_holdout_bars_are_not_training_bars():
    bars = []
    start = HOLDOUT_START - 4 * 5 * 60
    for index in range(MA_PERIOD + 6):
        bars.append({"time": start + index * 5 * 60, "close": 100.0})
    groups = split_indexes(bars)
    assert groups["train"] == []
    assert all(bars[index]["time"] >= HOLDOUT_START for index in groups["holdout"])
    assert all(bars[index]["time"] < HOLDOUT_START for index in groups["validation"])
