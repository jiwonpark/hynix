"""Confirmed turns · shared. Completed market inputs only, never account state."""

import numpy as np

from . import burst_gb_strategy as gb
from .burst_hold_build import lag
from .burst_hold_feed import SYMBOLS
from .burst_hold_inventory import cs

ID = "hold_frequency_retrace_one"
NAME = "Confirmed turns · shared"

# Toggle each setup and its filters separately. Price thresholds are gross moves
# from the signal close. The short trades use the opposite sign throughout.
SWITCHES = (
    "breakout", "quiet", "quiet_move", "quiet_volume", "pullback", "pullback_move",
    "turn_confirm", "pullback_confirm", "reversal", "reversal_move", "reversal_volume", "reversal_trend",
    "long_vote", "price_vote", "turn_tp", "turn_sl", "turn_timeout",
)
# Default, minimum, maximum. All lookbacks count completed hours or 5m bars.
FIELDS = {
    "breakout_pct": (99, 0, 100),
    "turn_pct": (10, 0.1, 100),
    "rms_hours": (168, 2, 720),
    "rms_floor_pct": (0.1, 0.001, 10),
    "volume_hours": (168, 2, 720),
    "quiet_min": (2, 0.01, 20),
    "quiet_max_volume": (1.5, 0.01, 100),
    "pullback_peers": (2, 1, 5),
    "turn_bars": (3, 1, 12),
    "pullback_bars": (3, 1, 12),
    "reversal_min": (1, 0.01, 20),
    "reversal_min_volume": (2, 0.01, 100),
    "trend_hours": (168, 1, 720),
    "long_vote_hours": (72, 1, 168),
    "long_vote_min_bp": (0, -500, 500),
    "price_vote_bars": (48, 1, 288),
    "turn_tp_pct": (0.6, 0.01, 50),
    "turn_sl_pct": (3, 0.01, 50),
    "turn_timeout_hours": (24, 1, 336),
}


def configure(c, raw):
    for key in SWITCHES:
        c["use_" + key] = raw.get("use_" + key, True) is True
    for key, (default, lo, hi) in FIELDS.items():
        v = gb._clamp(raw.get(key, default), lo, hi, default)
        c[key] = int(v) if key.endswith(("_hours", "_bars", "_peers")) else round(v, 5)


def average(x, periods):
    sums = cs(x)
    t = np.arange(1, len(sums))
    return (sums[t] - sums[(t - periods).clip(min=0)]) / np.minimum(t, periods)[:, None]


def entry_calls(p, c, h, primary, reference):
    """Signed votes. Store the same predicates that the scanner reports."""
    turnover = p.get("turnover_1h")
    if turnover is None or turnover.shape != primary.shape or not np.isfinite(turnover).all() or (turnover < 0).any():
        raise ValueError("Confirmed turns needs aligned hourly turnover")
    prices = p["price"]
    x = np.log(prices[h])
    r = x - lag(x, 1)
    r4 = x - lag(x, 4)
    rms = np.sqrt(lag(average(r * r, c["rms_hours"]), 4).clip(min=0))
    rms = rms.clip(min=c["rms_floor_pct"] / 100)
    volume = turnover / lag(average(turnover, c["volume_hours"]), 1).clip(min=1)
    # A disabled breakout setup can still supply observations of peer moves.
    breadth = lag(reference.sum(1, keepdims=True) - reference, 1)
    bounce = x - np.log(prices[(h - c["turn_bars"]).clip(min=0)])
    recovery = x - np.log(prices[(h - c["pullback_bars"]).clip(min=0)])
    trend = x - lag(x, c["trend_hours"])
    quiet = -np.sign(r)
    follow = np.sign(breadth)
    reversal = -np.sign(r4)
    checks = {}

    def gate(key, ok, values, threshold):
        checks[key] = (ok[-1], values[-1], threshold)
        return ok if c["use_" + key] else True

    confirm = gate("turn_confirm", quiet * bounce > 0, bounce * 100, "Opposes last hour")
    z = abs(r) / rms
    quiet *= gate("quiet_move", z > c["quiet_min"], z, f"> {c['quiet_min']} RMS")
    quiet *= gate("quiet_volume", volume < c["quiet_max_volume"], volume, f"< {c['quiet_max_volume']}×")
    quiet *= confirm
    follow *= gate("pullback_move", follow * r < 0, r * 100, "Against prior breadth")
    follow *= abs(breadth) >= c["pullback_peers"]
    follow *= gate("pullback_confirm", breadth * recovery > 0, recovery * 100, "Agrees with prior breadth")
    z4 = abs(r4) / (2 * rms)
    reversal *= r * r4 < 0
    reversal *= gate("reversal_move", z4 > c["reversal_min"], z4, f"> {c['reversal_min']} units")
    reversal *= gate("reversal_volume", volume > c["reversal_min_volume"], volume, f"> {c['reversal_min_volume']}×")
    reversal *= gate("reversal_trend", -r4 * trend > 0, trend * 100, "Against 4h move")

    eligible = np.broadcast_to([s in c["enabled_coins"] for s in SYMBOLS], primary.shape).copy()
    warm = max(c["rms_hours"] + 4, c["volume_hours"] + 1, c["trend_hours"])
    eligible[:warm] = False
    total = np.zeros_like(primary)
    for key, side, value, label in (
        ("quiet", quiet, r * 100, "Fade 1h"),
        ("pullback", follow, breadth, f"Net peers ≥ {c['pullback_peers']} in magnitude"),
        ("reversal", reversal, r4 * 100, "Fade 4h after 1h turn"),
    ):
        ok = eligible & (side != 0)
        if c["direction_mode"] != "both":
            ok &= side == (1 if c["direction_mode"] == "long_only" else -1)
        checks[key] = (ok[-1], value[-1], label)
        if c["use_" + key]:
            total += np.where(ok, side, 0).astype("i1")
    calls = np.where(primary == 0, np.sign(total), 0).astype("i1")
    return calls, checks


def retention(p, c, h, active, fast, scores, longer):
    r = np.diff(np.log(p["price"]), axis=0)
    sums = cs(r * abs(r))
    start = h - c["price_vote_bars"]
    price_vote = np.sign(sums[h] - sums[start.clip(min=0)])
    price_vote[start < 0] = 0
    votes = np.zeros_like(scores, dtype="i1")
    count = 0
    for key, yes in (
        ("learned", scores > c["hold_min_bp"]),
        ("long_vote", longer > c["long_vote_min_bp"]),
        ("price_vote", price_vote[..., None] * [1, -1] > 0),
    ):
        if c["use_" + key]:
            votes += yes
            count += 1
    keep = votes * 2 > count
    if c["use_channel"]:
        keep |= fast[..., None] * [1, -1] > 0
    keep[active] = False
    return keep, price_vote


def primary_clock(active, target, keep):
    """Only an uninterrupted permission following a primary request reserves a coin."""
    t = np.arange(len(active))[:, None]
    last = np.maximum.accumulate(np.where(active, t, -1), axis=0)
    side = np.sign(target[last.clip(min=0), np.arange(len(SYMBOLS))])
    allowed = ((side > 0) & keep[:, :, 0]) | ((side < 0) & keep[:, :, 1])
    off = np.maximum.accumulate(np.where(~active & ~allowed, t, -1), axis=0)
    return last > off


def hit(move, c):
    return ((c["use_turn_tp"] & (move >= c["turn_tp_pct"] / 100)) |
            (c["use_turn_sl"] & (move <= -c["turn_sl_pct"] / 100)))


def combine(p, c, h, d, longer, reference):
    """Schedule extra requests independently of fills. All targets refresh hourly."""
    active = d["base"] != 0
    keep, vote = retention(p, c, h, active, d["fast"], d["scores"], longer)
    primary = d["signals"]
    extra, checks = entry_calls(p, c, h, primary, reference)
    target = d["target"] * (c["breakout_pct"] / 100)
    busy = primary_clock(active, target, keep)
    keep[~busy] = False
    price = p["price"]
    directions = np.zeros_like(primary)
    until = np.zeros(len(SYMBOLS), dtype=int)
    for i, j in zip(*np.nonzero((extra != 0) & ~busy)):
        if i < until[j]:
            continue
        a = h[i]
        # The latest observed close is not an expiry. An unfinished request
        # must remain actionable in live mode until a real exit occurs.
        stop = a + 12 * c["turn_timeout_hours"] if c["use_turn_timeout"] else len(price) + 1
        end = h.searchsorted(stop)
        takeover = np.flatnonzero(busy[i:end, j])
        if takeover.size:
            stop = h[i + takeover[0]]
        move = (price[a + 1:stop + 1, j] / price[a, j] - 1) * extra[i, j]
        hits = np.flatnonzero(hit(move, c))
        if hits.size:
            stop = a + 1 + hits[0]
        until[j] = h.searchsorted(stop)
        span = slice(i, until[j])
        directions[span, j] = extra[i, j]
        d["start"][span, j] = i
        d["end"][span, j] = stop

    # Divide by fresh calls this hour, including calls without a fill, as
    # in row 257. Separately limit all outstanding extras to spare capacity.
    count = np.count_nonzero(extra, axis=1).clip(min=1)
    spare = (c["budget"] - abs(target).sum(1)).clip(min=0)
    available = spare / np.count_nonzero(directions, axis=1).clip(min=1)
    size = np.minimum(c["turn_pct"] * c["risk_scale"] / 100 / count, available)
    target += directions * size.clip(max=c["per_coin_cap"])[:, None]
    d.update(signals=primary + extra, primary=primary, extra=extra, turn_side=directions,
             turn_checks=checks, price_vote=vote, longer=longer, keep=keep, target=target)


def scan(c, d, j, add, check, ix, gain, age):
    for key, (ok, value, threshold) in d["turn_checks"].items():
        add(key, key, bool(ok[j]), f"{value[j]:+.3f}", threshold)
    add("breakout", "breakout", bool(d["primary"][-1, j]), int(d["primary"][-1, j]), "Original breakout")
    for key, threshold, passed, measured in (
        ("turn_tp", c["turn_tp_pct"], gain >= c["turn_tp_pct"], f"{gain:+.3f}%"),
        ("turn_sl", c["turn_sl_pct"], gain <= -c["turn_sl_pct"], f"{gain:+.3f}%"),
        ("turn_timeout", c["turn_timeout_hours"], age >= c["turn_timeout_hours"], f"{age}h"),
    ):
        add(key, key, passed if age >= 0 else None, measured if age >= 0 else "Idle", threshold, "exit")
    long = d["longer"][-1, j]
    add("long_vote", "long_vote", long[ix] > c["long_vote_min_bp"] if check and np.isfinite(long[ix]) else None,
        " / ".join(f"{v:.1f}" if np.isfinite(v) else "—" for v in long), c["long_vote_min_bp"], "exit")
    vote = d["price_vote"][-1, j]
    add("price_vote", "price_vote", vote == 1 - 2 * ix if check else None, int(vote), "Matches position", "exit")
