"""Unit tests for empirical insight extraction, adaptive strategy rules, and InsightJournal."""

from pathlib import Path

from backend.upbit_arb_insights import (
    InsightJournal,
    classify_opportunity_empirically,
    extract_spike_insights,
)
from backend.upbit_arb_scanner import (
    ArbStrategyConfig,
    PASS,
    UNAVAILABLE,
    WAITING,
    evaluate_market_opportunity,
)


def _sample_spikes():
    """Realistic mix mirroring observed Upbit spikes: backwardated squeezes vs clean micro-bursts."""
    return [
        # Transfer-survivable backwardated squeezes (>=120s)
        {
            "symbol": "DIA",
            "started_at_ms": 1798531697000,
            "started_at_kst": "2026-12-29 17:08:17 KST",
            "duration_sec": 1064,
            "peak_net_pct": 7.50,
            "cheapest_network": "ETH",
            "withdraw_fee_usd": 0.38,
            "bn_funding_8h_pct": -0.19,
            "bn_fut_basis_pct": -6.28,
        },
        {
            "symbol": "ID",
            "started_at_ms": 1798588900000,
            "started_at_kst": "2026-12-30 09:01:40 KST",
            "duration_sec": 326,
            "peak_net_pct": 2.24,
            "cheapest_network": "ETH",
            "withdraw_fee_usd": 0.35,
            "bn_funding_8h_pct": -0.32,
            "bn_fut_basis_pct": -3.10,
        },
        {
            "symbol": "ZRX",
            "started_at_ms": 1798589500000,
            "started_at_kst": "2026-12-30 09:11:40 KST",
            "duration_sec": 318,
            "peak_net_pct": 1.96,
            "cheapest_network": "ETH",
            "withdraw_fee_usd": 0.40,
            "bn_funding_8h_pct": -0.28,
            "bn_fut_basis_pct": -1.85,
        },
        {
            "symbol": "POWR",
            "started_at_ms": 1798590100000,
            "started_at_kst": "2026-12-30 09:21:40 KST",
            "duration_sec": 250,
            "peak_net_pct": 2.89,
            "cheapest_network": "ETH",
            "withdraw_fee_usd": 0.36,
            "bn_funding_8h_pct": -0.20,
            "bn_fut_basis_pct": -2.10,
        },
        # Clean-basis fast micro-bursts (<45s)
        {
            "symbol": "HOME",
            "started_at_ms": 1798599897000,
            "started_at_kst": "2026-12-30 12:04:57 KST",
            "duration_sec": 24,
            "peak_net_pct": 1.13,
            "cheapest_network": "BASE",
            "withdraw_fee_usd": 0.16,
            "bn_funding_8h_pct": 0.028,
            "bn_fut_basis_pct": 0.81,
        },
        {
            "symbol": "HOME",
            "started_at_ms": 1798605811000,
            "started_at_kst": "2026-12-30 13:43:31 KST",
            "duration_sec": 17,
            "peak_net_pct": 1.23,
            "cheapest_network": "BASE",
            "withdraw_fee_usd": 0.17,
            "bn_funding_8h_pct": 0.019,
            "bn_fut_basis_pct": -0.16,
        },
        {
            "symbol": "STRK",
            "started_at_ms": 1798591000000,
            "started_at_kst": "2026-12-30 09:36:40 KST",
            "duration_sec": 21,
            "peak_net_pct": 1.78,
            "cheapest_network": "STARKNET",
            "withdraw_fee_usd": 0.05,
            "bn_funding_8h_pct": 0.001,
            "bn_fut_basis_pct": 0.15,
        },
    ]


def test_extract_spike_insights_splits_regimes_and_derives_rules():
    ins = extract_spike_insights(_sample_spikes(), now_ms=1798606800000)
    assert ins["total_spikes"] == 7
    assert ins["survivable_count"] == 4
    assert ins["fast_burst_count"] == 3

    basis_map = {b["key"]: b for b in ins["basis_regimes"]}
    assert basis_map["DEEP_BACKWARDATION"]["survivable_count"] == 4
    assert basis_map["DEEP_BACKWARDATION"]["survival_pct"] == 100.0
    assert basis_map["CLEAN_OR_CONTANGO"]["survivable_count"] == 0
    assert basis_map["CLEAN_OR_CONTANGO"]["survival_pct"] == 0.0

    # Peak KST hour must identify 09:00 KST (4/7 spikes)
    assert 9 in ins["peak_kst_hours"]

    # Derived strategy cutoffs retain 100% of survivable spikes and reject 100% of clean fast bursts
    derived = ins["derived_strategy_rules"]
    assert derived["recommended_playbook_filter"] == "TRANSFER_SQUEEZE"
    assert derived["survivable_retention_pct"] == 100.0
    assert derived["fast_burst_rejection_pct"] == 100.0
    assert derived["max_fut_basis_pct"] <= -1.0
    assert derived["max_funding_8h_pct"] <= -0.05

    # Per-symbol empirical playbooks separate DIA/ID/ZRX/POWR from HOME/STRK
    sym_map = {p["symbol"]: p for p in ins["symbol_profiles"]}
    assert sym_map["DIA"]["empirical_playbook"] == "TRANSFER_SQUEEZE"
    assert sym_map["HOME"]["empirical_playbook"] == "INVENTORY_BURST"
    assert sym_map["STRK"]["empirical_playbook"] == "INVENTORY_BURST"

    # Must generate actionable insight cards
    keys = {c["key"] for c in ins["insights"]}
    assert "SQUEEZE_SURVIVAL_EDGE" in keys
    assert "DO_NOT_CHASE_CLEAN_BURSTS" in keys


def test_classify_opportunity_empirically_and_playbook_strategy_rule():
    ins = extract_spike_insights(_sample_spikes(), now_ms=1798606800000)

    squeeze_cls = classify_opportunity_empirically(
        {"symbol": "DIA", "bn_fut_basis_pct": -2.5, "bn_funding_8h_pct": -0.15},
        ins,
    )
    assert squeeze_cls["playbook"] == "TRANSFER_SQUEEZE"
    assert squeeze_cls["squeeze_signal"] is True
    assert squeeze_cls["empirical_survival_120s_pct"] == 100.0

    clean_cls = classify_opportunity_empirically(
        {"symbol": "HOME", "bn_fut_basis_pct": -0.1, "bn_funding_8h_pct": 0.01},
        ins,
    )
    assert clean_cls["playbook"] == "INVENTORY_BURST"
    assert clean_cls["squeeze_signal"] is False
    assert clean_cls["empirical_survival_120s_pct"] == 0.0

    # Verify live strategy condition in evaluate_market_opportunity
    common = dict(
        symbol="HOME",
        market_meta={"english_name": "Defi App", "korean_name": "홈", "market_event": {"warning": False}},
        upbit_ticker={"trade_price": 1500.0, "acc_trade_price_24h": 5e9},
        upbit_book_units=[{"bid_price": 1500.0, "bid_size": 5000.0, "ask_price": 1501.0, "ask_size": 5000.0}],
        upbit_wallet_entries=[{"wallet_state": "working", "block_state": "normal", "net_type": "BASE"}],
        binance_spot_book={"askPrice": "1.00", "bidPrice": "0.999"},
        binance_trading=True,
        binance_coin_meta={
            "name": "Defi App",
            "networkList": [
                {"network": "BASE", "withdrawEnable": True, "depositEnable": True, "withdrawFee": "0.15", "estimatedArrivalTime": 2}
            ],
        },
        lighter_active=False,
        usdt_bid_krw=1450.0,
        usdt_ask_krw=1450.0,
    )

    # Clean basis (+0.1% basis, +0.01% FR) with +3% net spread:
    # - Under TRANSFER_SQUEEZE filter: BLOCKED from qualifying (playbook_regime = WAITING)
    row_clean_sq = evaluate_market_opportunity(
        **common,
        binance_futures_book={"bidPrice": "1.001"},
        binance_premium={"lastFundingRate": "0.0001"},
        config=ArbStrategyConfig(playbook_filter="TRANSFER_SQUEEZE", max_fut_basis_pct=-1.0, max_funding_8h_pct=-0.05),
    )
    assert row_clean_sq["all_safeguards_pass"] is True
    assert row_clean_sq["conditions"]["playbook_regime"]["status"] == WAITING
    assert row_clean_sq["alert_qualified"] is False
    assert row_clean_sq["estimated_arrival_min"] == 2.0

    # - Under INVENTORY_BURST filter: PASSES & QUALIFIES
    row_clean_inv = evaluate_market_opportunity(
        **common,
        binance_futures_book={"bidPrice": "1.001"},
        binance_premium={"lastFundingRate": "0.0001"},
        config=ArbStrategyConfig(playbook_filter="INVENTORY_BURST", max_fut_basis_pct=-1.0, max_funding_8h_pct=-0.05),
    )
    assert row_clean_inv["conditions"]["playbook_regime"]["status"] == PASS
    assert row_clean_inv["alert_qualified"] is True

    # Backwardated (-2.5% basis) with TRANSFER_SQUEEZE filter: PASSES & QUALIFIES
    row_back_sq = evaluate_market_opportunity(
        **common,
        binance_futures_book={"bidPrice": "0.975"},
        binance_premium={"lastFundingRate": "-0.0015"},
        config=ArbStrategyConfig(playbook_filter="TRANSFER_SQUEEZE", max_fut_basis_pct=-1.0, max_funding_8h_pct=-0.05),
    )
    assert row_back_sq["conditions"]["playbook_regime"]["status"] == PASS
    assert row_back_sq["alert_qualified"] is True

    # Missing futures telemetry under TRANSFER_SQUEEZE: fails safe (UNAVAILABLE)
    row_noperp = evaluate_market_opportunity(
        **common,
        binance_futures_book=None,
        binance_premium=None,
        config=ArbStrategyConfig(playbook_filter="TRANSFER_SQUEEZE"),
    )
    assert row_noperp["conditions"]["playbook_regime"]["status"] == UNAVAILABLE
    assert row_noperp["alert_qualified"] is False


def test_insight_journal_throttles_and_persists(tmp_path: Path):
    jpath = tmp_path / "insights.jsonl"
    journal = InsightJournal(storage_path=jpath, min_interval_seconds=7200.0, min_new_spikes=5)
    ins1 = extract_spike_insights(_sample_spikes(), now_ms=1_700_000_000_000)
    rec1 = journal.maybe_record(ins1)
    assert rec1 is not None
    assert rec1["total_spikes"] == 7
    assert isinstance(rec1["assessment_score"], int)
    assert 0 <= rec1["assessment_score"] <= 100
    assert rec1["assessment_grade"] in {"A", "B+", "B", "B-", "C+", "C", "WARMING UP"}
    assert rec1["delta_score"] is None
    assert rec1["rail_survivable_count"] == 4

    # Immediate repeat without enough time or new spikes is skipped
    ins2 = extract_spike_insights(_sample_spikes(), now_ms=1_700_000_060_000)
    assert journal.maybe_record(ins2) is None

    # After 2+ hours, new snapshot persists with delta_score and reloads cleanly
    ins3 = extract_spike_insights(_sample_spikes(), now_ms=1_700_007_500_000)
    rec3 = journal.maybe_record(ins3)
    assert rec3 is not None
    assert rec3["delta_score"] == 0
    reloaded = InsightJournal(storage_path=jpath)
    assert len(reloaded.entries) == 2
    assert reloaded.entries[-1]["assessment_score"] == rec3["assessment_score"]


def test_fast_rail_hedgeable_edge_and_assessment_score_pillars():
    spikes = _sample_spikes() + [
        {
            "symbol": "TAO",
            "started_at_ms": 1798608240000,
            "started_at_kst": "2026-12-30 14:24:00 KST",
            "duration_sec": 119,
            "peak_net_pct": 1.74,
            "cheapest_network": "TAO",
            "estimated_arrival_min": 1.0,
            "withdraw_fee_usd": 0.07,
            "hedge_venue": "LIGHTER_0BP",
            "bn_funding_8h_pct": 0.005,
            "bn_fut_basis_pct": -0.30,
        }
    ]
    ins = extract_spike_insights(spikes, now_ms=1798611000000)
    assert ins["survivable_count"] == 4
    assert ins["rail_survivable_count"] == 5
    assert ins["fast_rail_hedgeable_count"] == 1

    keys = {c["key"] for c in ins["insights"]}
    assert "FAST_RAIL_HEDGEABLE_EDGE" in keys

    tao_prof = next(p for p in ins["symbol_profiles"] if p["symbol"] == "TAO")
    assert tao_prof["survivable_count"] == 0
    assert tao_prof["rail_survivable_count"] == 1

    score = ins["assessment_score"]
    assert score["max"] == 100
    assert score["pillars"]["regime_separation"]["score"] == 25
    assert score["pillars"]["execution_readiness"]["score"] == 17  # arrival telemetry present, read-only
    assert score["total"] == sum(p["score"] for p in score["pillars"].values())
    assert len(score["gaps"]) >= 2

