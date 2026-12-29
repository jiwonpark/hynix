"""Offline deterministic unit tests for backend.polymarket_arb_scanner (1B)."""

from pathlib import Path
import pytest

from backend.polymarket_arb_scanner import (
    BLOCKED,
    OFF,
    PASS,
    PolySpikeRecorder,
    PolyStrategyConfig,
    WAITING,
    compute_taker_fee_per_share,
    evaluate_maker_spread_market,
    evaluate_monotonicity_ladders,
    evaluate_negrisk_event,
    is_maker_zero_fee,
    maker_rebate_pct,
)


def test_dynamic_2026_fee_schedule_math():
    mkt_5 = {"feesEnabled": True, "feeSchedule": {"rate": 0.05, "exponent": 1, "takerOnly": True, "rebateRate": 0.25}}
    # At p=0.50: 0.05 * (0.5 * 0.5)^1 = 0.0125 per share (1.25c)
    assert compute_taker_fee_per_share(0.50, mkt_5) == pytest.approx(0.0125, abs=1e-6)
    assert compute_taker_fee_per_share(0.10, mkt_5) == pytest.approx(0.0045, abs=1e-6)
    assert is_maker_zero_fee(mkt_5) is True
    assert maker_rebate_pct(mkt_5) == 25.0

    mkt_0 = {"feesEnabled": False, "feeSchedule": None}
    assert compute_taker_fee_per_share(0.50, mkt_0) == 0.0
    assert is_maker_zero_fee(mkt_0) is True
    assert maker_rebate_pct(mkt_0) == 0.0


def test_negrisk_exhaustive_vs_augmented_safeguard():
    # Closed exhaustive 3-way event: asks sum to 0.96 -> +4.0% gross, ~+3.65% net after 1% rate fees
    closed_ev = {
        "id": "e1",
        "slug": "fed-march",
        "title": "Fed Decision in March?",
        "volume24hr": 50000.0,
        "enableNegRisk": True,
        "negRiskAugmented": False,
        "endDate": "2027-03-19T00:00:00Z",
        "markets": [
            {"id": "m1", "groupItemTitle": "Cut 25bp", "bestBid": 0.30, "bestAsk": 0.32, "liquidityClob": 10000.0, "feesEnabled": True, "feeType": "economics_fees", "feeSchedule": {"rate": 0.01, "exponent": 1, "takerOnly": True, "rebateRate": 0.25}},
            {"id": "m2", "groupItemTitle": "No change", "bestBid": 0.48, "bestAsk": 0.50, "liquidityClob": 12000.0, "feesEnabled": True, "feeType": "economics_fees", "feeSchedule": {"rate": 0.01, "exponent": 1, "takerOnly": True, "rebateRate": 0.25}},
            {"id": "m3", "groupItemTitle": "Hike 25bp", "bestBid": 0.12, "bestAsk": 0.14, "liquidityClob": 9000.0, "feesEnabled": True, "feeType": "economics_fees", "feeSchedule": {"rate": 0.01, "exponent": 1, "takerOnly": True, "rebateRate": 0.25}},
        ],
    }
    res = evaluate_negrisk_event(closed_ev, PolyStrategyConfig(trade_size_usd=1000.0, min_dutch_net_pct=0.50))
    assert res is not None
    assert res["all_safeguards_pass"] is True
    assert res["direction"] == "BUY_ALL_YES"
    assert res["gross_pct"] == pytest.approx(4.0, abs=0.01)
    assert res["net_pct"] > 3.3
    assert res["alert_qualified"] is True

    # Open-field augmented event WITHOUT Other bucket -> BLOCKED by exhaustive_outcomes
    aug_ev = dict(closed_ev, slug="pres-2028", title="Presidential Election 2028", negRiskAugmented=True)
    res_aug = evaluate_negrisk_event(aug_ev, PolyStrategyConfig())
    assert res_aug["all_safeguards_pass"] is False
    assert res_aug["safeguards"]["exhaustive_outcomes"]["status"] == BLOCKED
    assert res_aug["alert_qualified"] is False

    # Same augmented event WITH an explicit Other leg -> PASSES exhaustive_outcomes
    aug_with_other = dict(
        aug_ev,
        markets=closed_ev["markets"][:2] + [dict(closed_ev["markets"][2], groupItemTitle="Other", negRiskOther=True)],
    )
    res_oth = evaluate_negrisk_event(aug_with_other, PolyStrategyConfig())
    assert res_oth["all_safeguards_pass"] is True
    assert res_oth["has_other"] is True


def test_exact_enddate_and_strike_monotonicity_ladders_no_year_wrap_bug():
    # December 31, 2026 (bid 0.10) vs June 30, 2027 (ask 0.50) is properly monotone -> NO violation
    monotone_ev = {
        "slug": "hegseth-out",
        "title": "Hegseth out?",
        "volume24hr": 80000.0,
        "enableNegRisk": False,
        "markets": [
            {"id": "d1", "question": "Hegseth out by December 31?", "groupItemTitle": "December 31", "endDate": "2026-12-31T23:59:59Z", "bestBid": 0.10, "bestAsk": 0.12, "liquidityClob": 15000.0, "feesEnabled": False},
            {"id": "d2", "question": "Hegseth out by June 30, 2027?", "groupItemTitle": "June 30, 2027", "endDate": "2027-06-30T23:59:59Z", "bestBid": 0.48, "bestAsk": 0.50, "liquidityClob": 25000.0, "feesEnabled": False},
        ],
    }
    assert evaluate_monotonicity_ladders(monotone_ev, PolyStrategyConfig()) == []

    # True calendar inversion: earlier 2026-12-31 bid (0.55) > later 2027-03-31 ask (0.50) -> +5% risk-free arb!
    inverted_ev = dict(
        monotone_ev,
        markets=[
            dict(monotone_ev["markets"][0], bestBid=0.55, bestAsk=0.57),
            dict(monotone_ev["markets"][1], question="Hegseth out by March 31, 2027?", endDate="2027-03-31T23:59:59Z", bestBid=0.48, bestAsk=0.50),
        ],
    )
    rows = evaluate_monotonicity_ladders(inverted_ev, PolyStrategyConfig(trade_size_usd=1000.0, min_ladder_net_pct=0.50))
    assert len(rows) == 1
    assert rows[0]["kind"] == "DATE_LADDER"
    assert rows[0]["net_pct"] == pytest.approx(5.0, abs=0.01)
    assert rows[0]["net_usd"] == pytest.approx(50.0, abs=0.1)
    assert rows[0]["alert_qualified"] is True

    # Upward strike ladder inversion: reach $150k bid (0.44) > reach $100k ask (0.40) on same expiry -> +4% arb!
    strike_ev = {
        "slug": "btc-strikes",
        "title": "BTC price in 2027",
        "volume24hr": 120000.0,
        "enableNegRisk": False,
        "markets": [
            {"id": "s1", "question": "Will BTC reach $100k in 2027?", "groupItemTitle": "$100k", "endDate": "2027-12-31T23:59:59Z", "bestBid": 0.38, "bestAsk": 0.40, "liquidityClob": 30000.0, "feesEnabled": False},
            {"id": "s2", "question": "Will BTC reach $150k in 2027?", "groupItemTitle": "$150k", "endDate": "2027-12-31T23:59:59Z", "bestBid": 0.44, "bestAsk": 0.46, "liquidityClob": 25000.0, "feesEnabled": False},
        ],
    }
    s_rows = evaluate_monotonicity_ladders(strike_ev, PolyStrategyConfig())
    assert len(s_rows) == 1
    assert s_rows[0]["kind"] == "STRIKE_LADDER"
    assert s_rows[0]["net_pct"] == pytest.approx(4.0, abs=0.01)


def test_maker_spread_evaluation_and_spike_recorder(tmp_path: Path):
    ev = {"slug": "grok-48", "title": "Next Grok Model"}
    mkt = {
        "id": "g1",
        "groupItemTitle": "December 30",
        "bestBid": 0.11,
        "bestAsk": 0.21,
        "volume24hrClob": 25000.0,
        "liquidityClob": 14000.0,
        "rewardsMaxSpread": 6.5,
        "feesEnabled": True,
        "feeType": "tech_fees",
        "feeSchedule": {"rate": 0.05, "exponent": 1, "takerOnly": True, "rebateRate": 0.25},
        "endDate": "2026-12-30T23:59:59Z",
    }
    row = evaluate_maker_spread_market(ev, mkt, PolyStrategyConfig(trade_size_usd=500.0, min_maker_spread_cents=3.0))
    assert row is not None
    assert row["qualified"] is True
    assert row["spread_cents"] == pytest.approx(10.0, abs=0.01)
    assert row["maker_zero_fee"] is True
    assert row["maker_rebate_pct"] == 25.0

    # Raising min_maker_spread_cents above 10c flips condition to WAITING
    row_wait = evaluate_maker_spread_market(ev, mkt, PolyStrategyConfig(min_maker_spread_cents=12.0))
    assert row_wait["qualified"] is False
    assert row_wait["conditions"]["min_maker_spread_cents"]["status"] == WAITING

    # Spike recorder lifecycle & persistence
    p = tmp_path / "poly_spikes.jsonl"
    rec = PolySpikeRecorder(storage_path=p, min_net_pct=0.30)
    fake_arb = {
        "id": "dutch:fed-march",
        "kind": "DUTCH_BOOK",
        "title": "Fed Decision",
        "direction": "BUY_ALL_YES",
        "legs": 3,
        "url": "https://polymarket.com/event/fed-march",
        "all_safeguards_pass": True,
        "net_pct": 1.20,
        "net_usd": 12.0,
        "vol_24h_usd": 50000.0,
        "min_leg_liq_usd": 10000.0,
    }
    assert len(rec.update([fake_arb], now_ms=1_700_000_000_000)) == 1
    rec.update([dict(fake_arb, net_pct=1.80, net_usd=18.0)], now_ms=1_700_000_060_000)
    assert rec.active["dutch:fed-march"]["peak_net_pct"] == 1.80
    rec.update([], now_ms=1_700_000_120_000)
    assert len(rec.active) == 0 and len(rec.history) == 1
    assert rec.history[0]["duration_sec"] == 120
    rec2 = PolySpikeRecorder(storage_path=p, min_net_pct=0.30)
    assert len(rec2.history) == 1 and rec2.history[0]["peak_net_pct"] == 1.80
