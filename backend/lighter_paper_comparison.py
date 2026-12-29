"""Forward-only portfolios for the quote classifier. No exchange/account access.

State shares the learner's atomic checkpoint, including its unresolved forecasts.
All forecasts are made before any portfolio sees the current book.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Mapping, Optional

MODELS = ("adaptive", "anchor", "sequence_mlp", "frozen")
CLASS_NAMES = ("down", "flat", "up")
# Realized moves are stored in basis points; the dashboard renders these as
# readable two-percentage-point ranges from -10% through +10%.
MOVE_STATS_VERSION = 2
MOVE_BUCKETS = (
    ("lte_-10", "≤ -10%"),
    ("-10_to_-8", "-10% to -8%"),
    ("-8_to_-6", "-8% to -6%"),
    ("-6_to_-4", "-6% to -4%"),
    ("-4_to_-2", "-4% to -2%"),
    ("-2_to_0", "-2% to 0%"),
    ("0_to_2", "0% to +2%"),
    ("2_to_4", "+2% to +4%"),
    ("4_to_6", "+4% to +6%"),
    ("6_to_8", "+6% to +8%"),
    ("8_to_10", "+8% to +10%"),
    ("gte_10", "≥ +10%"),
)
INITIAL_USD = 10_000.0
STAKE_USD = 100.0
WINDOW = 100
HISTORY = 60
TRADE_HISTORY = 30
CHART_INTERVAL_MS = 10_000
CHART_POINTS = 180


def _empty_class_stats():
    return {
        name: {"predicted": 0, "hits": 0, "misses": 0}
        for name in CLASS_NAMES
    }


def _class_stats_for(wallet):
    """Return the persisted per-predicted-class counters, repairing old state."""
    stats = wallet.get("class_stats")
    if not isinstance(stats, dict):
        stats = _empty_class_stats()
        wallet["class_stats"] = stats
    for name in CLASS_NAMES:
        row = stats.get(name)
        if not isinstance(row, dict):
            row = {}
            stats[name] = row
        row["predicted"] = int(row.get("predicted") or 0)
        row["hits"] = int(row.get("hits") or 0)
        row["misses"] = int(row.get("misses") or 0)
    return stats


def _record_class_result(wallet, call, hit):
    try:
        class_index = int(call.get("class"))
    except (AttributeError, TypeError, ValueError):
        return
    if not 0 <= class_index < len(CLASS_NAMES):
        return
    row = _class_stats_for(wallet)[CLASS_NAMES[class_index]]
    row["predicted"] += 1
    row["hits"] += int(hit)
    row["misses"] += int(not hit)


def _empty_move_stats():
    return {
        key: {"samples": 0, "hits": 0, "misses": 0}
        for key, _label in MOVE_BUCKETS
    }


def _move_stats_for(wallet):
    """Return realized-price-move counters, repairing old state in place."""
    stats = wallet.get("move_stats")
    if not isinstance(stats, dict):
        stats = _empty_move_stats()
        wallet["move_stats"] = stats
    for key, _label in MOVE_BUCKETS:
        row = stats.get(key)
        if not isinstance(row, dict):
            row = {}
            stats[key] = row
        row["samples"] = int(row.get("samples") or 0)
        row["hits"] = int(row.get("hits") or 0)
        row["misses"] = int(row.get("misses") or 0)
    return stats


def _move_bucket(move_bps):
    try:
        value = float(move_bps)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    # move_bps is basis points, so 2% is 200 bps.
    if value <= -1000.0:
        return "lte_-10"
    if value <= -800.0:
        return "-10_to_-8"
    if value <= -600.0:
        return "-8_to_-6"
    if value <= -400.0:
        return "-6_to_-4"
    if value <= -200.0:
        return "-4_to_-2"
    if value <= 0.0:
        return "-2_to_0"
    if value <= 200.0:
        return "0_to_2"
    if value <= 400.0:
        return "2_to_4"
    if value <= 600.0:
        return "4_to_6"
    if value <= 800.0:
        return "6_to_8"
    if value < 1000.0:
        return "8_to_10"
    return "gte_10"


def _record_move_result(wallet, move_bps, hit):
    key = _move_bucket(move_bps)
    if key is None:
        return
    row = _move_stats_for(wallet)[key]
    row["samples"] += 1
    row["hits"] += int(hit)
    row["misses"] += int(not hit)


def migrate_class_stats(state):
    """Add class counters to a legacy comparison without inventing old history."""
    if not state or not isinstance(state.get("models"), dict):
        return False
    missing = [k for k, w in state["models"].items() if not isinstance(w.get("class_stats"), dict)]
    if not missing:
        return False
    for wallet in state["models"].values():
        _class_stats_for(wallet)
    for row in state.get("predictions", []):
        actual = row.get("actual")
        if not isinstance(actual, int) or not 0 <= actual < len(CLASS_NAMES):
            continue
        for name in missing:
            call = row.get(name)
            if isinstance(call, dict):
                _record_class_result(state["models"][name], call, int(call.get("class") == actual))
    state["class_stats_seeded"] = True
    return True


def migrate_move_stats(state):
    """Rebuild realized-move counters using the bounded retained forecast tail."""
    if not state or not isinstance(state.get("models"), dict):
        return False
    version_changed = state.get("move_stats_version") != MOVE_STATS_VERSION
    missing = [
        name for name in state["models"]
        if not isinstance(state["models"].get(name, {}).get("move_stats"), dict)
    ]
    if version_changed:
        for wallet in state["models"].values():
            wallet["move_stats"] = _empty_move_stats()
        missing = list(state["models"])
        state["move_stats_version"] = MOVE_STATS_VERSION
    else:
        for wallet in state["models"].values():
            _move_stats_for(wallet)
    if not missing and not version_changed:
        return False
    for row in state.get("predictions", []):
        move_bps = row.get("move_bps")
        actual = row.get("actual")
        if move_bps is None or not isinstance(actual, int):
            continue
        for name in missing:
            call = row.get(name)
            if isinstance(call, dict):
                _record_move_result(state["models"][name], move_bps,
                                    int(call.get("class") == actual))
    state["move_stats_seeded"] = True
    return True


def _scores():
    return {
        "scored": 0, "correct": 0, "brier_sum": 0.0, "recent": [],
        "class_stats": _empty_class_stats(), "move_stats": _empty_move_stats(),
        "direction_calls": 0, "direction_hits": 0,
    }


def _wallet(timestamp_ms):
    return {
        **_scores(), "started_ms": timestamp_ms,
        "signals": 0, "entries": 0, "closed": 0, "wins": 0,
        "position": None, "trades": [], "realized": 0.0, "unrealized": 0.0,
        "equity": INITIAL_USD, "peak": INITIAL_USD, "max_drawdown": 0.0,
    }


def start(timestamp_ms, weights):
    return {
        "started_ms": timestamp_ms, "anchor_weights": weights,
        "move_stats_version": MOVE_STATS_VERSION,
        "scored": 0, "missed": 0, "predictions": [], "curve": [],
        "models": {name: _wallet(timestamp_ms) for name in MODELS},
    }


def join_sequence_mlp(state, timestamp_ms):
    """Open one forward-only comparison without resetting legacy wallets or weights."""
    if "matched" in state:
        return
    models = state["models"]
    if "sequence_mlp" not in models:
        models["sequence_mlp"] = _wallet(timestamp_ms)
    state["matched"] = {
        "started_ms": timestamp_ms, "scored": 0, "missed": 0, "moves": 0,
        "models": {key: {
            **_scores(), "up_down_hits": 0, "start_equity": w["equity"],
            "start_entries": w["entries"], "start_signals": w["signals"],
        } for key, w in models.items()},
    }


def _score(scores, call, label, move_bps):
    hit = int(call["class"] == label)
    scores["scored"] += 1
    scores["correct"] += hit
    _record_class_result(scores, call, hit)
    _record_move_result(scores, move_bps, hit)
    scores["brier_sum"] += sum((p - int(i == label)) ** 2
                               for i, p in enumerate(call["probabilities"]))
    scores["recent"].append(hit)
    del scores["recent"][:-2 * WINDOW]
    if call["action"]:
        scores["direction_calls"] += 1
        scores["direction_hits"] += hit


def resolve(state, sample, now, label=None, move_bps=None):
    # Pending forecasts inherited from a pre-dashboard checkpoint have no
    # matched starting prediction. They still train the original classifier.
    row = sample.get("comparison")
    if row is None or state is None:
        return
    row.update(resolved_ms=now, actual=label, move_bps=move_bps)
    state["predictions"].append(row)
    del state["predictions"][:-HISTORY]
    # Pre-upgrade pending calls still belong to their original wallets only.
    matched = state.get("matched")
    if matched and (row["time_ms"] < matched["started_ms"] or not all(k in row for k in MODELS)):
        matched = None
    if label is None:
        state["missed"] += 1
        if matched:
            matched["missed"] += 1
        return
    if matched:
        matched["scored"] += 1
        matched["moves"] += int(label != 1)
    for name, wallet in state["models"].items():
        call = row.get(name)
        if call is None:
            continue
        wallet.setdefault("scored", state["scored"])
        _score(wallet, call, label, move_bps)
        if matched:
            scores = matched["models"][name]
            _score(scores, call, label, move_bps)
            if label != 1:
                down, _, up = call["probabilities"]
                scores["up_down_hits"] += 0.5 if up == down else int((up > down) == (label == 2))
    state["scored"] += 1


def _exit_price(quote: Mapping[str, Any], position: Dict[str, Any]) -> Optional[float]:
    # Require the entire remaining size within observable depth. No invented
    # liquidity on a thin book, no re-use of a stale pre-outage price.
    remaining = position["qty"]
    cost = 0.0
    for price, size in quote["bids" if position["side"] > 0 else "asks"]:
        if size <= 0 or price <= 0:
            continue
        take = min(size, remaining)
        cost += take * price
        remaining -= take
        if remaining <= 0:
            return cost / position["qty"]
    return None


def _mark(wallet, quote, action, executable, horizon, lag):
    now = quote["timestamp_ms"]
    position = wallet["position"]
    if action:
        wallet["signals"] += 1
    if not executable:
        return "stale" if action else None
    if position:
        price = _exit_price(quote, position)
        if price is None:
            return "depth"
        wallet["unrealized"] = position["side"] * position["qty"] * (price - position["entry"])
        position.update(mark=price, marked_ms=now)
        if now >= position["due_ms"]:
            pnl = wallet["unrealized"]
            wallet["trades"].append({
                **position, "exit": price, "closed_ms": now, "pnl": pnl,
                "late": now > position["due_ms"] + lag,
            })
            del wallet["trades"][:-TRADE_HISTORY]
            wallet["realized"] += pnl
            wallet["unrealized"] = 0.0
            wallet["closed"] += 1
            wallet["wins"] += int(pnl > 0)
            wallet["position"] = None
    status = None
    if action and wallet["position"]:
        status = "occupied"
    elif action:
        available = INITIAL_USD + wallet["realized"]
        entry, size = quote["asks" if action > 0 else "bids"][0]
        qty = min(size, STAKE_USD / entry, available / entry)
        if qty <= 0:
            status = "capacity" if available <= 0 else "depth"
        else:
            # Size at the touch, reserve its full notional and immediately
            # mark at the cost of closing on the opposite side.
            position = {"side": action, "qty": qty, "entry": entry,
                        "opened_ms": now, "due_ms": now + horizon}
            mark = _exit_price(quote, position)
            if mark is None:
                status = "depth"
            else:
                wallet["entries"] += 1
                wallet["position"] = dict(position, mark=mark, marked_ms=now)
                wallet["unrealized"] = action * qty * (mark - entry)
                status = "filled"
    wallet["equity"] = INITIAL_USD + wallet["realized"] + wallet["unrealized"]
    wallet["peak"] = max(wallet["peak"], wallet["equity"])
    wallet["max_drawdown"] = max(wallet["max_drawdown"], wallet["peak"] - wallet["equity"])
    wallet["marked_ms"] = now
    return status


def _mean(values):
    return sum(values) / len(values) if values else None


def _point(state):
    scores = state.get("matched", state)["models"]
    return {
        "time_ms": state["as_of_ms"],
        "equity": {k: w["equity"] if w.get("marked_ms") == state["as_of_ms"] else None
                   for k, w in state["models"].items()},
        "accuracy": {k: _mean(w["recent"][-WINDOW:]) for k, w in scores.items()},
    }


def record(state, quote, forecasts, executable, horizon, lag):
    now = quote["timestamp_ms"]
    if "sequence_mlp" in forecasts:
        join_sequence_mlp(state, now)
    state["as_of_ms"] = now
    row = {"time_ms": now, "mid": quote["mid"], **forecasts}
    for name, call in forecasts.items():
        edge_blocked = bool(
            call.get("raw_action")
            and not call.get("action")
            and call.get("edge_filter_enabled")
            and call.get("edge_filter_passed") is False
        )
        # An entry veto must never prevent an existing mark or a due exit.
        result = _mark(state["models"][name], quote, call["action"], executable, horizon, lag)
        call["execution"] = "edge" if edge_blocked and result is None else result
    curve = state["curve"]
    if not curve or now == state.get("matched", {}).get("started_ms") or now - curve[-1]["time_ms"] >= CHART_INTERVAL_MS:
        curve.append(_point(state))
        del curve[:-CHART_POINTS]
    return row


def forecast_rows(state, pending):
    """Return newest first, including unresolved calls, within the model lock."""
    outstanding = [p["comparison"] for p in pending if "comparison" in p]
    return list(reversed(state["predictions"] + outstanding))[:HISTORY]


def _public_scores(scores, scored):
    recent = scores["recent"]
    directions = scores["direction_calls"]
    return {
        **{k: v for k, v in scores.items() if k not in ("recent", "brier_sum", "peak")},
        "scored": scored,
        "accuracy": scores["correct"] / scored if scored else None,
        "direction_accuracy": scores["direction_hits"] / directions if directions else None,
        "brier": scores["brier_sum"] / scored if scored else None,
        "recent_accuracy": _mean(recent[-WINDOW:]),
        "previous_accuracy": _mean(recent[:-WINDOW]) if len(recent) == 2 * WINDOW else None,
    }


def _matched_report(state, pending):
    matched = state.get("matched")
    if not matched:
        return None
    models = {}
    for key, scores in matched["models"].items():
        wallet = state["models"][key]
        models[key] = {
            **_public_scores(scores, matched["scored"]),
            "up_down_accuracy": scores["up_down_hits"] / matched["moves"] if matched["moves"] else None,
            "signals": wallet["signals"] - scores["start_signals"],
            "entries": wallet["entries"] - scores["start_entries"],
            "equity_change": (wallet["equity"] - scores["start_equity"]
                              if wallet.get("marked_ms") == state["as_of_ms"] else None),
        }
    return {
        **matched, "models": models,
        "pending": sum("sequence_mlp" in p.get("comparison", {}) for p in pending),
        "move_stats_coverage": matched["scored"],
    }


def report(state, pending):
    """Return a bounded snapshot. Caller owns the lock and copies for transport."""
    if not state:
        return None
    # Older checkpoints predate class-conditional counters. Seed the bounded
    # dashboard tail once so the new panels are useful immediately, while the
    # coverage field keeps the UI honest about history that cannot be rebuilt.
    migrate_class_stats(state)
    # Realized move buckets are similarly bounded for legacy checkpoints; new
    # observations are recorded continuously after this migration.
    migrate_move_stats(state)
    # The fast status poll carries one complete fallback frame. Historical
    # matrices go over the stream once, not in every dashboard response.
    predictions = forecast_rows(state, pending)
    predictions[1:] = [{k: v for k, v in row.items() if k != "trace"}
                       for row in predictions[1:]]
    models = {}
    for name, wallet in state["models"].items():
        pos = wallet["position"]
        models[name] = {
            **_public_scores(wallet, wallet.get("scored", state["scored"])),
            "started_ms": wallet.get("started_ms", state["started_ms"]),
            "available": INITIAL_USD + wallet["realized"] - (pos["qty"] * pos["entry"] if pos else 0),
        }
    curve = state["curve"][:]
    if not curve or curve[-1]["time_ms"] != state["as_of_ms"]:
        curve.append(_point(state))
    class_stats_coverage = min(
        (sum(row["predicted"] for row in _class_stats_for(wallet).values())
         for wallet in state["models"].values()),
        default=0,
    )
    move_stats_coverage = min(
        (sum(row["samples"] for row in _move_stats_for(wallet).values())
         for wallet in state["models"].values()),
        default=0,
    )
    return {
        "started_ms": state["started_ms"], "as_of_ms": state["as_of_ms"],
        "initial_usd": INITIAL_USD, "stake_usd": STAKE_USD, "window": WINDOW,
        "anchor_weights": state["anchor_weights"],
        "scored": state["scored"], "missed": state["missed"],
        "matched": _matched_report(state, pending),
        "class_stats_coverage": class_stats_coverage,
        "class_stats_seeded": bool(state.get("class_stats_seeded")),
        "move_stats_coverage": move_stats_coverage,
        "move_stats_seeded": bool(state.get("move_stats_seeded")),
        "pending": sum("comparison" in p for p in pending),
        "predictions": predictions, "models": models, "curve": curve,
        "entry_signals": [
            {"time_ms": p["time_ms"], "model": name, "side": p[name]["action"]}
            for p in predictions for name in MODELS if name in p and p[name]["action"]
        ],
    }
