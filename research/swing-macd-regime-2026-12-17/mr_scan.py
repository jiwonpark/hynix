"""Track A: Fast exact ETH perpetual 3-window scan of MACD combos & wider-TF regimes.

Uses verified s.accounts() minute bars (m+1 open execution, signed funding,
0.001 ETH step, 20 USDT min notional, 1x all-in/all-out) and exact 249-bar
rolling MACD(12, 26, 9) via dh_macd.so.
"""
import ctypes as ct
import gc
import hashlib
import os
import sys
import time
from pathlib import Path
import numpy as np
import pandas as pd

import safety as s
import four_state as raw

BASE = Path(__file__).resolve().parent
STUDY_ROOT = Path(os.environ["STUDY_ROOT"])
MDH_DIR = BASE.parent / "swing-macd-dh-2026-12-17"

lib = ct.CDLL(str(MDH_DIR / "dh_macd.so")).macd_dh
lib.argtypes = [ct.c_void_p, ct.c_int, ct.c_void_p, ct.c_void_p, ct.c_void_p, ct.c_void_p, ct.c_void_p]
lib.restype = None


def calc_macd(vals):
    arr = np.ascontiguousarray(vals, dtype="f8")
    n = len(arr)
    st = np.zeros(n, "i1")
    om = np.zeros(n, "f8")
    os_ = np.zeros(n, "f8")
    oh = np.zeros(n, "f8")
    odh = np.zeros(n, "f8")
    lib(arr.ctypes.data, n, st.ctypes.data, om.ctypes.data, os_.ctypes.data, oh.ctypes.data, odh.ctypes.data)
    return st, om, os_, oh, odh


def persistent_sign(x, start_idx=248):
    out = np.zeros(len(x), "i1")
    sg = np.sign(x[start_idx:]).astype("i1")
    loc = np.maximum.accumulate(np.where(sg != 0, np.arange(len(sg)), -1))
    out[start_idx:] = np.where(loc < 0, 0, sg[loc])
    return out


def sma(x, p):
    cs = np.r_[0.0, np.cumsum(x, dtype="f8")]
    out = np.full(len(x), np.nan)
    out[p - 1 :] = (cs[p:] - cs[:-p]) / p
    return out


def build_coin_features(coin):
    """Return dict of tf -> dict(t, c, st, s, h, dh, ma8, ma16, ma32, ma64, entries)."""
    ref = pd.read_csv(STUDY_ROOT / "swing-macd-slices" / "sources.csv")
    a, x = raw.perp(coin, True)
    b, y = raw.perp(coin, False)
    assert a[-1] + 5 == b[0]
    times = np.r_[a, b]
    vals = np.r_[x, y]
    assert np.all(np.diff(times) == 5) and times[-1] == raw.end
    daily = times % 1440 == 0
    digest = ref[(ref.source == "perp") & (ref.coin == coin)].digest.item()
    assert hashlib.sha256(times[daily].tobytes() + vals[daily].tobytes()).hexdigest() == digest

    feats = {}
    for tf_name, step in [("1h", 60), ("4h", 240), ("1d", 1440)]:
        mask = times % step == 0
        ut = times[mask]
        uv = np.ascontiguousarray(vals[mask], dtype="f8")
        st, om, os_, oh, odh = calc_macd(uv)
        v_dh = persistent_sign(odh, 248)
        v_hz = persistent_sign(oh, 248)
        prev_dh = np.r_[np.int8(0), v_dh[:-1]]
        prev_hz = np.r_[np.int8(0), v_hz[:-1]]
        flip_dh = np.where((prev_dh != 0) & (v_dh != 0) & (v_dh != prev_dh), v_dh, 0).astype("i1")
        flip_hz = np.where((prev_hz != 0) & (v_hz != 0) & (v_hz != prev_hz), v_hz, 0).astype("i1")

        # Entry impulse arrays (-1, 0, +1) — strictly independent of positions and regime!
        ent = {
            "dh": flip_dh,
            "dh_turn": np.where((flip_dh > 0) & (oh < 0), 1, np.where((flip_dh < 0) & (oh > 0), -1, 0)).astype("i1"),
            "hzero": flip_hz,
            "dh_pullback": np.where(
                (flip_dh > 0) & (os_ > 0) & (oh < 0), 1,
                np.where((flip_dh < 0) & (os_ < 0) & (oh > 0), -1, 0),
            ).astype("i1"),
        }
        feats[tf_name] = dict(
            t=ut, c=uv, st=st, m=om, s=os_, h=oh, dh=odh,
            ma8=sma(uv, 8), ma16=sma(uv, 16), ma32=sma(uv, 32), ma64=sma(uv, 64),
            ent=ent,
        )
    # Truncation causality sanity check on 4h and 1d
    for tf_name in ("4h", "1d"):
        f = feats[tf_name]
        cut = len(f["c"]) // 2
        st_c, _, _, oh_c, odh_c = calc_macd(f["c"][: cut + 1])
        np.testing.assert_array_equal(st_c, f["st"][: cut + 1])
        np.testing.assert_array_equal(odh_c, f["dh"][: cut + 1])
    return feats


def build_regimes(feats, tf_name):
    """Map wider-TF completed candle regimes onto tf_name's bar grid (strictly <= t)."""
    f = feats[tf_name]
    ut = f["t"]
    fd = feats["1d"]
    ix_d_raw = fd["t"].searchsorted(ut, "right") - 1
    assert ix_d_raw[ut >= raw.old].min() >= 248
    ix_d = np.maximum(ix_d_raw, 0)
    assert np.all(fd["t"][ix_d[ut >= raw.old]] <= ut[ut >= raw.old])

    reg = {
        "none": np.zeros(len(ut), "i1"),
        "d_ma16_32": np.where(fd["ma16"][ix_d] > fd["ma32"][ix_d], 1, np.where(fd["ma16"][ix_d] < fd["ma32"][ix_d], -1, 0)).astype("i1"),
        "d_ma32_64": np.where(fd["ma32"][ix_d] > fd["ma64"][ix_d], 1, np.where(fd["ma32"][ix_d] < fd["ma64"][ix_d], -1, 0)).astype("i1"),
        "d_c_ma32": np.where(fd["c"][ix_d] > fd["ma32"][ix_d], 1, np.where(fd["c"][ix_d] < fd["ma32"][ix_d], -1, 0)).astype("i1"),
    }
    if tf_name in ("1h", "4h"):
        htf = "4h" if tf_name == "1h" else "1d"
        fh = feats[htf]
        ix_h_raw = fh["t"].searchsorted(ut, "right") - 1
        assert ix_h_raw[ut >= raw.old].min() >= 248
        ix_h = np.maximum(ix_h_raw, 0)
        assert np.all(fh["t"][ix_h[ut >= raw.old]] <= ut[ut >= raw.old])
        reg["htf_s"] = np.sign(fh["s"][ix_h]).astype("i1")
        reg["htf_h"] = np.sign(fh["h"][ix_h]).astype("i1")
        reg["htf_dh"] = np.sign(fh["dh"][ix_h]).astype("i1")
        reg["d_sh"] = np.where((fd["s"][ix_d] > 0) & (fd["h"][ix_d] > 0), 1, np.where((fd["s"][ix_d] < 0) & (fd["h"][ix_d] < 0), -1, 0)).astype("i1")
        # Mark mixed (0) in d_sh with special value 2? Wait: in sim, if reg_name == 'none', allow both; else require reg == d!
    return reg


def sim_eth_1x(ent, reg_arr, reg_none, exit_mode, h, dh, c, ma8, exec_open, bar_close, bar_fund, fee_rate):
    """Fast exact 1x all-in/all-out ETH perpetual backtest on one window's bar array."""
    n = len(ent)
    cash = 1000.0
    high = 1000.0
    dd = 0.0
    pos = 0.0  # ETH units (0.001 step)
    entry_px = 0.0
    nc = 0
    wins = 0
    fees = 0.0
    streak = 0
    in_mkt = 0
    entry_fee = 0.0
    pos_fund = 0.0

    for i in range(n - 1):  # last bar doesn't open; marked at n-1
        if pos != 0.0:
            in_mkt += 1
            fnd = -pos * bar_fund[i]
            cash += fnd
            pos_fund += fnd
            eq = cash + pos * bar_close[i]
            if eq <= 0.0:
                return -100.0, -100.0, nc, (100.0 * wins / nc if nc else 0.0), fees, 100.0 * in_mkt / n
            if eq > high:
                high = eq
            cur_dd = 100.0 * (eq / high - 1.0)
            if cur_dd < dd:
                dd = cur_dd

        op = exec_open[i]
        if op <= 0.0:
            continue

        de = int(ent[i])
        rg = int(reg_arr[i])
        allow = reg_none or (rg == de)
        d_qual = de if (de != 0 and allow) else 0

        if pos != 0.0:
            side = 1 if pos > 0.0 else -1
            want = False
            if d_qual * side < 0:
                want = True
            elif exit_mode == "dh_flip":
                if side * dh[i] < 0.0:
                    want = True
            elif exit_mode == "dh_2":
                streak = streak + 1 if side * dh[i] < 0.0 else 0
                if streak >= 2:
                    want = True
            elif exit_mode == "h_zero":
                if side * h[i] < 0.0:
                    want = True
            elif exit_mode == "ma8":
                mv = ma8[i]
                if mv == mv and side * (c[i] - mv) < 0.0:
                    want = True

            if want:
                fee = abs(pos) * op * fee_rate
                pnl = pos * (op - entry_px) + pos_fund - entry_fee - fee
                nc += 1
                if pnl > 0.0:
                    wins += 1
                cash += pos * op - fee
                fees += fee
                pos = 0.0
                streak = 0
                if cash <= 0.0:
                    return -100.0, -100.0, nc, (100.0 * wins / nc if nc else 0.0), fees, 100.0 * in_mkt / n
                if cash > high:
                    high = cash
                cur_dd = 100.0 * (cash / high - 1.0)
                if cur_dd < dd:
                    dd = cur_dd

        if pos == 0.0 and d_qual != 0:
            sz = int((cash / op) * 1000.0) / 1000.0
            if sz * op >= 20.0:
                fee = sz * op * fee_rate
                pos = sz * d_qual
                entry_px = op
                entry_fee = fee
                pos_fund = 0.0
                streak = 0
                cash -= pos * op + fee
                fees += fee

    # Final mark
    if pos != 0.0:
        fnd = -pos * bar_fund[n - 1]
        cash += fnd
    eq = cash + pos * bar_close[n - 1]
    if eq < 0.0:
        eq = 0.0
    return (eq / 1000.0 - 1.0) * 100.0, dd, nc, (100.0 * wins / nc if nc else 0.0), fees, 100.0 * in_mkt / n


def build_combo_list():
    entries = ["dh", "dh_turn", "hzero", "dh_pullback"]
    exits = ["reverse", "dh_flip", "dh_2", "h_zero", "ma8"]
    combos = []
    for tf in ("1h", "4h", "1d"):
        regs = ["none", "htf_s", "htf_h", "htf_dh", "d_sh", "d_ma16_32", "d_ma32_64", "d_c_ma32"] if tf != "1d" else ["none", "d_ma16_32", "d_ma32_64", "d_c_ma32"]
        for en in entries:
            for ex in exits:
                for rg in regs:
                    combos.append((tf, en, ex, rg))
    return combos


def main():
    t0 = time.time()
    feats = build_coin_features("ETH")
    reg_maps = {tf: build_regimes(feats, tf) for tf in ("1h", "4h", "1d")}
    combos = build_combo_list()
    print(f"Loaded ETH features; scanning {len(combos)} combos x 3 windows x 3 fees = {len(combos)*9} runs", flush=True)

    # Extract per-window ETH execution arrays once (m+1 open, bar close, bar-summed funding)
    eth_j = s.A.index("ETH")
    win_data = {}
    for w, first, z in s.accounts():
        n_min = len(z) - 1
        # z[k] is bar ending at first + k; minute open at first + k is z[k+1, j, 0]
        # So for decision at offset m (first + m), execution at m+1 is minute [m+1, m+2], open = z[m+2, j, 0]!
        fund_cum = np.r_[0.0, np.cumsum(z[1:, eth_j, 4], dtype="f8")]
        win_data[w] = {}
        for tf_name, step in [("1h", 60), ("4h", 240), ("1d", 1440)]:
            ts = np.arange((-first) % step, n_min - 5, step, dtype="i8")
            f = feats[tf_name]
            ix = f["t"].searchsorted(first + ts, "right") - 1
            assert ix.min() >= 248 and np.array_equal(f["t"][ix], first + ts)
            exec_open = z[ts + 2, eth_j, 0].copy()
            bar_close = z[ts, eth_j, 3].copy()
            # Sum funding over (ts[i-1], ts[i]] (since ts[0] is start, no funding accrued yet while flat)
            prev_ts = np.r_[ts[0], ts[:-1]]
            bar_fund = fund_cum[ts] - fund_cum[prev_ts]
            win_data[w][tf_name] = (ix, exec_open, bar_close, bar_fund)
        del z
        gc.collect()

    rows = []
    for tf, en, ex, rg in combos:
        f = feats[tf]
        ent_all = f["ent"][en]
        reg_all = reg_maps[tf][rg]
        reg_none = rg == "none"
        cid = f"{tf}_{en}_{ex}_{rg}"
        for bp in (5, 2, 0):
            fr = bp / 10000.0
            rec = {"combo": cid, "tf": tf, "entry": en, "exit": ex, "regime": rg, "fee_bp": bp}
            for w in ("older", "middle", "recent"):
                ix, eo, bc, bf = win_data[w][tf]
                net, dd, nc, wr, fe, pct_in = sim_eth_1x(
                    ent_all[ix], reg_all[ix], reg_none, ex,
                    f["h"][ix], f["dh"][ix], f["c"][ix], f["ma8"][ix],
                    eo, bc, bf, fr,
                )
                rec[f"{w}_net"] = net
                rec[f"{w}_dd"] = dd
                rec[f"{w}_n"] = nc
                rec[f"{w}_wr"] = wr
                rec[f"{w}_in"] = pct_in
            rec["worst_net"] = min(rec["older_net"], rec["middle_net"], rec["recent_net"])
            rec["worst_dd"] = min(rec["older_dd"], rec["middle_dd"], rec["recent_dd"])
            rec["mean_net"] = (rec["older_net"] + rec["middle_net"] + rec["recent_net"]) / 3.0
            rec["total_n"] = rec["older_n"] + rec["middle_n"] + rec["recent_n"]
            rec["all3_pos"] = (rec["older_net"] > 0) and (rec["middle_net"] > 0) and (rec["recent_net"] > 0)
            rows.append(rec)

    df = pd.DataFrame(rows)
    df.to_csv(BASE / "eth_combo_scan.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    print(f"Done in {time.time()-t0:.1f}s. Saved {len(df)} rows.", flush=True)

    for bp in (5, 2, 0):
        sub = df[df.fee_bp == bp]
        n_pos = int(sub.all3_pos.sum())
        print(f"\n=== Fee {bp} bp/side: {n_pos} / {len(sub)} combos positive in ALL 3 windows ===")

    s5 = df[df.fee_bp == 5].copy()
    print("\n=== ALL-3 POSITIVE at 5 bp (sorted by worst_net desc) ===")
    p5 = s5[s5.all3_pos].sort_values("worst_net", ascending=False)
    if len(p5):
        print(p5[["combo", "older_net", "middle_net", "recent_net", "worst_dd", "total_n", "older_in"]].head(20).round(2).to_string(index=False))
    else:
        print("None!")

    print("\n=== OLDER-ONLY TOP 10 at 5 bp (pseudo-OOS check on middle & recent) ===")
    o10 = s5[s5.older_n >= 15].sort_values("older_net", ascending=False).head(10)
    print(o10[["combo", "older_net", "middle_net", "recent_net", "worst_dd", "older_n", "middle_n", "recent_n"]].round(2).to_string(index=False))
    print(f"  Older-top-10 median: older={o10.older_net.median():+.1f}%, middle={o10.middle_net.median():+.1f}%, recent={o10.recent_net.median():+.1f}%")

    print("\n=== OVERALL TOP 15 at 5 bp by worst_net (in-sample diagnostic) ===")
    t15 = s5[s5.total_n >= 30].sort_values("worst_net", ascending=False).head(15)
    print(t15[["combo", "older_net", "middle_net", "recent_net", "worst_dd", "total_n", "older_in"]].round(2).to_string(index=False))


if __name__ == "__main__":
    main()
