"""Unit tests for `backend.burst_gb_strategy` and `backend.burst_gb_bot`."""

from __future__ import annotations

import asyncio
import math
import time
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest

from backend.burst_gb_bot import BurstGbBot
from backend.burst_gb_strategy import (
    ALL_SYMBOLS,
    DEFAULT_CONFIG,
    N_FEATURES,
    TRADED_SYMBOLS,
    calc_risks_1h,
    evaluate_coin_bar,
    extract_features_from_klines,
    load_model_bundle,
    model_set_for_timestamp,
    normalize_config,
    predict_proba_single,
    run_paper_replay,
    unavailable_coin_snapshot,
)


def _make_synthetic_klines(n_hours: int = 760, n_5m_hours: int = 120, burst_hours=(), start_s: int = 1794700800):
    """Build deterministic aligned Binance Futures 1h + 5m klines across all 6 coins.

    Default start_s puts the end right around 2026-12-16 so both fold_2026 and live_2027 can be tested.
    """
    rng = np.random.default_rng(123)
    k1h = {sym: [] for sym in ALL_SYMBOLS}
    k5m = {sym: [] for sym in ALL_SYMBOLS}
    funding = {sym: [] for sym in ALL_SYMBOLS}

    for j, sym in enumerate(ALL_SYMBOLS):
        px = 1000.0 * (j + 1)
        five_start_h = max(0, n_hours - n_5m_hours)
        for h in range(n_hours):
            op_s = start_s + h * 3600
            ret = float(rng.normal(0.0, 0.004))
            qv = 1_000_000.0
            if h in burst_hours and sym == "ETHUSDT":
                ret = 0.045 * burst_hours[h]
                qv = 8_000_000.0
            # Keep slight asymmetric bias if needed
            o = px
            c = max(1.0, o * (1.0 + ret))
            hi = max(o, c) * 1.003
            lo = min(o, c) * 0.997
            tbqv = qv * (0.65 if ret >= 0 else 0.35)
            k1h[sym].append([
                op_s * 1000, str(o), str(hi), str(lo), str(c),
                str(qv / c), (op_s + 3599) * 1000, str(qv), 100, str(tbqv / c), str(tbqv), "0",
            ])
            if h >= five_start_h:
                sub_p = o
                for s_i in range(12):
                    sop = op_s + s_i * 300
                    frac = (s_i + 1) / 12.0
                    sc = o + (c - o) * frac
                    shi = max(sub_p, sc) * 1.0005
                    slo = min(sub_p, sc) * 0.9995
                    sqv = qv / 12.0
                    stbv = tbqv / 12.0
                    k5m[sym].append([
                        sop * 1000, str(sub_p), str(shi), str(slo), str(sc),
                        str(sqv / sc), (sop + 299) * 1000, str(sqv), 10, str(stbv / sc), str(stbv), "0",
                    ])
                    sub_p = sc
            if h % 8 == 0:
                funding[sym].append({"symbol": sym, "fundingTime": op_s * 1000, "fundingRate": "0.0001"})
            px = c
        # Append one forming 1h candle
        fop = start_s + n_hours * 3600
        k1h[sym].append([
            fop * 1000, str(px), str(px * 1.001), str(px * 0.999), str(px * 1.0002),
            "100", (fop + 3599) * 1000, "100000", 5, "50", "50000", "0",
        ])

    now_s = start_s + n_hours * 3600 + 600  # 10 min into forming hour
    return k1h, k5m, funding, now_s


def test_exported_model_golden_parity():
    bundle = load_model_bundle()
    assert bundle["strategy_id"] == "sz_r48_gb_percoin_cv"
    assert len(bundle["fnames"]) == N_FEATURES
    assert set(bundle["traded_symbols"]) == set(TRADED_SYMBOLS)
    assert "XRPUSDT" not in bundle["traded_symbols"]

    for sym in TRADED_SYMBOLS:
        g = bundle["golden"][sym]
        for k, x_row in enumerate(g["X"]):
            p26 = predict_proba_single(bundle["models"]["fold_2026"][sym], x_row)
            p27 = predict_proba_single(bundle["models"]["live_2027"][sym], x_row)
            assert abs(p26 - g["p_fold_2026"][k]) < 1e-12, f"{sym} fold_2026 drift"
            assert abs(p27 - g["p_live_2027"][k]) < 1e-12, f"{sym} live_2027 drift"
            assert 0.0 < p26 < 1.0 and 0.0 < p27 < 1.0


def test_model_cutoff_routing():
    bundle = load_model_bundle()
    cutoff = bundle["live_cutoff_epoch_s"]
    assert model_set_for_timestamp(bundle, cutoff - 1) == "fold_2026"
    assert model_set_for_timestamp(bundle, cutoff) == "live_2027"
    assert model_set_for_timestamp(bundle, cutoff + 86400 * 30) == "live_2027"


def test_feature_extraction_and_forming_separation():
    k1h, k5m, funding, now_s = _make_synthetic_klines(n_hours=220, n_5m_hours=48)
    feat = extract_features_from_klines(k1h, k5m, funding, now_s)
    assert feat["M"] == 220
    assert feat["X_dir"].shape == (220, 6, 41)
    assert feat["X_und"].shape == (220, 6, 14)
    assert np.all(np.isfinite(feat["X_dir"]))
    assert np.all(np.isfinite(feat["X_und"]))
    assert bool(feat["has_5m_full"][-1]) is True
    assert bool(feat["has_5m_full"][0]) is False
    # Latest forming candle separated cleanly
    assert feat["forming_1h"]["ETHUSDT"] is not None
    assert feat["forming_1h"]["ETHUSDT"]["open_s"] == feat["close_s"][-1]


def test_entry_signal_position_independence_invariant():
    """Second qualifying candle while a simulated position is already open MUST remain in entry_signals."""
    bundle = load_model_bundle()
    # Two strong upward bursts 6 hours apart (both well inside 48h max_hold)
    k1h, k5m, funding, now_s = _make_synthetic_klines(n_hours=240, n_5m_hours=72, burst_hours={220: +1, 226: +1})
    feat = extract_features_from_klines(k1h, k5m, funding, now_s)
    cfg = normalize_config({
        "enabled_coins": ["ETHUSDT"],
        "use_room_gate": False,  # isolate z4+qr4 burst trigger cleanly
        "use_take_profit": False,
        "max_hold_hours": 48,
        "z4_min": 2.0,
        "qr4_min": 1.5,
    })
    rep = run_paper_replay(feat, bundle, cfg, days=2, fee_bps=5.0)
    eth_sigs = [s for s in rep["entry_signals"] if s["symbol"] == "ETHUSDT"]
    assert len(eth_sigs) >= 2, f"Expected >=2 independent entry signals, got {len(eth_sigs)}"
    filled_sigs = [s for s in eth_sigs if s["filled"]]
    unfilled_sigs = [s for s in eth_sigs if not s["filled"]]
    assert len(filled_sigs) == 1, "Only the first signal should fill while position stays open"
    assert len(unfilled_sigs) >= 1, "Subsequent qualifying signals must remain in entry_signals (unfilled)"
    assert rep["summary"]["entry_signals_count"] == len(eth_sigs)
    assert rep["summary"]["simulated_fills_count"] == 1


def test_condition_toggles_and_missing_data():
    bundle = load_model_bundle()
    k1h, k5m, funding, now_s = _make_synthetic_klines(n_hours=220, n_5m_hours=48, burst_hours={219: +1})
    feat = extract_features_from_klines(k1h, k5m, funding, now_s)

    cfg_on = normalize_config({"z4_min": 1.5, "qr4_min": 1.5, "use_room_gate": False, "use_ml_sizing": False})
    ev_on = evaluate_coin_bar(feat, bundle, cfg_on, 219, "ETHUSDT")
    cmap = {c["key"]: c for c in ev_on["conditions"]}
    assert cmap["z4_gate"]["status"] == "PASS"
    assert cmap["room_gate"]["status"] == "OFF"
    assert cmap["ml_sizing"]["status"] == "OFF"
    assert ev_on["ml_mult"] == 1.0
    assert cmap["tp_exit"]["status"] == "N/A"  # flat

    # Raise threshold above measured z4 -> flips PASS to WAITING
    cfg_hi = normalize_config({"z4_min": 7.9, "qr4_min": 1.5, "use_room_gate": False})
    ev_hi = evaluate_coin_bar(feat, bundle, cfg_hi, 219, "ETHUSDT")
    assert {c["key"]: c for c in ev_hi["conditions"]}["z4_gate"]["status"] == "WAITING"
    assert ev_hi["signal_dir"] == 0

    # Missing data -> UNAVAILABLE, never PASS
    unavail = unavailable_coin_snapshot("ETHUSDT", DEFAULT_CONFIG, "feed down")
    assert all(c["status"] in ("UNAVAILABLE", "OFF") for c in unavail["conditions"])


class _FakeBinanceClient:
    def __init__(self, authenticated=True, equity=1000.0, avail=1000.0, positions=None, stale=False):
        self.authenticated = authenticated
        self.equity = equity
        self.avail = avail
        self.positions = list(positions or [])
        self.stale = stale
        self.orders = []

    async def request(self, method, endpoint, params=None):
        if endpoint == "/fapi/v1/exchangeInfo":
            return {
                "symbols": [
                    {
                        "symbol": sym,
                        "status": "TRADING",
                        "filters": [
                            {"filterType": "LOT_SIZE", "stepSize": "0.001", "minQty": "0.001"},
                            {"filterType": "MIN_NOTIONAL", "notional": "5"},
                        ],
                    }
                    for sym in TRADED_SYMBOLS
                ]
            }
        if endpoint == "/fapi/v1/ticker/bookTicker":
            return {"bidPrice": "2000.0", "askPrice": "2000.2"}
        return []

    async def get_detailed_account_overview(self):
        if not self.authenticated:
            return {"authenticated": False, "error": "no keys", "positions": []}
        return {
            "authenticated": True,
            "stale": self.stale,
            "summary": {
                "total_equity_usd": self.equity,
                "total_wallet_balance_usd": self.equity,
                "available_margin_usd": self.avail,
                "total_unrealized_pnl_usd": 0.0,
            },
            "positions": self.positions,
            "timestamp": int(time.time() * 1000),
        }

    async def get_detailed_account_telemetry(self):
        return await self.get_detailed_account_overview()

    async def set_margin_type(self, symbol, margin_type="CROSSED"):
        return {}

    async def set_leverage(self, symbol, leverage):
        return {}

    async def create_order(self, **kwargs):
        self.orders.append(kwargs)
        return {"orderId": len(self.orders), "avgPrice": "2000.2", "executedQty": str(kwargs["quantity"])}


def test_bot_safeguards_and_duplicate_bar_guard(tmp_path: Path):
    client = _FakeBinanceClient(equity=1000.0, avail=1000.0)
    bot = BurstGbBot(client, state_path=tmp_path / "state.json")
    assert bot.state["enabled"] is False
    assert bot.state["config"]["max_gross_leverage"] == 4.5
    assert bot.state["config"]["risk_scale"] == 1.0

    fake_scanner = {
        "ETHUSDT": {
            "symbol": "ETHUSDT",
            "signal_dir": 1,
            "bar_close_s": 1797400000,
            "target_weight": 0.8,
            "p_real": 0.58,
            "ml_mult": 1.22,
            "model_set": "live_2027",
        }
    }

    async def _run():
        ov = await client.get_detailed_account_overview()
        # 1. Disabled -> never orders
        await bot._maybe_execute_entries(fake_scanner, ov)
        assert len(client.orders) == 0

        # 2. Stale account -> never orders even when enabled
        bot.state["enabled"] = True
        stale_ov = dict(ov, stale=True)
        await bot._maybe_execute_entries(fake_scanner, stale_ov)
        assert len(client.orders) == 0

        # 3. Gross cap full -> never orders
        full_ov = dict(ov, positions=[{"symbol": "BTCUSDT", "notional": 4600.0, "position_amt": 0.05}])
        await bot._maybe_execute_entries(fake_scanner, full_ov)
        assert len(client.orders) == 0

        # 4. Low margin -> never orders
        low_m_ov = dict(ov, summary=dict(ov["summary"], available_margin_usd=20.0))
        await bot._maybe_execute_entries(fake_scanner, low_m_ov)
        assert len(client.orders) == 0

        # 5. Fresh & valid -> places exactly 1 order
        await bot._maybe_execute_entries(fake_scanner, ov)
        assert len(client.orders) == 1
        assert client.orders[0]["side"] == "BUY"
        assert client.orders[0]["reduce_only"] is False

        # 6. Duplicate bar guard -> even if position removed, same bar_close_s blocked
        bot.state["positions"].pop("ETHUSDT", None)
        await bot._maybe_execute_entries(fake_scanner, ov)
        assert len(client.orders) == 1

        # 7. Unmanaged exchange position warning blocks new bar
        bot.state["last_traded_bar_s"].clear()
        bot._reconcile_positions([{"symbol": "ETHUSDT", "position_amt": 0.25, "notional": 500.0}])
        assert "ETHUSDT" in bot.state["reconcile_warnings"]
        await bot._maybe_execute_entries(fake_scanner, ov)
        assert len(client.orders) == 1

        # 8. TP exit sends reduce_only=True
        bot.state["reconcile_warnings"].clear()
        bot.state["positions"]["ETHUSDT"] = {
            "side": "LONG", "qty": 0.4, "entry_price": 2000.0,
            "entry_time_ms": int(time.time() * 1000) - 3600_000,
            "expire_time_ms": int(time.time() * 1000) + 47 * 3600_000,
        }
        await bot._check_live_exits([{"symbol": "ETHUSDT", "mark_price": 2170.0}])  # +8.5% >= 8%
        assert len(client.orders) == 2
        assert client.orders[1]["side"] == "SELL"
        assert client.orders[1]["reduce_only"] is True
        assert "ETHUSDT" not in bot.state["positions"]

        # 9. Grace window & allow_clear=False never wipe freshly opened position on stale telemetry
        now_ms = int(time.time() * 1000)
        bot.state["positions"]["SOLUSDT"] = {
            "side": "LONG", "qty": 2.39, "entry_price": 56.91,
            "entry_time_ms": now_ms - 5000,
            "expire_time_ms": now_ms + 48 * 3600_000,
        }
        bot._reconcile_positions([], allow_clear=False)
        assert "SOLUSDT" in bot.state["positions"]
        bot._reconcile_positions([], allow_clear=True)  # still within 120s grace window!
        assert "SOLUSDT" in bot.state["positions"]

        # 10. Recovery adopts position falsely cleared within 120s of open
        bot.state["positions"].clear()
        bot.state["events"] = [
            {"time_ms": now_ms - 50_000, "level": "trade", "symbol": "DOGEUSDT", "message": "Opened LONG 3480 @ 0.04713 (~164.0 USDT, P=48.8%)"},
            {"time_ms": now_ms - 45_000, "level": "warn", "symbol": "DOGEUSDT", "message": "Tracked LONG position no longer on exchange; cleared."},
        ]
        warns = bot._reconcile_positions(
            [{"symbol": "DOGEUSDT", "position_amt": 3480.0, "entry_price": 0.04713, "notional": 175.0}],
            allow_clear=True,
        )
        assert "DOGEUSDT" in bot.state["positions"]
        assert "DOGEUSDT" not in warns
        assert bot.state["positions"]["DOGEUSDT"]["qty"] == 3480.0

    asyncio.run(_run())
