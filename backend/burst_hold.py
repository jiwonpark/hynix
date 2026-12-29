"""Hold · All idle hours (release_hold_pool). Signals and targets never read an account."""

import threading
import time
from functools import lru_cache

import numpy as np

from . import burst_gb_strategy as gb
from . import burst_turns as turns
from .burst_hold_build import channel, lag
from .burst_hold_feed import CACHE, SYMBOLS
from .burst_hold_inventory import cs

ID = "release_hold_pool"
IDS = (ID, turns.ID)
BASE = np.array([1.6, 0.8, 0.15, 0.15, 0.15, 0.15])
# Weekly folds retain the research clock, including across process restarts.
ANCHOR = (29428585 + 35) * 60
OPTIONS = {
    "pressure": ("Flow tilt", "flow_pct", 25, 0, 100),
    "inventory": ("Opposing inventory trim", "trim_pct", 50, 0, 100),
    "counter": ("Against weekly channel", "counter_pct", 10, 0, 100),
    "channel": ("Keep side matching channel", "channel_hours", 24, 2, 336),
    "learned": ("Keep positive hold value", "hold_min_bp", 0, -500, 500),
}
EXTRA = {
    "hold_hours": (24, 1, 72),
    "damage_pct": (25, 0, 100),
    "slow_hours": (168, 2, 336),
    "smooth_hours": (96, 1, 336),
    "xrp_pct": (25, 0, 100),
    "active_pct": (90, 0, 100),
    "budget": (3, 0.1, 5),
    "tolerance_pct": (10, 0, 50),
}


def config(raw=None):
    raw = raw or {}
    c = gb.normalize_config(raw)
    c["strategy_id"] = raw.get("strategy_id", ID)
    if c["strategy_id"] not in IDS:
        raise ValueError("Unknown Hold strategy")
    if c["strategy_id"] == turns.ID:
        turns.configure(c, raw)
    c["enabled_coins"] = [s for s in SYMBOLS if s in raw.get("enabled_coins", SYMBOLS)]
    for key, (_, param, value, lo, hi) in OPTIONS.items():
        c["use_" + key] = raw.get("use_" + key, True) is True
        c[param] = gb._clamp(raw.get(param, value), lo, hi, value)
    for param, (value, lo, hi) in EXTRA.items():
        c[param] = gb._clamp(raw.get(param, value), lo, hi, value)
    for key in ("hold_hours", "channel_hours", "slow_hours", "smooth_hours"):
        c[key] = int(c[key])
    return c


@lru_cache(1)
def read_panel(path, stamp):
    with np.load(path, allow_pickle=False) as blob:
        panel = dict(blob)
    t = panel["close_s"]
    if (
        len(t) < 220 * 24
        or np.any(np.diff(t) != 3600)
        or panel["price"].shape != (12 * (len(t) - 1) + 1, 6)
        or not all(np.isfinite(a).all() for a in panel.values())
    ):
        raise ValueError("Invalid Hold market history")
    return panel


_panel_lock = threading.Lock()


def current(at=None):
    path = CACHE / "panel.npz"
    # Concurrent cold reads of the same file otherwise both miss lru_cache
    # and each decompress the full 230-day panel.
    with _panel_lock:
        if not path.is_file():
            raise ValueError("Hold public market history has not loaded")
        panel = read_panel(path, path.stat().st_mtime_ns)
    stamp = int(time.time() if at is None else at) // 3600 * 3600
    if panel["close_s"][-1] != stamp:
        raise ValueError(
            "Hold data out of date, last completed hour " + gb.fmt_kst(int(panel["close_s"][-1]))
        )
    return panel


def breakouts(p, c):
    d = np.sign(p["r4"])
    mlp = p["prob"]
    confidence = mlp.mean(2)
    confidence[:, 3] = mlp[:, 3, 0]
    mask = np.broadcast_to([s in c["enabled_coins"] for s in SYMBOLS], d.shape).copy()
    if c["use_z4_gate"]:
        mask &= abs(p["z4"]) > c["z4_min"]
    if c["use_qr4_gate"]:
        mask &= p["qr4_raw"] > c["qr4_min"]
    if c["use_room_gate"]:
        mask &= d == p["room_sgn"]
    if c["use_ml_prob_gate"]:
        mask &= confidence >= c["ml_prob_min"]
    if c["direction_mode"] != "both":
        mask &= d == (1 if c["direction_mode"] == "long_only" else -1)
    signals = (d * mask).astype("i1")
    scaled = ((mlp - c["ml_p_floor"]) / c["ml_p_span"]).clip(c["ml_mult_min"], c["ml_mult_max"])
    mult = scaled.mean(2)
    mult[:, 3] = scaled[:, 3, 0]
    if not c["use_ml_sizing"]:
        mult[:] = 1
    vol = np.repeat(p["va5"][:, None], 6, axis=1)
    vol[:, 3] = np.maximum(0.15, np.sqrt(8760) * p["v1"]).mean(1)
    kelly = ((c["kelly_target_vol"] / vol) ** 2).clip(0.1, 2) if c["use_kelly_vol"] else np.ones_like(vol)
    size = 2.5 * kelly * mult * np.where(d > 0, p["r1_l"], p["r1_s"])
    tilt = c["flow_pct"] / 100 if c["use_pressure"] else 0
    weight = size * c["active_pct"] / 100 * (1 + tilt * d * p["pressure"])
    weight[:, 3] = size[:, 3] * c["xrp_pct"] / 100
    raw = np.rint(signals * weight.clip(max=c["per_coin_cap"]) * 1e4) / 1e4
    return signals, raw, confidence, mult, kelly


def campaigns(price, h, raw, inventory, c):
    # A second signal is always a marker, but cannot restart an active clock.
    active = np.zeros_like(raw, dtype=float)
    end = np.zeros_like(raw, dtype="i8")
    start = np.full_like(end, -1)
    trigger = np.zeros_like(end, dtype=bool)
    p = np.rint(price * 1.0e8).astype("i8")
    last = np.zeros(6, dtype="i8")
    for i, j in zip(*np.nonzero(raw)):
        a = h[i]
        if a < last[j]:
            continue
        stop = a + 12 * c["max_hold_hours"] if c["use_max_hold"] else len(p) + 1
        if c["use_take_profit"]:
            path = (p[a + 1 : stop + 1, j] - p[a, j]) * np.sign(raw[i, j])
            hits = np.flatnonzero(path * 1.0e6 >= round(c["tp_pct"] * 1.0e4) * int(p[a, j]))
            if len(hits):
                stop = a + 1 + hits[0]
        last[j] = stop
        sl = slice(i, h.searchsorted(stop))
        active[sl, j] = raw[i, j]
        start[sl, j] = i
        end[sl, j] = stop
        trigger[sl, j] = raw[i, j] * inventory[i, j] < 0
    active *= np.minimum(1, c["budget"] / np.maximum(1.0e-10, abs(active).sum(1, keepdims=True)))
    if c["use_inventory"]:
        active[trigger] *= 1 - c["trim_pct"] / 100
    return active, start, end, trigger


def channel_values(p, c):
    v = p["levels"]
    fast = channel(v, c["channel_hours"])
    weekly = channel(v, c["slow_hours"])
    integral = cs(weekly.astype(float))
    t = np.arange(len(v)) + 1
    return fast, -np.sign(integral[t] - integral[(t - c["smooth_hours"]).clip(min=0)])


def hold_features(p, active, core, fast, slow):
    t = np.arange(len(core))[:, None]
    j = np.arange(6)
    last = np.maximum.accumulate(np.where(active, t, 0), 0)
    side = np.sign(core[last, j])
    old = core[last, j] / BASE
    ret = np.tanh((p["levels"] - p["levels"][last, j]) / 50000.0)
    peer = ((core != 0).sum(1)[:, None] - (core != 0)) / 5
    prev = np.maximum.accumulate(np.where((core != 0) & (lag(core, 1) * core <= 0), t, 0), 0)
    ctx = np.stack(
        [
            side,
            old,
            np.log1p(t - last),
            np.log1p(last - prev),
            ret,
            side * ret,
            fast,
            slow,
            peer,
            np.sign(core).sum(1)[:, None] - np.sign(core),
            fast * side,
            slow * side,
            np.sign(fast).sum(1)[:, None] - np.sign(fast),
        ],
        axis=2,
    )
    return np.concatenate((ctx, p["context"]), axis=2), side


def labels(p, active, core, h, life):
    # Only matured outcomes can be selected at fit time. Price the value
    # of retaining an existing unit, including avoided reacquisition costs.
    n = len(active)
    t = np.arange(n)[:, None]
    next_call = np.minimum.accumulate(np.where(active, t, n)[::-1], 0)[::-1]
    end = np.minimum(next_call, t + life)
    ix = end.clip(max=n - 2)
    j = np.arange(6)
    q = np.pad(p["quotes"], ((0, 1), (0, 0), (0, 0)))
    paid = cs(p["funding"])[(h + 2).clip(max=len(p["funding"]))]
    side = np.array([1.0, -1.0])
    leave = q[ix, j]

    def cash(a):
        return (side - 0.0005) * a[:, :, ::-1]

    saved = np.where(core[ix, j, None] * side > 0, (side + 0.0005) * leave, cash(leave))
    payoff = (
        (saved - cash(q) - (paid[ix, j] - paid)[..., None] * side)
        * 1.0e4
        / q.mean(2, keepdims=True).clip(1.0e-12)
    )
    valid = (~active) & (end < n - 1) & (q.min(2) > 0) & (leave.min(2) > 0)
    return payoff.clip(-1500, 1500), end, valid


def hold_scores(p, active, core, fast, slow, h, c, first):
    life = c["hold_hours"]
    X, side = hold_features(p, active, core, fast, slow)
    y, end, valid = labels(p, active, core, h, life)
    valid &= side != 0
    n = len(active)
    t = np.arange(n)[:, None]
    events = np.full_like(active, -1, dtype="i8")
    for j in range(6):
        eligible = np.flatnonzero(~active[:, j] & (side[:, j] != 0) & (side[:, j] * fast[:, j] <= 0))
        stop = 0
        for i in eligible:
            if i >= stop:
                stop = end[i, j]
                events[i:stop, j] = i
    result = np.full((n, 6, 2), np.nan)
    offset = int((ANCHOR - p["close_s"][0]) // 3600) % 168
    for a in range(offset + 168 * 6, n, 168):
        if a + 168 + life <= first:
            continue
        i, j = np.where(valid & (t >= a - 180 * 24) & (t < a - 48) & (end <= a - 25))
        k, m = np.where((events == t) & (t >= a) & (t < a + 168))
        if not len(k) or not len(i):
            continue
        A = X[i, j]
        center = A.mean(0)
        sd = A.std(0).clip(min=1.0e-7)
        A -= center
        A /= sd
        target = y[i, j]
        Y = np.column_stack((target, np.maximum(0, -target)))
        coef = np.linalg.solve(A.T @ A + np.eye(A.shape[1]) * (0.2 * len(A)), A.T @ (Y - Y.mean(0)))
        v = ((X[k, m] - center) / sd) @ coef + Y.mean(0)
        result[k, m] = v[:, :2] - c["damage_pct"] / 100 * v[:, 2:].clip(min=0)
    return result[events, np.arange(6)] * np.where(events >= 0, 1.0, np.nan)[..., None]


def decide(p, c, days=7):
    h = np.arange(len(p["close_s"])) * 12
    signals, raw, prob, mult, kelly = breakouts(p, c)
    reference = signals
    confirmed = c["strategy_id"] == turns.ID
    if confirmed and not c["use_breakout"]:
        signals = np.zeros_like(signals)
        raw = np.zeros_like(raw)
    base, start, end, trim = campaigns(p["price"], h, raw, p["inventory"], c)
    active = base != 0
    fast, slow = channel_values(p, c)
    core = base.copy()
    if c["use_counter"]:
        core += active * slow * BASE * c["counter_pct"] / 100
    core[abs(core) < 1.0e-12] = 0.0
    first = max(0, len(h) - 24 * days)
    # Include the pre-window hold decisions needed by the supplemental clock.
    fit_first = max(0, first - 24 * 10) if confirmed else first
    scores = (
        hold_scores(p, active, core, fast, slow, h, c, fit_first)
        if c["use_learned"]
        else np.full((*core.shape, 2), np.nan)
    )
    keep = scores > c["hold_min_bp"]
    if c["use_channel"]:
        keep |= fast[..., None] * [1, -1] > 0
    keep[active] = False
    target = (core * c["risk_scale"]).clip(-c["per_coin_cap"], c["per_coin_cap"])
    # Never let a channel reversal override a user-selected direction limit.
    if c["direction_mode"] != "both":
        target[target * (1 if c["direction_mode"] == "long_only" else -1) < 0] = 0
    d = {
        "signals": signals,
        "raw": raw,
        "prob": prob,
        "mult": mult,
        "kelly": kelly,
        "base": base,
        "start": start,
        "end": end,
        "trim": trim,
        "fast": fast,
        "slow": slow,
        "scores": scores,
        "keep": keep,
        "target": target,
        "first": first,
    }
    if confirmed:
        longer = np.full_like(scores, np.nan)
        if c["use_long_vote"]:
            other = dict(c, hold_hours=c["long_vote_hours"])
            longer = hold_scores(p, active, core, fast, slow, h, other, fit_first)
        turns.combine(p, c, h, d, longer, reference)
    return d


def intent(d, i, j, step=0):
    target = d["target"][i, j] if i * 12 + step < d["end"][i, j] else 0.0
    return float(target), bool(d["keep"][i, j, 0]), bool(d["keep"][i, j, 1])


def signal_row(p, d, i, j):
    sym = SYMBOLS[j]
    side = int(d["signals"][i, j])
    t = int(p["close_s"][i])
    return {
        "symbol": sym,
        "coin": sym[:-4],
        "direction": side,
        "side": {1: "LONG", -1: "SHORT", 0: "WAIT"}[side],
        "price": float(p["C1"][i, j]),
        "time": t - 3600,
        "close_time": t,
        "time_kst": gb.fmt_kst(t),
        "z4": float(p["z4"][i, j]),
        "qr4": float(p["qr4_raw"][i, j]),
        "p_real": float(d["prob"][i, j]),
        "ml_mult": float(d["mult"][i, j]),
        "kelly_mult": float(d["kelly"][i, j]),
        "model_set": "Confirmed turns · GB + NN + ridge" if "extra" in d else "Hold · GB + NN + ridge",
        "setup": ("Turn" if "extra" in d and d["extra"][i, j] else "Breakout") if side else "Wait",
        "target_weight": float(d["target"][i, j]),
        "filled": False,
    }


def scanner(p, d, c, positions, source):
    result = {}
    i = len(p["close_s"]) - 1
    for j, sym in enumerate(SYMBOLS):
        e = signal_row(p, d, i, j)
        conditions = []
        side = int(np.sign(p["r4"][i, j]))

        def add(key, enable, passed, value, threshold, role="entry", conditions=conditions):
            status = (
                "OFF"
                if not c["use_" + enable]
                else "N/A"
                if passed is None
                else "PASS"
                if passed
                else "WAITING"
            )
            conditions.append(
                gb._cond(key, key, role, c["use_" + enable], status, str(value), str(threshold))
            )

        add("z4_gate", "z4_gate", abs(e["z4"]) > c["z4_min"], f"{e['z4']:+.2f}σ", c["z4_min"])
        add("qr4_gate", "qr4_gate", e["qr4"] > c["qr4_min"], f"{e['qr4']:.2f}×", c["qr4_min"])
        add(
            "room_gate",
            "room_gate",
            side != 0 and side == p["room_sgn"][i, j],
            int(p["room_sgn"][i, j]),
            "Direction",
        )
        add(
            "ml_prob_gate",
            "ml_prob_gate",
            e["p_real"] >= c["ml_prob_min"],
            f"{100 * e['p_real']:.2f}%",
            c["ml_prob_min"],
        )
        add("ml_sizing", "ml_sizing", True, f"{e['ml_mult']:.2f}×", "Clipped", "sizing")
        add("kelly_vol", "kelly_vol", True, f"{e['kelly_mult']:.2f}×", c["kelly_target_vol"], "sizing")
        k = int(d["start"][i, j])
        turn = "turn_side" in d and d["turn_side"][i, j] != 0
        active = k >= 0 and not turn
        pos = positions.get(sym)
        add(
            "pressure",
            "pressure",
            None if j == 3 else p["pressure"][i, j] != 0,
            "XRP exempt" if j == 3 else int(p["pressure"][i, j]),
            c["flow_pct"],
            "sizing",
        )
        add(
            "inventory",
            "inventory",
            bool(d["trim"][i, j]) if active else None,
            f"{p['inventory'][k if active else i, j]:+.3f}",
            "Opposing",
            "sizing",
        )
        add(
            "counter",
            "counter",
            bool(d["slow"][i, j]) if active else None,
            int(d["slow"][i, j]),
            c["counter_pct"],
            "sizing",
        )
        gain = 100 * np.sign(d["raw"][k, j]) * (e["price"] / p["C1"][k, j] - 1) if active else 0
        add(
            "tp_exit",
            "take_profit",
            gain >= c["tp_pct"] if active else None,
            f"{gain:+.2f}%" if active else "Idle",
            c["tp_pct"],
            "exit",
        )
        add(
            "max_hold_exit",
            "max_hold",
            i - k >= c["max_hold_hours"] if active else None,
            f"{i - k}h" if active else "Idle",
            c["max_hold_hours"],
            "exit",
        )
        ix = 0 if (pos or {}).get("side") == "LONG" else 1
        keep = d["scores"][i, j]
        check = bool(pos) and k < 0
        add(
            "channel",
            "channel",
            d["fast"][i, j] == 1 - 2 * ix if check else None,
            int(d["fast"][i, j]),
            "Matches position",
            "exit",
        )
        add(
            "learned",
            "learned",
            keep[ix] > c["hold_min_bp"] if check and np.isfinite(keep[ix]) else None,
            " / ".join(f"{v:.1f}" if np.isfinite(v) else "—" for v in keep),
            "Long / short bp",
            "exit",
        )
        if "extra" in d:
            move = 100 * d["turn_side"][i, j] * (e["price"] / p["C1"][k, j] - 1) if turn else 0
            turns.scan(c, d, j, add, check, ix, move, i - k if turn else -1)
        e.update(
            source=source,
            bar_close_s=e["close_time"],
            bar_open_s=e["time"],
            bar_close_kst=e["time_kst"],
            signal_label=e["side"],
            signal_dir=e["direction"],
            coin_enabled=sym in c["enabled_coins"],
            room_sgn=int(p["room_sgn"][i, j]),
            ofi4=float(p["ofi4"][i, j]),
            conditions=conditions,
            tracked_position=pos,
            keep_long=bool(d["keep"][i, j, 0]),
            keep_short=bool(d["keep"][i, j, 1]),
        )
        result[sym] = e
    return result


def desired(now, target, long_ok, short_ok, tolerance):
    """Signed equity fractions. Reversals must pass through zero."""
    if not target:
        return now if (long_ok if now > 0 else short_ok) else 0.0
    if now * target < 0:
        return 0.0
    if now * target > 0 and abs(target - now) <= abs(target) * tolerance / 100:
        return now
    return target


def replay(p, d, c, days, fee_bp):
    from .burst_gb_strategy import chart_series

    first = d["first"]
    n = len(p["close_s"])
    signals = [signal_row(p, d, i + first, j) for i, j in zip(*np.nonzero(d["signals"][first:]))]
    by_time = {(s["close_time"], s["symbol"]): s for s in signals}
    fee = fee_bp / 1e4
    cash = peak = 1000.0
    worst = 0.0
    pos = {}
    q = np.zeros(6)
    fills = {s: 0 for s in SYMBOLS}
    trades, curve = [], []
    weights = {s: [] for s in SYMBOLS}

    def record(sym, now, price, reason):
        a = pos[sym]
        direction = a["direction"]
        net = a["net"] + a["qty"] * (price - a["entry_price"])
        return {
            "symbol": sym,
            "side": a["side"],
            "direction": direction,
            "entry_time": a["time"] - 3600,
            "exit_time": now - 3600,
            "entry_kst": gb.fmt_kst(a["time"]),
            "exit_kst": gb.fmt_kst(now),
            "entry_price": a["entry_price"],
            "exit_price": price,
            "weight": a["weight"],
            "p_real": a["p_real"],
            "hold_hours": round((now - a["time"]) / 3600, 2),
            "exit_reason": reason,
            "fee_usd": a["fees"],
            "net_pnl_usd": net,
            "gross_return_pct": 100 * (price / a["entry_price"] - 1) * direction,
            "status": "OPEN" if reason == "OPEN" else "CLOSED",
        }

    for i in range(first, n):
        stamp = int(p["close_s"][i])
        t = 12 * i
        px = p["price"][t]
        equity = cash + float(q @ px)
        gross = abs(q * px).sum() / max(equity, 0.01)
        curve.append(
            {
                "time": stamp - 3600,
                "close_time": stamp,
                "equity": round(equity, 3),
                "gross": round(float(gross), 4),
                "dd_pct": 100 * (equity / peak - 1),
            }
        )
        for j, sym in enumerate(SYMBOLS):
            weights[sym].append(round(float(q[j] * px[j] / max(equity, 0.01)), 5))
        if i == n - 1:
            break
        for step in range(12):
            at = t + step
            price = p["price"][at]
            marked = cash + q @ price
            cap = max(0.0, c["max_gross_leverage"] * marked - abs(q * price).sum())
            for j, sym in enumerate(SYMBOLS):
                funding = float(q[j] * p["funding"][at, j])
                cash -= funding
                if sym in pos:
                    pos[sym]["net"] -= funding
                # A target from the previous completed 5m bar is executed now.
                if at == first * 12 or marked <= 0:
                    continue
                k, r = divmod(at - 1, 12)
                target, lok, sok = intent(d, k, j, r)
                # Mirror activation while flat. A signal before the replay
                # window cannot create a position or a synthetic entry marker.
                if not q[j] and d["start"][k, j] < first:
                    continue
                if r and (target or not q[j]):
                    continue
                current_weight = q[j] * price[j] / marked
                goal = desired(current_weight, target, lok, sok, c["tolerance_pct"])
                if goal == current_weight:
                    continue
                delta = goal * marked / price[j] - q[j]
                adding = delta * q[j] >= 0
                if adding:
                    delta = np.sign(delta) * min(abs(delta), cap / price[j])
                    cap -= abs(delta) * price[j]
                if abs(delta) < 1.0e-12:
                    continue
                now = stamp + step * 300
                fill = float(price[j])
                cost = float(abs(delta) * fill * fee)
                cash -= float(delta * fill) + cost
                fills[sym] += 1
                if sym not in pos:
                    pos[sym] = {
                        "time": now,
                        "qty": 0.0,
                        "entry_price": fill,
                        "weight": goal,
                        "net": 0.0,
                        "fees": 0.0,
                        "side": "LONG" if delta > 0 else "SHORT",
                        "direction": 1 if delta > 0 else -1,
                        "p_real": float(d["prob"][k, j]),
                    }
                a = pos[sym]
                a["net"] -= cost
                a["fees"] += cost
                if adding:
                    a["entry_price"] = float((q[j] * a["entry_price"] + delta * fill) / (q[j] + delta))
                    sig = by_time.get((int(p["close_s"][k]), sym))
                    if sig and d["start"][k, j] == k:
                        sig["filled"] = True
                else:
                    a["net"] -= float(delta * (fill - a["entry_price"]))
                q[j] += delta
                a["qty"] = float(q[j])
                if abs(q[j]) < 1.0e-12:
                    q[j] = 0.0
                    trades.append(record(sym, now, fill, "Reverse" if target else "Release"))
                    del pos[sym]
            marked = float(cash + q @ p["price"][at + 1])
            peak = max(peak, marked)
            worst = min(worst, marked / peak - 1)
            if marked <= 0:
                raise ValueError("Simulated equity exhausted")
    open_list = [record(s, stamp, float(px[j]), "OPEN") for j, s in enumerate(SYMBOLS) if s in pos]
    if abs(equity - 1000 - sum(x["net_pnl_usd"] for x in trades + open_list)) > 0.001:
        raise ValueError("Hold replay cash mismatch")
    lev = [a["gross"] for a in curve]
    count = n - first
    summary = {
        "days_requested": days,
        "bars_evaluated": count,
        "bars_with_exact_5m": count,
        "start_kst": gb.fmt_kst(p["close_s"][first] - 3600),
        "end_kst": gb.fmt_kst(stamp),
        "end_time_s": stamp,
        "initial_equity": 1000,
        "ending_equity": round(equity, 2),
        "net_return_pct": round(equity / 10 - 100, 3),
        "max_drawdown_pct": round(worst * 100, 3),
        "entry_signals_count": len(signals),
        "simulated_fills_count": sum(fills.values()),
        "fills_by_symbol": fills,
        "closed_trades": len(trades),
        "open_trades": len(pos),
        "win_rate_pct": round(100 * sum(x["net_pnl_usd"] > 0 for x in trades) / len(trades), 1)
        if trades
        else None,
        "avg_gross_leverage": round(float(np.mean(lev)), 3),
        "peak_gross_leverage": max(lev),
        "fee_bps": fee_bp,
        "model_sets_used": ["GB + NN · 28d inventory ridge · weekly hold ridge"],
        "live_only_note": "Paper starts flat. Uses 5m closes with a 5m delay, funding and fees. Live lot sizes, order book, margin, partial fills and reconciliation are excluded. Turn signals can differ from adjusted targets.",
    }
    return {
        "strategy_id": c["strategy_id"],
        "source": "PAPER",
        "config": c,
        "summary": summary,
        "entry_signals": signals,
        "trades": trades,
        "open_trades": open_list,
        "equity_curve": curve,
        "weights_by_sym": weights,
        "chart_bars": chart_series(dict(p, opens_s=p["close_s"] - 3600), first, n, SYMBOLS),
        "latest_paper_eval": scanner(p, d, c, pos, "PAPER"),
    }
