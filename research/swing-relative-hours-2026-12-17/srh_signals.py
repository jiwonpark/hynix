"""Scale- and account-independent hourly adjacent SMA signals for swing-relative-hours.

Reads ONLY completed perpetual close prices via four_state.perp. Never imports
any execution engine, balance, position, filter, or taker-tape module.
"""
import csv
import gzip
import hashlib
import os
import sys
from pathlib import Path
import numpy as np
import pandas as pd

import four_state as raw

BASE = Path(__file__).resolve().parent
STUDY_ROOT = Path(os.environ["STUDY_ROOT"])
COINS = ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE"]
FIXED = ["older", "middle", "recent"]
FAST = [2, 4, 8, 16, 32, 64, 128]
SCALES = [("g4", 4.0), ("g1", 1.0)]
WINDOWS = {
    "older": (raw.old, 700),
    "middle": (raw.start + 30 * raw.D, 335),
    "recent": (raw.end - 365 * raw.D, 360),
}


def load_hourly_perp():
    """Load contiguous 5m perp closes, verify daily digests, sample exact 1h closes."""
    ref = pd.read_csv(STUDY_ROOT / "swing-macd-slices" / "sources.csv")
    common_t = None
    marks_list = []
    for coin in COINS:
        a, x = raw.perp(coin, True)
        b, y = raw.perp(coin, False)
        assert a[-1] + 5 == b[0], f"{coin}: gap between early and late archive"
        times = np.r_[a, b]
        vals = np.r_[x, y]
        assert np.all(np.diff(times) == 5) and times[0] % 5 == 0 and times[-1] == raw.end
        cells = vals * 1.0e8
        marks = np.rint(cells).astype("i8")
        assert np.max(np.abs(cells - marks)) < 0.005 and marks.min() > 0
        assert sum(map(int, marks)) < 2**63
        daily = times % 1440 == 0
        digest = ref[(ref.source == "perp") & (ref.coin == coin)].digest.item()
        actual = hashlib.sha256(times[daily].tobytes() + vals[daily].tobytes()).hexdigest()
        assert actual == digest, f"{coin}: daily digest mismatch"
        if common_t is None:
            common_t = times
        else:
            assert np.array_equal(common_t, times), f"{coin}: timestamp grid mismatch"
        marks_list.append(marks)
        print(f"loaded {coin}: {len(times)} 5m bars, digest OK", flush=True)
    hmask = common_t % 60 == 0
    htimes = common_t[hmask]
    assert np.all(np.diff(htimes) == 60)
    hmarks = np.column_stack([m[hmask] for m in marks_list])  # (T, 6) int64
    return htimes, hmarks


def raw_votes_int(marks_1d):
    """Exact integer persistent SMA(n, 2n) votes for one coin: shape (T, 7) int8."""
    sums = np.r_[np.int64(0), marks_1d.cumsum()]
    votes = np.zeros((len(marks_1d), len(FAST)), "i1")
    for j, n in enumerate(FAST):
        last = sums[n:] - sums[:-n]
        gap = last[n:] - last[:-n]
        signs = np.sign(gap).astype("i1")
        loc = np.maximum.accumulate(np.where(signs != 0, np.arange(len(signs)), -1))
        votes[2 * n - 1 :, j] = np.where(loc < 0, 0, signs[loc])
    return votes


def check_direct_sums(marks_1d, side, indices):
    """Independent direct integer sum audit walking back through exact ties."""
    for a in indices:
        for j, n in enumerate(FAST):
            k = int(a) + 1
            sign = 0
            while k >= 2 * n and sign == 0:
                left = sum(map(int, marks_1d[k - 2 * n : k - n]))
                right = sum(map(int, marks_1d[k - n : k]))
                sign = int(right > left) - int(right < left)
                k -= 1
            assert side[a, j] == sign, f"direct sum mismatch at {a}, n={n}: {side[a,j]} vs {sign}"


def relative_ratio_votes(hmarks):
    """Persistent SMA(n, 2n) votes on P_j / I_t, where I_t is equal-weight geometric index.

    Returns (T, 6, 7) int8. Uses only closes <= t (strictly causal).
    """
    logp = np.log(hmarks.astype("f8"))
    log_rel = logp - logp.mean(axis=1, keepdims=True)
    # Center by initial row only for numerical scale; ratio SMA_n/SMA_2n is invariant.
    rel = np.exp(log_rel - log_rel[0:1])
    T, C = rel.shape
    votes = np.zeros((T, C, len(FAST)), "i1")
    # Compute rolling sums explicitly without cumulative float cancellation drift.
    # For truncation bit-identity, use pandas rolling or direct strided sum;
    # here n <= 128 so strided view / cumulative difference on float64: use sliding_window_view
    # summed along the last axis so every bar depends ONLY on [t-n+1 .. t]!
    from numpy.lib.stride_tricks import sliding_window_view

    for j, n in enumerate(FAST):
        win = sliding_window_view(rel, n, axis=0)  # (T - n + 1, C, n)
        rs = win.sum(axis=-1)  # (T - n + 1, C)
        gap = rs[n:] - rs[:-n]  # (T - 2n + 1, C)
        signs = np.sign(gap).astype("i1")
        for c in range(C):
            sc = signs[:, c]
            loc = np.maximum.accumulate(np.where(sc != 0, np.arange(len(sc)), -1))
            votes[2 * n - 1 :, c, j] = np.where(loc < 0, 0, sc[loc])
    return votes


def relative_spread_rank(hmarks):
    """Top-3 (+1) / bottom-3 (-1) by causal log(SMA_n(P_j) / SMA_{2n}(P_j)).

    Ties broken deterministically by coin index 0..5. Returns (T, 6, 7) int8.
    """
    T, C = hmarks.shape
    assert C == 6
    sums = np.vstack([np.zeros((1, C), "i8"), hmarks.cumsum(axis=0)])
    out = np.zeros((T, C, len(FAST)), "i1")
    for j, n in enumerate(FAST):
        last_n = (sums[n:] - sums[:-n]).astype("f8")  # (T - n + 1, C)
        prev_n = last_n[:-n]
        curr_n = last_n[n:]
        # log(SMA_n / SMA_2n) = log(2 * curr_n / (curr_n + prev_n))
        spread = np.log(2.0 * curr_n / (curr_n + prev_n))
        # Descending order, ties broken by smaller coin index (mergesort is stable).
        order = np.argsort(-spread, axis=1, kind="mergesort")
        slot = np.empty_like(order, dtype="i1")
        rows = np.arange(len(order))[:, None]
        slot[rows, order[:, :3]] = 1
        slot[rows, order[:, 3:]] = -1
        out[2 * n - 1 :, :, j] = slot
    return out


def compute_weights(rv, qv, uv):
    """Map panel votes (N, 6, 7) int8 to 46 target weight matrices (N, 6) float64."""
    assert rv.shape == qv.shape == uv.shape and rv.shape[1:] == (6, 7)
    assert (np.abs(rv) == 1).all() and (np.abs(qv) == 1).all() and (np.abs(uv) == 1).all()
    assert (uv.sum(axis=1) == 0).all()

    base_signals = {}
    for j, n in enumerate(FAST):
        tag = f"{n}_{2 * n}"
        # 1. Raw control: each coin gets v_{t,j} / 6
        base_signals[f"raw_{tag}"] = rv[:, :, j].astype("f8") / 6.0

        # 2. Relative ratio demeaned (exact integer zero-sum check)
        q6 = qv[:, :, j].astype("i4")
        d6 = 6 * q6 - q6.sum(axis=1, keepdims=True)  # exact integer, sum == 0
        denom = np.abs(d6).sum(axis=1, keepdims=True)
        base_signals[f"relratio_{tag}"] = np.where(denom > 0, d6 / np.maximum(denom, 1), 0.0)

        # 3. Relative spread rank top-3 / bottom-3
        base_signals[f"relrank_{tag}"] = uv[:, :, j].astype("f8") / 6.0

    # 4. Raw 7-pair equal-weight aggregate
    base_signals["raw_eq7"] = rv.astype("i4").sum(axis=2) / 42.0

    # 5. Relative ratio 7-pair equal-weight aggregate, demeaned, capped at |w| <= 0.5 per unit G
    a42 = qv.astype("i4").sum(axis=2)  # exact integer in [-7, 7]
    d42 = 6 * a42 - a42.sum(axis=1, keepdims=True)  # exact integer, sum == 0
    denom42 = np.abs(d42).sum(axis=1, keepdims=True)
    w_rel7 = np.where(denom42 > 0, d42 / np.maximum(denom42, 1), 0.0)
    peak = np.abs(w_rel7).max(axis=1, keepdims=True)
    w_rel7 = np.where(peak > 0.5, w_rel7 * (0.5 / np.maximum(peak, 0.5)), w_rel7)
    base_signals["relratio_eq7"] = w_rel7

    weights = {}
    for bname, bw in base_signals.items():
        assert np.isfinite(bw).all()
        assert np.abs(bw).sum(axis=1).max() <= 1.0 + 1e-12
        assert np.abs(bw).max() <= 0.5 + 1e-12
        if bname.startswith("rel"):
            assert np.abs(bw.sum(axis=1)).max() <= 1e-12, f"{bname}: not dollar-neutral"
        for sname, G in SCALES:
            w = np.ascontiguousarray(bw * G, dtype="f8")
            assert np.abs(w).sum(axis=1).max() <= G + 1e-11
            assert np.abs(w).max() <= G * 0.5 + 1e-11
            weights[f"{bname}_{sname}"] = w
    return base_signals, weights


def verify_eth_crosses(htimes, rv_all):
    """Verify every overlapping 1h ETH perpetual cross matches swing-ma-crosses."""
    eth_v = rv_all[:, COINS.index("ETH"), :]
    keep = htimes >= raw.end - 700 * raw.D
    changes = (np.diff(eth_v, axis=0, prepend=eth_v[:1]) // 2)[keep]
    tk = htimes[keep]
    ii, kk = np.nonzero(changes)
    ours = {(int(tk[a] - (raw.end - 700 * raw.D)), FAST[b], int(changes[a, b])) for a, b in zip(ii, kk)}
    ref_set = set()
    with gzip.open(STUDY_ROOT / "swing-ma-crosses" / "entry_signals.csv.gz", "rt") as fp:
        for row in csv.DictReader(fp):
            if row["feed"] == "perp" and row["interval"] == "1h":
                ref_set.add((int(row["minute"]), int(row["fast"]), int(row["direction"])))
    assert ours == ref_set, f"ETH 1h perp cross mismatch: +{len(ours-ref_set)} -{len(ref_set-ours)}"
    print(f"ETH 1h perp crosses matched swing-ma-crosses: {len(ours)} events", flush=True)


def verify_truncation(hmarks, rv_all, qv_all, uv_all, cuts):
    """Truncate raw hourly closes and verify bit-identical signals up to each cut."""
    for cut in cuts:
        sub = hmarks[: cut + 1]
        for c in range(6):
            np.testing.assert_array_equal(raw_votes_int(sub[:, c]), rv_all[: cut + 1, c, :])
        np.testing.assert_array_equal(relative_ratio_votes(sub), qv_all[: cut + 1])
        np.testing.assert_array_equal(relative_spread_rank(sub), uv_all[: cut + 1])
    print(f"truncation causality verified at cuts {cuts}", flush=True)


def stored(window):
    """Load saved hourly panel and reconstruct deterministic target weights."""
    with np.load(BASE / f"{window}_panel.npz") as z:
        t = z["decision"]
        _, weights = compute_weights(z["raw"], z["relratio"], z["relrank"])
    return t, weights


def record_csv(name, df, gz=False):
    path = BASE / (name + (".csv.gz" if gz else ".csv"))
    if "--check" in sys.argv:
        expected = pd.read_csv(path, float_precision="round_trip")
        pd.testing.assert_frame_equal(
            df.reset_index(drop=True).rename_axis(columns=None),
            expected,
            atol=1e-9,
            rtol=1e-10,
            check_dtype=False,
        )
    elif gz:
        df.to_csv(path, index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    else:
        df.to_csv(path, index=False)


def main():
    htimes, hmarks = load_hourly_perp()
    T = len(htimes)
    rv_all = np.stack([raw_votes_int(hmarks[:, c]) for c in range(6)], axis=1)
    qv_all = relative_ratio_votes(hmarks)
    uv_all = relative_spread_rank(hmarks)

    # Check ETH overlap against frozen swing-ma-crosses
    verify_eth_crosses(htimes, rv_all)

    # Direct integer sum check on sampled timestamps per coin
    for c in range(6):
        sample = np.arange(300, T, max(1, (T - 300) // 25))
        check_direct_sums(hmarks[:, c], rv_all[:, c, :], sample)
    print("direct integer sum audit passed for all 6 coins", flush=True)

    # Truncation causality check at 1/3 and 2/3 of older window
    old_first, old_days = WINDOWS["older"]
    old_i0 = int(htimes.searchsorted(old_first))
    old_i1 = int(htimes.searchsorted(old_first + old_days * raw.D))
    cuts = [old_i0 + (old_i1 - old_i0) // 3, old_i0 + 2 * (old_i1 - old_i0) // 3]
    verify_truncation(hmarks, rv_all, qv_all, uv_all, cuts)

    # Check raw cross deltas
    delta = np.diff(rv_all, axis=0, prepend=rv_all[:1])

    counts = []
    crosses = []
    entries = []
    activity = []
    params = []
    params_done = False

    for w in FIXED:
        first, days = WINDOWS[w]
        ts = np.arange((-first) % 60, days * raw.D - 5, 60, dtype="i8")
        abs_ts = first + ts
        assert np.all(abs_ts % 60 == 0)
        ix = htimes.searchsorted(abs_ts, "right") - 1
        assert ix.min() >= 255 and np.array_equal(htimes[ix], abs_ts)

        rv = rv_all[ix]
        qv = qv_all[ix]
        uv = uv_all[ix]
        base_sig, weights = compute_weights(rv, qv, uv)

        # Save panel
        panel_path = BASE / f"{w}_panel.npz"
        if "--check" in sys.argv:
            with np.load(panel_path) as old:
                np.testing.assert_array_equal(old["decision"], ts)
                np.testing.assert_array_equal(old["raw"], rv)
                np.testing.assert_array_equal(old["relratio"], qv)
                np.testing.assert_array_equal(old["relrank"], uv)
        else:
            np.savez_compressed(panel_path, decision=ts, raw=rv, relratio=qv, relrank=uv)

        # Entry signals (signs of the 23 base constructions, independent of G and execution)
        sig_cols = {"window": w, "decision": ts}
        for bname, bw in base_sig.items():
            sg = np.sign(bw).astype("i1")
            for c, coin in enumerate(COINS):
                sig_cols[f"{bname}_{coin}"] = sg[:, c]
        entries.append(pd.DataFrame(sig_cols))

        # Raw cross counts & events within [first, first + days * 1440)
        in_win = (htimes >= first) & (htimes < first + days * raw.D)
        dwin = delta[in_win]
        twin = htimes[in_win] - first
        for c, coin in enumerate(COINS):
            for j, n in enumerate(FAST):
                y = dwin[:, c, j]
                assert (np.abs(y) % 2 == 0).all()
                counts.append(
                    dict(window=w, coin=coin, fast=n, slow=2 * n, golden=int((y > 0).sum()), death=int((y < 0).sum()))
                )
        at, ci, fi = np.nonzero(dwin)
        crosses.append(
            pd.DataFrame(
                dict(
                    window=w,
                    coin=np.array(COINS)[ci],
                    fast=np.array(FAST)[fi],
                    decision=twin[at],
                    side=(dwin[at, ci, fi] // 2).astype("i1"),
                )
            )
        )

        # Activity summary for all 46 rules
        for rname, hw in weights.items():
            if not params_done:
                parts = rname.split("_")
                scale_tag = parts[-1]
                family = parts[0]
                pair_tag = "_".join(parts[1:-1])
                params.append(
                    dict(
                        rule=rname,
                        family=family,
                        pair=pair_tag,
                        scale=scale_tag,
                        target_gross=4.0 if scale_tag == "g4" else 1.0,
                        dollar_neutral=family.startswith("rel"),
                        decision_minutes=60,
                    )
                )
            activity.append(
                dict(
                    window=w,
                    rule=rname,
                    decisions=len(ts),
                    long_slots=int((hw > 0).sum()),
                    short_slots=int((hw < 0).sum()),
                    active_hours=int(hw.any(axis=1).sum()),
                    mean_gross=float(np.abs(hw).sum(axis=1).mean()),
                    max_gross=float(np.abs(hw).sum(axis=1).max()),
                    max_abs_weight=float(np.abs(hw).max()),
                    turnover_day=float(np.abs(np.diff(hw, axis=0, prepend=np.zeros((1, 6)))).sum() * 24.0 / len(ts)),
                    sign_flips=int((np.diff(np.sign(hw), axis=0) != 0).sum()),
                )
            )
        params_done = True
        print(f"window {w}: {len(ts)} hourly decisions, {len(at)} raw crosses", flush=True)

    count_df = pd.DataFrame(counts)
    cross_df = pd.concat(crosses, ignore_index=True)
    assert len(cross_df) == int(count_df.golden.sum() + count_df.death.sum())
    record_csv("parameters", pd.DataFrame(params), gz=False)
    record_csv("raw_counts", count_df, gz=False)
    record_csv("raw_crosses", cross_df, gz=True)
    record_csv("activity", pd.DataFrame(activity), gz=False)
    record_csv("entry_signals", pd.concat(entries, ignore_index=True), gz=True)
    print(
        f"saved {len(params)} rules, {len(cross_df)} raw crosses, "
        f"{sum(len(e) for e in entries)} hourly decision rows",
        flush=True,
    )


if __name__ == "__main__":
    main()
