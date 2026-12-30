"""Use only an in-memory market and a stub exchange. No real network or orders."""

import asyncio
import time
from unittest.mock import AsyncMock

import numpy as np
import pytest

from backend import burst_hold as h
from backend.burst_gb_bot import BurstGbBot
from backend.burst_gb_strategy import STRATEGY_ID


def run_in_loop(coro):
    # Leave the caller’s default event loop intact on Python 3.9.
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def fixture(n=200):
    close = np.arange(n) * 3600 + int(time.time() // 3600) * 3600 - (n - 1) * 3600
    unit = np.ones((n, 6))
    z = np.zeros_like(unit)
    px = np.ones(((n - 1) * 12 + 1, 6)) * 100
    price = unit * 100
    return {
        "close_s": close,
        "prob": np.ones((n, 6, 2)) * 0.5,
        "r4": z.copy(),
        "v1": unit * 0.01,
        "va5": unit[:, 0],
        "z4": unit * 3,
        "qr4_raw": unit * 3,
        "room_sgn": unit,
        "r1_l": unit * 0.1,
        "r1_s": unit * 0.1,
        "price": px,
        "levels": z.copy(),
        "inventory": z.copy(),
        "pressure": z.copy(),
        "funding": px[:-1] * 0,
        "ofi4": z.copy(),
        "C1": price,
        "O1": price,
        "L1": price,
        "H1": price,
        "ema12": price,
        "ema48": price,
        "sma7d": price,
    }


def test_signals_and_hold():
    p = fixture()
    p["r4"][179:181, 3] = 0.01
    c = h.config({"use_learned": False, "max_hold_hours": 3})
    d = h.decide(p, c, 1)
    assert d["start"][180, 3] == 179 and d["raw"][180, 3] > 0
    result = h.replay(p, d, c, 1, 5)
    assert len(result["entry_signals"]) == 2 and len(result["trades"]) == 1
    assert result["summary"]["simulated_fills_count"] == 2
    assert result["trades"][0]["net_pnl_usd"] < 0
    assert "XRPUSDT" in result["chart_bars"]
    original = d["raw"][179, 3]
    p["inventory"][179, 3] = -1
    assert h.decide(p, c)["target"][179, 3] == pytest.approx(original / 2)
    assert h.decide(p, dict(c, use_inventory=False))["target"][179, 3] == pytest.approx(original)
    assert h.decide(p, dict(c, z4_min=4))["signals"].sum() == 0
    assert h.desired(-0.5, 0, True, False, 10) == 0
    assert h.desired(0.5, 0, True, False, 10) == 0.5
    assert h.desired(0.5, -0.75, True, False, 10) == 0
    assert h.desired(0.5, 0.49, False, False, 10) == 0.5


def test_timeout_and_intra_hour_termination():
    p = fixture()
    p["r4"][-2, 0] = 0.01
    p["price"][-5, 0] = 108
    d = h.decide(p, h.config({"use_learned": False}))
    assert h.intent(d, len(p["r4"]) - 2, 0, 7)[0] > 0
    assert h.intent(d, len(p["r4"]) - 2, 0, 8)[0] == 0
    assert h.intent(d, len(p["r4"]) - 1, 0)[0] == 0


def live():
    return {
        "timestamp": int(time.time() * 1000),
        "authenticated": True,
        "positions": [],
        "summary": {"total_equity_usd": 1000, "available_margin_usd": 500},
    }


@pytest.mark.parametrize("old,target", [(STRATEGY_ID, h.ID), (h.ID, h.turns.ID), (h.turns.ID, h.ID)])
def test_replacement_gate_and_restart(tmp_path, monkeypatch, old, target):
    async def run():
        client = AsyncMock()
        state = tmp_path / "bot.json"
        bot = BurstGbBot(client, state_path=state)
        if old in h.IDS:
            bot.state.update(strategy_id=old, config=h.config({"strategy_id": old}))
        original = bot.state["config"].copy()
        bot.state["enabled"] = True
        body = {
            "strategy_id": target,
            "replace_strategy": old,
            "config": h.config({"strategy_id": target}),
            "enabled": True,
            "confirm_live_trading": True,
        }
        bot.hold_decisions = AsyncMock(return_value=(None, None))
        bot.get_status = AsyncMock(return_value={"success": True})
        monkeypatch.setattr(h, "current", dict)
        bot._ensure_exchange_rules = AsyncMock(return_value={s: True for s in h.SYMBOLS})
        with pytest.raises(ValueError):
            await bot.configure(body)
        with pytest.raises(ValueError):
            await bot.replace_strategy(dict(body, confirm_live_trading=1))
        with pytest.raises(ValueError, match="Replay strategy"):
            await bot.replace_strategy(dict(body, config=dict(original, strategy_id=old)))
        for account in (
            dict(live(), stale=True),
            dict(live(), timestamp=1),
            dict(
                live(), positions=[{"symbol": "XRPUSDT", "position_amt": 1, "mark_price": 1, "notional": 1}]
            ),
        ):
            client.get_detailed_account_overview.return_value = account
            with pytest.raises(ValueError):
                await bot.replace_strategy(body)
        client.get_detailed_account_overview.return_value = live()
        bot.state["positions"]["ETHUSDT"] = {"qty": 1}
        with pytest.raises(ValueError):
            await bot.replace_strategy(body)
        bot.state["positions"].clear()
        bot.state["pending_order"] = {"symbol": "BTCUSDT"}
        with pytest.raises(ValueError):
            await bot.replace_strategy(body)
        bot.state.pop("pending_order")
        client.request.side_effect = [[], [{"symbol": "XRPUSDT"}], {"dualSidePosition": False}]
        with pytest.raises(ValueError):
            await bot.replace_strategy(body)
        assert bot.state["strategy_id"] == old and bot.state["enabled"]
        client.request.side_effect = [[], [], {"dualSidePosition": False}]
        await bot.replace_strategy(body)
        assert bot.state["strategy_id"] == target
        assert bot.state["enabled"] and not bot.state["positions"]
        loaded = BurstGbBot(client, state_path=state)
        assert loaded.state["strategy_id"] == target and loaded.state["enabled"]
        assert loaded.state["config"] == body["config"]
        assert "XRPUSDT" in loaded.state["config"]["enabled_coins"]
        assert loaded.state["saved_configs"][old] == original
        with pytest.raises(ValueError):
            await bot.replace_strategy(body)
        client.create_order.assert_not_awaited()
        client.set_leverage.assert_not_awaited()

    run_in_loop(run())


def test_interrupted_order(tmp_path):
    async def run():
        client = AsyncMock()
        path = tmp_path / "bot.json"
        bot = BurstGbBot(client, state_path=path)
        bot.state.update(strategy_id=h.ID, config=h.config(), armed_at_s=1, enabled=True)
        client.create_order.side_effect = TimeoutError()
        with pytest.raises(TimeoutError):
            await bot.place_hold("BTCUSDT", 0.003, False, 3600, 0.16, "Breakout")
        new = BurstGbBot(client, state_path=path)
        assert client.create_order.await_args.kwargs["quantity"] == "0.003"
        await new.tick_hold()
        assert client.create_order.await_count == 1
        job = new.state["pending_order"]
        reply = {
            "symbol": "BTCUSDT",
            "side": "BUY",
            "clientOrderId": job["cid"],
            "executedQty": "0.003",
            "avgPrice": "50000",
        }
        with pytest.raises(ValueError):
            new.settle_hold(dict(reply, status="NEW"))
        new.settle_hold(dict(reply, status="FILLED"))
        assert "pending_order" not in new.state and new.state["positions"]["BTCUSDT"]["qty"] == 0.003
        job.update(reduce=True, buy=False)
        new.state["pending_order"] = job
        new.settle_hold(dict(reply, status="EXPIRED", side="SELL", executedQty="0.001"))
        assert new.state["positions"]["BTCUSDT"]["qty"] == 0.002

    run_in_loop(run())


def turns_fixture():
    p = fixture()
    p["turnover_1h"] = np.ones_like(p["r4"]) * 100
    # Both signs reverse over the last three five-minute bars.
    p["price"][-4, :2] = [99.5, 100.5]
    p["price"][-1, :2] = [99.7, 100.3]
    p["C1"] = p["price"][::12]
    c = h.config({"strategy_id": h.turns.ID, "use_learned": False, "use_long_vote": False})
    return p, c


def test_shared_turns_and_independent_conditions():
    p, c = turns_fixture()
    d = h.decide(p, c)
    np.testing.assert_array_equal(d["extra"][-1], [1, -1, 0, 0, 0, 0])
    np.testing.assert_allclose(d["target"][-1], [.05, -.05, 0, 0, 0, 0])
    assert h.intent(d, 199, 0, 11)[0] == pytest.approx(.05)
    statuses = h.scanner(p, d, c, {}, "PAPER")[h.SYMBOLS[0]]["conditions"]
    states = {x["key"]: x["status"] for x in statuses}
    assert states["quiet"] == "PASS" and states["reversal"] == "WAITING"
    assert states["long_vote"] == "OFF"
    assert not h.decide(p, dict(c, quiet_min=4))["signals"].any()
    assert not h.decide(p, dict(c, use_quiet=False))["signals"].any()
    assert not h.decide(p, dict(c, turn_bars=12))["signals"].any()
    restricted = h.decide(p, dict(c, direction_mode="long_only"))
    assert restricted["target"][-1, 0] == pytest.approx(.1)
    assert not restricted["target"][-1, 1]
    # A concurrent primary campaign blocks a turn fill but never its marker.
    p["r4"][-2, 0] = .01
    busy = h.decide(p, c)
    assert busy["extra"][-1, 0] == 1 and busy["turn_side"][-1, 0] == 0
    assert len(h.replay(p, busy, c, 7, 5)["entry_signals"]) == 3
    # Disabling breakout execution leaves peer observations available.
    p["r4"][-2, 2:4] = .01
    peer = dict(c, use_quiet=False, use_breakout=False)
    assert h.decide(p, peer)["extra"][-1, 0] == 1
    assert not h.decide(p, dict(peer, pullback_peers=3))["extra"].any()
    with pytest.raises(ValueError, match="turnover"):
        h.decide(dict(p, turnover_1h=None), c)


def test_switch_reads_run_together_and_reject_timeout_and_hedge_mode(tmp_path):
    async def run():
        client = AsyncMock()
        bot = BurstGbBot(client, state_path=tmp_path / "bot.json")
        started, ready = set(), asyncio.Event()

        async def read(method, path, signed):
            assert method == "GET" and signed
            started.add(path)
            if len(started) == 3:
                ready.set()
            await asyncio.wait_for(ready.wait(), 1)
            return {"dualSidePosition": True} if path.endswith("/dual") else []

        client.request.side_effect = read
        with pytest.raises(ValueError, match="one-way"):
            await bot.verify_flat(live())
        client.request.side_effect = [[], TimeoutError(), {"dualSidePosition": False}]
        with pytest.raises(TimeoutError):
            await bot.verify_flat(live())
        client.create_order.assert_not_awaited()
    run_in_loop(run())


@pytest.mark.parametrize("strategy", [STRATEGY_ID, h.ID, h.turns.ID])
def test_account_poll_skips_scanner_and_keeps_snapshot_time(tmp_path, strategy):
    async def run():
        client = AsyncMock()
        bot = BurstGbBot(client, state_path=tmp_path / "bot.json")
        if strategy in h.IDS:
            bot.state.update(strategy_id=strategy, config=h.config({"strategy_id": strategy}))
        bot.get_status = bot.hold_decisions = bot.fetch_live_features = AsyncMock(side_effect=AssertionError)
        snapshot = live()
        snapshot["summary"].update(total_wallet_balance_usd=990, total_unrealized_pnl_usd=10)
        snapshot.update(timestamp=snapshot["timestamp"]-2000, positions=[{"notional": -150}])
        client.get_detailed_account_telemetry.return_value = dict(snapshot, stale=True)
        client.get_detailed_account_overview.return_value = snapshot
        async with bot._hold_lock, bot._hold_replay_lock:
            data = await asyncio.wait_for(bot.get_account_status(), 1)
        assert data["strategy_id"] == strategy and data["config"] == bot.state["config"]
        assert data["account"]["timestamp_ms"] == snapshot["timestamp"]
        assert data["account"]["gross_notional_usd"] == 150
        assert data["account"]["unrealized_pnl_usd"] == 10
        assert not data["account"]["stale"] and data["server_elapsed_ms"] >= 0
        assert data["safeguards"][0]["status"] == "PASS"
        assert not {"history", "events", "scanner", "saved_configs"}.intersection(data)
        client.get_detailed_account_overview.return_value = dict(snapshot, timestamp=1)
        assert (await bot.get_account_status())["account"]["stale"]
        client.get_detailed_account_overview.return_value = dict(snapshot, positions=None)
        assert (await bot.get_account_status())["account"]["equity_usd"] is None
        client.get_detailed_account_telemetry.return_value = {"authenticated": False, "error": "timed out"}
        failed = await bot.get_account_status()
        assert not failed["account"]["authenticated"] and failed["account"]["equity_usd"] is None
        assert client.get_detailed_account_overview.await_count == 3
        client.create_order.assert_not_awaited()
        bot.get_status.assert_not_awaited()
    run_in_loop(run())


def test_status_retries_only_timed_out_account_reads_once(tmp_path, monkeypatch):
    async def run():
        client = AsyncMock()
        bot = BurstGbBot(client, state_path=tmp_path / "bot.json")
        monkeypatch.setattr(asyncio, "sleep", AsyncMock())
        failure = {"authenticated": False, "error": "Binance GET /fapi/v2/account timed out"}
        client.get_detailed_account_telemetry.return_value = failure
        result = live()
        result["summary"].update(total_wallet_balance_usd=1000, total_unrealized_pnl_usd=0)
        client.get_detailed_account_overview.side_effect = [result, failure]
        assert (await bot._status_overview())["authenticated"]
        assert not (await bot._status_overview())["authenticated"]
        client.get_detailed_account_telemetry.return_value = dict(failure, error="Access denied")
        assert not (await bot._status_overview())["authenticated"]
        assert client.get_detailed_account_overview.await_count == 2
        client.create_order.assert_not_awaited()
    run_in_loop(run())


def test_turn_preview_never_blocks_or_evicts_live_scan(tmp_path, monkeypatch):
    import threading

    async def run():
        p, preview = turns_fixture()
        monkeypatch.setattr(h, "current", lambda: p)
        client = AsyncMock()
        bot = BurstGbBot(client, state_path=tmp_path / "bot.json")
        cfg = h.config({"use_learned": False})
        bot.state.update(strategy_id=h.ID, config=cfg)
        fit = h.decide
        calls = []
        calculating, release = threading.Event(), threading.Event()

        def decide(panel, config, days):
            calls.append(config["strategy_id"])
            if config["strategy_id"] == h.turns.ID:
                calculating.set()
                assert release.wait(5)
            return fit(panel, config, days)

        def account():
            assert calls[0] == h.ID  # A cold scan must precede the live balance read.
            result = live()
            result["summary"].update(total_wallet_balance_usd=1000, total_unrealized_pnl_usd=0)
            return result

        monkeypatch.setattr(h, "decide", decide)
        client.get_detailed_account_telemetry.side_effect = account
        status = await bot.get_status()
        assert status["account"]["authenticated"] and status["server_elapsed_ms"] >= 0
        assert len(status["scanner"]) == 6
        paper = asyncio.create_task(bot.run_replay(days=7, config_override=preview))
        try:
            assert await asyncio.to_thread(calculating.wait, 3)
            current = await asyncio.wait_for(bot.get_status(), 1)
            assert current["strategy_id"] == h.ID and not current["account"]["stale"]
        finally:
            release.set()
        assert (await paper)["strategy_id"] == h.turns.ID
        await bot.get_status()
        assert calls == [h.ID, h.turns.ID]
        client.create_order.assert_not_awaited()

    run_in_loop(run())


@pytest.mark.parametrize("price,reduce", [(100.4, True), (96.5, True), (99.8, False)])
def test_turn_live_exit_uses_completed_close_only(tmp_path, monkeypatch, price, reduce):
    p, c = turns_fixture()
    d = h.decide(p, c)
    bar = int(p["close_s"][-1])
    monkeypatch.setattr(time, "time", lambda: bar + 600)
    sym = h.SYMBOLS[0]
    client = AsyncMock()
    pos = dict(symbol=sym, position_amt=1, mark_price=price, notional=price)
    client.get_detailed_account_overview.return_value = dict(live(), positions=[pos])
    bot = BurstGbBot(client, state_path=tmp_path / "bot.json")
    bot.state.update(enabled=True, strategy_id=h.turns.ID, config=c,
                     positions={sym: dict(qty=1, side="LONG", entry_price=99.7)})
    bot.hold_decisions = AsyncMock(return_value=(p, d))
    bot._ensure_exchange_rules = AsyncMock(return_value={sym: (.01, .01, 5)})
    bot._get_klines_paginated = AsyncMock(return_value=[
        [bar * 1000, 99.7, 101, 95, price, 1, 0, 100, 1, 1, 50],
        [(bar + 300) * 1000, price, 101, 95, 95, 1, 0, 100, 1, 1, 50],
    ])
    bot.place_hold = AsyncMock()
    run_in_loop(bot.tick_hold())
    if reduce:
        bot.place_hold.assert_awaited_once_with(sym, -1, True, bar, 0, "Release")
    else:
        bot.place_hold.assert_not_awaited()


def test_flat_replay_does_not_inherit_pre_window_positions():
    p = fixture()
    p["r4"][174, 0] = 0.01
    c = h.config({"use_learned": False})
    d = h.decide(p, c, 1)
    assert d["target"][-1, 0] > 0
    result = h.replay(p, d, c, 1, 5)
    assert not result["entry_signals"]
    assert not result["summary"]["simulated_fills_count"]


def test_handover_requires_exchange_proof_and_explicit_consent(tmp_path, monkeypatch):
    import copy
    from types import SimpleNamespace
    from unittest.mock import Mock

    from backend.burst_handover import candidate

    async def run():
        client = AsyncMock()
        now = int(time.time())
        row = {"side": 1, "price": 100, "qty": 0.002, "time": now - 600, "order_id": "112"}
        symbol = "BTCUSDT"
        tab4 = SimpleNamespace(
            state={
                "enabled": False,
                "recovery_required": True,
                "pending_order": None,
                "last_error": "Exchange position differs from the bot's persisted fills",
                "tranches": [row],
                "selected_symbol": symbol,
                "execution_history": [dict(row, event="ENTRY", symbol=symbol)],
            },
            lock=asyncio.Lock(),
            _save=Mock(),
            _fetch_user_trade_window=AsyncMock(),
            client=client,
        )

        def conflict(sym):
            return "Tab 4 busy" if sym == symbol and tab4.state["tranches"] else None

        path = tmp_path / "bot.json"
        bot = BurstGbBot(client, state_path=path, tab4_bot=tab4, conflict_checker=conflict)
        bot.state["enabled"] = True
        bot._save_state()
        bot.hold_decisions = AsyncMock(return_value=(None, None))
        bot.get_status = AsyncMock(return_value={"success": True})
        monkeypatch.setattr(h, "current", dict)
        bot._ensure_exchange_rules = AsyncMock(return_value={s: True for s in h.SYMBOLS})
        client.get_detailed_account_overview.return_value = live()
        before = copy.deepcopy(tab4.state)
        record = candidate(tab4)
        assert record and record["symbol"] == symbol
        body = {
            "strategy_id": h.ID,
            "replace_strategy": STRATEGY_ID,
            "enabled": True,
            "config": h.config(),
            "confirm_live_trading": True,
            "archive_tab4": record,
            "confirm_archive_tab4": True,
        }
        for invalid in (
            dict(body, confirm_archive_tab4=1),
            dict(body, confirm_live_trading=False),
            dict(body, archive_tab4=dict(record, order="stale")),
        ):
            with pytest.raises(ValueError):
                await bot.replace_strategy(invalid)
        for k, v in (
            ("enabled", True),
            ("pending_order", {"cid": "x"}),
            ("tranches", [row, row]),
            ("recovery_required", False),
        ):
            previous = tab4.state[k]
            tab4.state[k] = v
            with pytest.raises(ValueError):
                await bot.replace_strategy(body)
            tab4.state[k] = previous
        tab4._fetch_user_trade_window.assert_not_awaited()
        fill = {
            "symbol": symbol,
            "side": "BUY",
            "id": 1,
            "orderId": 112,
            "qty": "0.002",
            "positionSide": "BOTH",
            "time": row["time"] * 1000,
        }
        sell = dict(fill, id=2, orderId=113, side="SELL", time=fill["time"] + 300000)
        for rows in (
            [],
            [fill],
            [fill, dict(sell, qty="0.001")],
            [fill, dict(sell, id=1)],
            [fill, dict(sell, positionSide="LONG")],
            [dict(fill, orderId=111), sell],
        ):
            tab4._fetch_user_trade_window.return_value = rows
            with pytest.raises(ValueError):
                await bot.replace_strategy(body)
        tab4._fetch_user_trade_window.return_value = [sell, fill]
        flat = [{"symbol": symbol, "positionSide": "BOTH", "positionAmt": "0"}]
        ok = [flat, [], [], {"dualSidePosition": False}]
        for replies in (
            [[]],
            [[dict(flat[0], positionAmt="0.001")]],
            [flat, [{"symbol": symbol}], [], {"dualSidePosition": False}],
            [flat, [], [{"symbol": symbol}], {"dualSidePosition": False}],
        ):
            client.request.side_effect = replies
            with pytest.raises(ValueError):
                await bot.replace_strategy(body)
        client.request.side_effect = ok
        bot.conflict_checker = lambda sym: "Tab 11 busy" if sym == symbol else None
        with pytest.raises(ValueError, match="Tab 11 busy"):
            await bot.replace_strategy(body)
        assert tab4.state == before
        tab4._save.assert_not_called()
        assert bot.state["strategy_id"] == STRATEGY_ID and bot.state["enabled"]
        bot.conflict_checker = conflict
        # Even a failure on the last durable write restores both previous states.
        orig_save = bot._save_state

        def fail_on_hold():
            if bot.state["strategy_id"] == h.ID:
                raise OSError("disk")
            orig_save()

        bot._save_state = fail_on_hold
        client.request.side_effect = ok
        with pytest.raises(OSError):
            await bot.replace_strategy(body)
        assert tab4.state == before
        assert BurstGbBot(client, state_path=path).state["enabled"]
        assert bot.state["strategy_id"] == STRATEGY_ID
        bot._save_state = orig_save
        client.request.side_effect = ok
        await bot.replace_strategy(body)
        assert (
            not tab4.state["enabled"] and not tab4.state["recovery_required"] and not tab4.state["tranches"]
        )
        assert tab4.state["execution_history"][0]["flat_reconciliation"]["record"] == row
        assert bot.state["strategy_id"] == h.ID and bot.state["enabled"]
        assert all(c.args[0] == "GET" for c in client.request.await_args_list)
        client.create_order.assert_not_awaited()
        client.set_leverage.assert_not_awaited()

    run_in_loop(run())
