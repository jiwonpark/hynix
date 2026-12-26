"""Proof for a single stopped Tab 4 entry. This module only reads Binance."""

import copy
import time
from decimal import Decimal


def candidate(bot):
    """An offer for user review, never evidence that a position closed."""
    if bot is None:
        return None
    s = bot.state
    if (
        s.get("enabled") is not False
        or s.get("recovery_required") is not True
        or s.get("pending_order") is not None
        or len(s.get("tranches") or []) != 1
        or "Exchange position differs from the bot's persisted fills" not in str(s.get("last_error"))
    ):
        return None
    row = s["tranches"][0]
    symbol = s["selected_symbol"]
    order = str(row.get("order_id") or "")
    if not order or row["side"] not in (-1, 1) or not float(row["qty"]) > 0:
        return None
    history = s["execution_history"]
    entries = [
        e
        for e in history
        if e.get("symbol") == symbol and e.get("event") == "ENTRY" and str(e.get("order_id")) == order
    ]
    if len(entries) != 1 or any(entries[0].get(k) != row[k] for k in ("time", "side", "qty", "price")):
        return None
    if entries[0].get("flat_reconciliation") or any(
        e.get("symbol") == symbol and str(e.get("entry_order_id")) == order for e in history
    ):
        return None
    return {"symbol": symbol, "order": order, "time": row["time"], "side": row["side"], "qty": row["qty"]}


async def prove_closed(bot, expected):
    if not expected or candidate(bot) != expected:
        raise ValueError("Tab 4 inventory changed. Refresh before reviewing it again.")
    symbol = expected["symbol"]
    # Require the entire entry and an exact return to zero in a complete window.
    start = int(expected["time"] * 1000) - 300000
    end = min(int(time.time() * 1000), start + 7 * 86400000 - 1)
    rows = await bot._fetch_user_trade_window(symbol, start, end)
    quantity = Decimal(str(expected["qty"])) * expected["side"]
    net = entry = Decimal(0)
    seen = set()
    fills = []
    for row in sorted(rows, key=lambda r: (int(r["time"]), int(r["id"]))):
        when, tid = int(row["time"]), str(row["id"])
        size = Decimal(str(row["qty"]))
        if (
            row["symbol"] != symbol
            or row.get("positionSide") != "BOTH"
            or tid in seen
            or not start <= when <= end
            or row["side"] not in ("BUY", "SELL")
            or not size.is_finite()
            or size <= 0
        ):
            raise ValueError("Ambiguous Tab 4 fill history")
        seen.add(tid)
        match = str(row["orderId"]) == expected["order"]
        if not match and not fills:
            continue
        delta = size if row["side"] == "BUY" else -size
        if match:
            if delta * quantity <= 0 or abs(when - expected["time"] * 1000) > 300000:
                raise ValueError("Entry fill does not match Tab 4")
            entry += delta
        net += delta
        fills.append({"id": tid, "time": when, "delta": str(delta), "order": str(row["orderId"])})
        if net == 0 and entry == quantity:
            break
    if net or entry != quantity:
        raise ValueError("No verified offset for the complete Tab 4 entry. Trading state unchanged.")
    result = await bot.client.request("GET", "/fapi/v2/positionRisk", {"symbol": symbol}, signed=True)
    if (
        not isinstance(result, list)
        or len(result) != 1
        or result[0].get("symbol") != symbol
        or result[0].get("positionSide") != "BOTH"
        or Decimal(str(result[0]["positionAmt"])) != 0
    ):
        raise ValueError("Binance has not confirmed a flat Tab 4 market")
    return {
        "record": copy.deepcopy(bot.state["tranches"][0]),
        "fills": fills,
        "verified_at": int(time.time()),
    }


def archive_state(bot, expected, proof):
    if candidate(bot) != expected or proof["record"] != bot.state["tranches"][0]:
        raise ValueError("Tab 4 changed during verification")
    state = copy.deepcopy(bot.state)
    # Preserve the original entry and proof without inventing a bot exit or P&L.
    for event in state["execution_history"]:
        if (
            event.get("event") == "ENTRY"
            and event.get("symbol") == expected["symbol"]
            and str(event.get("order_id")) == expected["order"]
        ):
            event["flat_reconciliation"] = proof
    state.update(
        tranches=[], recovery_required=False, execution_blocked=False, last_error=None, blocked_reason=None
    )
    return state
