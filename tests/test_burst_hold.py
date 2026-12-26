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


def test_replacement_gate_and_restart(tmp_path, monkeypatch):
    async def run():
        client = AsyncMock()
        state = tmp_path / "bot.json"
        bot = BurstGbBot(client, state_path=state)
        bot.state["enabled"] = True
        body = {
            "strategy_id": h.ID,
            "replace_strategy": STRATEGY_ID,
            "config": h.config(),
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
        client.request.side_effect = [[], [{"symbol": "XRPUSDT"}]]
        with pytest.raises(ValueError):
            await bot.replace_strategy(body)
        assert bot.state["strategy_id"] == STRATEGY_ID and bot.state["enabled"]
        client.request.side_effect = [[], [], {"dualSidePosition": False}]
        await bot.replace_strategy(body)
        assert bot.state["strategy_id"] == h.ID
        assert bot.state["enabled"] and not bot.state["positions"]
        loaded = BurstGbBot(client, state_path=state)
        assert loaded.state["strategy_id"] == h.ID and loaded.state["enabled"]
        assert "XRPUSDT" in loaded.state["config"]["enabled_coins"]
        assert "XRPUSDT" not in loaded.state["saved_configs"][STRATEGY_ID]["enabled_coins"]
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
            [flat, [{"symbol": symbol}]],
            [flat, [], [{"symbol": symbol}]],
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
