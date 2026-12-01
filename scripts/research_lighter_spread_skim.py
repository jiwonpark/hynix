"""Lighter ETH spread skim. The rule below was fixed before the tape was read.

Public Lighter ETH perpetual prints (market 0). A quote is allowed only when
the opposite touch printed within the age limit and the implied spread is
inside the quiet-book cap. The fresh side is the print just observed. The
paper order joins that price. In the shipped queue mode it fills only when a
later print trades through the price, which is the last-in-queue handicap.
The other side of the spread seen at the signal is the maker target. If that
target has not printed before the scratch deadline, the next print after the
300 ms taker delay is the scratch. Market fees default to the public schedule
of zero. Leverage scales the equity path and does not change the signal.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import time
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Sequence


MARKET_ID = 0
WINDOW_MS = 6 * 60 * 60 * 1000
API_BASE = "https://mainnet.zklighter.elliot.ai"


@dataclass
class SpreadSettings:
    max_spread_age_ms: int = 1000
    max_spread_bp: float = 3.0
    entry_rest_ms: int = 1000
    scratch_ms: int = 3000
    taker_delay_ms: int = 300
    join_delay_ms: int = 0
    queue_mode: str = "through"
    use_long: bool = True
    use_short: bool = True
    maker_fee_bps: float = 0.0
    taker_fee_bps: float = 0.0
    leverage: float = 1.0


def normalize_settings(raw: Optional[Dict[str, Any]] = None) -> SpreadSettings:
    base = SpreadSettings()
    incoming = raw or {}
    mode = str(incoming.get("queue_mode", base.queue_mode))
    if mode not in {"through", "touch"}:
        mode = "through"

    def num(name: str, low: float, high: float, digits: int = 4) -> float:
        try:
            value = float(incoming.get(name, getattr(base, name)))
        except (TypeError, ValueError):
            value = float(getattr(base, name))
        return round(min(high, max(low, value)), digits)

    def flag(name: str) -> bool:
        value = incoming.get(name, getattr(base, name))
        if isinstance(value, str):
            return value.strip().lower() not in {"0", "false", "off", "no"}
        return bool(value)

    return SpreadSettings(
        max_spread_age_ms=int(num("max_spread_age_ms", 0, 60_000, 0)),
        max_spread_bp=num("max_spread_bp", 0.01, 50),
        entry_rest_ms=int(num("entry_rest_ms", 0, 120_000, 0)),
        scratch_ms=int(num("scratch_ms", 0, 120_000, 0)),
        taker_delay_ms=int(num("taker_delay_ms", 0, 10_000, 0)),
        join_delay_ms=int(num("join_delay_ms", 0, 10_000, 0)),
        queue_mode=mode,
        use_long=flag("use_long"),
        use_short=flag("use_short"),
        maker_fee_bps=num("maker_fee_bps", 0, 50),
        taker_fee_bps=num("taker_fee_bps", 0, 50),
        leverage=num("leverage", 1, 5, 2),
    )


def parse_trades(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    trades = []
    for row in rows:
        try:
            trades.append({
                "time": int(row["time"] if "time" in row else row["timestamp"]),
                "price": float(row["price"] if "price" in row else row["p"]),
                "maker_ask": bool(row["maker_ask"]) if "maker_ask" in row else bool(row.get("is_maker_ask")),
                "trade_id": int(row.get("trade_id") or row.get("id") or 0),
            })
        except (KeyError, TypeError, ValueError):
            continue
    trades.sort(key=lambda item: (item["time"], item["trade_id"]))
    return [row for row in trades if row["price"] > 0 and row["time"] > 0]


def _quote_at(trades: Sequence[Dict[str, Any]], settings: SpreadSettings) -> List[Optional[Dict[str, float]]]:
    last_bid_time = None
    last_bid = None
    last_ask_time = None
    last_ask = None
    quotes: List[Optional[Dict[str, float]]] = []
    for trade in trades:
        if trade["maker_ask"]:
            last_ask_time = int(trade["time"])
            last_ask = float(trade["price"])
            opposite_time, bid, ask = last_bid_time, last_bid, last_ask
        else:
            last_bid_time = int(trade["time"])
            last_bid = float(trade["price"])
            opposite_time, bid, ask = last_ask_time, last_bid, last_ask
        quote = None
        if (
            opposite_time is not None
            and bid is not None
            and ask is not None
            and int(trade["time"]) - int(opposite_time) <= settings.max_spread_age_ms
            and ask > bid
        ):
            mid = (ask + bid) / 2.0
            spread_bp = (ask - bid) / mid * 10_000.0
            if 0 < spread_bp <= settings.max_spread_bp:
                quote = {"bid": bid, "ask": ask, "spread_bp": spread_bp}
        quotes.append(quote)
    return quotes


def evaluate_entry_signals(
    trades: Sequence[Dict[str, Any]],
    settings: SpreadSettings,
) -> List[Dict[str, Any]]:
    if not settings.use_long and not settings.use_short:
        return []
    signals = []
    for index, (trade, quote) in enumerate(zip(trades, _quote_at(trades, settings))):
        if quote is None:
            continue
        side = -1 if trade["maker_ask"] else 1
        if side == 1 and not settings.use_long:
            continue
        if side == -1 and not settings.use_short:
            continue
        signals.append({
            "signal_index": index,
            "time": int(trade["time"]),
            "side": side,
            "limit": quote["ask"] if side == -1 else quote["bid"],
            "target": quote["bid"] if side == -1 else quote["ask"],
            "spread_bp": quote["spread_bp"],
        })
    return signals


def _crossed(price: float, limit: float, side: int, mode: str) -> bool:
    if mode == "touch":
        return price <= limit if side == 1 else price >= limit
    return price < limit if side == 1 else price > limit


def _entry_hit(trade: Dict[str, Any], order: Dict[str, Any], mode: str) -> bool:
    sell = not trade["maker_ask"]
    if order["side"] == 1:
        return sell and _crossed(float(trade["price"]), float(order["limit"]), 1, mode)
    return (not sell) and _crossed(float(trade["price"]), float(order["limit"]), -1, mode)


def _target_hit(trade: Dict[str, Any], position: Dict[str, Any], mode: str) -> bool:
    buy = bool(trade["maker_ask"])
    if position["side"] == 1:
        return buy and _crossed(float(trade["price"]), float(position["target"]), -1, mode)
    return (not buy) and _crossed(float(trade["price"]), float(position["target"]), 1, mode)


def simulate(
    trades: Sequence[Dict[str, Any]],
    settings: SpreadSettings,
) -> Dict[str, Any]:
    signals = evaluate_entry_signals(trades, settings)
    by_index = {int(signal["signal_index"]): signal for signal in signals}
    fills: List[Dict[str, Any]] = []
    equity = 1.0
    peak = 1.0
    max_drawdown = 0.0
    gross_profit = 0.0
    gross_loss = 0.0
    pending: Optional[Dict[str, Any]] = None
    position: Optional[Dict[str, Any]] = None

    def close(exit_index: int, exit_price: float, reason: str, exit_kind: str) -> None:
        nonlocal equity, peak, max_drawdown, gross_profit, gross_loss, position
        assert position is not None
        side = int(position["side"])
        entry_price = float(position["entry_price"])
        fee_bps = settings.maker_fee_bps + (settings.maker_fee_bps if exit_kind == "maker" else settings.taker_fee_bps)
        net_return = side * (exit_price / entry_price - 1.0) - fee_bps / 10_000.0
        applied = settings.leverage * net_return
        starting = equity
        equity = max(0.0, starting * (1.0 + applied))
        dollar = equity - starting
        gross_profit += max(0.0, dollar)
        gross_loss += max(0.0, -dollar)
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - equity) / peak)
        fills.append({
            "signal_index": int(position["signal_index"]),
            "entry_index": int(position["entry_index"]),
            "exit_index": exit_index,
            "side": side,
            "entry_time": int(position["entry_time"]),
            "exit_time": int(trades[exit_index]["time"]),
            "entry_price": entry_price,
            "exit_price": float(exit_price),
            "spread_bp": float(position["spread_bp"]),
            "gross_return": side * (exit_price / entry_price - 1.0),
            "net_return": net_return,
            "equity_return": applied,
            "reason": reason,
            "equity": equity,
        })
        position = None

    for index, trade in enumerate(trades):
        if position is not None:
            deadline = int(position["entry_time"]) + settings.scratch_ms + settings.taker_delay_ms
            if int(trade["time"]) >= deadline:
                close(index, float(trade["price"]), "scratch", "taker")
            elif _target_hit(trade, position, settings.queue_mode):
                close(index, float(position["target"]), "target", "maker")
        elif pending is not None:
            if int(trade["time"]) > int(pending["expire"]):
                pending = None
            elif int(trade["time"]) >= int(pending["live"]) and _entry_hit(trade, pending, settings.queue_mode):
                position = {
                    "signal_index": int(pending["signal_index"]),
                    "entry_index": index,
                    "side": int(pending["side"]),
                    "entry_price": float(pending["limit"]),
                    "target": float(pending["target"]),
                    "entry_time": int(trade["time"]),
                    "spread_bp": float(pending["spread_bp"]),
                }
                pending = None
        signal = by_index.get(index)
        if signal is not None and position is None and pending is None and equity > 0:
            pending = {
                **signal,
                "live": int(signal["time"]) + settings.join_delay_ms,
                "expire": int(signal["time"]) + settings.join_delay_ms + settings.entry_rest_ms,
            }
    if position is not None and trades:
        close(len(trades) - 1, float(trades[-1]["price"]), "data_end", "taker")
    return {
        "signals": signals,
        "trades": fills,
        "summary": summarize(trades, signals, fills, equity, max_drawdown, gross_profit, gross_loss),
    }


def summarize(
    trades: Sequence[Dict[str, Any]],
    signals: Sequence[Dict[str, Any]],
    fills: Sequence[Dict[str, Any]],
    equity: float,
    max_drawdown: float,
    gross_profit: float,
    gross_loss: float,
) -> Dict[str, Any]:
    if len(trades) >= 2:
        span_ms = max(1, int(trades[-1]["time"]) - int(trades[0]["time"]))
    else:
        span_ms = 1
    days = span_ms / 86_400_000.0
    nets = [float(row["net_return"]) * 10_000.0 for row in fills]
    grosses = [float(row["gross_return"]) * 10_000.0 for row in fills]
    wins = sum(1 for row in fills if float(row["net_return"]) > 0)
    targets = sum(1 for row in fills if row["reason"] == "target")
    scratches = sum(1 for row in fills if row["reason"] == "scratch")
    return {
        "prints": len(trades),
        "entry_signals": len(signals),
        "trades": len(fills),
        "wins": wins,
        "targets": targets,
        "scratches": scratches,
        "win_rate_pct": (wins / len(fills) * 100.0) if fills else None,
        "return_pct": (equity - 1.0) * 100.0,
        "max_drawdown_pct": max_drawdown * 100.0,
        "profit_factor": (gross_profit / gross_loss) if gross_loss > 0 else (None if gross_profit > 0 else 0.0),
        "mean_net_bps": (sum(nets) / len(nets)) if nets else 0.0,
        "mean_gross_bps": (sum(grosses) / len(grosses)) if grosses else 0.0,
        "trades_per_day": (len(fills) / days) if days else 0.0,
        "days": days,
        "span_ms": span_ms,
    }


def perfect_ceiling(spread_bp: float, trips_per_day: float, days: float, leverage: float) -> Optional[float]:
    step = leverage * (spread_bp / 10_000.0)
    count = trips_per_day * days
    if step <= -1 or count < 0:
        return None
    return (1.0 + step) ** count - 1.0


def _median(values: Sequence[float]) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def _hour_rows(fills: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    buckets: Dict[int, List[Dict[str, Any]]] = {}
    for row in fills:
        hour = int(row["entry_time"]) // 3_600_000 * 3_600_000
        buckets.setdefault(hour, []).append(row)
    rows = []
    for hour in sorted(buckets):
        group = buckets[hour]
        nets = [float(row["net_return"]) * 10_000.0 for row in group]
        equity = 1.0
        for item in group:
            equity *= 1.0 + float(item["equity_return"])
        rows.append({
            "hour_ms": hour,
            "trades": len(group),
            "mean_net_bps": sum(nets) / len(nets),
            "return_pct": (equity - 1.0) * 100.0,
        })
    return rows


def build_artifact(
    raw_trades: Sequence[Dict[str, Any]],
    settings: SpreadSettings,
    market: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    trades = parse_trades(raw_trades)
    result = simulate(trades, settings)
    summary = result["summary"]
    spreads = [float(row["spread_bp"]) for row in result["signals"]]
    median_spread = _median(spreads)
    ceiling = None if median_spread is None else perfect_ceiling(median_spread, 100, 30, 5)
    hours = _hour_rows(result["trades"])
    positive_hours = sum(1 for row in hours if row["mean_net_bps"] > 0)
    start = int(trades[0]["time"]) if trades else None
    end = int(trades[-1]["time"]) if trades else None
    maker = float((market or {}).get("maker_fee_bps", settings.maker_fee_bps))
    taker = float((market or {}).get("taker_fee_bps", settings.taker_fee_bps))
    span = "The downloaded window has no prints."
    if start is not None and end is not None:
        span = (
            f"Public prints {start} to {end} ms, "
            f"{summary['days'] * 24:.2f} hours."
        )
    disclosure = (
        f"Pre-specified Lighter ETH spread skim. {span} "
        f"{summary['entry_signals']} signals, {summary['trades']} fills, "
        f"mean {summary['mean_net_bps']:+.2f} bp after the public market fee "
        f"({maker:.2f} maker / {taker:.2f} taker bp) at {settings.leverage:.2f}x. "
        f"{positive_hours} of {len(hours)} hours in this tape had a positive average fill. "
        "A resting quote fills only when a later print trades through its price. "
        "The perfect-fill ceiling is arithmetic and is not this replay. "
        "This tape is the downloaded public window, not a six-month holdout. "
        "Research evidence, not a live order path."
    )
    return {
        "schema_version": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "status": "RESEARCH_ONLY",
        "symbol": "ETH",
        "market_id": MARKET_ID,
        "venue": "Lighter ETH perpetual, public trades. Standard market schedule is read from order book details.",
        "strategy": {
            "name": "Lighter ETH spread skim",
            "architecture": "explicit_rule",
            "trainable_parameters": 0,
            "queue": "through",
            "selection": "Age, spread cap, rest, scratch, and delay were fixed before this tape was scored.",
        },
        "backtest_defaults": asdict(settings),
        "market": market or {},
        "performance": summary,
        "hours": hours,
        "ceiling": {
            "label": "Perfect-fill arithmetic, not the replay",
            "spread_bp": median_spread,
            "trips_per_day": 100,
            "days": 30,
            "leverage": 5,
            "return_pct": None if ceiling is None else ceiling * 100.0,
        },
        "disclosure": disclosure,
        "prints": [[int(row["time"]), row["price"], 1 if row["maker_ask"] else 0, int(row["trade_id"])] for row in trades],
    }


def _get_json(path: str, params: Dict[str, Any]) -> Dict[str, Any]:
    url = API_BASE + path + "?" + urllib.parse.urlencode(params)
    last_error: Optional[Exception] = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                return json.loads(response.read().decode())
        except Exception as exc:  # noqa: BLE001 - retry the public endpoint
            last_error = exc
            time.sleep(0.4 * (attempt + 1))
    raise RuntimeError(f"Lighter request failed for {path}: {last_error}")


def fetch_market() -> Dict[str, Any]:
    payload = _get_json("/api/v1/orderBookDetails", {"market_id": MARKET_ID})
    detail = (payload.get("order_book_details") or [{}])[0]
    maker = float(detail.get("maker_fee") or 0.0) * 10_000.0
    taker = float(detail.get("taker_fee") or 0.0) * 10_000.0
    return {
        "symbol": detail.get("symbol") or "ETH",
        "market_id": MARKET_ID,
        "maker_fee_bps": maker,
        "taker_fee_bps": taker,
        "min_base_amount": detail.get("min_base_amount"),
        "last_trade_price": detail.get("last_trade_price"),
    }


def fetch_trades(window_ms: int = WINDOW_MS) -> List[Dict[str, Any]]:
    params: Dict[str, Any] = {
        "market_id": MARKET_ID,
        "limit": 100,
        "sort_by": "timestamp",
        "sort_dir": "desc",
    }
    rows: List[Dict[str, Any]] = []
    newest: Optional[int] = None
    cursor = None
    pages = 0
    while pages < 20000:
        if cursor:
            params["cursor"] = cursor
        payload = _get_json("/api/v1/trades", params)
        batch = payload.get("trades") or []
        pages += 1
        if not batch:
            break
        for row in batch:
            stamp = int(row.get("timestamp") or 0)
            newest = stamp if newest is None else max(newest, stamp)
            if newest is not None and newest - stamp > window_ms:
                return rows
            rows.append(row)
        cursor = payload.get("next_cursor")
        if not cursor:
            break
        if pages % 50 == 0:
            print(f"pages={pages} prints={len(rows)}", flush=True)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Score the pre-specified Lighter ETH spread skim")
    parser.add_argument("--output", required=True)
    parser.add_argument("--window-hours", type=float, default=6.0)
    args = parser.parse_args()
    settings = normalize_settings()
    market = fetch_market()
    settings.maker_fee_bps = float(market["maker_fee_bps"])
    settings.taker_fee_bps = float(market["taker_fee_bps"])
    raw = fetch_trades(int(args.window_hours * 3_600_000))
    artifact = build_artifact(raw, settings, market)
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(artifact, handle, separators=(",", ":"))
    summary = artifact["performance"]
    print(
        f"prints={summary['prints']} signals={summary['entry_signals']} "
        f"fills={summary['trades']} mean={summary['mean_net_bps']:.2f} "
        f"return={summary['return_pct']:.2f} output={args.output}"
    )


if __name__ == "__main__":
    main()
