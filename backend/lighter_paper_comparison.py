"""Forward-only portfolios for the quote classifier. No exchange/account access.

State shares the learner's atomic checkpoint, including its unresolved forecasts.
All forecasts are made before any portfolio sees the current book.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
import math
from typing import Any, Dict, Mapping, Optional

MODELS = ("adaptive", "anchor", "sequence_mlp", "frozen")
CLASS_NAMES = ("down", "flat", "up")
# Five-second BTC moves are usually fractions of a basis point to a few bps.
# Exact cutoffs belong to the bin nearer zero, including both flat boundaries.
FLAT_BPS = 0.20
MOVE_STATS_VERSION = 3
MOVE_EDGES_BPS = (-4, -2, -1, -0.5, -FLAT_BPS, FLAT_BPS, 0.5, 1, 2, 4)
MOVE_BUCKETS = tuple(
    {"key": (f"bps_lt_{high}" if low is None else f"bps_gt_{low}" if high is None
             else f"bps_{low}_to_{high}"), "low": low, "high": high}
    for low, high in zip((None, *MOVE_EDGES_BPS), (*MOVE_EDGES_BPS, None))
)
INITIAL_USD = 10_000.0
STAKE_USD = 100.0
WINDOW = 100
HISTORY = 60
TRADE_HISTORY = 30
CHART_INTERVAL_MS = 10_000
CHART_POINTS = 180
EQUITY_ARCHIVE_POINTS = 360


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
    return {bucket["key"]: {"samples": 0, "hits": 0, "misses": 0} for bucket in MOVE_BUCKETS}


def _move_coverage(group):
    return min((sum(row["samples"] for row in w["move_stats"].values())
                for w in group["models"].values()), default=0)


def _move_bucket(move_bps):
    try:
        value = float(move_bps)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    index = bisect_right(MOVE_EDGES_BPS, value) if value < 0 else bisect_left(MOVE_EDGES_BPS, value)
    return MOVE_BUCKETS[index]["key"]


def _record_move_result(wallet, move_bps, hit):
    key = _move_bucket(move_bps)
    if key is None:
        return
    row = wallet["move_stats"][key]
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
    changed = state.get("move_stats_version") != MOVE_STATS_VERSION
    keys = {bucket["key"] for bucket in MOVE_BUCKETS}
    repaired = False
    for group in (state, state.get("matched"), state.get("hybrid_matched")):
        if not group:
            continue
        # The old percentage totals cannot be split reliably. Only replay the
        # retained individual predictions, respecting the MLP enrollment time.
        targets = {}
        for name, wallet in group["models"].items():
            stats = wallet.get("move_stats")
            if (changed or not isinstance(stats, dict) or set(stats) != keys
                    or any(not isinstance(r, dict) or not {"samples", "hits", "misses"} <= r.keys()
                           for r in stats.values())):
                wallet["move_stats"] = _empty_move_stats()
                targets[name] = wallet
        if not targets:
            continue
        repaired = True
        for row in state.get("predictions", []):
            actual = row.get("actual")
            if actual not in (0, 1, 2) or row["time_ms"] < group["started_ms"]:
                continue
            if group is not state and not all(k in row for k in group["models"]):
                continue
            for name, wallet in targets.items():
                call = row.get(name)
                if isinstance(call, dict):
                    _record_move_result(wallet, row.get("move_bps"), int(call.get("class") == actual))
    if repaired:
        state["move_stats_version"] = MOVE_STATS_VERSION
        state["move_stats_seeded"] = True
    return repaired


def _scores():
    return {
        "scored": 0, "correct": 0, "brier_sum": 0.0, "recent": [],
        "class_stats": _empty_class_stats(), "move_stats": _empty_move_stats(),
        "direction_calls": 0, "direction_hits": 0,
    }


def _portfolio(timestamp_ms):
    return {
        "started_ms": timestamp_ms,
        "signals": 0, "entries": 0, "closed": 0, "wins": 0,
        "position": None, "trades": [], "realized": 0.0, "unrealized": 0.0,
        "equity": INITIAL_USD, "peak": INITIAL_USD, "max_drawdown": 0.0,
    }


def _wallet(timestamp_ms):
    return {**_scores(), **_portfolio(timestamp_ms)}


def _wallets(state):
    # A second execution policy is not a sixth five-second forecaster.
    if "hybrid_execution" not in state:
        return state["models"]
    return {**state["models"], "hybrid_multi": state["hybrid_execution"]["wallet"]}


def _enroll_multi(state, now):
    execution = state["hybrid_execution"] = {
        "wallet": _portfolio(now), "forecasts": 0, "eligible": 0, "by_horizon": {},
    }
    execution["baseline"] = {
        key: {k: w[k] for k in ("equity", "signals", "entries", "closed", "wins")}
        for key, w in _wallets(state).items()
    }


def _wallet_report(state, wallets):
    execution = state.get("hybrid_execution")
    if not execution:
        return None
    rows = {}
    for key, baseline in execution["baseline"].items():
        w = wallets[key]
        rows[key] = {
            **{k: w[k] - baseline[k] for k in ("signals", "entries", "closed", "wins")},
            "start_equity": baseline["equity"],
            "equity_change": (w["equity"] - baseline["equity"]
                              if w.get("marked_ms") == state["as_of_ms"] else None),
        }
    return {"started_ms": execution["wallet"]["started_ms"], "models": rows,
            "forecasts": execution["forecasts"], "eligible": execution["eligible"],
            "by_horizon": execution["by_horizon"]}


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
    state["matched"] = _cohort(models, timestamp_ms)


def _cohort(models, timestamp_ms):
    return {
        "started_ms": timestamp_ms, "scored": 0, "missed": 0, "moves": 0, "down": 0,
        "models": {key: {
            **_scores(), "up_down_hits": 0, "down_hits": 0, "start_equity": w["equity"],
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
    groups = [g for g in (state.get("matched"), state.get("hybrid_matched"))
              if g and row["time_ms"] >= g["started_ms"] and all(k in row for k in g["models"])]
    if label is None:
        state["missed"] += 1
        for group in groups:
            group["missed"] += 1
        return
    for group in groups:
        group["scored"] += 1
        group["moves"] += int(label != 1)
        if "down" in group:
            group["down"] += int(label == 0)
    for name, wallet in state["models"].items():
        call = row.get(name)
        if call is None:
            continue
        wallet.setdefault("scored", state["scored"])
        _score(wallet, call, label, move_bps)
        for group in groups:
            if name not in group["models"]:
                continue
            scores = group["models"][name]
            _score(scores, call, label, move_bps)
            if label != 1:
                down, _, up = call["probabilities"]
                hit = .5 if up == down else int((up > down) == (label == 2))
                scores["up_down_hits"] += hit
                if label == 0 and "down" in group:
                    scores["down_hits"] += hit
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
    scores = state.get("hybrid_matched", state.get("matched", state))["models"]
    return {
        "time_ms": state["as_of_ms"],
        "equity": {k: w["equity"] if w.get("marked_ms") == state["as_of_ms"] else None
                   for k, w in _wallets(state).items()},
        "accuracy": {k: _mean(w["recent"][-WINDOW:]) for k, w in scores.items()},
    }


def _archive_equity(state, point):
    """Keep real marks beyond the rolling score chart, with bounded storage."""
    history = state.setdefault("equity_archive", [])
    now = point["time_ms"]
    if history and now <= history[-1]["time_ms"]:
        return
    values = point["equity"]
    gap = bool(history and now - history[-1]["time_ms"] > 2 * CHART_INTERVAL_MS)
    history.append({"time_ms": now, "equity": dict(values), "gap": gap})
    if len(history) <= EQUITY_ARCHIVE_POINTS:
        return

    # Thin the most densely sampled spans first. Preserve the endpoints,
    # enrollment points and both sides of outages wherever possible.
    launches = {w.get("started_ms") for w in _wallets(state).values()}

    def priority(i):
        left, current, right = history[i-1], history[i], history[i+1]
        boundary = (current["gap"] or right["gap"]
                    or None in current["equity"].values())
        return (current["time_ms"] in launches, boundary, right["time_ms"] - left["time_ms"])

    removed = min(range(1, len(history)-1), key=priority)
    old = history.pop(removed)
    if old["gap"] or None in old["equity"].values():
        history[removed]["gap"] = True


def restore_equity_history(state, saved):
    """Backfill only older observations from the same paper session, once."""
    if (not state or state.get("equity_archive") or not state.get("curve")
            or not isinstance(saved, dict) or saved.get("started_ms") != state["started_ms"]):
        return False
    cutoff = state["curve"][0]["time_ms"]
    rows = {}
    for row in saved.get("curve", []):
        t = row["time_ms"]
        if not isinstance(t, int) or not state["started_ms"] <= t < cutoff:
            continue
        values = {}
        for name, wallet in _wallets(state).items():
            if t < wallet.get("started_ms", state["started_ms"]):
                continue
            v = row["equity"].get(name)
            if type(v) in (float, int) and math.isfinite(v):
                values[name] = v
            else:
                values[name] = None
        rows[t] = values
    for t in sorted(rows):
        _archive_equity(state, {"time_ms": t, "equity": rows[t]})
    return bool(rows)


def record(state, quote, forecasts, executable, horizon, lag):
    now = quote["timestamp_ms"]
    if "sequence_mlp" in forecasts:
        join_sequence_mlp(state, now)
    if "hybrid" in forecasts and "hybrid_matched" not in state:
        state["models"].setdefault("hybrid", _wallet(now))
        state["hybrid_matched"] = _cohort(state["models"], now)
    joined = "hybrid_multi" in forecasts and "hybrid_execution" not in state
    if joined:
        _enroll_multi(state, now)
    wallets = _wallets(state)
    # Even during a context warm-up or an unavailable forecast, mark and
    # close existing positions on the same book. Never synthesize a signal.
    for name in wallets.keys() - forecasts.keys():
        _mark(wallets[name], quote, 0, executable, horizon, lag)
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
        wallet = wallets[name]
        hold = call.get("horizon_ms", horizon)
        result = _mark(wallet, quote, call["action"], executable, hold, lag)
        call["execution"] = "edge" if edge_blocked and result is None else result
        if name == "hybrid_multi":
            execution = state["hybrid_execution"]
            execution["forecasts"] += 1
            execution["eligible"] += int(bool(call["raw_action"]))
            if call["action"]:
                counts = execution["by_horizon"].setdefault(str(hold), {"signals": 0, "entries": 0})
                counts["signals"] += 1
                if result == "filled":
                    counts["entries"] += 1
                    wallet["position"].update(horizon_ms=hold,
                                              expected_edge_bps=call["expected_edge_bps"])
    curve = state["curve"]
    if joined or not curve or now == state.get("hybrid_matched", state.get("matched", {})).get("started_ms") or now - curve[-1]["time_ms"] >= CHART_INTERVAL_MS:
        curve.append(_point(state))
        while len(curve) > CHART_POINTS:
            _archive_equity(state, curve.pop(0))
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


def _matched_report(state, pending, key_name="matched"):
    matched = state.get(key_name)
    if not matched:
        return None
    models = {}
    for key, scores in matched["models"].items():
        wallet = state["models"][key]
        down = matched.get("down", 0)
        up = matched["moves"] - down
        balanced = (.5 * (scores["down_hits"]/down + (scores["up_down_hits"]-scores["down_hits"])/up)
                    if down and up else None)
        models[key] = {
            "balanced_direction": balanced,
            **_public_scores(scores, matched["scored"]),
            "up_down_accuracy": scores["up_down_hits"] / matched["moves"] if matched["moves"] else None,
            "signals": wallet["signals"] - scores["start_signals"],
            "entries": wallet["entries"] - scores["start_entries"],
            "equity_change": (wallet["equity"] - scores["start_equity"]
                              if wallet.get("marked_ms") == state["as_of_ms"] else None),
        }
    return {
        **matched, "models": models,
        "pending": sum(all(k in p.get("comparison", {}) for k in matched["models"]) for p in pending),
        "move_stats_coverage": _move_coverage(matched),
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
    for name, wallet in _wallets(state).items():
        pos = wallet["position"]
        models[name] = {
            **(_public_scores(wallet, wallet.get("scored", state["scored"]))
               if name != "hybrid_multi" else {k: v for k, v in wallet.items() if k != "peak"}),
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
    return {
        "started_ms": state["started_ms"], "as_of_ms": state["as_of_ms"],
        "initial_usd": INITIAL_USD, "stake_usd": STAKE_USD, "window": WINDOW,
        "anchor_weights": state["anchor_weights"],
        "scored": state["scored"], "missed": state["missed"],
        "matched": _matched_report(state, pending, "hybrid_matched") or _matched_report(state, pending),
        "wallet_matched": _wallet_report(state, models),
        "mlp_matched": _matched_report(state, pending) if "hybrid_matched" in state else None,
        "class_stats_coverage": class_stats_coverage,
        "class_stats_seeded": bool(state.get("class_stats_seeded")),
        "move_stats_coverage": _move_coverage(state),
        "move_buckets_bps": list(MOVE_BUCKETS),
        "move_stats_seeded": bool(state.get("move_stats_seeded")),
        "pending": sum("comparison" in p for p in pending),
        "predictions": predictions, "models": models, "curve": curve,
        "equity_archive": state.get("equity_archive", []),
        "entry_signals": [
            {"time_ms": p["time_ms"], "model": name, "side": p[name]["action"],
             **({"horizon_ms": p[name]["horizon_ms"]} if name == "hybrid_multi" else {})}
            for p in predictions for name in models if name in p and p[name]["action"]
        ],
    }
